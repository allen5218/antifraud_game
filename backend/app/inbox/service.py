"""訊息事件的 DB 編排：排程、送達、按卡、165、封鎖、自動結束與結算。

規則都在 `rules.py`／`schedule.py`（純函式）；這裡只負責讀寫與交易。
"""

from __future__ import annotations

import random
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, text
from sqlmodel import Session, col, select

from app.core.age import is_elder
from app.core.fraud_types import FRAUD_TYPES
from app.core.weakness import WEAKNESS_LABELS
from app.daily.dates import taipei_today
from app.economy.service import (
    add_xp,
    adjust_cash,
    asset_snapshot,
    lock_user,
    recover_transfer,
    touch_streak,
    transfer_asset,
)
from app.estate.service import credit, load_state
from app.inbox import rules
from app.inbox.agent import InboxDeps, InboxReply
from app.inbox.config import (
    ASK_THEM_LABEL,
    IDLE_CLOSE,
    MAX_OPEN,
    RECENT_PERSONAS,
    RECENT_SCRIPTS,
    RECOVERY_STEPS,
    ROLE_BALANCE_WINDOW,
)
from app.inbox.content import get_persona, get_script, load_personas, load_scripts
from app.inbox.models import InboxEvent, InboxStatus
from app.inbox.schedule import (
    pick_persona,
    pick_script,
    plan_times,
    scam_probability,
)
from app.models import User
from app.practice.service import practice_weights, record_answers


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _iso(dt: datetime) -> str:
    return _aware(dt).isoformat()


def player_name(user: User) -> str | None:
    return user.nickname or user.full_name or None


def _lock_user_schedule(session: Session, user_id: uuid.UUID) -> None:
    """同一位玩家同時只排一次（交易結束自動放開）。"""
    key = user_id.int & 0x7FFF_FFFF_FFFF_FFFF
    session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": key})


# ── 排程與送達 ────────────────────────────────────────────


def ensure_schedule(
    session: Session,
    user: User,
    now: datetime | None = None,
    rng: random.Random | None = None,
) -> list[InboxEvent]:
    """今天（台灣日期）還沒排過就排 1～3 則。已經有進行中的太多就先不排。"""
    now = now or utcnow()
    rng = rng or random.Random()
    day = taipei_today(now)
    _lock_user_schedule(session, user.id)
    if session.exec(
        select(InboxEvent.id).where(
            InboxEvent.user_id == user.id, InboxEvent.day == day
        )
    ).first():
        return []
    pending = session.exec(
        select(func.count())
        .select_from(InboxEvent)
        .where(
            InboxEvent.user_id == user.id,
            col(InboxEvent.status).in_([InboxStatus.SCHEDULED, InboxStatus.OPEN]),
        )
    ).one()
    room = MAX_OPEN - pending
    if room <= 0:
        return []
    scripts = list(load_scripts().values())
    personas = list(load_personas().values())
    if not scripts or not personas:
        return []
    recent = list(
        session.exec(
            select(InboxEvent)
            .where(InboxEvent.user_id == user.id)
            .order_by(col(InboxEvent.created_at).desc())
            .limit(RECENT_SCRIPTS)
        ).all()
    )
    script_keys = [e.script_key for e in recent]
    persona_keys = [e.persona_key for e in recent[:RECENT_PERSONAS]]
    roles = [e.role for e in recent[:ROLE_BALANCE_WINDOW]]
    reported_before = any(
        e.close_reason == rules.CLOSE_REPORT and e.losses for e in recent
    )
    snapshot = asset_snapshot(session, user)
    weights = practice_weights(session, user.id)
    created: list[InboxEvent] = []
    for at in plan_times(rng, now, day)[:room]:
        role = "scam" if rng.random() < scam_probability(roles) else "legit"
        script = pick_script(
            rng,
            scripts,
            role=role,
            snapshot=snapshot,
            recent_keys=script_keys,
            weights=weights,
            elder=is_elder(user.birth_year),
            reported_before=reported_before,
        )
        if script is None:
            continue
        persona = pick_persona(rng, personas, persona_keys)
        event = InboxEvent(
            user_id=user.id,
            day=day,
            script_key=script.key,
            persona_key=persona.key,
            role=script.role,
            fraud_type=script.fraud_type,
            channel=script.channel,
            display_name=persona.name,
            deliver_at=at,
            clues=rules.place_clues(script.clues, rng),
        )
        session.add(event)
        created.append(event)
        roles.insert(0, role)
        script_keys.insert(0, script.key)
        persona_keys.insert(0, persona.key)
    return created


