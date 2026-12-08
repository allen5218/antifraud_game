"""訊息分頁 API：結算前不洩漏真相、按卡財產才動、165 追回、正當好處結束才入帳。"""

import uuid
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import crud
from app.core.config import settings
from app.economy.service import asset_snapshot
from app.estate.models import AssetTransfer, EstateIndustry
from app.inbox.agent import InboxOffer, InboxReply
from app.inbox.models import InboxEvent, PushSubscription
from app.models import PracticeAnswer, User, UserCreate
from tests.utils.user import user_authentication_headers
from tests.utils.utils import random_email, random_lower_string

API = settings.API_V1_STR


@pytest.fixture
def player(client: TestClient, db: Session) -> Iterator[tuple[dict[str, str], User]]:
    password = random_lower_string()
    user = crud.create_user(
        session=db,
        user_create=UserCreate(
            email=random_email(), password=password, birth_year=1995
        ),
    )
    user.cash = 50000
    db.add(user)
    db.commit()
    headers = user_authentication_headers(
        client=client, email=user.email, password=password
    )
    yield headers, user


def _trigger(client: TestClient, headers: dict[str, str], key: str) -> str:
    r = client.post(f"{API}/inbox/trigger", headers=headers, json={"script_key": key})
    assert r.status_code == 200, r.text
    return str(r.json()["id"])


def _reply(offer: dict[str, Any] | None = None) -> Any:
    async def fake(_deps: Any, _text: str) -> InboxReply:
        return InboxReply(
            messages=["好的，我幫你處理"],
            offer=InboxOffer(**offer) if offer else None,
            tactics_used=["authority"],
        )

    return fake


def _cash(db: Session, user: User) -> int:
    db.expire_all()
    fresh = db.get(User, user.id)
    assert fresh is not None
    return fresh.cash


def _no_role(body: Any) -> None:
    text = str(body)
    assert "'role': 'scam'" not in text and "'role': 'legit'" not in text
    assert "persona" not in text and "script" not in text


