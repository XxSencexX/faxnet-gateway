"""FaxNet Gateway: a tiny dependency-free HTTP gateway for legacy fax machines.

The gateway stores fax jobs locally and forwards outbound jobs to a configurable
HTTP provider. A physical fax machine connects through an ATA/modem adapter;
the adapter integration is deliberately isolated behind Adapter so hardware
drivers can be added without changing the web API.
"""

from __future__ import annotations

import base64
import json
import os
import sqlite3
import threading
import urllib.request
import uuid
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


ROOT = Path(os.getenv("FAXNET_DATA", "./data"))
DB = ROOT / "faxnet.sqlite3"
HOST = os.getenv("FAXNET_HOST", "127.0.0.1")
PORT = int(os.getenv("FAXNET_PORT", "8080"))
PROVIDER_URL = os.getenv("FAXNET_PROVIDER_URL", "")
PROVIDER_TOKEN = os.getenv("FAXNET_PROVIDER_TOKEN", "")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def db() -> sqlite3.Connection:
    ROOT.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB)
    connection.row_factory = sqlite3.Row
    connection.execute(
        """CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, direction TEXT NOT NULL, destination TEXT,
            filename TEXT NOT NULL, content_type TEXT NOT NULL, payload BLOB NOT NULL,
            status TEXT NOT NULL, error TEXT, created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )"""
    )
    connection.commit()
    return connection


class Adapter:
    """Hardware boundary for a USB/serial modem or SIP/T.38 ATA.

    A production adapter can call into CAPI, AT commands, or a T.38 bridge.
    The default implementation keeps the gateway usable for development.
    """

    def send(self, destination: str, payload: bytes, filename: str) -> None:
        if not PROVIDER_URL:
            raise RuntimeError("FAXNET_PROVIDER_URL is not configured")
        request = urllib.request.Request(
            PROVIDER_URL,
            data=json.dumps({
                "destination": destination,
                "filename": filename,
                "content_base64": base64.b64encode(payload).decode("ascii"),
            }).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                **({"Authorization": f"Bearer {PROVIDER_TOKEN}"} if PROVIDER_TOKEN else {}),
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            if response.status >= 300:
                raise RuntimeError(f"provider returned HTTP {response.status}")


ADAPTER = Adapter()


def row_json(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"], "direction": row["direction"],
        "destination": row["destination"], "filename": row["filename"],
        "content_type": row["content_type"], "status": row["status"],
        "error": row["error"], "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def create_job(body: dict[str, Any], direction: str = "outbound") -> dict[str, Any]:
    encoded = body.get("content_base64")
    if not isinstance(encoded, str):
        raise ValueError("content_base64 is required")
    try:
        payload = base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise ValueError("content_base64 is not valid base64") from exc
    filename = str(body.get("filename") or "fax.bin")[:255]
    destination = str(body.get("destination") or "")[:128]
    content_type = str(body.get("content_type") or "application/octet-stream")[:128]
    if direction == "outbound" and not destination:
        raise ValueError("destination is required")
    job_id, timestamp = uuid.uuid4().hex, now()
    connection = db()
    connection.execute(
        "INSERT INTO jobs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (job_id, direction, destination, filename, content_type, payload,
         "queued", None, timestamp, timestamp),
    )
    connection.commit()
    connection.close()
    if direction == "outbound":
        threading.Thread(target=deliver, args=(job_id,), daemon=True).start()
    return {"id": job_id, "status": "queued"}


def deliver(job_id: str) -> None:
    connection = db()
    row = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if not row:
        connection.close()
        return
    connection.execute("UPDATE jobs SET status = ?, updated_at = ? WHERE id = ?", ("sending", now(), job_id))
    connection.commit()
    try:
        ADAPTER.send(row["destination"], row["payload"], row["filename"])
        status, error = "sent", None
    except Exception as exc:  # provider errors must be visible in the job record
        status, error = "failed", str(exc)[:500]
    connection.execute(
        "UPDATE jobs SET status = ?, error = ?, updated_at = ? WHERE id = ?",
        (status, error, now(), job_id),
    )
    connection.commit()
    connection.close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_: Any) -> None:
        return

    def send_json(self, status: int, payload: Any) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length > 15 * 1024 * 1024:
            raise ValueError("request is too large")
        return json.loads(self.rfile.read(length) or b"{}")

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/api/health":
            self.send_json(200, {"ok": True, "service": "faxnet-gateway", "provider_configured": bool(PROVIDER_URL)})
        elif self.path == "/api/jobs":
            connection = db()
            rows = connection.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT 100").fetchall()
            connection.close()
            self.send_json(200, [row_json(row) for row in rows])
        elif self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            body = """<!doctype html><meta name=viewport content='width=device-width'><title>FaxNet</title>
            <style>body{font:16px system-ui;max-width:850px;margin:40px auto;padding:0 16px}code{background:#eee;padding:2px 4px}li{margin:8px 0}</style>
            <h1>FaxNet Gateway</h1><p>Your legacy fax machine's internet bridge is online.</p>
            <p>API: <code>POST /api/send</code>, <code>POST /api/inbound</code>, <code>GET /api/jobs</code>.</p>
            <p>Connect the machine through a USB/serial modem or SIP/T.38 ATA and configure the provider URL.</p>""".encode()
            self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body)
        else:
            self.send_json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        try:
            body = self.read_json()
            if self.path == "/api/send":
                result = create_job(body, "outbound")
            elif self.path == "/api/inbound":
                result = create_job(body, "inbound")
            else:
                self.send_json(404, {"error": "not found"}); return
            self.send_json(202, result)
        except (ValueError, json.JSONDecodeError) as exc:
            self.send_json(400, {"error": str(exc)})


def main() -> None:
    db().close()
    print(f"FaxNet listening on http://{HOST}:{PORT}")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()

