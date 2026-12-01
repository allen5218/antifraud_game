"""訊息事件的排程與抽籤（純函式，不碰 DB）。

一天 1～3 則（台灣日期），詐騙和正當長期各半；劇本和人格各自隨機抽，
不是一種案件配一種人格。第一則在玩家開始玩之後幾分鐘內就來。
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from datetime import date, datetime, time

from app.daily.dates import TAIPEI
from app.economy.service import AssetSnapshot
from app.inbox.config import (
    DAY_END_HOUR,
    EVENTS_PER_DAY,
    FIRST_DELAY,
    LATE_SPAN,
    NEXT_GAP,
    ROLE_BALANCE_STEP,
    ROLE_PROB_RANGE,
    SCAM_RATIO,
)
from app.inbox.content import AFTER_REPORT_SCRIPTS, Persona, Script
from app.inbox.rules import (
    GIVE_AWAY_PROPERTY,
    PAY_ACTIONS,
    PROPERTY_ACTIONS,
    cash_of,
    estate_properties,
    sells_item,
)


def plan_times(rng: random.Random, now: datetime, day: date) -> list[datetime]:
    """今天的事件幾點送達。`now` 要帶時區。"""
    count = rng.choice(EVENTS_PER_DAY)
    first = now + FIRST_DELAY[0] + (FIRST_DELAY[1] - FIRST_DELAY[0]) * rng.random()
    times = [first]
    day_end = datetime.combine(day, time(DAY_END_HOUR), tzinfo=TAIPEI)
    start = first + NEXT_GAP
    end = day_end if day_end - start >= NEXT_GAP * (count - 1) else start + LATE_SPAN
    for _ in range(count - 1):
        times.append(start + (end - start) * rng.random())
    times.sort()
    # 後面幾則彼此至少隔一段時間，不會兩則同時跳出來
    for i in range(1, len(times)):
        times[i] = max(times[i], times[i - 1] + NEXT_GAP)
    return times


def scam_probability(recent_roles: Sequence[str]) -> float:
    """最近詐騙比較多就降低詐騙的機率，長期接近各半。"""
    scams = sum(r == "scam" for r in recent_roles)
    legits = len(recent_roles) - scams
    p = SCAM_RATIO + ROLE_BALANCE_STEP * (legits - scams)
    return min(max(p, ROLE_PROB_RANGE[0]), ROLE_PROB_RANGE[1])


def feasible(script: Script, snapshot: AssetSnapshot) -> bool:
    """玩家現在的財產讓這個劇本至少有一張卡能出現。"""
    for action in script.actions:
        if action in PAY_ACTIONS:
            if cash_of(snapshot) > 0:
                return True
        elif sells_item(action, script.target_assets):
            return True
        elif action in GIVE_AWAY_PROPERTY:
            if any(p.transferable > 0 for p in estate_properties(snapshot)):
                return True
        elif action in PROPERTY_ACTIONS:
            if estate_properties(snapshot):
                return True
        else:
            return True
    return False


def pick_script(
    rng: random.Random,
    scripts: Sequence[Script],
    *,
    role: str,
    snapshot: AssetSnapshot,
    recent_keys: Sequence[str],
    weights: dict[str, float] | None = None,
    elder: bool = False,
    reported_before: bool = False,
) -> Script | None:
    """照角色抽一個劇本：避開最近用過的、玩家財產用不上的；練習重點那一類比較常出。"""
    candidates = [
        s
        for s in scripts
        if s.role == role
        and (s.elder_ok or not elder)
        and (reported_before or s.key not in AFTER_REPORT_SCRIPTS)
        and feasible(s, snapshot)
    ]
    fresh = [s for s in candidates if s.key not in set(recent_keys)]
    pool = fresh or candidates
    if not pool:
        return None
    if not weights:
        return rng.choice(pool)
    average = sum(weights.values()) / len(weights)
    return rng.choices(
        pool, weights=[weights.get(s.fraud_type, average) for s in pool], k=1
    )[0]


def pick_persona(
    rng: random.Random, personas: Sequence[Persona], recent_keys: Sequence[str]
) -> Persona:
    fresh = [p for p in personas if p.key not in set(recent_keys)]
    return rng.choice(fresh or list(personas))
