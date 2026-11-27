from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from enum import Enum

from sqlmodel import Session, col, select

from app.models import PropertyTier, User, UserProperty

LIQUIDATION_RATIO = 0.6
ACCRUAL_TICK_SECONDS = 86400
ACCRUAL_MAX_TICKS = 3


class EconomyError(str, Enum):
    INSUFFICIENT_CASH = "insufficient_cash"
    LEVEL_REQUIRED = "level_required"
    BANKRUPTCY_PENDING = "bankruptcy_pending"
    PROPERTY_NOT_OWNED = "property_not_owned"


def touch_streak(user: User, today: date) -> None:
    """完成一輪練習時更新連續天數：今天已算過不變、昨天有練 +1、中斷就從 1 開始。

    呼叫端要先 lock_user，並在同一個交易裡 commit。
    """
    if user.streak_last_day == today:
        return
    if user.streak_last_day == today - timedelta(days=1):
        user.streak_days += 1
    else:
        user.streak_days = 1
    user.streak_last_day = today


def lock_user(session: Session, user: User) -> User:
    """在同一交易內對 User 列取得 FOR UPDATE 鎖並重新載入最新值。

    adjust_cash/add_xp 是變更 cash/xp 的唯一入口，但它們作用在 ORM 物件上；
    若該物件是在鎖之前載入的，並發請求會各自以過期的值計算後互相覆蓋。
    refresh 會略過同一 Session 的 identity map，真正從已鎖定的資料列重載。
    """
    session.refresh(user, with_for_update=True)
    return user


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def settle_accrual(
    user: User,
    owned: list[UserProperty],
    *,
    tiers: dict[int, PropertyTier],
    now: datetime | None = None,
) -> int:
    """Compute pending accrual since user.last_settled_at; mutate user in place. Returns amount added."""
    now = now or datetime.now(timezone.utc)
    last = _aware(user.last_settled_at)
    elapsed = (now - last).total_seconds()
    ticks = int(min(elapsed // ACCRUAL_TICK_SECONDS, ACCRUAL_MAX_TICKS))
    if ticks <= 0:
        return 0

    user.last_settled_at = last + timedelta(seconds=ticks * ACCRUAL_TICK_SECONDS)
    daily = sum(tiers[p.tier_id].daily_income for p in owned if p.tier_id in tiers)
    added = ticks * daily
    user.pending_accrual += added
    return added


def claim_accrual(user: User) -> int:
    """Move pending into cash. Returns amount claimed."""
    amount = user.pending_accrual
    if amount <= 0:
        return 0
    adjust_cash(user, amount, reason="accrual_claim")
    user.pending_accrual = 0
    return amount


def adjust_cash(user: User, delta: int, *, reason: str) -> None:  # noqa: ARG001
    """The ONLY way to mutate User.cash. Maintains the invariant bankruptcy_pending == (cash < 0)."""
    user.cash += delta
    user.bankruptcy_pending = user.cash < 0


def reconcile_bankruptcy(user: User) -> bool:
    """強制修復不變量 bankruptcy_pending == (cash < 0)。

    正常流程走 adjust_cash 不會壞，但直接改 DB（例如管理員手動補現金）
    可能留下 cash >= 0 卻 bankruptcy_pending=True 的矛盾狀態，
    讓前端強制變賣視窗永遠關不掉。回傳是否有修正。
    """
    expected = user.cash < 0
    if user.bankruptcy_pending == expected:
        return False
    user.bankruptcy_pending = expected
    return True


def add_xp(user: User, amount: int, *, reason: str) -> None:  # noqa: ARG001
    """增加 User.xp 的唯一入口（與 adjust_cash 對稱）。負值忽略。"""
    user.xp += max(0, amount)


def liquidate(
    user: User,
    properties: list[UserProperty],
    *,
    tiers: dict[int, PropertyTier],
    now: datetime | None = None,
) -> int:
    """Mark properties sold, credit cash, possibly clear bankruptcy_pending. Returns total recovered.

    May be called when not bankrupt; bankruptcy_count increments only when a liquidation clears
    a pending bankruptcy.
    """
    now = now or datetime.now(timezone.utc)
    was_pending = user.bankruptcy_pending
    total = 0
    for p in properties:
        if p.sold_at is not None:
            continue
        if p.tier_id not in tiers:
            continue
        sell_price = int(tiers[p.tier_id].price * LIQUIDATION_RATIO)
        p.sold_at = now
        p.sold_price = sell_price
        total += sell_price
    if total > 0:
        adjust_cash(user, total, reason="liquidation")
    if was_pending and user.cash >= 0:
        user.bankruptcy_count += 1
    return total


# ── 玩家財產：訊息事件（app/inbox/）讀取與轉走 ─────────────────────────
#
# 最小版本：接到現有的 User.cash 與 UserProperty。放置經營重做時要對齊這組介面
# （起始住處、產業清單換掉後，asset_snapshot／take_property 的回傳形狀不變就好）。


@dataclass(frozen=True)
class PropertyHolding:
    id: uuid.UUID
    tier_id: int
    name: str
    value: int
    daily_income: int
    # 起始住處：遊戲不會因為被騙而沒地方住，這一間不會被拿走、也不能賣
    protected: bool


@dataclass(frozen=True)
class AssetSnapshot:
    """玩家財產的唯讀快照（像大富翁：只有現金與房產，不含平台上其他資訊）。"""

    cash: int
    properties: tuple[PropertyHolding, ...]

    @property
    def net_worth(self) -> int:
        return self.cash + sum(p.value for p in self.properties)

    def holding(self, property_id: uuid.UUID) -> PropertyHolding | None:
        return next((p for p in self.properties if p.id == property_id), None)


def _home_id(owned: list[UserProperty], tiers: dict[int, PropertyTier]) -> uuid.UUID:
    """起始住處＝最便宜、最早買的那一間。"""
    return min(
        owned,
        key=lambda p: (
            tiers[p.tier_id].price if p.tier_id in tiers else 0,
            _aware(p.purchased_at),
        ),
    ).id


def asset_snapshot(session: Session, user: User) -> AssetSnapshot:
    owned = list(
        session.exec(
            select(UserProperty).where(
                UserProperty.user_id == user.id,
                col(UserProperty.sold_at).is_(None),
            )
        ).all()
    )
    tiers = {t.id: t for t in session.exec(select(PropertyTier)).all()}
    home = _home_id(owned, tiers) if owned else None
    holdings = tuple(
        PropertyHolding(
            id=p.id,
            tier_id=p.tier_id,
            name=tiers[p.tier_id].name if p.tier_id in tiers else "房子",
            value=tiers[p.tier_id].price if p.tier_id in tiers else 0,
            daily_income=tiers[p.tier_id].daily_income if p.tier_id in tiers else 0,
            protected=p.id == home,
        )
        for p in sorted(owned, key=lambda p: (-p.tier_id, _aware(p.purchased_at)))
    )
    return AssetSnapshot(cash=max(0, user.cash), properties=holdings)


def take_cash(user: User, amount: int, *, reason: str) -> int:
    """從玩家身上拿走現金（被騙、付款）。最多拿到 0 為止，回傳實際拿走多少。

    呼叫端要先 lock_user。
    """
    taken = max(0, min(amount, user.cash))
    if taken:
        adjust_cash(user, -taken, reason=reason)
    return taken


def take_property(
    session: Session,
    user: User,
    property_id: uuid.UUID,
    *,
    reason: str,  # noqa: ARG001
    now: datetime | None = None,
) -> PropertyHolding | None:
    """把一間房產轉走（過戶給對方、賣掉）。起始住處與不是自己的房子不動，回傳 None。"""
    snapshot = asset_snapshot(session, user)
    holding = snapshot.holding(property_id)
    if holding is None or holding.protected:
        return None
    prop = session.get(UserProperty, property_id)
    if prop is None:
        return None
    prop.sold_at = now or datetime.now(timezone.utc)
    prop.sold_price = 0
    session.add(prop)
    return holding


def restore_property(session: Session, user: User, property_id: uuid.UUID) -> bool:
    """165 及時凍結：把剛轉走的房產還給玩家。"""
    prop = session.get(UserProperty, property_id)
    if prop is None or prop.user_id != user.id or prop.sold_at is None:
        return False
    prop.sold_at = None
    prop.sold_price = None
    session.add(prop)
    return True
