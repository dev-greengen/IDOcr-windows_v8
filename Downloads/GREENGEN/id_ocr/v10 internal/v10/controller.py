#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Unified folder watcher for the “documenti essenziali” directory.

It monitors each document-specific subfolder and dispatches new images to the
standalone processor scripts in this folder.
"""

import json
import os
import time
from pathlib import Path
from typing import Dict, Optional, Tuple, List

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

import importlib.util
import platform
from collections import defaultdict

import processing_status
from log_manager import append_log_entry, format_terminal_output
from status_server import start_status_server, SERVER_PORT
from system_metrics import current_ram_percent
from telegram_notifier import send_message
from watch_registry import set_found_folders

try:
    import psutil  # type: ignore
except ImportError:  # pragma: no cover - optional dependency
    psutil = None

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_PREFERRED_SEARCH_ROOTS = [
    os.path.normpath(r"E:\Condivisa Group\.CANTIERI APERTI"),
]
_LOCAL_FALLBACK_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, os.pardir))


def _resolve_search_root() -> str:
    for root in _PREFERRED_SEARCH_ROOTS:
        if os.path.isdir(root):
            print(f"[watcher] Using preferred search root: {root}")
            return root
        print(f"[watcher] Preferred search root unavailable: {root}")
    print(
        f"[watcher] Falling back to local project directory {_LOCAL_FALLBACK_ROOT}."
    )
    return _LOCAL_FALLBACK_ROOT


SEARCH_ROOT = _resolve_search_root()
USING_PREFERRED_ROOT = any(
    os.path.normcase(SEARCH_ROOT) == os.path.normcase(root)
    for root in _PREFERRED_SEARCH_ROOTS
)

ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}

ProcessorResult = Tuple[Dict, str]
WATCHED_PATHS: defaultdict[str, Dict[str, Dict[str, object]]] = defaultdict(dict)

def send_notification(title: str, message: str) -> None:
    """Send a desktop notification on Windows; fallback to stdout elsewhere."""
    if platform.system().lower() != "windows":
        return

    try:
        from win10toast import ToastNotifier

        if not hasattr(send_notification, "_toast"):
            send_notification._toast = ToastNotifier()  # type: ignore[attr-defined]
        send_notification._toast.show_toast(title, message, duration=5, threaded=True)  # type: ignore[attr-defined]
    except ImportError:
        try:
            from plyer import notification

            notification.notify(title=title, message=message, timeout=5)
        except ImportError:
            print(f"[Notification] {title}: {message}")


def is_ram_over_threshold(threshold_percent: float = 90.0) -> bool:
    """Return True if the system RAM usage is >= threshold_percent."""
    if psutil is None:
        return False
    try:
        mem = psutil.virtual_memory()
        return mem.percent >= threshold_percent
    except Exception:  # pragma: no cover - psutil failure fallback
        return False


PROCESSOR_CONFIGS = [
    {
        "name": "Carta d'identità - Fronte",
        "watch_folder_name": "fronte - IDOCR",
        "module_path": os.path.join(SCRIPT_DIR, "carta_identita_fronte.py"),
        "module_key": "carta_identita_fronte",
    },
    {
        "name": "Carta d'identità - Retro",
        "watch_folder_name": "retro - IDOCR",
        "module_path": os.path.join(SCRIPT_DIR, "carta_identita_retro.py"),
        "module_key": "carta_identita_retro",
    },
    {
        "name": "Patente - Fronte",
        "watch_folder_name": "fronte - PTOCR",
        "module_path": os.path.join(SCRIPT_DIR, "patente_fronte.py"),
        "module_key": "patente_fronte",
    },
    {
        "name": "Patente - Retro",
        "watch_folder_name": "retro - PTOCR",
        "module_path": os.path.join(SCRIPT_DIR, "patente_retro.py"),
        "module_key": "patente_retro",
    },
    {
        "name": "Tessera Sanitaria - Fronte",
        "watch_folder_name": "fronte - TSOCR",
        "module_path": os.path.join(SCRIPT_DIR, "tessera_sanitaria_fronte.py"),
        "module_key": "tessera_sanitaria_fronte",
    },
    {
        "name": "Tessera Sanitaria - Retro",
        "watch_folder_name": "retro - TSOCR",
        "module_path": os.path.join(SCRIPT_DIR, "tessera_sanitaria_retro.py"),
        "module_key": "tessera_sanitaria_retro",
    },
    {
        "name": "Passaporto - Fronte",
        "watch_folder_name": "fronte - PPOCHR",
        "module_path": os.path.join(SCRIPT_DIR, "passaporto_fronte.py"),
        "module_key": "passaporto_fronte",
    },
    {
        "name": "Visura Camerale - Prima Pagina",
        "watch_folder_name": "prima pagina - VCOCR",
        "module_path": os.path.join(SCRIPT_DIR, "visura_camerale_prima_pagina.py"),
        "module_key": "visura_camerale_prima_pagina",
    },
]


class DocumentProcessorLoader:
    """Lazy loader for processor modules defined alongside the controller."""

    def __init__(self) -> None:
        self._cache: Dict[str, object] = {}

    def load(self, module_key: str, module_path: Optional[str]) -> Optional[object]:
        if module_key in self._cache:
            return self._cache[module_key]

        if not module_path:
            self._cache[module_key] = None
            return None

        if not os.path.exists(module_path):
            print(f"✗ Processor script not found: {module_path}")
            self._cache[module_key] = None
            return None

        module_name = f"document_processor_{module_key}"
        spec = importlib.util.spec_from_file_location(module_name, module_path)
        if spec is None or spec.loader is None:
            print(f"✗ Unable to load module spec for {module_path}")
            self._cache[module_key] = None
            return None

        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)  # type: ignore[arg-type]
        self._cache[module_key] = module
        return module


PROCESSOR_LOADER = DocumentProcessorLoader()


class DocumentEventHandler(FileSystemEventHandler):
    """Observer handler that processes new images in a single directory."""

    def __init__(self, config: Dict) -> None:
        super().__init__()
        self.config = config
        self.processed_files = set()

    def on_created(self, event):
        if event.is_directory:
            return

        file_path = event.src_path
        extension = Path(file_path).suffix.lower()

        if extension not in ALLOWED_EXTENSIONS:
            return

        if file_path in self.processed_files:
            return

        if any(suffix in file_path for suffix in ("_result.json", "_raw.txt")):
            return

        # Allow time for the file to be fully written to disk
        time.sleep(1)

        self.processed_files.add(file_path)
        entry_id = processing_status.queue_entry(self.config["name"], file_path)
        module = PROCESSOR_LOADER.load(self.config["module_key"], self.config["module_path"])

        if module is None:
            print(f"✗ No processor available for {self.config['name']}. Skipping {file_path}")
            send_notification(
                f"{self.config['name']} – non elaborato",
                "Nessun processore configurato per questo documento.",
            )
            processing_status.update_entry(entry_id, "error", "No processor configured")
            return

        process_image = getattr(module, "process_image", None)
        process_document = getattr(module, "process_document", None)

        if callable(process_image):
            try:
                process_image(file_path, entry_id=entry_id)
            except Exception as exc:  # pragma: no cover - propagate to queue/log
                print(f"✗ Unexpected error while processing {file_path}: {exc}")
                processing_status.update_entry(entry_id, "error", str(exc))
                append_log_entry(
                    {
                        "document_type": self.config["name"],
                        "image_path": file_path,
                        "status": "error",
                        "error": str(exc),
                        "terminal_output": format_terminal_output(
                            ["Controller caught exception during process_image"]
                        ),
                        "job_id": entry_id,
                    }
                )
                send_notification(
                    f"{self.config['name']} – errore inatteso",
                    str(exc),
                )
            return

        if not callable(process_document):
            print(
                f"✗ Processor module {self.config['module_key']} "
                "does not expose process_document()."
            )
            send_notification(
                f"{self.config['name']} – errore",
                "Il modulo non espone process_document().",
            )
            processing_status.update_entry(entry_id, "error", "process_document() missing")
            return

        processing_status.update_entry(entry_id, "processing", "Processing image")
        log_messages = [
            f"Controller fallback for {os.path.basename(file_path)}"
        ]
        ram_start = current_ram_percent()
        ram_end = None

        def _metrics():
            nonlocal ram_end
            if ram_end is None:
                ram_end = current_ram_percent()
            metrics = {"ram_start": ram_start, "ram_end": ram_end}
            if ram_start is not None and ram_end is not None:
                metrics["ram_average"] = (ram_start + ram_end) / 2
            return metrics

        try:
            parsed_json, ocr_text = process_document(file_path, include_base64=True, log_steps=False)
        except ValueError as exc:
            print(f"✗ {self.config['name']}: {exc}")
            send_notification(f"{self.config['name']} – errore", str(exc))
            processing_status.update_entry(entry_id, "error", str(exc))
            append_log_entry(
                {
                    "document_type": self.config["name"],
                    "image_path": file_path,
                    "status": "error",
                    "error": str(exc),
                    "terminal_output": format_terminal_output(log_messages),
                    "job_id": entry_id,
                    **_metrics(),
                }
            )
            return
        except Exception as exc:  # pylint: disable=broad-except
            print(f"✗ Unexpected error while processing {file_path}: {exc}")
            send_notification(
                f"{self.config['name']} – errore inatteso",
                str(exc),
            )
            processing_status.update_entry(entry_id, "error", str(exc))
            append_log_entry(
                {
                    "document_type": self.config["name"],
                    "image_path": file_path,
                    "status": "error",
                    "error": str(exc),
                    "terminal_output": format_terminal_output(log_messages),
                    "job_id": entry_id,
                    **_metrics(),
                }
            )
            return

        self._write_outputs(file_path, parsed_json, ocr_text)
        processing_status.update_entry(entry_id, "completed", "Completed")
        append_log_entry(
            {
                "document_type": self.config["name"],
                "image_path": file_path,
                "status": "success",
                "json_path": os.path.join(
                    os.path.dirname(file_path),
                    f"{Path(file_path).stem}_result.json",
                ),
                "raw_text_path": os.path.join(
                    os.path.dirname(file_path),
                    f"{Path(file_path).stem}_raw.txt",
                ),
                "terminal_output": format_terminal_output(log_messages),
                "job_id": entry_id,
                **_metrics(),
            }
        )

    def _write_outputs(self, image_path: str, parsed_json: Dict, ocr_text: str) -> None:
        image_dir = os.path.dirname(image_path)
        base_name = Path(image_path).stem

        json_path = os.path.join(image_dir, f"{base_name}_result.json")
        txt_path = os.path.join(image_dir, f"{base_name}_raw.txt")

        with open(json_path, "w", encoding="utf-8") as json_file:
            json.dump(parsed_json, json_file, indent=2, ensure_ascii=False)

        with open(txt_path, "w", encoding="utf-8") as txt_file:
            txt_file.write(ocr_text)

        print(f"✓ {self.config['name']} → Saved results for {os.path.basename(image_path)}")
        send_notification(
            f"{self.config['name']} – completato",
            f"File {os.path.basename(image_path)} elaborato con successo.",
        )


def ensure_directories() -> None:
    """Ensure the search root exists and is accessible."""
    if USING_PREFERRED_ROOT:
        if not os.path.isdir(SEARCH_ROOT):
            raise FileNotFoundError(
                f"Search root {SEARCH_ROOT} is not accessible. "
                "Verify the network share is mounted."
            )
        return
    os.makedirs(SEARCH_ROOT, exist_ok=True)


def discover_watch_dirs(target_folder: str) -> List[str]:
    """Search SEARCH_ROOT for directories whose name matches target_folder (with suffixes)."""
    matches: List[str] = []
    root_path = Path(SEARCH_ROOT)
    for current_root, dirs, _ in os.walk(root_path):
        current_path = Path(current_root)
        for dirname in list(dirs):
            # Allow exact match or variants like "fronte - IDOCR 1", "fronte - IDOCR clientX"
            if dirname == target_folder or dirname.startswith(target_folder + " "):
                match_path = current_path / dirname
                matches.append(str(match_path))
                # optional: avoid descending into the same folder multiple times
                # but keep dirname in dirs so os.walk still descends if needed
    return matches


def refresh_watch_dirs(observer: Optional[Observer]) -> None:
    entries: List[Dict[str, str]] = []
    for config in PROCESSOR_CONFIGS:
        module_available = bool(config.get("module_path"))
        matches = discover_watch_dirs(config["watch_folder_name"])
        if matches:
            for path in matches:
                folder_name = os.path.basename(path)
                entries.append(
                    {
                        "document_type": config["name"],
                        "folder": folder_name,
                        "path": path,
                        "status": "watching" if module_available else "no processor",
                    }
                )
        else:
            entries.append(
                {
                    "document_type": config["name"],
                    "folder": config["watch_folder_name"],
                    "path": "",
                    "status": "missing",
                }
            )

        if observer is None or not module_available:
            continue

        tracked = WATCHED_PATHS[config["module_key"]]

        for path in matches:
            if path not in tracked:
                print(f"Watching {config['name']} at {path}")
                handler = DocumentEventHandler(config)
                watch = observer.schedule(handler, path, recursive=False)
                tracked[path] = {"handler": handler, "watch": watch}

        for path in list(tracked.keys()):
            if path not in matches:
                watch = tracked[path]["watch"]
                observer.unschedule(watch)
                del tracked[path]

    set_found_folders(entries)

def main():
    observer: Optional[Observer] = None
    forced_stop = False
    started = False
    crashed = False
    final_message: Optional[str] = None
    final_message_sent = False

    try:
        ensure_directories()
        send_message("🚀 Watcher avviato. Monitoraggio delle cartelle in corso.")

        print(f"\n{'=' * 60}")
        print(f"Search root: {SEARCH_ROOT}")
        print("Document processors:")
        for config in PROCESSOR_CONFIGS:
            status = "ready" if config["module_path"] else "missing"
            status_symbol = "->" if config["module_path"] else "x"
            print(f" - {config['name']} {status_symbol} {status}")
        print(f"{'=' * 60}\n")
        print("Waiting for new images... (Press Ctrl+C to stop)\n")
        if psutil is None:
            print("Warning: psutil not installed; RAM monitoring disabled.\n")

        if not start_status_server():
            print(f"[status] dashboard unavailable on port {SERVER_PORT}")

        observer = Observer()
        refresh_watch_dirs(observer)

        observer.start()
        started = True

        last_scan = time.time()
        scan_interval = 1

        try:
            while True:
                time.sleep(1)
                if time.time() - last_scan >= scan_interval:
                    refresh_watch_dirs(observer)
                    last_scan = time.time()
                if is_ram_over_threshold():
                    forced_stop = True
                    message = "Utilizzo RAM ≥ 90%. Arresto del watcher per evitare sovraccarichi."
                    print(f"\n{message}")
                    send_notification("Watcher arrestato", message)
                    break
        except KeyboardInterrupt:
            print("\nStopping unified document watcher...")
    except Exception as exc:
        crashed = True
        final_message = f"❗️ Watcher arrestato per errore: {exc}"
        send_message(final_message)
        final_message_sent = True
        raise
    finally:
        if observer is not None:
            observer.stop()
            observer.join()
        if started:
            if forced_stop:
                final_message = "⛔️ Watcher terminato per alto uso RAM."
                print("Watcher terminato a causa dell'alto utilizzo di RAM.")
            elif not crashed:
                final_message = "🛑 Watcher arrestato manualmente."
                print("Done.")
        if final_message and not final_message_sent:
            send_message(final_message)
if __name__ == "__main__":
    main()

