"""Zero-dependency HTTP server for GrantMatch API and Frontend."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.error
import urllib.request
from datetime import date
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
ADMIN_SECRET = os.environ.get("GRANTMATCH_ADMIN_SECRET") or secrets.token_hex(24)
TOKEN_TTL_SECONDS = 12 * 3600


def _admin_credentials() -> tuple[str, str]:
    return (
        os.environ.get("GRANTMATCH_ADMIN_USER", "admin"),
        os.environ.get("GRANTMATCH_ADMIN_PASS", "grantmatch123"),
    )


def _issue_admin_token(username: str) -> str:
    exp = int(time.time()) + TOKEN_TTL_SECONDS
    payload = f"{username}:{exp}"
    sig = hmac.new(ADMIN_SECRET.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"


def _verify_admin_token(token: str) -> str | None:
    parts = token.strip().split(":")
    if len(parts) != 3:
        return None
    username, exp_str, sig = parts
    try:
        if int(exp_str) < int(time.time()):
            return None
    except ValueError:
        return None
    payload = f"{username}:{exp_str}"
    expected = hmac.new(ADMIN_SECRET.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if hmac.compare_digest(sig, expected):
        return username
    return None


def _check_url_health(url: str) -> dict[str, Any]:
    """Check whether an official scheme portal URL responds cleanly."""
    req = urllib.request.Request(
        url,
        method="HEAD",
        headers={"User-Agent": "GrantMatch-FreshnessChecker/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=3) as resp:
            return {"status_code": resp.status, "reachable": True, "note": f"HTTP {resp.status} OK"}
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 405):
            # Many .gov.in WAFs block HEAD or bot User-Agents even though the portal is live
            return {"status_code": exc.code, "reachable": True, "note": f"HTTP {exc.code} (Portal Live / Bot-Protected)"}
        return {"status_code": exc.code, "reachable": False, "note": f"HTTP {exc.code}"}
    except Exception as exc:
        return {"status_code": 0, "reachable": False, "note": str(exc)[:80]}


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

        if path == "/api/admin/session":
            user = _verify_admin_token(self.headers.get("X-Admin-Token", ""))
            self._send_json(HTTPStatus.OK, {"authenticated": bool(user), "user": user})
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

        if path == "/api/admin/login":
            expected_user, expected_pass = _admin_credentials()
            username = str(data.get("username", "")).strip()
            password = str(data.get("password", ""))
            if hmac.compare_digest(username, expected_user) and hmac.compare_digest(password, expected_pass):
                token = _issue_admin_token(username)
                self._send_json(HTTPStatus.OK, {"token": token, "user": username})
            else:
                self._send_json(HTTPStatus.UNAUTHORIZED, {"detail": "Invalid admin username or password."})
            return

        if path == "/api/schemes":
            if not _verify_admin_token(self.headers.get("X-Admin-Token", "")):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"detail": "Admin sign-in required to add schemes."})
                return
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

        if path == "/api/admin/check-freshness":
            if not _verify_admin_token(self.headers.get("X-Admin-Token", "")):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"detail": "Admin sign-in required to run freshness check."})
                return
            schemes = list_schemes(self.db_path)
            target_id = str(data.get("scheme_id", "")).strip()
            if target_id:
                schemes = [s for s in schemes if s["id"] == target_id]
            checked_at = date.today().isoformat()
            report = []
            for sch in schemes:
                health = _check_url_health(sch["official_url"])
                report.append({
                    "id": sch["id"],
                    "name": sch["name"],
                    "official_url": sch["official_url"],
                    "last_verified": sch["last_verified"],
                    "checked_at": checked_at,
                    **health,
                })
            self._send_json(HTTPStatus.OK, {"checked_at": checked_at, "items": report})
            return

        if path.startswith("/api/schemes/") and path.endswith("/verify"):
            if not _verify_admin_token(self.headers.get("X-Admin-Token", "")):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"detail": "Admin sign-in required to verify schemes."})
                return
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

