"""PWA 網頁推播（Web Push，VAPID）。

沒設定 VAPID 金鑰就不推播，訊息照樣在玩家打開遊戲時出現。
iPhone 要把網站加到主畫面（iOS 16.4 以上）才收得到。

產生金鑰：`cd backend && uv run python -m app.inbox.push --gen-keys`
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
import sys
import uuid
from datetime import datetime, timezone

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid01  # type: ignore[import-untyped]
from pywebpush import WebPushException, webpush  # type: ignore[import-untyped]
from sqlmodel import Session, select

from app.inbox.models import PushSubscription

logger = logging.getLogger(__name__)


def push_enabled() -> bool:
    # 設定在用到時才讀：產生金鑰（--gen-keys）不需要整套環境變數
    from app.core.config import settings

    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def generate_keys() -> tuple[str, str]:
    """回傳（公開金鑰，私密金鑰），都是 base64url，填進 .env。"""
    vapid = Vapid01()
    vapid.generate_keys()
    public = vapid.public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    private = vapid.private_key.private_numbers().private_value.to_bytes(32, "big")
    return _b64(public), _b64(private)


def subscribe(
    session: Session, user_id: uuid.UUID, endpoint: str, p256dh: str, auth: str
) -> None:
    """同一個 endpoint 換人登入就改掛到新帳號。呼叫端 commit。"""
    sub = session.exec(
        select(PushSubscription).where(PushSubscription.endpoint == endpoint)
    ).first()
    if sub is None:
        sub = PushSubscription(
            user_id=user_id, endpoint=endpoint, p256dh=p256dh, auth=auth
        )
    else:
        sub.user_id, sub.p256dh, sub.auth = user_id, p256dh, auth
    session.add(sub)


def unsubscribe(session: Session, user_id: uuid.UUID, endpoint: str) -> None:
    sub = session.exec(
        select(PushSubscription).where(
            PushSubscription.endpoint == endpoint, PushSubscription.user_id == user_id
        )
    ).first()
    if sub is not None:
        session.delete(sub)


def send_to_user(
    session: Session,
    user_id: uuid.UUID,
    *,
    title: str,
    body: str,
    url: str,
    tag: str,
) -> int:
    """送到這位玩家的每台裝置。過期的訂閱（404／410）順便刪掉。回傳送成功幾台。"""
    from app.core.config import settings

    if not push_enabled():
        return 0
    payload = json.dumps({"title": title, "body": body, "url": url, "tag": tag})
    sent = 0
    subs = session.exec(
        select(PushSubscription).where(PushSubscription.user_id == user_id)
    ).all()
    for sub in subs:
        try:
            webpush(
                subscription_info={
                    "endpoint": sub.endpoint,
                    "keys": {"p256dh": sub.p256dh, "auth": sub.auth},
                },
                data=payload,
                vapid_private_key=settings.VAPID_PRIVATE_KEY,
                vapid_claims={"sub": settings.VAPID_SUBJECT},
                ttl=24 * 3600,
                timeout=10,
            )
        except WebPushException as exc:
            status = exc.response.status_code if exc.response is not None else None
            if status in (404, 410):
                session.delete(sub)
            else:
                logger.warning("Web push failed status=%s", status)
            continue
        except Exception:
            logger.exception("Web push failed")
            continue
        sub.last_ok_at = datetime.now(timezone.utc)
        session.add(sub)
        sent += 1
    return sent


def main() -> int:
    parser = argparse.ArgumentParser(description="網頁推播工具")
    parser.add_argument("--gen-keys", action="store_true", help="產生 VAPID 金鑰")
    args = parser.parse_args()
    if args.gen_keys:
        public, private = generate_keys()
        sys.stdout.write(f"VAPID_PUBLIC_KEY={public}\nVAPID_PRIVATE_KEY={private}\n")
        return 0
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
