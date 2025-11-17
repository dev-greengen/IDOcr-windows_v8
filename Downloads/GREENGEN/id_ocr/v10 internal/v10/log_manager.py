import json
import os
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from db_manager import insert_log_entry as insert_sql_log_entry


_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_LOG_DIR = os.path.join(_BASE_DIR, "logs")
_LOG_FILE = os.path.join(_LOG_DIR, "events.jsonl")
_LOG_LOCK = threading.Lock()


def _ensure_log_dir() -> None:
    if not os.path.isdir(_LOG_DIR):
        os.makedirs(_LOG_DIR, exist_ok=True)


def format_terminal_output(lines: List[str]) -> str:
    body = "\n".join(lines)
    return "____ terminal start ____\n" + body + "\n____ terminal end ____"


def append_log_entry(entry: Dict[str, Any]) -> None:
    record = dict(entry)
    if "timestamp" not in record:
        record["timestamp"] = datetime.now(timezone.utc).isoformat()
    _ensure_log_dir()
    payload = json.dumps(record, ensure_ascii=False)
    with _LOG_LOCK:
        with open(_LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(payload)
            fh.write("\n")
    insert_sql_log_entry(record)


def read_logs(limit: Optional[int] = None) -> List[Dict[str, Any]]:
    if not os.path.exists(_LOG_FILE):
        return []
    with _LOG_LOCK:
        with open(_LOG_FILE, "r", encoding="utf-8") as fh:
            lines = fh.readlines()
    if limit is not None:
        lines = lines[-limit:]
    entries: List[Dict[str, Any]] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    entries.sort(key=lambda e: e.get("timestamp", ""), reverse=True)
    return entries


def log_summary() -> Dict[str, Any]:
    logs = read_logs()
    summary: Dict[str, Any] = {
        "total_entries": len(logs),
    }
    if logs:
        summary["last_entry"] = logs[0]
    return summary

