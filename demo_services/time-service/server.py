#!/usr/bin/env python3
"""A tiny in-memory countdown-timer service for panel demos.

The service is deliberately standalone: Home Assistant is not required,
and nothing here imports the Habi Panel integration. Run it with:

    python3 demo_services/time-service/server.py

Endpoints:

    GET    /health
    GET    /timers
    POST   /timers          {"name": "Tea", "duration": "5m"}
    DELETE /timers          cancel all
    DELETE /timers/<id>     cancel one

``duration`` accepts seconds as a number or a short string such as
``90s``, ``5m``, or ``1h30m``. State is kept in memory and intentionally
disappears on restart.
"""

from __future__ import annotations

import argparse
import json
import re
import threading
import time
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

MAX_TIMERS = 10
MAX_NAME = 40
MAX_SECONDS = 24 * 60 * 60

_DURATION_PART = re.compile(r"(\d+)\s*([hms])", re.IGNORECASE)


def parse_duration(value: Any) -> float | None:
    """Parse seconds, or a compact duration such as ``1h30m``."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        seconds = float(value)
        return seconds if 0 < seconds <= MAX_SECONDS else None
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if not text:
        return None
    try:
        seconds = float(text)
    except ValueError:
        seconds = 0.0
        position = 0
        for match in _DURATION_PART.finditer(text):
            if match.start() != position:
                return None
            amount = int(match.group(1))
            unit = match.group(2)
            seconds += amount * {"h": 3600, "m": 60, "s": 1}[unit]
            position = match.end()
        if position != len(text):
            return None
    if not 0 < seconds <= MAX_SECONDS:
        return None
    return seconds


class TimerStore:
    """Thread-safe in-memory timer list."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._timers: list[dict[str, Any]] = []

    def _prune_locked(self) -> None:
        now = time.monotonic()
        self._timers = [timer for timer in self._timers if timer["ends_at"] > now]

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            self._prune_locked()
            now = time.monotonic()
            return [
                {
                    "id": timer["id"],
                    "name": timer["name"],
                    "duration_seconds": timer["duration_seconds"],
                    "remaining_seconds": max(0, round(timer["ends_at"] - now)),
                }
                for timer in sorted(self._timers, key=lambda item: item["ends_at"])
            ]

    def add(self, *, name: str, seconds: float) -> dict[str, Any] | None:
        duration = round(seconds)
        if duration < 1:
            return None
        timer = {
            "id": uuid.uuid4().hex,
            "name": (name.strip() or "Timer")[:MAX_NAME],
            "duration_seconds": duration,
            "ends_at": time.monotonic() + duration,
        }
        with self._lock:
            self._prune_locked()
            if len(self._timers) >= MAX_TIMERS:
                return None
            self._timers.append(timer)
        return {
            "id": timer["id"],
            "name": timer["name"],
            "duration_seconds": timer["duration_seconds"],
            "remaining_seconds": duration,
        }

    def cancel(self, timer_id: str) -> bool:
        with self._lock:
            self._prune_locked()
            for index, timer in enumerate(self._timers):
                if timer["id"] == timer_id:
                    del self._timers[index]
                    return True
        return False

    def clear(self) -> int:
        with self._lock:
            count = len(self._timers)
            self._timers.clear()
        return count


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


def _make_handler(store: TimerStore) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "HabiTimeDemo/1.0"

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
                self._send(HTTPStatus.OK, {"ok": True, "service": "time"})
            elif self.path == "/timers":
                self._send(HTTPStatus.OK, {"timers": store.list()})
            else:
                self._send_error(HTTPStatus.NOT_FOUND, "not found")

        def do_POST(self) -> None:
            if self.path != "/timers":
                self._send_error(HTTPStatus.NOT_FOUND, "not found")
                return
            payload = self._read_json()
            if payload is None:
                self._send_error(HTTPStatus.BAD_REQUEST, "expected a JSON object")
                return
            seconds = parse_duration(payload.get("duration"))
            if seconds is None:
                self._send_error(
                    HTTPStatus.BAD_REQUEST,
                    "duration is required (seconds or e.g. 5m)",
                )
                return
            name = payload.get("name", "Timer")
            if not isinstance(name, str):
                self._send_error(HTTPStatus.BAD_REQUEST, "name must be a string")
                return
            timer = store.add(name=name, seconds=seconds)
            if timer is None:
                self._send_error(HTTPStatus.CONFLICT, "too many active timers")
                return
            self._send(HTTPStatus.CREATED, {"timer": timer})

        def do_DELETE(self) -> None:
            if self.path == "/timers":
                count = store.clear()
                self._send(HTTPStatus.OK, {"cleared": count})
                return
            prefix = "/timers/"
            if self.path.startswith(prefix):
                timer_id = self.path[len(prefix) :]
                if not timer_id:
                    self._send_error(HTTPStatus.BAD_REQUEST, "missing id")
                    return
                if store.cancel(timer_id):
                    self._send(HTTPStatus.OK, {"cancelled": timer_id})
                else:
                    self._send_error(HTTPStatus.NOT_FOUND, "unknown timer")
                return
            self._send_error(HTTPStatus.NOT_FOUND, "not found")

        def log_message(self, format: str, *args: Any) -> None:
            print(f"{self.address_string()} - {format % args}", flush=True)

    return Handler


def build_server(host: str, port: int) -> ThreadingHTTPServer:
    """Create the HTTP server without starting it (useful for tests)."""
    return ThreadingHTTPServer((host, port), _make_handler(TimerStore()))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8100)
    args = parser.parse_args()
    server = build_server(args.host, args.port)
    print(f"time-service listening on http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
