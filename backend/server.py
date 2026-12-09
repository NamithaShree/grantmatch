"""Zero-dependency HTTP server for GrantMatch API and Frontend."""

from __future__ import annotations

import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from backend.db import (
    DEFAULT_DB_PATH,
    add_scheme,
    init_db,
    list_schemes,
    list_sources,
    mark_scheme_verified,
    update_opted_count,
)
from backend.matcher import match_schemes

FRONTEND_INDEX = Path(__file__).resolve().parent.parent / "frontend" / "index.html"


class GrantMatchHandler(BaseHTTPRequestHandler):
    """HTTP request handler serving static UI and JSON API routes."""

    db_path: Path | str = DEFAULT_DB_PATH

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return  # Keep test & console output clean

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path

        if path in ("/", "/index.html"):
            if not FRONTEND_INDEX.exists():
                self._send_json(HTTPStatus.NOT_FOUND, {"detail": "frontend not found"})
                return
            html_bytes = FRONTEND_INDEX.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html_bytes)))
            self.end_headers()
            self.wfile.write(html_bytes)
            return

        if path == "/api/health":
            self._send_json(HTTPStatus.OK, {"status": "ok"})
            return

        if path == "/api/schemes":
            self._send_json(HTTPStatus.OK, {"items": list_schemes(self.db_path)})
            return

        if path == "/api/sources":
            self._send_json(HTTPStatus.OK, {"items": list_sources(self.db_path)})
            return

        if path.startswith("/api/schemes/") and path.endswith("/opt"):
            parts = [p for p in path.split("/") if p]
            if len(parts) == 4:
                scheme_id = parts[2]
                delta = 1 if int(data.get("delta", 1)) >= 0 else -1
                new_count = update_opted_count(scheme_id, delta=delta, db_path=self.db_path)
                if new_count is not None:
                    self._send_json(HTTPStatus.OK, {"id": scheme_id, "opted_count": new_count})
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"detail": "Scheme not found"})
                return

        self._send_json(HTTPStatus.NOT_FOUND, {"detail": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path

        try:
            data = self._read_json()
        except (ValueError, UnicodeDecodeError):
            self._send_json(HTTPStatus.BAD_REQUEST, {"detail": "Invalid JSON body"})
            return

        if path == "/api/match":
            vision = str(data.get("vision", "")).strip()
            if len(vision) < 10:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"detail": "Please describe your startup vision in at least 10 characters."},
                )
                return

            schemes = list_schemes(self.db_path)
            result = match_schemes(
                schemes=schemes,
                vision=vision,
                sector=str(data.get("sector", "Auto")),
                stage=str(data.get("stage", "Auto")),
                state=str(data.get("state", "Auto")),
                dpiit_status=str(data.get("dpiit_status", "Not Sure")),
                support_filter=str(data.get("support_filter", "All")),
            )
            self._send_json(HTTPStatus.OK, result)
            return

        if path == "/api/schemes":
            required = ("id", "name", "ministry", "support_type", "funding_range", "summary", "eligibility_notes", "official_url")
            missing = [f for f in required if not str(data.get(f, "")).strip()]
            if missing:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"detail": f"Missing required fields: {', '.join(missing)}"},
                )
                return
            try:
                created = add_scheme(data, self.db_path)
                self._send_json(HTTPStatus.CREATED, created)
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"detail": str(exc)})
            return

        if path.startswith("/api/schemes/") and path.endswith("/verify"):
            parts = [p for p in path.split("/") if p]
            if len(parts) == 4:
                scheme_id = parts[2]
                if mark_scheme_verified(scheme_id, self.db_path):
                    self._send_json(HTTPStatus.OK, {"status": "verified", "id": scheme_id})
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"detail": "Scheme not found"})
                return

        if path.startswith("/api/schemes/") and path.endswith("/opt"):
            parts = [p for p in path.split("/") if p]
            if len(parts) == 4:
                scheme_id = parts[2]
                delta = 1 if int(data.get("delta", 1)) >= 0 else -1
                new_count = update_opted_count(scheme_id, delta=delta, db_path=self.db_path)
                if new_count is not None:
                    self._send_json(HTTPStatus.OK, {"id": scheme_id, "opted_count": new_count})
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"detail": "Scheme not found"})
                return

        self._send_json(HTTPStatus.NOT_FOUND, {"detail": "Not found"})


def run_server(host: str = "127.0.0.1", port: int = 8090, db_path: Path | str = DEFAULT_DB_PATH) -> None:
    """Initialize SQLite DB and start the threaded HTTP server."""
    init_db(db_path)
    GrantMatchHandler.db_path = db_path
    server = ThreadingHTTPServer((host, port), GrantMatchHandler)
    print(f"GrantMatch running at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down GrantMatch...")
    finally:
        server.server_close()

