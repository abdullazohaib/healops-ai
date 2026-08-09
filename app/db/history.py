"""
Incident History Database
---------------------------
Lightweight SQLite persistence layer (no external DB required to run locally).
Swap this for the RDS Postgres module in production (see README) — the
function signatures below are the only thing that would need to change.
"""

import json
import logging
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger("incident-response-ai.db")

DB_PATH = Path(__file__).parent / "incidents.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS incidents (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    anomaly_score REAL NOT NULL,
    anomaly_detected INTEGER NOT NULL,
    summary TEXT,
    root_cause TEXT,
    suggested_action TEXT,
    confidence REAL,
    log_count INTEGER,
    services TEXT,
    raw_logs TEXT
);
CREATE INDEX IF NOT EXISTS idx_incidents_created_at ON incidents (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_incidents_anomaly ON incidents (anomaly_detected);
"""


@contextmanager
def get_connection():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    """Create the incidents table if it doesn't exist. Safe to call on every startup."""
    try:
        with get_connection() as conn:
            conn.executescript(SCHEMA)
        logger.info("Database initialized at %s", DB_PATH)
    except Exception:
        logger.exception("Failed to initialize database")
        raise


def save_incident(result: dict, logs: list[dict]) -> str:
    """Persist an analysis result. Returns the generated incident id.
    Never raises — a DB failure should not break the /analyze response.
    """
    incident_id = str(uuid.uuid4())
    services = sorted({log.get("service", "unknown") for log in logs})

    try:
        with get_connection() as conn:
            conn.execute(
                """
                INSERT INTO incidents
                    (id, created_at, anomaly_score, anomaly_detected, summary,
                     root_cause, suggested_action, confidence, log_count, services, raw_logs)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    incident_id,
                    datetime.now(timezone.utc).isoformat(),
                    result.get("anomaly_score", 0.0),
                    int(bool(result.get("anomaly_detected"))),
                    result.get("summary"),
                    result.get("root_cause"),
                    result.get("suggested_action"),
                    result.get("confidence"),
                    len(logs),
                    json.dumps(services),
                    json.dumps(logs[:50]),  # cap stored raw logs to keep rows small
                ),
            )
        return incident_id
    except Exception:
        logger.exception("Failed to save incident to history (continuing anyway)")
        return incident_id


def list_incidents(limit: int = 50, offset: int = 0, only_anomalies: bool = False) -> list[dict]:
    query = "SELECT * FROM incidents"
    if only_anomalies:
        query += " WHERE anomaly_detected = 1"
    query += " ORDER BY created_at DESC LIMIT ? OFFSET ?"

    with get_connection() as conn:
        rows = conn.execute(query, (limit, offset)).fetchall()

    return [_row_to_dict(r) for r in rows]


def get_incident(incident_id: str) -> Optional[dict]:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
    return _row_to_dict(row) if row else None


def get_stats() -> dict:
    with get_connection() as conn:
        total = conn.execute("SELECT COUNT(*) AS c FROM incidents").fetchone()["c"]
        anomalies = conn.execute("SELECT COUNT(*) AS c FROM incidents WHERE anomaly_detected = 1").fetchone()["c"]
        avg_conf_row = conn.execute(
            "SELECT AVG(confidence) AS a FROM incidents WHERE confidence IS NOT NULL"
        ).fetchone()
    return {
        "total_incidents": total,
        "anomalies_detected": anomalies,
        "avg_confidence": round(avg_conf_row["a"], 3) if avg_conf_row["a"] is not None else None,
    }


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["anomaly_detected"] = bool(d["anomaly_detected"])
    d["services"] = json.loads(d["services"]) if d.get("services") else []
    d["raw_logs"] = json.loads(d["raw_logs"]) if d.get("raw_logs") else []
    return d
