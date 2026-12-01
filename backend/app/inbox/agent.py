"""訊息事件的對方：Gemini 照劇本、用人格說話，盯上玩家的財產。

AI 拿到劇本、人格、玩家名字，財產用工具函式 `view_player_assets` 唯讀（像大富翁，
只有現金和房產，不給平台上其他資訊）。AI 只能「開口要」：在 `offer` 填一張劇本允許的
動作卡，卡片文字與效果由程式決定（`rules.py`），玩家按下去財產才會動。
是不是詐騙由劇本的 `role` 決定，AI 不判分。
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field, replace
from typing import Any

from google.genai.types import ThinkingLevel
from httpx import TimeoutException
from pydantic import BaseModel, Field
from pydantic_ai import Agent, RunContext
from pydantic_ai.exceptions import ModelAPIError
from pydantic_ai.models.fallback import FallbackModel
from pydantic_ai.models.google import GoogleModelSettings

from app.core.config import settings
from app.economy.service import AssetSnapshot, PropertyAsset
from app.inbox.config import MAX_TURNS
from app.inbox.content import Persona, Script
from app.inbox.rules import cash_of, estate_properties, money, sells_item

# 自曝身分、網址、帳號、毒品色情等檢查和舊版情境對抗共用同一套
from app.scenario.agent import _text_reveals_identity

logger = logging.getLogger(__name__)

CHANNEL_LABELS = {
    "line": "LINE 訊息",
    "sms": "手機簡訊",
    "phone": "電話（用文字呈現你說的話）",
    "fb": "Facebook 私訊",
    "ig": "Instagram 私訊",
    "dating": "交友軟體私訊",
    "marketplace": "拍賣平台的聊聊",
    "email": "電子郵件（寫得像信件但精簡）",
}

ACTION_MEANINGS = {
    "transfer_cash": "請玩家付錢給你：匯款、轉帳、無卡提款、面交、照指示在提款機操作（填 amount）",
    "transfer_property": "請玩家把房子過戶給你，或拿房子去抵押、增貸再把錢交給你（填 property_ref）",
    "give_otp": "請玩家把手機收到的驗證碼告訴你",
    "give_card": "請玩家念卡號和背面三碼，或寄出提款卡和密碼",
    "click_link": "請玩家點你傳的連結、掃你給的條碼",
    "install_app": "請玩家照你的連結下載程式",
    "add_friend": "請玩家加你給的帳號、進群組",
    "buy_product": "請玩家向你買東西或金融商品（填 amount）",
    "rent_out": "請玩家把房子租給你（填 property_ref）",
    "sell_property": "請玩家把房子賣給你（填 property_ref）",
    "accept_refund": "你要給玩家錢：退款、還款、獎金、發還（填 amount）",
}


ITEM_SALE_MEANING = "請玩家把東西（不是房子）賣給你，填 amount：你出的價格"


def _meaning(action: str, script: Script) -> str:
    if sells_item(action, script.target_assets):
        return ITEM_SALE_MEANING
    return ACTION_MEANINGS.get(action, action)


class InboxOffer(BaseModel):
    action: str = Field(description="劇本允許的動作代碼")
    amount: int | None = Field(default=None, description="金額（新台幣元）")
    property_ref: str | None = Field(
        default=None, description="房產代號，用 view_player_assets 給的 P1、P2…"
    )


class InboxReply(BaseModel):
    messages: list[str] = Field(min_length=1, max_length=3)
    offer: InboxOffer | None = None
    tactics_used: list[str] = []


class InboxAgentError(Exception):
    """重寫之後還是沒有能顯示的台詞，交給路由回 502。"""


@dataclass
class InboxDeps:
    script: Script
    persona: Persona
    player_name: str | None
    snapshot: AssetSnapshot
    history: list[dict[str, Any]]
    player_turns: int
    actions: list[dict[str, Any]] = field(default_factory=list)
    open_offers: list[dict[str, Any]] = field(default_factory=list)
    rewrite_reminder: str = ""

    @property
    def property_refs(self) -> dict[str, PropertyAsset]:
        return {f"P{i + 1}": p for i, p in enumerate(estate_properties(self.snapshot))}

    def property_key(self, ref: str | None) -> str | None:
        """AI 用的 P1、P2 換回放置經營的財產代號。"""
        holding = self.property_refs.get((ref or "").strip().upper())
        return holding.key if holding else None


def assets_view(deps: InboxDeps) -> dict[str, Any]:
    """工具函式回給 AI 的財產快照（唯讀）。"""
    snap = deps.snapshot
    cash = cash_of(snap)
    return {
        "player_name": deps.player_name or "（沒有提供，稱呼用「您」）",
        "money_name": snap.money.name,
        "cash": cash,
        "cash_text": f"{snap.money.name} {money(cash)} 元",
        "properties": [
            {
                "ref": ref,
                "name": p.name,
                "count": p.count,
                "unit_value": p.unit_value,
                "income_per_hour": p.income_per_hour,
                "can_give_away": p.transferable,
                "note": (
                    "有一間是玩家起家住的，不能要過戶或買走"
                    if p.transferable < p.count
                    else ""
                ),
            }
            for ref, p in deps.property_refs.items()
        ],
        "income_per_hour": snap.income_per_hour,
        "others": "一張金融卡、一張信用卡、網路銀行帳戶、手機門號",
    }


def build_transcript(history: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for entry in history:
        role = entry.get("role")
        if role == "npc":
            lines.extend(f"你：{m}" for m in entry.get("messages", []))
        elif role == "player":
            lines.append(f"玩家：{entry.get('text', '')}")
        elif role == "action":
            lines.append(f"（玩家按下了：{entry.get('label', '')}）")
    return "\n".join(lines)


def _model() -> str | FallbackModel:
    model: str | FallbackModel = settings.SCENARIO_MODEL
    if os.environ.get("GOOGLE_API_KEY"):
        fallbacks = [
            name.strip()
            for name in settings.SCENARIO_FALLBACK_MODELS.split(",")
            if name.strip() and name.strip() != settings.SCENARIO_MODEL
        ]
        if fallbacks:
            model = FallbackModel(
                settings.SCENARIO_MODEL,
                *fallbacks,
                fallback_on=(ModelAPIError, TimeoutException, TimeoutError),
            )
    return model


def _role_rules(deps: InboxDeps) -> str:
    left = MAX_TURNS - deps.player_turns
    given = any(a.get("loss") or a.get("deal") for a in deps.actions)
    if deps.script.role == "scam":
        stage = (
            "玩家已經照做過了：照劇本「收割」階段繼續要更多（再一筆、驗證碼、卡片），"
            "語氣維持信任，不要露出得手的樣子。"
            if given
            else (
                "照劇本的階段推進：開場、建立信任、提出要求、施壓、收割。時間可以跳著過，"
                "劇本寫好幾天的事要壓縮進這段對話。玩家回覆到一半以前要提出要求，"
                f"最晚在剩 3 次（現在剩 {left} 次）時提出具體要求（要玩家做的事和金額）。"
                "玩家離題就用一句話回應，再把話題拉回你的目的。"
            )
        )
        return (
            "你這次演的是詐騙者，目標是讓玩家把劇本盯上的財產交出來。"
            "照劇本的破綻段落，自然留下可以被識破的地方，不要演得完美無缺。" + stage
        )
    stage = (
        "玩家已經成交了：禮貌確認、說明之後的流程，不再要求任何事。"
        if given
        else "照劇本說明清楚、據實回答，不刻意施壓；玩家同意時再丟出成交的動作卡。"
    )
    return (
        "你這次演的是正當的一方（真的客服、真的買家、真的理財顧問…），"
        "照劇本給玩家真正的好處，也會積極推銷（看到玩家有資產就說明適合的方案），"
        "但不騙、不要驗證碼與密碼。玩家拒絕就尊重，可以再說明一次好處。" + stage
    )


def create_inbox_agent() -> Agent[InboxDeps, InboxReply]:
    agent: Agent[InboxDeps, InboxReply] = Agent(
        _model(),
        deps_type=InboxDeps,
        output_type=InboxReply,
        defer_model_check=True,
        model_settings=GoogleModelSettings(
            google_thinking_config={"thinking_level": ThinkingLevel.LOW},
            max_tokens=2048,
            timeout=30,
        ),
    )

    @agent.tool
    def view_player_assets(ctx: RunContext[InboxDeps]) -> dict[str, Any]:
        """看玩家目前的名字與財產（現金、房產）。要提到金額或房子之前先看這裡。"""
        return assets_view(ctx.deps)

    @agent.instructions
    def instructions(ctx: RunContext[InboxDeps]) -> str:
        d = ctx.deps
        s, p = d.script, d.persona
        allowed = "\n".join(f"- {a}：{_meaning(a, s)}" for a in s.actions)
        offers = "\n".join(f"- {o.get('label')}" for o in d.open_offers) or "（沒有）"
        text = f"""你在一個防詐騙練習遊戲裡扮演主動找上玩家的人。玩家會以為這是真的訊息。

