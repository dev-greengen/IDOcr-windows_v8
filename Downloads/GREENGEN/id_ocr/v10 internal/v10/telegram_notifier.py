#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Simple Telegram notifier.

By default it uses the token provided by the user. Set TELEGRAM_BOT_TOKEN or
TELEGRAM_CHAT_ID env vars to override. CHAT_ID is required (e.g. -100... for a
group). To retrieve it, add the bot to the group and call getUpdates.
"""

from __future__ import annotations

import os
import threading
from typing import Optional

import requests

DEFAULT_TOKEN = "8261858735:AAHJot30wrV1_d5OCyjUOUmY7t9bQIGm6v0"

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", DEFAULT_TOKEN)
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "-1003380962657").strip()

_SESSION = requests.Session()
_LOCK = threading.Lock()
_ERROR_LOGGED = False


def is_configured() -> bool:
    return bool(BOT_TOKEN and CHAT_ID)


def send_message(text: str) -> bool:
    global _ERROR_LOGGED
    if not is_configured():
        if not _ERROR_LOGGED:
            print("[telegram] CHAT_ID not configured; skipping notifications.")
            _ERROR_LOGGED = True
        return False
    payload = {
        "chat_id": CHAT_ID,
        "text": text,
        "disable_web_page_preview": True,
    }
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    try:
        with _LOCK:
            resp = _SESSION.post(url, data=payload, timeout=10)
        if not resp.ok and not _ERROR_LOGGED:
            print(f"[telegram] Failed to send message: {resp.text}")
            _ERROR_LOGGED = True
        return resp.ok
    except Exception as exc:  # pragma: no cover
        if not _ERROR_LOGGED:
            print(f"[telegram] Exception sending message: {exc}")
            _ERROR_LOGGED = True
        return False

