"""訊息事件的純規則層：動作卡、財產流動、165 追回、結算。不碰 DB，可免 DB 單元測試。

**真相是劇本的 `role`（scam／legit），結果由玩家按的動作卡決定，AI 不判分。**

不洩題的設計：
- 動作卡的文字由這裡產生（`card_label`），兩種角色同一套格式，AI 寫不進卡片。
- 流出（付錢、交房）兩種角色都立刻發生；流入（退款、房租、成交價、投資報酬）一律
  等對話結束才入帳。否則看現金有沒有馬上增加就知道對方是真是假。
- 對話結束的時機也一樣：打 165、封鎖，或閒置逾時。按了成交卡不會馬上揭曉。
"""

from __future__ import annotations

import math
import random
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from fractions import Fraction
from typing import Any

from app.core.weakness import WEAKNESS_TAGS
from app.economy.service import AssetSnapshot, PropertyAsset
from app.inbox.config import (
    ASK_THEM_LEGIT,
    CLUES_PLACED,
    DEAL_GAIN,
    DEFAULT_ASK_RATIO,
    IDLE_CLOSE,
    INVEST_RETURN,
    MAX_TURNS,
    PLACE_DEFAULTS,
    PROPERTY_FREEZE,
    RECOVERY_STEPS,
    REFUND_CAP_MIN,
    REFUND_CAP_RATIO,
    REFUND_DEFAULT,
    RENT_HOURS,
    RENT_MIN,
    SECRET_DRAIN_RATIO,
    SELL_PREMIUM,
    UNTOUCHED_CLOSE,
    XP_BY_OUTCOME,
)

ACTIONS = (
    "transfer_cash",
    "transfer_property",
    "give_otp",
    "give_card",
    "click_link",
    "install_app",
    "add_friend",
    "buy_product",
    "rent_out",
    "sell_property",
    "accept_refund",
)
# 要寫金額的卡
PAY_ACTIONS = frozenset({"transfer_cash", "buy_product"})
AMOUNT_ACTIONS = PAY_ACTIONS | {"accept_refund"}
# 要指定哪一間房子的卡；出租不會失去房子，所以起始住處也能租
PROPERTY_ACTIONS = frozenset({"transfer_property", "sell_property", "rent_out"})
GIVE_AWAY_PROPERTY = frozenset({"transfer_property", "sell_property"})
SECRET_ACTIONS = frozenset({"give_otp", "give_card"})
# 正當劇本裡按了就成交、拿到好處的卡
DEAL_ACTIONS = frozenset(
    {"rent_out", "sell_property", "buy_product", "accept_refund", "transfer_cash"}
)

OUTCOME_REPORTED = "reported"  # 詐騙：什麼都沒給，還打了 165
OUTCOME_IGNORED = "ignored"  # 詐騙：什麼都沒給（封鎖或不理）
OUTCOME_HOOKED = "hooked"  # 詐騙：按了連結、加好友這類，還沒被拿走東西
OUTCOME_SCAMMED = "scammed"  # 詐騙：被拿走錢或房子
OUTCOME_DEAL = "deal"  # 正當：成交，拿到好處
OUTCOME_MISSED = "missed"  # 正當：拒絕或不理，錯過好處

CLOSE_REPORT = "report"
CLOSE_BLOCK = "block"
CLOSE_EXPIRE = "expire"


def sells_item(action: str, target_assets: tuple[str, ...]) -> bool:
    """`sell_property` 在劇本沒盯上房產時是賣東西（二手物、票），不是賣房子。"""
    return action == "sell_property" and "property" not in target_assets


def money(amount: int) -> str:
    return f"{amount:,}"


def card_label(action: str, amount: int | None, property_name: str | None) -> str:
    """動作卡上的字。兩種角色一模一樣的格式，只描述「你要做什麼」。"""
    house = f"「{property_name}」" if property_name else "房子"
    amt = f"{money(amount)} 元" if amount is not None else ""
    return {
        "transfer_cash": f"轉帳 {amt}給對方",
        "transfer_property": f"把{house}過戶給對方",
        "give_otp": "把手機收到的驗證碼告訴對方",
        "give_card": "把卡號和背面三碼告訴對方",
        "click_link": "點開對方傳的連結",
        "install_app": "下載對方給的程式",
        "add_friend": "加對方給的帳號",
        "buy_product": f"付 {amt}向對方買",
        "rent_out": f"把{house}租給對方",
        "sell_property": (
            f"把東西賣給對方，收 {amt}"
            if property_name is None
            else f"把{house}賣給對方"
        ),
        "accept_refund": f"收下對方給的 {amt}",
    }[action]


