"""訊息事件與推播訂閱的資料表。"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import Column, DateTime, Index, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


def _now() -> datetime:
    return datetime.now(timezone.utc)


class InboxStatus:
    SCHEDULED = "scheduled"  # 排好了，還沒到送達時間
    OPEN = "open"  # 送達，對話進行中
    CLOSED = "closed"  # 結束並結算


class InboxEvent(SQLModel, table=True):
    """一則找上玩家的訊息事件（一段對話）。

    `role` 是真相（scam／legit），結算前絕不出現在任何 API 回應。
    """

    __tablename__ = "inbox_event"
    __table_args__ = (
        Index("ix_inbox_event_due", "status", "deliver_at"),
        Index("ix_inbox_event_user_day", "user_id", "day"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE", index=True
    )
    # 排程那天（台灣日期），一天 1～3 則
    day: date
    script_key: str = Field(max_length=64)
    persona_key: str = Field(max_length=64)
    role: str = Field(max_length=8)
    fraud_type: str = Field(max_length=32)
    channel: str = Field(max_length=16)
    display_name: str = Field(max_length=64)
    status: str = Field(default=InboxStatus.SCHEDULED, max_length=16)
    deliver_at: datetime = Field(sa_type=DateTime(timezone=True))  # type: ignore
    delivered_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))  # type: ignore
    read_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))  # type: ignore
    pushed_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))  # type: ignore
    # 玩家最後一次回覆或按卡的時間；沒動過是 null（自動結束的時間不同）
    last_activity_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    # 對話：npc {messages, at}、player {text, at}、action {offer_id, label, at}
    history: list[dict[str, Any]] = Field(
        default=[], sa_column=Column(JSONB, nullable=False, server_default="[]")
    )
    # AI 丟出、還沒按的動作卡（rules.Offer.to_json）
    offers: list[dict[str, Any]] = Field(
        default=[], sa_column=Column(JSONB, nullable=False, server_default="[]")
    )
    # 玩家按過的卡：{offer_id, action, label, deal, at}
    actions: list[dict[str, Any]] = Field(
        default=[], sa_column=Column(JSONB, nullable=False, server_default="[]")
    )
    # 被拿走的財產：{kind: cash|property, amount, property_id, name, at}
    losses: list[dict[str, Any]] = Field(
        default=[], sa_column=Column(JSONB, nullable=False, server_default="[]")
    )
    # 正當成交、結束才入帳的好處（rules.realize_gain 的輸入）
    gains: list[dict[str, Any]] = Field(
        default=[], sa_column=Column(JSONB, nullable=False, server_default="[]")
    )
    player_turns: int = Field(default=0)
    tactics_seen: list[str] = Field(
        default=[], sa_column=Column(JSONB, nullable=False, server_default="[]")
    )
    # 這次放進「我的手機」的線索 {place, text}，與玩家看過的地點
    clues: list[dict[str, Any]] = Field(
        default=[], sa_column=Column(JSONB, nullable=False, server_default="[]")
    )
    places_viewed: list[str] = Field(
        default=[], sa_column=Column(JSONB, nullable=False, server_default="[]")
    )
    close_reason: str | None = Field(default=None, max_length=16)
    outcome: str | None = Field(default=None, max_length=16)
    correct: bool | None = Field(default=None)
    # 結算結果（揭曉卡），結束後才有
    result: dict[str, Any] | None = Field(default=None, sa_column=Column(JSONB))
    closed_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))  # type: ignore
    # 每次寫入加一：AI 回覆回來時對一下，中間有別的請求改過就不寫（樂觀鎖）
    version: int = Field(default=0)
    created_at: datetime = Field(
        default_factory=_now,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class PushSubscription(SQLModel, table=True):
    """瀏覽器（PWA）的網頁推播訂閱。一個玩家可以有好幾台裝置。"""

    __tablename__ = "push_subscription"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE", index=True
    )
    endpoint: str = Field(sa_column=Column(Text, nullable=False, unique=True))
    p256dh: str = Field(max_length=255)
    auth: str = Field(max_length=255)
    created_at: datetime = Field(
        default_factory=_now,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    last_ok_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))  # type: ignore
