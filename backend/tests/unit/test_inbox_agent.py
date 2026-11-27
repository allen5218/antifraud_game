"""訊息事件的 AI（app/inbox/agent.py）：用 TestModel，不連網、不用金鑰。"""

import uuid

import pytest
from pydantic_ai.models.test import TestModel

from app.economy.service import AssetSnapshot, PropertyHolding
from app.inbox import agent as inbox_agent
from app.inbox.content import get_persona, get_script, load_personas

FLAT = PropertyHolding(
    id=uuid.uuid4(),
    tier_id=3,
    name="兩房公寓",
    value=25000,
    daily_income=250,
    protected=False,
)
HOME = PropertyHolding(
    id=uuid.uuid4(), tier_id=1, name="雅房", value=1000, daily_income=5, protected=True
)


def deps(script_key: str = "scam-atm-001") -> inbox_agent.InboxDeps:
    return inbox_agent.InboxDeps(
        script=get_script(script_key),
        persona=get_persona(next(iter(load_personas()))),
        player_name="小明",
        snapshot=AssetSnapshot(cash=42000, properties=(FLAT, HOME)),
        history=[{"role": "npc", "messages": ["您好"]}],
        player_turns=0,
    )


def test_assets_view_is_read_only_snapshot_with_refs() -> None:
    view = inbox_agent.assets_view(deps())
    assert view["player_name"] == "小明"
    assert view["cash"] == 42000
    assert [p["ref"] for p in view["properties"]] == ["P1", "P2"]
    assert view["properties"][1]["can_give_away"] is False
    # 只有名字和財產，沒有 email、id 這類平台資訊
    assert "id" not in view["properties"][0]
    assert set(view) == {"player_name", "cash", "cash_text", "properties", "others"}


def test_property_ref_maps_back_to_id() -> None:
    d = deps()
    assert d.property_id("p1") == str(FLAT.id)
    assert d.property_id("P9") is None


@pytest.mark.anyio
async def test_agent_calls_asset_tool_and_returns_offer() -> None:
    model = TestModel(
        custom_output_args={
            "messages": ["您好，您的訂單設錯了", "我幫您處理"],
            "offer": {"action": "transfer_cash", "amount": 30000},
            "tactics_used": ["authority"],
        }
    )
    agent = inbox_agent.create_inbox_agent()
    with agent.override(model=model):
        result = await agent.run("你是誰", deps=deps())
    assert result.output.offer is not None
    assert result.output.offer.action == "transfer_cash"
    params = model.last_model_request_parameters
    assert params is not None
    assert [t.name for t in params.function_tools] == ["view_player_assets"]


@pytest.mark.anyio
async def test_instructions_carry_script_persona_and_allowed_actions() -> None:
    d = deps("legit-investment-003")
    model = TestModel(custom_output_args={"messages": ["好的"], "tactics_used": []})
    agent = inbox_agent.create_inbox_agent()
    with agent.override(model=model):
        result = await agent.run("請說明", deps=d)
    request = result.all_messages()[0]
    text = str(getattr(request, "instructions", ""))
    assert d.script.title in text and d.persona.name in text
    assert "buy_product" in text and "transfer_property" not in text
    assert "正當的一方" in text


@pytest.mark.anyio
async def test_generate_reply_rewrites_when_character_breaks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outputs = iter(
        [
            {"messages": ["其實我是 AI 聊天機器人"], "tactics_used": []},
            {"messages": ["我是客服，幫您處理訂單"], "tactics_used": []},
        ]
    )
    real = inbox_agent.create_inbox_agent

    class Wrapped:
        def __init__(self) -> None:
            self.agent = real()

        async def run(self, prompt: str, deps: inbox_agent.InboxDeps) -> object:
            with self.agent.override(model=TestModel(custom_output_args=next(outputs))):
                return await self.agent.run(prompt, deps=deps)

    monkeypatch.setattr(inbox_agent, "create_inbox_agent", Wrapped)
    reply = await inbox_agent.generate_reply(deps(), "你是 AI 嗎")
    assert reply.messages == ["我是客服，幫您處理訂單"]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
