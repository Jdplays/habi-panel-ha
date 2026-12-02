#!/usr/bin/env python3
"""A tiny in-memory notification service for panel demos.

The service is deliberately standalone: Home Assistant is not required,
and nothing here imports the Habi Panel integration. Run it with:

    python3 demo_services/notification-service/server.py

Endpoints:

    GET    /health
    GET    /notifications
    POST   /notifications          {"title": "...", "message": "..."}
    DELETE /notifications          clear all
    DELETE /notifications/<id>     dismiss one

State is kept in memory and intentionally disappears on restart.
"""

from __future__ import annotations

import argparse
import json
import threading
import uuid
from datetime import UTC, datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

MAX_NOTIFICATIONS = 20
MAX_TITLE = 80
MAX_MESSAGE = 300


class NotificationStore:
    """Thread-safe in-memory notification list."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: list[dict[str, Any]] = []

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._items]

    def add(
        self,
        *,
        title: str = "",
        message: str,
        notification_id: str | None = None,
    ) -> dict[str, Any]:
        item = {
            "id": notification_id or uuid.uuid4().hex,
            "title": title[:MAX_TITLE],
            "message": message[:MAX_MESSAGE],
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        with self._lock:
            self._items.insert(0, item)
            del self._items[MAX_NOTIFICATIONS:]
        return dict(item)

    def dismiss(self, notification_id: str) -> bool:
        with self._lock:
            for index, item in enumerate(self._items):
                if item["id"] == notification_id:
                    del self._items[index]
                    return True
        return False

    def clear(self) -> int:
        with self._lock:
            count = len(self._items)
            self._items.clear()
        return count


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


def _make_handler(store: NotificationStore) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "HabiNotificationDemo/1.0"

        def _send(self, status: int, payload: Any) -> None:
            body = _json_bytes(payload)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

        def _send_error(self, status: int, message: str) -> None:
            self._send(status, {"error": message})

        def _read_json(self) -> dict[str, Any] | None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return None
            if length <= 0 or length > 8192:
                return None
            try:
                payload = json.loads(self.rfile.read(length))
            except json.JSONDecodeError, UnicodeDecodeError:
                return None
            return payload if isinstance(payload, dict) else None

        def do_OPTIONS(self) -> None:
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header(
                "Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS"
            )
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

        def do_GET(self) -> None:
            if self.path == "/health":
                self._send(HTTPStatus.OK, {"ok": True, "service": "notification"})
            elif self.path == "/notifications":
                self._send(HTTPStatus.OK, {"notifications": store.list()})
            else:
                self._send_error(HTTPStatus.NOT_FOUND, "not found")

        def do_POST(self) -> None:
            if self.path != "/notifications":
                self._send_error(HTTPStatus.NOT_FOUND, "not found")
                return
            payload = self._read_json()
            if payload is None:
                self._send_error(HTTPStatus.BAD_REQUEST, "expected a JSON object")
                return
            message = payload.get("message")
            if not isinstance(message, str) or not message.strip():
                self._send_error(HTTPStatus.BAD_REQUEST, "message is required")
                return
            title = payload.get("title")
            if title is not None and not isinstance(title, str):
                self._send_error(HTTPStatus.BAD_REQUEST, "title must be a string")
                return
            notification_id = payload.get("id")
            if notification_id is not None and not isinstance(notification_id, str):
                self._send_error(HTTPStatus.BAD_REQUEST, "id must be a string")
                return
            item = store.add(
                title=(title or "").strip(),
                message=message.strip(),
                notification_id=notification_id,
            )
            self._send(HTTPStatus.CREATED, {"notification": item})

        def do_DELETE(self) -> None:
            if self.path == "/notifications":
                count = store.clear()
                self._send(HTTPStatus.OK, {"cleared": count})
                return
            prefix = "/notifications/"
            if self.path.startswith(prefix):
                notification_id = self.path[len(prefix) :]
                if not notification_id:
                    self._send_error(HTTPStatus.BAD_REQUEST, "missing id")
                    return
                if store.dismiss(notification_id):
                    self._send(HTTPStatus.OK, {"dismissed": notification_id})
                else:
                    self._send_error(HTTPStatus.NOT_FOUND, "unknown notification")
                return
            self._send_error(HTTPStatus.NOT_FOUND, "not found")

        def log_message(self, format: str, *args: Any) -> None:
            print(f"{self.address_string()} - {format % args}", flush=True)

    return Handler


def build_server(host: str, port: int) -> ThreadingHTTPServer:
    """Create the HTTP server without starting it (useful for tests)."""
    return ThreadingHTTPServer((host, port), _make_handler(NotificationStore()))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8099)
    args = parser.parse_args()
    server = build_server(args.host, args.port)
    print(
        f"notification-service listening on http://{args.host}:{args.port}",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
