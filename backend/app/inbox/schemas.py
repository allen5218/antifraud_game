"""訊息分頁的 API 形狀。`role`（真相）只出現在結束後的 `result`。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas import DecimalStr


class InboxItem(BaseModel):
    id: str
    display_name: str
    channel: str
    status: str
    preview: str
    last_at: str | None
    unread: bool
    outcome: str | None = None
    correct: bool | None = None


class InboxList(BaseModel):
    items: list[InboxItem]
    unread: int
    push_available: bool


class InboxUnread(BaseModel):
    unread: int


class InboxEntry(BaseModel):
    role: Literal["npc", "player", "action"]
    messages: list[str] = []
    text: str | None = None
    label: str | None = None
    at: str | None = None


class InboxOfferPublic(BaseModel):
    id: str
    label: str


class InboxTactic(BaseModel):
    tag: str
    label: str


class InboxClue(BaseModel):
    place: str
    text: str
    viewed: bool


class InboxGain(BaseModel):
    amount: DecimalStr
    note: str


class InboxResult(BaseModel):
    role: Literal["scam", "legit"]
    outcome: str
    correct: bool
    close_reason: str
    title: str
    fraud_type: str
    reasons: list[str]
    tactics: list[InboxTactic]
    clues: list[InboxClue]
    lost_cash: DecimalStr
    lost_properties: list[str]
    recovered_cash: DecimalStr
    recovered_properties: list[str]
    could_recover: DecimalStr
    gains: list[InboxGain]
    missed_benefit: str | None
    xp: int


class InboxDetail(BaseModel):
    id: str
    display_name: str
    channel: str
    status: str
    history: list[InboxEntry]
    offers: list[InboxOfferPublic]
    turns_left: int
    can_reply: bool
    phone_places: list[str]
    ask_them_label: str
    places_viewed: list[str]
    result: InboxResult | None = None


class InboxMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=400)


class InboxActIn(BaseModel):
    offer_id: str = Field(min_length=1, max_length=32)


class InboxPhoneView(BaseModel):
    place: str
    title: str
    text: str


class PushKey(BaseModel):
    public_key: str | None


class PushKeys(BaseModel):
    p256dh: str = Field(max_length=255)
    auth: str = Field(max_length=255)


class PushSubscribeIn(BaseModel):
    endpoint: str = Field(min_length=10, max_length=2048)
    keys: PushKeys


class PushUnsubscribeIn(BaseModel):
    endpoint: str = Field(min_length=10, max_length=2048)


class InboxTriggerIn(BaseModel):
    role: Literal["scam", "legit"] | None = None
    script_key: str | None = None