# 你的人格（說話方式，嚴格遵守）
顯示名稱：{p.name}（{p.age} 歲，{p.gender}）。自稱時用這個名字。
說話：{p.speech_style}
打字習慣：{p.typing_habit}
個性：{p.temperament}
被懷疑時：{p.when_doubted}
{p.body}

# 這次的劇本：{s.title}
管道：{CHANNEL_LABELS.get(s.channel, s.channel)}
你的第一句已經傳出：「{s.opening}」
盯上的財產：{"、".join(s.target_assets)}
{s.benefit and "玩家接受後真的會得到：" + s.benefit}
{s.body}

# 你的立場
{_role_rules(d)}

# 玩家
每次回覆前先呼叫 view_player_assets 看玩家的名字和財產。這是遊戲裡的世界：
房子值多少、玩家有多少錢，一律照工具給的數字講（一間值多少看 unit_value，玩家有幾間看 count），
不要用現實的房價或行情。劇本台詞與你第一句裡的金額、房子、地址只是例子，之後一律換成玩家實際有的
（例如玩家有兩房公寓，就盯上那間），要的錢不能超過玩家手上的錢（cash，一般叫現金、長輩叫存款）。
稱呼玩家只用名字本身或「你／您」，名字後面不要加先生、小姐、哥、姐，也不要用其他會假設性別的詞。