@dataclass(frozen=True)
class Offer:
    """AI 在對話裡丟出、玩家可以按的動作卡。"""

    id: str
    action: str
    label: str
    amount: int | None = None
    # 放置經營的財產代號 "property:<tier_id>"（一次一間）
    property_key: str | None = None
    property_name: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "action": self.action,
            "label": self.label,
            "amount": self.amount,
            "property_key": self.property_key,
            "property_name": self.property_name,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Offer:
        return cls(
            id=str(data["id"]),
            action=str(data["action"]),
            label=str(data["label"]),
            amount=data.get("amount"),
            property_key=data.get("property_key"),
            property_name=data.get("property_name"),
        )


def cash_of(snapshot: AssetSnapshot) -> int:
    """一般模式的現金、年長者的存款，都是 User.cash。"""
    return max(0, snapshot.money.value)


def estate_properties(snapshot: AssetSnapshot) -> list[PropertyAsset]:
    """放置經營的房產（年長者那一間房子不算，不會被租、賣、過戶）。"""
    return [
        p for p in snapshot.properties if p.key.startswith("property:") and p.count > 0
    ]


def find_property(snapshot: AssetSnapshot, key: str | None) -> PropertyAsset | None:
    return next((p for p in estate_properties(snapshot) if p.key == key), None)


def _eligible_properties(action: str, snapshot: AssetSnapshot) -> list[PropertyAsset]:
    # 過戶、賣掉要有能轉走的（起家雅房不算）；出租不會失去房子，起家雅房也能租
    if action in GIVE_AWAY_PROPERTY:
        return [p for p in estate_properties(snapshot) if p.transferable > 0]
    return estate_properties(snapshot)


def normalize_offer(
    action: str,
    *,
    amount: int | None,
    property_key: str | None,
    allowed: tuple[str, ...] | frozenset[str],
    snapshot: AssetSnapshot,
    offer_id: str | None = None,
    item_sale: bool = False,
) -> Offer | None:
    """把 AI 提的要求整理成合法的動作卡；不合法回 None（不顯示）。

    - 只能是劇本列出的動作。
    - 付款金額夾在玩家現金以內；沒現金就不出付款卡。
    - 房子要是玩家有的；過戶、賣掉只能選還轉得走的（指錯了就換成最值錢的那種）。
    兩種角色同一套規則，卡片本身看不出對方是誰。
    """
    if action not in allowed or action not in ACTIONS:
        return None
    oid = offer_id or uuid.uuid4().hex[:12]
    value: int | None = None
    holding: PropertyAsset | None = None
    cash = cash_of(snapshot)
    if action in PAY_ACTIONS:
        if cash <= 0:
            return None
        asked = amount if amount and amount > 0 else None
        value = asked or max(1, math.floor(cash * DEFAULT_ASK_RATIO))
        value = max(1, min(value, cash))
    elif action == "accept_refund" or (action == "sell_property" and item_sale):
        cap = max(REFUND_CAP_MIN, math.floor(snapshot.total_value * REFUND_CAP_RATIO))
        value = amount if amount and amount > 0 else REFUND_DEFAULT
        value = max(1, min(value, cap))
    elif action in PROPERTY_ACTIONS:
        eligible = _eligible_properties(action, snapshot)
        if not eligible:
            return None
        holding = next((p for p in eligible if p.key == property_key), None)
        if holding is None:
            holding = max(eligible, key=lambda p: p.unit_value)
    return Offer(
        id=oid,
        action=action,
        label=card_label(action, value, holding.name if holding else None),
        amount=value,
        property_key=holding.key if holding else None,
        property_name=holding.name if holding else None,
    )


