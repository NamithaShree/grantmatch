"""SQLite database layer for GrantMatch."""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

from backend.seed_data import SCHEMES, SOURCES

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "grantmatch.db"


def get_connection(db_path: Path | str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Open a SQLite connection with row dictionary access and foreign keys."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: Path | str = DEFAULT_DB_PATH) -> None:
    """Create tables if missing and seed curated sources and schemes idempotently."""
    with get_connection(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sources (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                domain TEXT NOT NULL,
                url TEXT NOT NULL,
                licence_type TEXT NOT NULL,
                terms_notes TEXT NOT NULL,
                last_checked TEXT NOT NULL,
                approved_by TEXT NOT NULL DEFAULT 'Pending Internal Review'
            );

            CREATE TABLE IF NOT EXISTS schemes (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                ministry TEXT NOT NULL,
                level TEXT NOT NULL,
                state_scope TEXT NOT NULL,
                sectors_json TEXT NOT NULL,
                stages_json TEXT NOT NULL,
                support_type TEXT NOT NULL,
                funding_range TEXT NOT NULL,
                dpiit_required INTEGER NOT NULL DEFAULT 0,
                window_status TEXT NOT NULL,
                summary TEXT NOT NULL,
                eligibility_notes TEXT NOT NULL,
                documents_json TEXT NOT NULL,
                official_url TEXT NOT NULL,
                source_id TEXT NOT NULL,
                last_verified TEXT NOT NULL,
                adoption_scale TEXT NOT NULL DEFAULT '',
                adoption_rank INTEGER NOT NULL DEFAULT 0,
                opted_count INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (source_id) REFERENCES sources(id)
            );
            """
        )

        existing_cols = {
            row["name"] for row in conn.execute("PRAGMA table_info(schemes)").fetchall()
        }
        if "adoption_scale" not in existing_cols:
            conn.execute("ALTER TABLE schemes ADD COLUMN adoption_scale TEXT NOT NULL DEFAULT ''")
        if "adoption_rank" not in existing_cols:
            conn.execute("ALTER TABLE schemes ADD COLUMN adoption_rank INTEGER NOT NULL DEFAULT 0")
        if "opted_count" not in existing_cols:
            conn.execute("ALTER TABLE schemes ADD COLUMN opted_count INTEGER NOT NULL DEFAULT 0")

        for src in SOURCES:
            conn.execute(
                """
                INSERT OR IGNORE INTO sources
                    (id, name, domain, url, licence_type, terms_notes, last_checked, approved_by)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    src["id"],
                    src["name"],
                    src["domain"],
                    src["url"],
                    src["licence_type"],
                    src["terms_notes"],
                    src["last_checked"],
                    src["approved_by"],
                ),
            )

        for sch in SCHEMES:
            conn.execute(
                """
                INSERT OR IGNORE INTO schemes
                    (id, name, ministry, level, state_scope, sectors_json, stages_json,
                     support_type, funding_range, dpiit_required, window_status,
                     summary, eligibility_notes, documents_json, official_url, source_id,
                     last_verified, adoption_scale, adoption_rank, opted_count)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    sch["id"],
                    sch["name"],
                    sch["ministry"],
                    sch["level"],
                    sch["state_scope"],
                    json.dumps(sch["sectors"]),
                    json.dumps(sch["stages"]),
                    sch["support_type"],
                    sch["funding_range"],
                    1 if sch["dpiit_required"] else 0,
                    sch["window_status"],
                    sch["summary"],
                    sch["eligibility_notes"],
                    json.dumps(sch["documents"]),
                    sch["official_url"],
                    sch["source_id"],
                    sch["last_verified"],
                    sch.get("adoption_scale", ""),
                    int(sch.get("adoption_rank", 0)),
                ),
            )
            conn.execute(
                """
                UPDATE schemes
                SET adoption_scale = ?, adoption_rank = ?
                WHERE id = ? AND (adoption_scale = '' OR adoption_rank = 0)
                """,
                (
                    sch.get("adoption_scale", ""),
                    int(sch.get("adoption_rank", 0)),
                    sch["id"],
                ),
            )


def _row_to_scheme(row: sqlite3.Row) -> dict[str, Any]:
    """Convert a SQLite scheme row to a structured dictionary."""
    return {
        "id": row["id"],
        "name": row["name"],
        "ministry": row["ministry"],
        "level": row["level"],
        "state_scope": row["state_scope"],
        "sectors": json.loads(row["sectors_json"]),
        "stages": json.loads(row["stages_json"]),
        "support_type": row["support_type"],
        "funding_range": row["funding_range"],
        "dpiit_required": bool(row["dpiit_required"]),
        "window_status": row["window_status"],
        "summary": row["summary"],
        "eligibility_notes": row["eligibility_notes"],
        "documents": json.loads(row["documents_json"]),
        "official_url": row["official_url"],
        "source_id": row["source_id"],
        "last_verified": row["last_verified"],
        "adoption_scale": row["adoption_scale"],
        "adoption_rank": row["adoption_rank"],
        "opted_count": row["opted_count"],
    }


def list_schemes(db_path: Path | str = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    """Return all schemes sorted by level and name."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM schemes ORDER BY level DESC, name ASC"
        ).fetchall()
        return [_row_to_scheme(r) for r in rows]


