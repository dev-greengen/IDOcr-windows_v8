#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Thread-safe storage for discovered watch folders."""

from __future__ import annotations

import threading
from typing import List, Dict, Any

_LOCK = threading.Lock()
_FOUND_FOLDERS: List[Dict[str, Any]] = []


def set_found_folders(entries: List[Dict[str, Any]]) -> None:
    with _LOCK:
        _FOUND_FOLDERS.clear()
        _FOUND_FOLDERS.extend(entries)


def get_found_folders() -> List[Dict[str, Any]]:
    with _LOCK:
        return list(_FOUND_FOLDERS)