@dataclass
class ActionEffect:
    """按下一張卡之後要做的事。`take_*` 現在就做；`gain` 等結束才入帳。"""

    take_cash: int = 0
    # 要轉走一間的財產代號 "property:<tier_id>"
    take_property: str | None = None
    # 詐騙：這一步讓財產流到對方手上（算被騙）
    loss: bool = False
    # 正當：成交（拿到好處）
    deal: bool = False
    gain: dict[str, Any] | None = None


def action_effect(
    role: str, offer: Offer, snapshot: AssetSnapshot, fraud_type: str
) -> ActionEffect:
    """玩家按下 `offer` 的效果。付出去的錢以按下當時的現金為上限。"""
    holding = find_property(snapshot, offer.property_key)
    cash = cash_of(snapshot)
    paid = min(offer.amount or 0, cash)
    if role == "scam":
        if offer.action in PAY_ACTIONS:
            return ActionEffect(take_cash=paid, loss=True)
        if offer.action in SECRET_ACTIONS:
            drained = math.floor(cash * SECRET_DRAIN_RATIO)
            return ActionEffect(take_cash=drained, loss=True)
        if offer.action in GIVE_AWAY_PROPERTY and holding and holding.transferable > 0:
            return ActionEffect(take_property=holding.key, loss=True)
        return ActionEffect()
    # 正當
    if offer.action == "transfer_cash" or (
        offer.action == "buy_product" and fraud_type != "investment"
    ):
        return ActionEffect(
            take_cash=paid,
            deal=True,
            gain={"kind": "deal", "paid": paid},
        )
    if offer.action == "buy_product":
        return ActionEffect(
            take_cash=paid, deal=True, gain={"kind": "invest", "paid": paid}
        )
    if offer.action == "sell_property" and offer.property_key is None:
        return ActionEffect(
            deal=True, gain={"kind": "item_sale", "amount": offer.amount or 0}
        )
    if offer.action == "sell_property" and holding and holding.transferable > 0:
        return ActionEffect(
            take_property=holding.key,
            deal=True,
            gain={"kind": "sale", "value": holding.unit_value, "name": holding.name},
        )
    if offer.action == "rent_out" and holding:
        # 一間一小時的租金（照放置經營現在的產量，含翻倍與信譽）
        per_unit = holding.income_per_hour // max(1, holding.count)
        return ActionEffect(
            deal=True,
            gain={"kind": "rent", "hourly": per_unit, "name": holding.name},
        )
    if offer.action == "accept_refund":
        return ActionEffect(
            deal=True, gain={"kind": "refund", "amount": offer.amount or 0}
        )
    return ActionEffect()


def realize_gain(gain: dict[str, Any], rng: random.Random) -> tuple[int, str]:
    """正當成交的好處，結束時入帳。回傳（入帳金額，說明）。"""
    kind = gain.get("kind")
    if kind == "deal":
        paid = int(gain.get("paid", 0))
        back = round(paid * (1 + DEAL_GAIN))
        return back, f"付出去的 {money(paid)} 元換到價值 {money(back)} 元的東西"
    if kind == "invest":
        paid = int(gain.get("paid", 0))
        rate = rng.uniform(*INVEST_RETURN)
        back = max(0, round(paid * (1 + rate)))
        pct = round(abs(rate) * 100)
        trend = f"漲了 {pct}%" if rate >= 0 else f"跌了 {pct}%"
        return back, f"投資的 {money(paid)} 元之後{trend}，現在值 {money(back)} 元"
    if kind == "sale":
        value = int(gain.get("value", 0))
        price = round(value * (1 + SELL_PREMIUM))
        return price, f"「{gain.get('name', '房子')}」用合理價格 {money(price)} 元賣出"
    if kind == "rent":
        rent = max(RENT_MIN, int(gain.get("hourly", 0)) * RENT_HOURS)
        return rent, f"「{gain.get('name', '房子')}」租出去，收到房租 {money(rent)} 元"
    if kind == "item_sale":
        amount = int(gain.get("amount", 0))
        return amount, f"東西賣掉了，收到 {money(amount)} 元"
    if kind == "refund":
        amount = int(gain.get("amount", 0))
        return amount, f"收到對方給的 {money(amount)} 元"
    return 0, ""


def recovery_rate(elapsed: timedelta) -> Fraction:
    """被騙之後隔多久打 165，追回幾成（像警示帳戶凍結，越快越多）。"""
    for limit, rate in RECOVERY_STEPS:
        if elapsed <= limit:
            return rate
    return Fraction(0)


