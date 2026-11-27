"""訊息分頁的背景程式：排程、到時間送出訊息並推播、結束閒置的對話。

`python -m app.inbox.worker --watch`（正式環境在 deploy/compose.prod.yml 的 inbox-worker）。
沒有這支程式時，玩家打開訊息分頁也會補做排程、送達、結束（`service.housekeeping`），
只是收不到手機推播。
"""

from __future__ import annotations

import argparse
import logging
import signal
import sys
from datetime import datetime, timedelta, timezone
from threading import Event

from sqlmodel import Session, col, select

from app.core.db import engine
from app.daily.dates import taipei_today
from app.inbox import service
from app.inbox.config import ACTIVE_DAYS
from app.inbox.models import PushSubscription
from app.inbox.push import push_enabled, send_to_user
from app.models import User

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger("inbox_worker")


def schedule_subscribers(session: Session, now: datetime) -> int:
    """開了推播、最近幾天有玩的玩家，今天的訊息先排好（沒開遊戲也收得到）。"""
    since = taipei_today(now) - timedelta(days=ACTIVE_DAYS)
    users = session.exec(
        select(User).where(
            col(User.id).in_(select(PushSubscription.user_id).distinct()),
            col(User.streak_last_day) >= since,
        )
    ).all()
    created = 0
    for user in users:
        created += len(service.ensure_schedule(session, user, now))
        session.commit()
    return created


def run_once(session: Session, now: datetime | None = None) -> dict[str, int]:
    now = now or datetime.now(timezone.utc)
    created = schedule_subscribers(session, now) if push_enabled() else 0
    due = service.deliver_due(session, now=now)
    session.commit()
    pushed = 0
    for event in due:
        if event.pushed_at is not None:
            continue
        opening = event.history[0]["messages"][0] if event.history else ""
        pushed += send_to_user(
            session,
            event.user_id,
            title=event.display_name,
            body=opening,
            url=f"/messages/{event.id}",
            tag=str(event.id),
        )
        event.pushed_at = now
        session.add(event)
        session.commit()
    closed = service.close_expired(session, now=now)
    session.commit()
    return {
        "scheduled": created,
        "delivered": len(due),
        "pushed": pushed,
        "closed": closed,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="訊息分頁背景程式")
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--interval", type=int, default=30)
    args = parser.parse_args()
    if args.interval < 1:
        parser.error("interval must be positive")
    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    while not stop.is_set():
        try:
            with Session(engine) as session:
                stats = run_once(session)
            if any(stats.values()):
                logger.info("訊息事件 %s", stats)
        except Exception:
            logger.exception("訊息事件處理失敗，下次接續")
            if not args.watch:
                return 1
        if not args.watch:
            break
        stop.wait(args.interval)
    return 0


if __name__ == "__main__":
    sys.exit(main())
