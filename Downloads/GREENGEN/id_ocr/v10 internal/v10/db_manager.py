#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SQLite helper that mirrors the structured log entries stored in events.jsonl.

We only persist metadata (paths, statuses, timestamps, etc.), never the images
or base64 payloads—those stay on disk next to the source files.
"""

from __future__ import annotations

import os
import sqlite3
from typing import Dict, Any, List

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "processing_logs.db")

os.makedirs(DATA_DIR, exist_ok=True)

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS processing_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT,
    document_type TEXT,
    image_path TEXT,
    json_path TEXT,
    raw_text_path TEXT,
    status TEXT,
    error TEXT,
    codice_fiscale TEXT,
    job_id TEXT,
    terminal_output TEXT,
    ram_start REAL,
    ram_end REAL,
    ram_average REAL
);
"""


def _ensure_columns(conn: sqlite3.Connection) -> None:
    """Ensure optional columns exist when upgrading."""
    existing = {row[1] for row in conn.execute("PRAGMA table_info(processing_logs)").fetchall()}
    for name in ("ram_start", "ram_end", "ram_average"):
        if name not in existing:
            conn.execute(f"ALTER TABLE processing_logs ADD COLUMN {name} REAL")


def init_db() -> None:
    """Ensure the SQLite database and table exist."""
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(CREATE_TABLE_SQL)
        _ensure_columns(conn)


def insert_log_entry(entry: Dict[str, Any]) -> None:
    """Insert a structured log entry into SQLite."""
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO processing_logs (
                timestamp,
                document_type,
                image_path,
                json_path,
                raw_text_path,
                status,
                error,
                codice_fiscale,
                job_id,
                terminal_output,
                ram_start,
                ram_end,
                ram_average
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry.get("timestamp"),
                entry.get("document_type"),
                entry.get("image_path"),
                entry.get("json_path"),
                entry.get("raw_text_path"),
                entry.get("status"),
                entry.get("error"),
                entry.get("codice_fiscale"),
                entry.get("job_id"),
                entry.get("terminal_output"),
                entry.get("ram_start"),
                entry.get("ram_end"),
                entry.get("ram_average"),
            ),
        )


# Initialise on import so the file/table always exist.
init_db()


def read_recent_logs(limit: int = 200) -> List[Dict[str, Any]]:
    """Return the most recent log entries from SQLite."""
    if not os.path.exists(DB_PATH):
        return []
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f"SELECT * FROM processing_logs ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


# Initialise on import so the file/table always exist.
init_db()

