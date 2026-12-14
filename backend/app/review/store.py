"""SQLite-backed review session store with state machine and audit trail."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.review.models import AuditEntry, ReviewSessionOut, RevisionOut

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS review_sessions (
    session_id TEXT PRIMARY KEY,
    sme_id TEXT NOT NULL,
    status TEXT NOT NULL,
    current_revision INTEGER NOT NULL,
    published_revision INTEGER,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS review_revisions (
    revision_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    revision_no INTEGER NOT NULL,
    payload TEXT NOT NULL,
    note TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS review_audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    revision_no INTEGER NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""

_ALLOWED_TRANSITIONS: dict[str, dict[str, set[str]]] = {
    "submit": {"draft": {"in_review"}, "returned": {"in_review"}},
    "edit": {"draft": {"draft"}, "returned": {"draft"}, "approved": {"draft"}},
    "return": {"in_review": {"returned"}},
    "approve": {"in_review": {"approved"}},
    "publish": {"approved": {"published"}},
}


class ReviewWorkflowError(ValueError):
    """Raised when a review action violates the state machine."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class ReviewStore:
    """Persistent review sessions in an app-owned SQLite DB (separate from dataset)."""

    def __init__(self, db_path: Path | str) -> None:
        self._db_path = str(db_path)
        conn = self._connect()
        try:
            conn.executescript(SCHEMA_SQL)
            conn.commit()
        finally:
            conn.close()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def create_session(
        self, sme_id: str, created_by: str, analysis_payload: dict[str, Any]
    ) -> ReviewSessionOut:
        """Create a session in draft with revision 1 holding the analysis snapshot."""
        session_id = f"RS-{uuid.uuid4().hex[:10]}"
        revision_id = f"RV-{uuid.uuid4().hex[:10]}"
        now = _now()
        conn = self._connect()
        try:
            conn.execute(
                "INSERT INTO review_sessions VALUES (?, ?, ?, ?, ?, ?, ?)",
                (session_id, sme_id, "draft", 1, None, created_by, now),
            )
            conn.execute(
                "INSERT INTO review_revisions VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    revision_id,
                    session_id,
                    1,
                    json.dumps({"analysis": analysis_payload, "overrides": {}}, ensure_ascii=False),
                    "",
                    created_by,
                    now,
                ),
            )
            self._log(conn, session_id, 1, created_by, "create", "")
            conn.commit()
        finally:
            conn.close()
        return self.get_session(session_id)

    def get_session(self, session_id: str) -> ReviewSessionOut:
        """Load a session with all revisions and its audit trail."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM review_sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            if row is None:
                raise ReviewWorkflowError(f"Không tìm thấy phiên review '{session_id}'")
            revisions = [
                RevisionOut(
                    revision_id=str(r["revision_id"]),
                    revision_no=int(r["revision_no"]),
                    note=str(r["note"]),
                    overrides=json.loads(str(r["payload"])).get("overrides", {}),
                    created_by=str(r["created_by"]),
                    created_at=str(r["created_at"]),
                )
                for r in conn.execute(
                    "SELECT * FROM review_revisions WHERE session_id = ? ORDER BY revision_no",
                    (session_id,),
                ).fetchall()
            ]
            audit = [
                AuditEntry(
                    actor=str(a["actor"]),
                    action=str(a["action"]),
                    reason=str(a["reason"]),
                    revision_no=int(a["revision_no"]),
                    created_at=str(a["created_at"]),
                )
                for a in conn.execute(
                    "SELECT * FROM review_audit_log WHERE session_id = ? ORDER BY id",
                    (session_id,),
                ).fetchall()
            ]
            current = conn.execute(
                "SELECT payload FROM review_revisions WHERE session_id = ? AND revision_no = ?",
                (session_id, int(row["current_revision"])),
            ).fetchone()
            payload = json.loads(str(current["payload"])) if current else {}
            return ReviewSessionOut(
                session_id=session_id,
                sme_id=str(row["sme_id"]),
                status=str(row["status"]),  # type: ignore[arg-type]
                current_revision=int(row["current_revision"]),
                published_revision=(
                    int(row["published_revision"])
                    if row["published_revision"] is not None
                    else None
                ),
                created_by=str(row["created_by"]),
                created_at=str(row["created_at"]),
                revisions=revisions,
                audit_trail=audit,
                current_payload=payload,
            )
        finally:
            conn.close()

    def act(
        self,
        session_id: str,
        action: str,
        actor: str,
        reason: str = "",
        overrides: dict[str, Any] | None = None,
        note: str = "",
    ) -> ReviewSessionOut:
        """Apply a state-machine action with mandatory audit logging."""
        session = self.get_session(session_id)
        allowed = _ALLOWED_TRANSITIONS.get(action, {})
        if session.status not in allowed:
            raise ReviewWorkflowError(
                f"Không thể '{action}' khi phiên đang ở trạng thái '{session.status}'"
            )
        if action == "return" and not reason.strip():
            raise ReviewWorkflowError("Hành động 'return' bắt buộc ghi rõ lý do")

        new_status = sorted(allowed[session.status])[0]
        conn = self._connect()
        try:
            revision_no = session.current_revision
            if action == "edit":
                revision_no = session.current_revision + 1
                base_payload: dict[str, Any] = dict(session.current_payload)
                base_payload["overrides"] = overrides or {}
                conn.execute(
                    "INSERT INTO review_revisions VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        f"RV-{uuid.uuid4().hex[:10]}",
                        session_id,
                        revision_no,
                        json.dumps(base_payload, ensure_ascii=False),
                        note,
                        actor,
                        _now(),
                    ),
                )
            conn.execute(
                "UPDATE review_sessions SET status = ?, current_revision = ?, "
                "published_revision = ? WHERE session_id = ?",
                (
                    new_status,
                    revision_no,
                    revision_no if action == "publish" else session.published_revision,
                    session_id,
                ),
            )
            self._log(conn, session_id, revision_no, actor, action, reason)
            conn.commit()
        finally:
            conn.close()
        return self.get_session(session_id)

    @staticmethod
    def _log(
        conn: sqlite3.Connection,
        session_id: str,
        revision_no: int,
        actor: str,
        action: str,
        reason: str,
    ) -> None:
        conn.execute(
            "INSERT INTO review_audit_log "
            "(session_id, revision_no, actor, action, reason, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, revision_no, actor, action, reason, _now()),
        )
