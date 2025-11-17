#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lightweight helpers for system metrics."""

from __future__  import annotations

from typing import Optional

try:
    import psutil  # type: ignore
except ImportError:  # pragma: no cover
    psutil = None


def current_ram_percent() -> Optional[float]:
    """Return current system RAM percent, or None if psutil unavailable."""
    if psutil is None:
        return None
    try:
        return float(psutil.virtual_memory().percent)
    except Exception:  # pragma: no cover - psutil failure
        return None