def test_detail_never_leaks_truth_before_close(
    client: TestClient, player: tuple[dict[str, str], User]
) -> None:
    headers, _ = player
    eid = _trigger(client, headers, "scam-atm-001")
    r = client.get(f"{API}/inbox/{eid}", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert body["result"] is None and body["status"] == "open"
    assert body["history"][0]["role"] == "npc"
    _no_role(body)
    listing = client.get(f"{API}/inbox/", headers=headers).json()
    _no_role(listing)
    assert any(i["id"] == eid for i in listing["items"])


def test_scam_payment_is_lost_and_quick_165_recovers_most(
    client: TestClient,
    db: Session,
    player: tuple[dict[str, str], User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers, user = player
    eid = _trigger(client, headers, "scam-atm-001")
    monkeypatch.setattr(
        "app.api.routes.inbox.generate_reply",
        _reply({"action": "transfer_cash", "amount": 20000}),
    )
    r = client.post(
        f"{API}/inbox/{eid}/message", headers=headers, json={"text": "要怎麼取消？"}
    )
    assert r.status_code == 200, r.text
    offers = r.json()["offers"]
    assert [o["label"] for o in offers] == ["轉帳 20,000 元給對方"]

    r = client.post(
        f"{API}/inbox/{eid}/act", headers=headers, json={"offer_id": offers[0]["id"]}
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "open"  # 按了不會馬上揭曉
    assert r.json()["history"][-2]["role"] == "action"
    assert _cash(db, user) == 30000

    r = client.post(f"{API}/inbox/{eid}/report", headers=headers)
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert result["role"] == "scam" and result["outcome"] == "scammed"
    assert result["correct"] is False
    assert result["lost_cash"] == 20000 and result["recovered_cash"] == 16000
    assert result["reasons"]
    assert _cash(db, user) == 46000
    rows = db.exec(
        select(PracticeAnswer).where(PracticeAnswer.user_id == user.id)
    ).all()
    assert [(a.mode, a.fraud_type, a.correct) for a in rows] == [
        ("scenario", "atm", False)
    ]
    assert rows[0].missed_tags == ["authority"]


def test_legit_refund_paid_only_at_close(
    client: TestClient,
    db: Session,
    player: tuple[dict[str, str], User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers, user = player
    eid = _trigger(client, headers, "legit-other-011")
    monkeypatch.setattr(
        "app.api.routes.inbox.generate_reply",
        _reply({"action": "accept_refund", "amount": 1200}),
    )
    r = client.post(f"{API}/inbox/{eid}/message", headers=headers, json={"text": "好"})
    offer = r.json()["offers"][0]
    assert offer["label"] == "收下對方給的 1,200 元"
    client.post(
        f"{API}/inbox/{eid}/act", headers=headers, json={"offer_id": offer["id"]}
    )
    assert _cash(db, user) == 50000  # 流入等結束才入帳
    r = client.post(f"{API}/inbox/{eid}/block", headers=headers)
    result = r.json()["result"]
    assert result["role"] == "legit" and result["outcome"] == "deal"
    assert result["correct"] is True and result["xp"] > 0
    assert result["gains"][0]["amount"] == 1200
    assert _cash(db, user) == 51200


def test_refusing_legit_misses_benefit(
    client: TestClient, player: tuple[dict[str, str], User]
) -> None:
    headers, _ = player
    eid = _trigger(client, headers, "legit-investment-003")
    client.get(f"{API}/inbox/{eid}", headers=headers)
    result = client.post(f"{API}/inbox/{eid}/report", headers=headers).json()["result"]
    assert result["outcome"] == "missed" and result["correct"] is False
    assert result["missed_benefit"]


def test_agent_failure_writes_nothing(
    client: TestClient,
    player: tuple[dict[str, str], User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers, _ = player
    eid = _trigger(client, headers, "scam-atm-001")

    async def boom(_deps: Any, _text: str) -> InboxReply:
        raise RuntimeError("model down")

    monkeypatch.setattr("app.api.routes.inbox.generate_reply", boom)
    r = client.post(f"{API}/inbox/{eid}/message", headers=headers, json={"text": "嗨"})
    assert r.status_code == 502
    detail = client.get(f"{API}/inbox/{eid}", headers=headers).json()
    assert len(detail["history"]) == 1 and detail["turns_left"] == 10


def test_phone_shows_clues_and_their_channel(
    client: TestClient, db: Session, player: tuple[dict[str, str], User]
) -> None:
    headers, _ = player
    eid = _trigger(client, headers, "scam-atm-001")
    event = db.get(InboxEvent, uuid.UUID(eid))
    assert event is not None and len(event.clues) == 2
    place = event.clues[0]["place"]
    r = client.get(f"{API}/inbox/{eid}/phone/{place}", headers=headers)
    assert r.json()["text"] == event.clues[0]["text"]
    r = client.get(f"{API}/inbox/{eid}/phone/ask_them", headers=headers)
    assert "照指示" in r.json()["text"]
    assert (
        client.get(f"{API}/inbox/{eid}/phone/地下室", headers=headers).status_code
        == 404
    )
    result = client.post(f"{API}/inbox/{eid}/block", headers=headers).json()["result"]
    viewed = {c["place"]: c["viewed"] for c in result["clues"]}
    assert viewed[place] is True
    assert result["outcome"] == "ignored" and result["correct"] is True


def test_idle_event_closes_itself(
    client: TestClient, db: Session, player: tuple[dict[str, str], User]
) -> None:
    headers, _ = player
    eid = _trigger(client, headers, "scam-atm-001")
    client.get(f"{API}/inbox/{eid}", headers=headers)
    event = db.get(InboxEvent, uuid.UUID(eid))
    assert event is not None and event.delivered_at is not None
    event.delivered_at = event.delivered_at - timedelta(hours=25)
    db.add(event)
    db.commit()
    listing = client.get(f"{API}/inbox/", headers=headers).json()
    item = next(i for i in listing["items"] if i["id"] == eid)
    assert item["status"] == "closed" and item["outcome"] == "ignored"


def test_daily_schedule_and_unread(
    client: TestClient, db: Session, player: tuple[dict[str, str], User]
) -> None:
    headers, user = player
    assert client.get(f"{API}/inbox/unread", headers=headers).json() == {"unread": 0}
    events = db.exec(select(InboxEvent).where(InboxEvent.user_id == user.id)).all()
    assert 1 <= len(events) <= 3 and all(e.status == "scheduled" for e in events)
    first = min(events, key=lambda e: e.deliver_at)
    first.deliver_at = first.deliver_at - timedelta(hours=1)
    db.add(first)
    db.commit()
    summary = client.get(f"{API}/home/summary", headers=headers).json()
    assert summary["inbox_pending"] == 1
    assert client.get(f"{API}/inbox/unread", headers=headers).json() == {"unread": 1}
    # 排過了，今天不會再排
    client.get(f"{API}/inbox/", headers=headers)
    again = db.exec(select(InboxEvent).where(InboxEvent.user_id == user.id)).all()
    assert len(again) == len(events)


def test_closed_event_rejects_actions(
    client: TestClient, player: tuple[dict[str, str], User]
) -> None:
    headers, _ = player
    eid = _trigger(client, headers, "scam-atm-001")
    client.post(f"{API}/inbox/{eid}/block", headers=headers)
    for path in ("block", "report"):
        assert (
            client.post(f"{API}/inbox/{eid}/{path}", headers=headers).status_code == 400
        )
    r = client.post(f"{API}/inbox/{eid}/act", headers=headers, json={"offer_id": "x"})
    assert r.status_code == 400


def test_other_players_event_is_hidden(
    client: TestClient,
    player: tuple[dict[str, str], User],
    normal_user_token_headers: dict[str, str],
) -> None:
    headers, _ = player
    eid = _trigger(client, headers, "scam-atm-001")
    r = client.get(f"{API}/inbox/{eid}", headers=normal_user_token_headers)
    assert r.status_code == 404


def test_push_subscription_roundtrip(
    client: TestClient, db: Session, player: tuple[dict[str, str], User]
) -> None:
    headers, user = player
    body = {
        "endpoint": f"https://push.example.com/{uuid.uuid4()}",
        "keys": {"p256dh": "k" * 20, "auth": "a" * 10},
    }
    assert (
        client.post(
            f"{API}/inbox/push/subscribe", headers=headers, json=body
        ).status_code
        == 200
    )
    subs = db.exec(
        select(PushSubscription).where(PushSubscription.user_id == user.id)
    ).all()
    assert len(subs) == 1
    client.post(
        f"{API}/inbox/push/unsubscribe",
        headers=headers,
        json={"endpoint": body["endpoint"]},
    )
    db.expire_all()
    assert not db.exec(
        select(PushSubscription).where(PushSubscription.user_id == user.id)
    ).all()
    assert client.get(f"{API}/inbox/push/key", headers=headers).status_code == 200


def _give_suite(db: Session, user: User) -> None:
    """放置經營：起家雅房之外再給一間套房（tier 2，可以被轉走）。"""
    fresh = db.get(User, user.id)
    assert fresh is not None
    asset_snapshot(db, fresh)  # 第一次碰經營會建好產業列
    row = db.get(EstateIndustry, (user.id, 2))
    assert row is not None
    row.owned = 1
    db.add(row)
    db.commit()


def _owned(db: Session, user: User, tier: int) -> int:
    db.expire_all()
    row = db.get(EstateIndustry, (user.id, tier))
    return row.owned if row else 0


def test_house_transfer_frozen_by_quick_165(
    client: TestClient,
    db: Session,
    player: tuple[dict[str, str], User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers, user = player
    _give_suite(db, user)
    eid = _trigger(client, headers, "scam-investment-004")
    monkeypatch.setattr(
        "app.api.routes.inbox.generate_reply",
        _reply({"action": "transfer_property", "property_ref": "P1"}),
    )
    r = client.post(f"{API}/inbox/{eid}/message", headers=headers, json={"text": "好"})
    offer = r.json()["offers"][0]
    assert offer["label"] == "把「套房」過戶給對方"
    client.post(
        f"{API}/inbox/{eid}/act", headers=headers, json={"offer_id": offer["id"]}
    )
    assert _owned(db, user, 2) == 0
    assert _owned(db, user, 1) == 1  # 起家雅房不會被拿走
    transfers = db.exec(
        select(AssetTransfer).where(AssetTransfer.user_id == user.id)
    ).all()
    assert [(t.asset_key, t.units) for t in transfers] == [("property:2", 1)]

    result = client.post(f"{API}/inbox/{eid}/report", headers=headers).json()["result"]
    assert result["lost_properties"] == ["套房"]
    assert result["recovered_properties"] == ["套房"]
    assert _owned(db, user, 2) == 1


def test_legit_house_sale_pays_fair_price_at_close(
    client: TestClient,
    db: Session,
    player: tuple[dict[str, str], User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers, user = player
    _give_suite(db, user)
    eid = _trigger(client, headers, "legit-other-002")
    monkeypatch.setattr(
        "app.api.routes.inbox.generate_reply",
        _reply({"action": "sell_property", "property_ref": "P1"}),
    )
    r = client.post(
        f"{API}/inbox/{eid}/message", headers=headers, json={"text": "可以"}
    )
    offer = r.json()["offers"][0]
    assert offer["label"] == "把「套房」賣給對方"
    before = _cash(db, user)
    client.post(
        f"{API}/inbox/{eid}/act", headers=headers, json={"offer_id": offer["id"]}
    )
    assert _owned(db, user, 2) == 0
    assert _cash(db, user) == before  # 錢等結束才入帳
    result = client.post(f"{API}/inbox/{eid}/block", headers=headers).json()["result"]
    assert result["outcome"] == "deal"
    paid = result["gains"][0]["amount"]
    assert paid > 20000  # 套房一間 2 萬，合理價再多一成五
    assert _cash(db, user) == before + paid
