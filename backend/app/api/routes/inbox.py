"""訊息分頁（新版情境對抗）。

玩家隨時會收到訊息事件；AI 扮演對方，照劇本盯上玩家的財產。結果看玩家按了哪張
動作卡，真相是劇本的 role，AI 不判分。規則在 app/inbox/rules.py。
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException
from sqlmodel import col, select
from starlette.concurrency import run_in_threadpool

from app.api.deps import CurrentUser, SessionDep
from app.core.config import settings
from app.economy.service import lock_user
from app.exam.lifecycle import require_no_active_exam
from app.inbox import push, rules, service
from app.inbox.agent import InboxDeps, InboxReply, generate_reply
from app.inbox.config import ASK_THEM_LABEL, MAX_TURNS, PHONE_PLACES
from app.inbox.models import InboxEvent, InboxStatus
from app.inbox.schemas import (
    InboxActIn,
    InboxDetail,
    InboxEntry,
    InboxItem,
    InboxList,
    InboxMessageIn,
    InboxOfferPublic,
    InboxPhoneView,
    InboxResult,
    InboxTriggerIn,
    InboxUnread,
    PushKey,
    PushSubscribeIn,
    PushUnsubscribeIn,
)
from app.models import Message
from app.practice.service import queue_refresh
from app.scenario.input_guard import InputRejected, check_player_text

router = APIRouter(prefix="/inbox", tags=["inbox"])

LIST_LIMIT = 30


def _preview(event: InboxEvent) -> str:
    for entry in reversed(event.history):
        if entry.get("role") == "npc" and entry.get("messages"):
            return str(entry["messages"][-1])
        if entry.get("role") == "player":
            return str(entry.get("text", ""))
        if entry.get("role") == "action":
            return str(entry.get("label", ""))
    return ""


def _last_at(event: InboxEvent) -> str | None:
    if event.history:
        return event.history[-1].get("at")
    return event.delivered_at.isoformat() if event.delivered_at else None


def _item(event: InboxEvent) -> InboxItem:
    closed = event.status == InboxStatus.CLOSED
    return InboxItem(
        id=str(event.id),
        display_name=event.display_name,
        channel=event.channel,
        status=event.status,
        preview=_preview(event),
        last_at=_last_at(event),
        unread=event.read_at is None and event.status == InboxStatus.OPEN,
        outcome=event.outcome if closed else None,
        correct=event.correct if closed else None,
    )


def _detail(event: InboxEvent) -> InboxDetail:
    history = []
    for e in event.history:
        role = e.get("role")
        if role == "npc":
            history.append(
                InboxEntry(role="npc", messages=e.get("messages", []), at=e.get("at"))
            )
        elif role == "player":
            history.append(
                InboxEntry(role="player", text=e.get("text"), at=e.get("at"))
            )
        elif role == "action":
            history.append(
                InboxEntry(role="action", label=e.get("label"), at=e.get("at"))
            )
    is_open = event.status == InboxStatus.OPEN
    return InboxDetail(
        id=str(event.id),
        display_name=event.display_name,
        channel=event.channel,
        status=event.status,
        history=history,
        offers=[
            InboxOfferPublic(id=o["id"], label=o["label"])
            for o in (event.offers if is_open else [])
        ],
        turns_left=max(0, MAX_TURNS - event.player_turns),
        can_reply=is_open and rules.can_reply(event.player_turns),
        phone_places=list(PHONE_PLACES),
        ask_them_label=ASK_THEM_LABEL,
        places_viewed=list(event.places_viewed),
        result=InboxResult.model_validate(event.result) if event.result else None,
    )


def _owned(
    session: SessionDep, user: CurrentUser, event_id: uuid.UUID, *, lock: bool = False
) -> InboxEvent:
    query = select(InboxEvent).where(InboxEvent.id == event_id)
    if lock:
        query = query.with_for_update()
    event = session.exec(query).first()
    # 還沒送達的事件對玩家來說不存在
    if (
        event is None
        or event.user_id != user.id
        or event.status == InboxStatus.SCHEDULED
    ):
        raise HTTPException(404, {"code": "event_not_found"})
    return event


def _require_open(event: InboxEvent) -> None:
    if event.status != InboxStatus.OPEN:
        raise HTTPException(400, {"code": "event_closed"})


@router.get("/", response_model=InboxList)
def list_events(session: SessionDep, current_user: CurrentUser) -> Any:
    """打開訊息分頁：排今天的事件、送達到期的、結束閒置的，再列出來（新到舊）。"""
    service.housekeeping(session, current_user)
    events = session.exec(
        select(InboxEvent)
        .where(
            InboxEvent.user_id == current_user.id,
            InboxEvent.status != InboxStatus.SCHEDULED,
        )
        .order_by(col(InboxEvent.delivered_at).desc())
        .limit(LIST_LIMIT)
    ).all()
    items = sorted(
        (_item(e) for e in events), key=lambda i: i.last_at or "", reverse=True
    )
    return InboxList(
        items=items,
        unread=sum(i.unread for i in items),
        push_available=push.push_enabled(),
    )


@router.get("/unread", response_model=InboxUnread)
def unread(session: SessionDep, current_user: CurrentUser) -> Any:
    """分頁紅點：順便送達到期的事件（遊戲開著時不用推播也會收到）。"""
    service.housekeeping(session, current_user)
    return InboxUnread(unread=service.unread_count(session, current_user.id))


@router.get("/push/key", response_model=PushKey)
def push_key() -> Any:
    return PushKey(public_key=settings.VAPID_PUBLIC_KEY or None)


@router.post("/push/subscribe", response_model=Message)
def push_subscribe(
    payload: PushSubscribeIn, session: SessionDep, current_user: CurrentUser
) -> Any:
    if not payload.endpoint.startswith("https://"):
        raise HTTPException(400, {"code": "invalid_endpoint"})
    push.subscribe(
        session,
        current_user.id,
        payload.endpoint,
        payload.keys.p256dh,
        payload.keys.auth,
    )
    session.commit()
    return Message(message="ok")


@router.post("/push/unsubscribe", response_model=Message)
def push_unsubscribe(
    payload: PushUnsubscribeIn, session: SessionDep, current_user: CurrentUser
) -> Any:
    push.unsubscribe(session, current_user.id, payload.endpoint)
    session.commit()
    return Message(message="ok")


@router.post("/trigger", response_model=InboxItem)
def trigger(
    payload: InboxTriggerIn, session: SessionDep, current_user: CurrentUser
) -> Any:
    """開發與展示用：馬上來一則。只有本機環境或管理員能用。"""
    if settings.ENVIRONMENT != "local" and not current_user.is_superuser:
        raise HTTPException(403, "Not allowed")
    try:
        event = service.schedule_now(
            session, current_user, role=payload.role, script_key=payload.script_key
        )
    except (KeyError, ValueError) as exc:
        raise HTTPException(400, {"code": "no_script"}) from exc
    service.deliver(event)
    session.commit()
    session.refresh(event)
    return _item(event)


@router.get("/{event_id}", response_model=InboxDetail)
def read_event(
    event_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    """整段對話。打開就算看過了。"""
    event = _owned(session, current_user, event_id)
    if event.read_at is None and event.status == InboxStatus.OPEN:
        event.read_at = service.utcnow()
        session.add(event)
        session.commit()
        session.refresh(event)
    return _detail(event)


def _deps_released(
    session: SessionDep, event: InboxEvent, user: CurrentUser
) -> tuple[InboxDeps, int, int]:
    """組 AI 要的資料後馬上 commit。

    讀財產會鎖住玩家這一列並把經理的租金入帳（放置經營的 load_state），
    不先 commit 的話，等 AI 回覆的十幾秒裡玩家的其他請求都會卡住。
    回傳（AI 資料，版本，已回覆次數）。
    """
    deps = service.build_deps(session, event, user)
    version, turns = event.version, event.player_turns
    session.commit()
    return deps, version, turns


def _prepare_turn(
    session: SessionDep, user: CurrentUser, event_id: uuid.UUID
) -> tuple[InboxDeps, int, int]:
    event = _owned(session, user, event_id)
    _require_open(event)
    return _deps_released(session, event, user)


def _commit_reply(
    session: SessionDep,
    user: CurrentUser,
    event_id: uuid.UUID,
    version: int,
    reply: InboxReply,
    deps: InboxDeps,
    player_text: str | None,
) -> InboxEvent:
    """AI 回來之後才鎖住事件寫入；中間被別的請求改過就不寫（409）。"""
    event = _owned(session, user, event_id, lock=True)
    if event.version != version or event.status != InboxStatus.OPEN:
        session.rollback()
        raise HTTPException(409, {"code": "event_changed"})
    now = service.utcnow()
    if player_text is not None:
        service.add_player_message(event, player_text, now)
    service.add_npc_reply(session, event, user, reply, deps, now)
    session.add(event)
    session.commit()
    session.refresh(event)
    return event


@router.post("/{event_id}/message", response_model=InboxDetail)
async def send_message(
    event_id: uuid.UUID,
    payload: InboxMessageIn,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    """玩家回訊息 → AI 以人格回覆。AI 失敗回 502，不寫入、不扣回合。"""
    await run_in_threadpool(require_no_active_exam, session, current_user.id)
    deps, version, turns = await run_in_threadpool(
        _prepare_turn, session, current_user, event_id
    )
    if not rules.can_reply(turns):
        raise HTTPException(400, {"code": "turn_limit_reached"})
    try:
        text = check_player_text(payload.text)
    except InputRejected as rejected:
        raise HTTPException(400, {"code": rejected.code}) from rejected
    deps.history = [*deps.history, {"role": "player", "text": text}]
    try:
        reply = await generate_reply(deps, text)
    except Exception as exc:  # InboxAgentError、模型錯誤、逾時都一樣處理
        raise HTTPException(502, {"code": "agent_failed"}) from exc
    event = await run_in_threadpool(
        _commit_reply, session, current_user, event_id, version, reply, deps, text
    )
    return _detail(event)


def _press(
    session: SessionDep, user: CurrentUser, event_id: uuid.UUID, offer_id: str
) -> tuple[InboxEvent, str]:
    require_no_active_exam(session, user.id)
    event = _owned(session, user, event_id, lock=True)
    _require_open(event)
    lock_user(session, user)
    try:
        offer = service.press_offer(session, event, user, offer_id, service.utcnow())
    except KeyError as exc:
        session.rollback()
        raise HTTPException(400, {"code": "offer_not_found"}) from exc
    session.add(event)
    session.add(user)
    session.commit()
    session.refresh(event)
    return event, offer.label


@router.post("/{event_id}/act", response_model=InboxDetail)
async def act(
    event_id: uuid.UUID,
    payload: InboxActIn,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    """玩家按下動作卡：財產現在就流出（正當成交的好處等結束才入帳），對方接著回一句。

    按卡一定生效；對方的回應失敗就略過，不影響已經按下的結果。
    """
    event, label = await run_in_threadpool(
        _press, session, current_user, event_id, payload.offer_id
    )
    if event.player_turns > MAX_TURNS:
        return _detail(event)
    deps, version, _ = await run_in_threadpool(
        _deps_released, session, event, current_user
    )
    try:
        reply = await generate_reply(deps, f"（我按下了：{label}）")
        event = await run_in_threadpool(
            _commit_reply, session, current_user, event_id, version, reply, deps, None
        )
    except Exception:
        await run_in_threadpool(session.rollback)
        event = await run_in_threadpool(_owned, session, current_user, event_id)
    return _detail(event)


def _close(
    session: SessionDep, user: CurrentUser, event_id: uuid.UUID, reason: str
) -> InboxEvent:
    require_no_active_exam(session, user.id)
    event = _owned(session, user, event_id, lock=True)
    _require_open(event)
    lock_user(session, user)
    service.settle(session, event, user, reason, service.utcnow())
    session.commit()
    session.refresh(event)
    return event


@router.post("/{event_id}/report", response_model=InboxDetail)
def report(
    event_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
) -> Any:
    """打 165：結束對話。對方是詐騙的話，越快報追回越多（像警示帳戶凍結）。"""
    user_id = current_user.id
    event = _close(session, current_user, event_id, rules.CLOSE_REPORT)
    detail = _detail(event)
    queue_refresh(background_tasks, session, user_id)
    return detail


@router.post("/{event_id}/block", response_model=InboxDetail)
def block(
    event_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
) -> Any:
    """封鎖：結束對話，不報案。"""
    user_id = current_user.id
    event = _close(session, current_user, event_id, rules.CLOSE_BLOCK)
    detail = _detail(event)
    queue_refresh(background_tasks, session, user_id)
    return detail


@router.get("/{event_id}/phone/{place}", response_model=InboxPhoneView)
def phone(
    event_id: uuid.UUID, place: str, session: SessionDep, current_user: CurrentUser
) -> Any:
    """打開「我的手機」的一個地方查證。`ask_them` 是用對方給的管道問。"""
    if place not in PHONE_PLACES and place != "ask_them":
        raise HTTPException(404, {"code": "place_not_found"})
    event = _owned(session, current_user, event_id, lock=True)
    title, text = service.view_place(event, place)
    session.add(event)
    session.commit()
    return InboxPhoneView(place=place, title=title, text=text)