def schedule_now(
    session: Session,
    user: User,
    *,
    role: str | None = None,
    script_key: str | None = None,
) -> InboxEvent:
    """開發與測試用：馬上來一則（算進今天的排程，今天就不會再自動排）。"""
    rng = random.Random()
    snapshot = asset_snapshot(session, user)
    scripts = list(load_scripts().values())
    if script_key:
        script = get_script(script_key)
    else:
        picked = pick_script(
            rng,
            scripts,
            role=role or rng.choice(["scam", "legit"]),
            snapshot=snapshot,
            recent_keys=[],
            elder=is_elder(user.birth_year),
        )
        if picked is None:
            raise ValueError("no feasible script")
        script = picked
    persona = pick_persona(rng, list(load_personas().values()), [])
    now = utcnow()
    event = InboxEvent(
        user_id=user.id,
        day=taipei_today(now),
        script_key=script.key,
        persona_key=persona.key,
        role=script.role,
        fraud_type=script.fraud_type,
        channel=script.channel,
        display_name=persona.name,
        deliver_at=now,
        clues=rules.place_clues(script.clues, rng),
    )
    session.add(event)
    return event


def deliver(event: InboxEvent) -> None:
    script = get_script(event.script_key)
    event.status = InboxStatus.OPEN
    event.delivered_at = event.deliver_at
    event.history = [
        {"role": "npc", "messages": [script.opening], "at": _iso(event.deliver_at)}
    ]
    event.version += 1


def deliver_due(
    session: Session, *, user_id: uuid.UUID | None = None, now: datetime | None = None
) -> list[InboxEvent]:
    """送達時間到了的事件打開（對方的第一句出現）。回傳這次送達的，給推播用。"""
    now = now or utcnow()
    query = select(InboxEvent).where(
        InboxEvent.status == InboxStatus.SCHEDULED, InboxEvent.deliver_at <= now
    )
    if user_id is not None:
        query = query.where(InboxEvent.user_id == user_id)
    due = list(session.exec(query.with_for_update(skip_locked=True)).all())
    for event in due:
        deliver(event)
        session.add(event)
    return due


def close_due(event: InboxEvent) -> datetime | None:
    if event.status != InboxStatus.OPEN or event.delivered_at is None:
        return None
    return rules.close_due_at(
        _aware(event.delivered_at),
        _aware(event.last_activity_at) if event.last_activity_at else None,
    )


def close_expired(
    session: Session, *, user_id: uuid.UUID | None = None, now: datetime | None = None
) -> int:
    """閒置太久的對話自動結束並結算（不理詐騙算對，不理正當就錯過）。"""
    now = now or utcnow()
    query = select(InboxEvent).where(
        InboxEvent.status == InboxStatus.OPEN,
        col(InboxEvent.delivered_at) <= now - IDLE_CLOSE,
    )
    if user_id is not None:
        query = query.where(InboxEvent.user_id == user_id)
    closed = 0
    for event in session.exec(query.with_for_update(skip_locked=True)).all():
        due = close_due(event)
        if due is None or due > now:
            continue
        user = session.get(User, event.user_id)
        if user is None:
            continue
        lock_user(session, user)
        settle(session, event, user, rules.CLOSE_EXPIRE, now)
        closed += 1
    return closed


def housekeeping(session: Session, user: User, now: datetime | None = None) -> None:
    """玩家打開訊息分頁時：排今天的、送達到期的、結束閒置的，一次 commit。"""
    now = now or utcnow()
    ensure_schedule(session, user, now)
    deliver_due(session, user_id=user.id, now=now)
    close_expired(session, user_id=user.id, now=now)
    session.commit()


# ── 對話中的動作 ──────────────────────────────────────────


def build_deps(session: Session, event: InboxEvent, user: User) -> InboxDeps:
    return InboxDeps(
        script=get_script(event.script_key),
        persona=get_persona(event.persona_key),
        player_name=player_name(user),
        snapshot=asset_snapshot(session, user),
        history=list(event.history),
        player_turns=event.player_turns,
        actions=list(event.actions),
        open_offers=list(event.offers),
    )


def add_npc_reply(
    session: Session,
    event: InboxEvent,
    user: User,
    reply: InboxReply,
    deps: InboxDeps,
    now: datetime,
) -> None:
    """把 AI 的回覆寫進對話；動作卡照規則整理過才放上畫面（同一種卡只留最新一張）。"""
    script = get_script(event.script_key)
    offers = list(event.offers)
    if reply.offer is not None:
        offer = rules.normalize_offer(
            reply.offer.action,
            amount=reply.offer.amount,
            property_key=deps.property_key(reply.offer.property_ref),
            allowed=script.actions,
            snapshot=asset_snapshot(session, user),
            item_sale=rules.sells_item(reply.offer.action, script.target_assets),
        )
        if offer is not None:
            offers = [o for o in offers if o.get("action") != offer.action]
            offers.append(offer.to_json())
    event.offers = offers
    event.history = [
        *event.history,
        {"role": "npc", "messages": reply.messages, "at": _iso(now)},
    ]
    event.tactics_seen = rules.accumulate_tactics(
        event.tactics_seen, reply.tactics_used
    )
    event.version += 1