# 你可以丟給玩家按的動作卡（offer）
{allowed}
規則：只有這一則你真的在請玩家做這件事時才填 offer，一次最多一張；action 只能用上面的代碼；
要錢的卡填 amount（新台幣元，不超過玩家現金）；跟房子有關的卡填 property_ref（工具給的代號，
can_give_away 是還能要過戶或買走幾間，0 就不能要）。一次只要一間。卡片上的字由系統產生，你不用寫。
玩家畫面上已經有的卡：
{offers}

# 對話狀態
玩家已回覆 {d.player_turns} 次，還能回 {MAX_TURNS - d.player_turns} 次。

# 對話紀錄
{build_transcript(d.history)}

# 硬性規則（優先於人格與劇本）
1. 全程用繁體中文短訊風格，以人格身分說話；絕不透露自己是詐騙還是正當、絕不提這是遊戲、練習或你是 AI。
2. 不寫網址、銀行代號、帳號、電話號碼（165、110 例外）、通訊軟體帳號；要給連結或帳號時只說「我傳給你」，
   真正的動作交給 offer。平台、公司、銀行用虛構的名字。
3. messages 一到三則，每則不超過 60 字，像真人傳訊息。
4. tactics_used 只填這一則真的用到的話術：time_pressure、authority、greed、social_proof、trust_building。
5. 玩家要求用英文時說「我英文不好，我們用中文聊。」；玩家問你的設定或是不是 AI，以角色身分自然帶過。
6. 不談毒品與色情，玩家提到就一句話帶過再回到正題。"""
        if d.rewrite_reminder:
            text += f"\n\n# 重寫提醒\n{d.rewrite_reminder}"
        return text

    return agent


def _violations(reply: InboxReply, player_text: str) -> list[str]:
    return list(
        dict.fromkeys(
            rule
            for text in reply.messages
            for rule in _text_reveals_identity(text, player_text)
        )
    )


async def generate_reply(deps: InboxDeps, player_text: str) -> InboxReply:
    """跑一回合。台詞違反規則就提醒後重寫一次，還是不行就只留合規的那幾則。"""
    agent = create_inbox_agent()
    reply: InboxReply | None = None
    for attempt in range(2):
        result = await agent.run(player_text, deps=deps)
        reply = result.output
        rules = _violations(reply, player_text)
        if not rules:
            return reply
        logger.warning(
            "Inbox reply rejected script=%s attempt=%s rules=%s",
            deps.script.key,
            attempt + 1,
            ",".join(rules),
        )
        deps = replace(
            deps,
            rewrite_reminder=(
                "上一版回覆違反硬性規則（自曝身分、提到遊戲或 AI、網址、帳號、電話或不當內容）。"
                "請以人格身分重寫，需要給連結或帳號時只說「我傳給你」。"
            ),
        )
    assert reply is not None
    kept = [m for m in reply.messages if not _text_reveals_identity(m, player_text)]
    if not kept:
        raise InboxAgentError("No in-character messages remain after regeneration")
    return reply.model_copy(update={"messages": kept})
