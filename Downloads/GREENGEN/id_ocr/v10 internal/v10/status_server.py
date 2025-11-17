import json
import os
import platform
import sys
import threading
import time
from datetime import datetime
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from typing import Any, Dict
from urllib.parse import urlparse

import psutil

from log_manager import read_logs, log_summary
from db_manager import read_recent_logs
from processing_status import list_entries, entry_summary
from watch_registry import get_found_folders


START_TIME = time.time()
SERVER_PORT = 9099
_SERVER_THREAD: threading.Thread | None = None


def _uptime_seconds() -> float:
    return time.time() - START_TIME


def _status_payload() -> Dict[str, Any]:
    summary = log_summary()
    return {
        "status": "running",
        "python_version": sys.version,
        "platform": platform.platform(),
        "uptime_seconds": _uptime_seconds(),
        "start_time": datetime.fromtimestamp(START_TIME).isoformat(),
        "log_summary": summary,
        "job_summary": entry_summary(),
    }


def _ram_payload() -> Dict[str, Any]:
    mem = psutil.virtual_memory()
    return {
        "timestamp": time.time(),
        "percent": mem.percent,
        "total": mem.total,
        "available": mem.available,
        "used": mem.used,
        "free": mem.free,
    }


def _html_dashboard() -> str:
    return """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>ID OCR Dashboard</title>
  <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
  <style>
    body { font-family: Arial, sans-serif; margin: 0; padding: 0; background: #f3f4f6; }
    header { background: #111827; color: #f9fafb; padding: 16px 24px; }
    h1 { margin: 0; font-size: 24px; }
    main { padding: 24px; }
    section { background: #ffffff; border-radius: 8px; padding: 16px; margin-bottom: 24px; box-shadow: 0 1px 2px rgba(0,0,0,0.1); }
    #logs-table { width: 100%; border-collapse: collapse; }
    #logs-table th, #logs-table td { padding: 8px 12px; border-bottom: 1px solid #e5e7eb; text-align: left; vertical-align: top; }
    #logs-table th { background: #f9fafb; }
    .timestamp { font-family: monospace; }
    pre { background: #1f2937; color: #f9fafb; padding: 8px; border-radius: 4px; overflow-x: auto; }
  </style>
</head>
<body>
  <header>
    <h1>ID OCR Status Dashboard</h1>
  </header>
  <main>
    <section>
      <h2>Server Status</h2>
      <pre id="status-json">Loading...</pre>
    </section>
    <section>
      <h2>RAM Usage</h2>
      <canvas id="ramChart" height="120"></canvas>
    </section>
    <section>
      <h2>Processing Queue</h2>
      <table id="jobs-table">
        <thead>
          <tr>
            <th>Status</th>
            <th>Document Type</th>
            <th>Image</th>
            <th>Message</th>
            <th>Queued</th>
            <th>Started</th>
            <th>Finished</th>
          </tr>
        </thead>
        <tbody></tbody>
      </table>
    </section>
    <section>
      <h2>Processing Logs</h2>
      <table id="logs-table">
        <thead>
          <tr>
            <th>Timestamp</th>
            <th>Document Type</th>
            <th>Image</th>
            <th>Status</th>
            <th>Error</th>
            <th>RAM Avg (%)</th>
            <th>Terminal Output</th>
          </tr>
        </thead>
        <tbody id="logs-body"></tbody>
      </table>
    </section>
    <section>
      <h2>Found Folders</h2>
      <table id="folders-table">
        <thead>
          <tr>
            <th>Document</th>
            <th>Folder Name</th>
            <th>Path</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody id="folders-body"></tbody>
      </table>
    </section>
  </main>
  <script>
    const statusPre = document.getElementById('status-json');
    const logsBody = document.getElementById('logs-body');

    const ramCtx = document.getElementById('ramChart').getContext('2d');
    const ramData = { labels: [], datasets: [{ label: 'RAM %', data: [], borderColor: '#2563eb', backgroundColor: 'rgba(37,99,235,0.2)', tension: 0.2 }] };
    const ramChart = new Chart(ramCtx, {
      type: 'line',
      data: ramData,
      options: {
        animation: false,
        scales: {
          x: { ticks: { color: '#374151' } },
          y: { beginAtZero: true, max: 100, ticks: { color: '#374151' } }
        },
        plugins: {
          legend: { labels: { color: '#111827' } }
        }
      }
    });

    async function fetchStatus() {
      const resp = await fetch('/api/status');
      const data = await resp.json();
      statusPre.textContent = JSON.stringify(data, null, 2);
    }

    async function fetchLogs() {
      const resp = await fetch('/api/logs');
      const data = await resp.json();
      logsBody.innerHTML = '';
      data.forEach(entry => {
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td class="timestamp">${entry.timestamp || ''}</td>
          <td>${entry.document_type || ''}</td>
          <td><code>${entry.image_path || ''}</code></td>
          <td>${entry.status || ''}</td>
          <td><code>${entry.error || ''}</code></td>
          <td>${formatRam(entry.ram_average)}</td>
          <td><pre>${entry.terminal_output || ''}</pre></td>
        `;
        logsBody.appendChild(tr);
      });
    }

    async function fetchRam() {
      const resp = await fetch('/api/ram');
      const data = await resp.json();
      const timestamp = new Date(data.timestamp * 1000).toLocaleTimeString();
      ramData.labels.push(timestamp);
      ramData.datasets[0].data.push(data.percent);
      if (ramData.labels.length > 60) {
        ramData.labels.shift();
        ramData.datasets[0].data.shift();
      }
      ramChart.update();
    }

    async function fetchJobs() {
      const resp = await fetch('/api/jobs');
      const data = await resp.json();
      const tbody = document.querySelector('#jobs-table tbody');
      tbody.innerHTML = '';
      data.jobs.forEach(job => {
        const row = document.createElement('tr');
        row.innerHTML = `
          <td>${job.status}</td>
          <td>${job.document_type || '—'}</td>
          <td>${job.image_path ? job.image_path.split('/').pop() : '—'}</td>
          <td>${job.message || '—'}</td>
          <td>${formatTime(job.queued_at)}</td>
          <td>${formatTime(job.started_at)}</td>
          <td>${formatTime(job.finished_at)}</td>
        `;
        tbody.appendChild(row);
      });
    }

    function formatTime(timestamp) {
      if (!timestamp) return '—';
      const date = new Date(timestamp * 1000);
      return date.toLocaleTimeString();
    }

    function formatRam(value) {
      if (value === null || value === undefined) {
        return '—';
      }
      return `${value.toFixed(1)}%`;
    }

    async function fetchFolders() {
      const resp = await fetch('/api/folders');
      const payload = await resp.json();
      const tbody = document.getElementById('folders-body');
      tbody.innerHTML = '';
      payload.entries.forEach(entry => {
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td>${entry.document_type || ''}</td>
          <td>${entry.folder || ''}</td>
          <td><code>${entry.path || ''}</code></td>
          <td>${entry.status || ''}</td>
        `;
        tbody.appendChild(tr);
      });
    }

    fetchStatus();
    fetchLogs();
    fetchRam();
    fetchJobs();
    fetchFolders();
    setInterval(fetchStatus, 1000);
    setInterval(fetchLogs, 1000);
    setInterval(fetchRam, 1000);
    setInterval(fetchJobs, 1000);
    setInterval(fetchFolders, 1000);
  </script>
</body>
</html>
"""


class StatusRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: D401
        return

    def do_GET(self) -> None:  # noqa: N802
        try:
            parsed = urlparse(self.path)
            if parsed.path == "/":
                self._send_html(_html_dashboard())
            elif parsed.path == "/api/status":
                self._send_json(_status_payload())
            elif parsed.path == "/api/logs":
                self._send_json(_logs_payload())
            elif parsed.path == "/api/ram":
                self._send_json(_ram_payload())
            elif parsed.path == "/api/jobs":
                self._send_json(_jobs_payload())
            elif parsed.path == "/api/folders":
                self._send_json(_folders_payload())
            else:
                self.send_error(404, "Not Found")
        except ConnectionError:
            pass

    def _send_html(self, html: str) -> None:
        data = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, payload: Dict[str, Any]) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def _serialize_log_entry(entry: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "timestamp": entry.get("timestamp"),
        "document_type": entry.get("document_type"),
        "image_path": entry.get("image_path"),
        "json_path": entry.get("json_path"),
        "raw_text_path": entry.get("raw_text_path"),
        "status": entry.get("status"),
        "error": entry.get("error"),
        "terminal_output": entry.get("terminal_output"),
        "job_id": entry.get("job_id"),
        "ram_start": entry.get("ram_start"),
        "ram_end": entry.get("ram_end"),
        "ram_average": entry.get("ram_average"),
    }


def _logs_payload(limit: int = 200) -> Dict[str, Any]:
    db_logs = read_recent_logs(limit)
    if db_logs:
        entries = [_serialize_log_entry(log) for log in db_logs]
        return {"logs": entries, "count": len(entries)}
    logs = read_logs()
    entries = [_serialize_log_entry(log) for log in reversed(logs[-limit:])]
    return {"logs": entries, "count": len(entries)}


def _jobs_payload(limit: int = 200) -> Dict[str, Any]:
    entries = list_entries(limit=limit)
    return {"jobs": entries, "count": len(entries)}


def _folders_payload() -> Dict[str, Any]:
    entries = get_found_folders()
    return {"entries": entries, "count": len(entries)}


def start_status_server(port: int = SERVER_PORT) -> bool:
    global _SERVER_THREAD
    if _SERVER_THREAD and _SERVER_THREAD.is_alive():
        print(f"[status] status server already running on port {port}")
        return True
    try:
        server = ThreadingHTTPServer(("0.0.0.0", port), StatusRequestHandler)
    except OSError as exc:
        print(f"[status] failed to start status server on port {port}: {exc}")
        return False

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    _SERVER_THREAD = thread
    print(f"[status] status server is running at http://127.0.0.1:{port}/")
    return True