def add_player_message(event: InboxEvent, text: str, now: datetime) -> None:
    event.history = [*event.history, {"role": "player", "text": text, "at": _iso(now)}]
    event.player_turns += 1
    event.last_activity_at = now
    event.read_at = event.read_at or now


def press_offer(
    session: Session, event: InboxEvent, user: User, offer_id: str, now: datetime
) -> rules.Offer:
    """玩家按下一張動作卡：流出的財產現在就走，正當成交的好處等結束再入帳。

    呼叫端要先鎖住 event 與 user。找不到卡丟 KeyError。
    """
    data = next((o for o in event.offers if o.get("id") == offer_id), None)
    if data is None:
        raise KeyError(offer_id)
    offer = rules.Offer.from_json(data)
    snapshot = asset_snapshot(session, user)
    effect = rules.action_effect(event.role, offer, snapshot, event.fraud_type)
    losses = list(event.losses)
    # 同一張卡重送不會再轉一次（economy.transfer_asset 的防重送鍵）
    key = f"inbox:{event.id}:{offer.id}"
    if effect.take_cash:
        if event.role == "scam":
            record = transfer_asset(
                session,
                user,
                snapshot.money.key,
                amount=effect.take_cash,
                reason=f"inbox:{offer.action}",
                idempotency_key=key,
            )
            taken = record.amount
            if taken:
                losses.append(
                    {
                        "kind": "cash",
                        "transfer_id": str(record.id),
                        "amount": taken,
                        "at": _iso(now),
                    }
                )
        else:
            # 付給真的對象（補繳、買東西、投資）不是被騙，不記轉移紀錄
            lock_user(session, user)
            taken = max(0, min(effect.take_cash, user.cash))
            if taken:
                adjust_cash(user, -taken, reason=f"inbox_pay:{offer.action}")
        if effect.gain and "paid" in effect.gain:
            effect.gain["paid"] = taken
    if effect.take_property:
        # 被騙過戶與賣給真買家都是一間房子離開玩家，用同一個經營介面轉走
        record = transfer_asset(
            session,
            user,
            effect.take_property,
            units=1,
            reason=f"inbox:{offer.action}" if effect.loss else "inbox_sale",
            idempotency_key=f"{key}:property",
        )
        if record.units and effect.loss:
            losses.append(
                {
                    "kind": "property",
                    "transfer_id": str(record.id),
                    "asset_key": record.asset_key,
                    "name": offer.property_name or "房子",
                    "amount": record.value,
                    "at": _iso(now),
                }
            )
        if not record.units:
            # 已經沒有能轉走的（例如中間賣掉了）：這張卡沒有成交
            effect.deal = False
            effect.gain = None
    event.losses = losses
    if effect.gain:
        event.gains = [*event.gains, effect.gain]
    event.actions = [
        *event.actions,
        {
            "offer_id": offer.id,
            "action": offer.action,
            "label": offer.label,
            "deal": effect.deal,
            "loss": effect.loss,
            "at": _iso(now),
        },
    ]
    event.offers = [o for o in event.offers if o.get("id") != offer_id]
    event.history = [
        *event.history,
        {"role": "action", "label": offer.label, "at": _iso(now)},
    ]
    event.player_turns += 1
    event.last_activity_at = now
    event.read_at = event.read_at or now
    event.version += 1
    return offer


def view_place(event: InboxEvent, place: str) -> tuple[str, str]:
    """打開「我的手機」的某個地方。回傳（標題，內容）。"""
    if place == "ask_them":
        script = get_script(event.script_key)
        title, _, body = rules.ask_them(event.role, script.trap).partition("：")
        content = (title, body) if body else (ASK_THEM_LABEL, title)
    else:
        content = (place, rules.phone_lookup(place, event.clues))
    if place not in event.places_viewed:
        event.places_viewed = [*event.places_viewed, place]
    return content


# ── 結算 ──────────────────────────────────────────────


def _pay(session: Session, user: User, amount: int, *, reason: str) -> int:
    """正當成交的好處入帳。一般玩家照放置經營的收入入帳（算進歷來租金與信譽）；
    年長者沒有經營，直接進存款。"""
    if amount <= 0:
        return 0
    if is_elder(user.birth_year):
        lock_user(session, user)
        adjust_cash(user, amount, reason=reason)
        return amount
    state = load_state(session, user)
    return credit(state.user, state.estate, amount, reason=reason)


