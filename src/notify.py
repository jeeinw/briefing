"""선택 기능: 텔레그램 알림. 시크릿이 없으면 조용히 건너뜀."""

from __future__ import annotations

import os

import requests


def send_telegram(text: str) -> bool:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("Telegram secrets not set, skip notification")
        return False
    resp = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
        timeout=15,
    )
    print(f"Telegram: {resp.status_code}")
    return resp.ok