def list_sources(db_path: Path | str = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    """Return all official sources in the licence register."""
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM sources ORDER BY name ASC").fetchall()
        return [dict(r) for r in rows]


def add_scheme(payload: dict[str, Any], db_path: Path | str = DEFAULT_DB_PATH) -> dict[str, Any]:
    """Insert a new curated scheme record and return it."""
    scheme_id = payload["id"].strip().lower().replace(" ", "-")
    today = date.today().isoformat()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO schemes
                (id, name, ministry, level, state_scope, sectors_json, stages_json,
                 support_type, funding_range, dpiit_required, window_status,
                 summary, eligibility_notes, documents_json, official_url, source_id, last_verified)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                scheme_id,
                payload["name"].strip(),
                payload["ministry"].strip(),
                payload.get("level", "Central"),
                payload.get("state_scope", "All India"),
                json.dumps(payload.get("sectors", ["All"])),
                json.dumps(payload.get("stages", ["Idea", "Prototype", "MVP"])),
                payload["support_type"].strip(),
                payload["funding_range"].strip(),
                1 if payload.get("dpiit_required", False) else 0,
                payload.get("window_status", "Open / Rolling"),
                payload["summary"].strip(),
                payload["eligibility_notes"].strip(),
                json.dumps(payload.get("documents", ["Pitch deck", "Incorporation certificate"])),
                payload["official_url"].strip(),
                payload.get("source_id", "src-startupindia"),
                today,
            ),
        )
        row = conn.execute("SELECT * FROM schemes WHERE id = ?", (scheme_id,)).fetchone()
        return _row_to_scheme(row)


def mark_scheme_verified(scheme_id: str, db_path: Path | str = DEFAULT_DB_PATH) -> bool:
    """Update a scheme's last_verified date to today."""
    today = date.today().isoformat()
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "UPDATE schemes SET last_verified = ? WHERE id = ?",
            (today, scheme_id),
        )
        return cur.rowcount > 0


def update_opted_count(
    scheme_id: str, delta: int = 1, db_path: Path | str = DEFAULT_DB_PATH
) -> int | None:
    """Adjust a scheme's in-app opted_count (clamped at 0) and return the new count."""
    step = 1 if delta >= 0 else -1
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "UPDATE schemes SET opted_count = MAX(0, opted_count + ?) WHERE id = ?",
            (step, scheme_id),
        )
        if cur.rowcount == 0:
            return None
        row = conn.execute(
            "SELECT opted_count FROM schemes WHERE id = ?", (scheme_id,)
        ).fetchone()
        return int(row["opted_count"]) if row else None