def settle(
    session: Session, event: InboxEvent, user: User, reason: str, now: datetime
) -> dict[str, Any]:
    """結束一則事件：165 追回、正當好處入帳、經驗值、連續天數、作答紀錄、揭曉卡。

    呼叫端要先鎖住 event 與 user（lock_user），並在同一個交易 commit。
    """
    script = get_script(event.script_key)
    recovered_cash = 0
    recovered_props: list[str] = []
    if reason == rules.CLOSE_REPORT and event.role == "scam" and event.losses:
        by_transfer = {str(lo.get("transfer_id")): lo for lo in event.losses}
        for transfer_id, ratio in rules.recovery_plan(event.losses, now):
            back = recover_transfer(session, user, uuid.UUID(transfer_id), ratio=ratio)
            loss = by_transfer.get(transfer_id, {})
            if loss.get("kind") == "property":
                if back:
                    recovered_props.append(str(loss.get("name", "房子")))
            else:
                recovered_cash += back

    gains: list[dict[str, Any]] = []
    if event.role == "legit":
        rng = random.Random(event.id.int)
        for gain in event.gains:
            amount, note = rules.realize_gain(gain, rng)
            paid = _pay(session, user, amount, reason=f"inbox_{gain.get('kind')}")
            gains.append({"amount": paid, "note": note})

    outcome, correct = rules.resolve(event.role, event.actions, event.losses, reason)
    xp = rules.xp_for(outcome) if correct else 0
    if xp:
        add_xp(user, xp, reason=f"inbox_{outcome}")
    engaged = bool(event.player_turns or event.actions) or reason in (
        rules.CLOSE_REPORT,
        rules.CLOSE_BLOCK,
    )
    if engaged:
        touch_streak(user, taipei_today(now))
    if event.read_at is not None and event.fraud_type in FRAUD_TYPES:
        missed = rules.missed_tags(
            event.role, correct, event.tactics_seen, script.tactics
        )
        record_answers(
            session, user.id, "scenario", [(event.fraud_type, correct, missed)]
        )

    lost_cash = sum(int(lo["amount"]) for lo in event.losses if lo["kind"] == "cash")
    could_recover = 0
    if event.role == "scam" and lost_cash and reason != rules.CLOSE_REPORT:
        best = RECOVERY_STEPS[0][1]
        could_recover = int(lost_cash * best)
    tactics = list(event.tactics_seen) or list(script.tactics)
    result: dict[str, Any] = {
        "role": event.role,
        "outcome": outcome,
        "correct": correct,
        "close_reason": reason,
        "title": script.title,
        "fraud_type": script.fraud_type,
        "reasons": list(script.reasons),
        "tactics": [
            {"tag": t, "label": WEAKNESS_LABELS.get(t, t)}
            for t in tactics
            if t in WEAKNESS_LABELS
        ],
        "clues": [
            {
                "place": c["place"],
                "text": c["text"],
                "viewed": c["place"] in event.places_viewed,
            }
            for c in event.clues
        ],
        "lost_cash": lost_cash,
        "lost_properties": [
            str(lo.get("name")) for lo in event.losses if lo["kind"] == "property"
        ],
        "recovered_cash": recovered_cash,
        "recovered_properties": recovered_props,
        "could_recover": could_recover,
        "gains": gains,
        "missed_benefit": (
            script.benefit if event.role == "legit" and not correct else None
        ),
        "xp": xp,
    }
    event.status = InboxStatus.CLOSED
    event.close_reason = reason
    event.outcome = outcome
    event.correct = correct
    event.result = result
    event.offers = []
    event.closed_at = now
    event.version += 1
    session.add(event)
    session.add(user)
    return result


def unread_count(session: Session, user_id: uuid.UUID) -> int:
    """唯讀：還沒看的訊息（含送達時間已到、還沒被標成送達的）。首頁與分頁紅點用。"""
    now = utcnow()
    return int(
        session.exec(
            select(func.count())
            .select_from(InboxEvent)
            .where(
                InboxEvent.user_id == user_id,
                col(InboxEvent.read_at).is_(None),
                (InboxEvent.status == InboxStatus.OPEN)
                | (
                    (InboxEvent.status == InboxStatus.SCHEDULED)
                    & (InboxEvent.deliver_at <= now)
                ),
            )
        ).one()
    )


def engaged_closed(session: Session, user_id: uuid.UUID) -> bool:
    """玩家完整處理過至少一則（新手任務、問卷條件用）。"""
    return (
        session.exec(
            select(InboxEvent.id).where(
                InboxEvent.user_id == user_id,
                InboxEvent.status == InboxStatus.CLOSED,
                col(InboxEvent.read_at).is_not(None),
            )
        ).first()
        is not None
    )
