import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from telegram_notifier import send_message


_LOCK = threading.Lock()
_ENTRIES: List[Dict[str, Any]] = []
_MAX_ENTRIES = 500


def _trim_entries() -> None:
    if len(_ENTRIES) <= _MAX_ENTRIES:
        return
    del _ENTRIES[:-_MAX_ENTRIES]


def queue_entry(document_type: str, image_path: str) -> str:
    entry_id = str(uuid.uuid4())
    queued_at = time.time()
    with _LOCK:
        ahead = sum(1 for entry in _ENTRIES if entry["status"] in {"queued", "processing"})
        entry = {
            "id": entry_id,
            "document_type": document_type,
            "image_path": image_path,
            "status": "queued",
            "message": f"In queue (position {ahead + 1})" if ahead else "In queue",
            "queued_at": queued_at,
            "started_at": None,
            "finished_at": None,
            "created_at": queued_at,
            "updated_at": queued_at,
        }
        _ENTRIES.append(entry)
        _trim_entries()
    _notify("uploaded", entry)
    return entry_id


def update_entry(entry_id: str, status: str, message: Optional[str] = None) -> None:
    now = time.time()
    with _LOCK:
        for entry in _ENTRIES:
            if entry["id"] == entry_id:
                entry["status"] = status
                if message is not None:
                    entry["message"] = message
                if status == "processing":
                    entry["started_at"] = now
                if status in {"completed", "error"}:
                    entry["finished_at"] = now
                entry["updated_at"] = now
                _notify(status, entry, message)
                break


def list_entries(limit: Optional[int] = None) -> List[Dict[str, Any]]:
    with _LOCK:
        entries = list(reversed(_ENTRIES))  # newest first
    if limit is not None:
        entries = entries[:limit]
    return entries


def entry_summary() -> Dict[str, Any]:
    with _LOCK:
        total = len(_ENTRIES)
        queued = sum(1 for e in _ENTRIES if e["status"] == "queued")
        processing = sum(1 for e in _ENTRIES if e["status"] == "processing")
    return {
        "total_entries": total,
        "queued": queued,
        "processing": processing,
    }


def _notify(event: str, entry: Dict[str, Any], custom_message: Optional[str] = None) -> None:
    if not send_message:
        return
    doc = entry.get("document_type", "Documento")
    file_name = (entry.get("image_path") or "").rsplit("/", 1)[-1]
    status_text = event
    if event == "uploaded":
        text = f"📥 Nuovo file: {doc}\n{file_name}"
    elif event == "processing":
        text = f"⚙️ Elaborazione avviata: {doc}\n{file_name}"
    elif event == "completed":
        text = f"✅ Elaborazione completata: {doc}\n{file_name}"
    elif event == "error":
        error_msg = custom_message or entry.get("message") or entry.get("error") or "Errore sconosciuto"
        text = f"❌ Errore durante l'elaborazione ({doc})\n{file_name}\n{error_msg}"
    else:
        text = f"{status_text.title()} - {doc}: {file_name}"
    send_message(text)