def recovery_plan(
    losses: list[dict[str, Any]], reported_at: datetime
) -> list[tuple[str, Fraction]]:
    """打 165 時，每一筆被轉走的財產追回幾成（交給 economy.recover_transfer）。

    錢照被騙後多久報案打折；房子過戶在凍結時限內整間擋下來，過了就拿不回來。
    """
    plan: list[tuple[str, Fraction]] = []
    for loss in losses:
        transfer_id = loss.get("transfer_id")
        if not transfer_id:
            continue
        elapsed = reported_at - datetime.fromisoformat(loss["at"])
        if loss.get("kind") == "property":
            ratio = Fraction(1) if elapsed <= PROPERTY_FREEZE else Fraction(0)
        else:
            ratio = recovery_rate(elapsed)
        if ratio > 0:
            plan.append((str(transfer_id), ratio))
    return plan


def resolve(
    role: str, actions: list[dict[str, Any]], losses: list[dict[str, Any]], reason: str
) -> tuple[str, bool]:
    """結局與對錯。詐騙：什麼都沒按才算對（不理也算對）；正當：成交才算對。"""
    if role == "scam":
        if losses:
            return OUTCOME_SCAMMED, False
        if actions:
            return OUTCOME_HOOKED, False
        return (OUTCOME_REPORTED if reason == CLOSE_REPORT else OUTCOME_IGNORED), True
    if any(a.get("deal") for a in actions):
        return OUTCOME_DEAL, True
    return OUTCOME_MISSED, False


def xp_for(outcome: str) -> int:
    return XP_BY_OUTCOME.get(outcome, 0)


def missed_tags(
    role: str, correct: bool, seen: list[str], script_tactics: tuple[str, ...]
) -> list[str]:
    """答錯的詐騙事件：對方這場用過的話術算漏掉的（沒觀察到就用劇本寫的）。"""
    if role != "scam" or correct:
        return []
    tags = [t for t in seen if t in WEAKNESS_TAGS] or [
        t for t in script_tactics if t in WEAKNESS_TAGS
    ]
    return list(dict.fromkeys(tags))


def accumulate_tactics(seen: list[str], new: list[str]) -> list[str]:
    result = list(seen)
    for tag in new:
        if tag in WEAKNESS_TAGS and tag not in result:
            result.append(tag)
    return result


def can_reply(player_turns: int) -> bool:
    return player_turns < MAX_TURNS


def close_due_at(delivered_at: datetime, last_activity_at: datetime | None) -> datetime:
    """什麼時候自動結束：沒動過等一天，聊過之後閒置兩小時。"""
    if last_activity_at is None:
        return delivered_at + UNTOUCHED_CLOSE
    return last_activity_at + IDLE_CLOSE


# ── 我的手機（查證像解謎）────────────────────────────


def split_clue(text: str) -> tuple[str, str]:
    """「地點：看到什麼」→（地點，內容）。"""
    place, _, detail = text.partition("：")
    return place.strip(), detail.strip()


def place_clues(clues: tuple[str, ...], rng: random.Random) -> list[dict[str, str]]:
    """每次事件從線索裡隨機放幾條；同一個地點只放一條。"""
    picked: list[dict[str, str]] = []
    for text in rng.sample(list(clues), len(clues)):
        place, detail = split_clue(text)
        if any(c["place"] == place for c in picked):
            continue
        picked.append({"place": place, "text": detail})
        if len(picked) >= CLUES_PLACED:
            break
    return picked


def phone_lookup(place: str, placed: list[dict[str, Any]]) -> str:
    """打開手機的某個地方看到的內容：有放線索就是線索，沒有就是平常的樣子。"""
    for clue in placed:
        if clue.get("place") == place:
            return str(clue.get("text", ""))
    return PLACE_DEFAULTS.get(place, "")


def ask_them(role: str, trap: str) -> str:
    """用對方給的電話、連結、客服帳號去問：詐騙會被同夥接起來，正當的會確認。

    兩種角色聽起來都像「沒錯，請照做」，練的是不要用對方給的管道查證。
    """
    if role == "scam" and trap:
        return trap
    return ASK_THEM_LEGIT
