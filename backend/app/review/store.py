"""SQLite-backed review session store with state machine and audit trail."""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.llm.guardrails import contains_banned_phrase
from app.review.models import AuditEntry, ReviewSessionOut, RevisionOut
from app.security.consent import CrossCustomerAccessError
from app.security.pii import redact_text_for_log
from app.security.state_token import InvalidStateToken, sign_state, verify_state

REVIEW_STATE_HEADER = "X-H4B-Review-State"
REVIEW_STATE_KIND = "review"
MAX_REVIEW_STATE_TOKENS = 5

AnalysisBuilder = Callable[[str, dict[str, Any] | None], dict[str, Any]]

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS review_sessions (
    session_id TEXT PRIMARY KEY,
    sme_id TEXT NOT NULL,
    status TEXT NOT NULL,
    current_revision INTEGER NOT NULL,
    approved_revision INTEGER,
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
    "edit": {
        "draft": {"draft"},
        "returned": {"draft"},
        "approved": {"draft"},
        "published": {"draft"},
    },
    "scenario_change": {
        "draft": {"draft"},
        "returned": {"draft"},
        "approved": {"draft"},
        "published": {"draft"},
    },
    "return": {"in_review": {"returned"}},
    "approve": {"in_review": {"approved"}},
    "publish": {"approved": {"published"}},
}


class ReviewWorkflowError(ValueError):
    """Raised when a review action violates the state machine or content guardrails."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _validate_and_scrub_text(text: str, field_label: str) -> str:
    """Reject approval-implying phrases and mask any accidental PII."""
    cleaned = text.strip()
    banned = contains_banned_phrase(cleaned)
    if banned:
        raise ReviewWorkflowError(
            f"{field_label} chứa ngôn từ ngụ ý phê duyệt khoản vay bị cấm ('{banned}'). "
            "Vui lòng diễn giải trung lập theo kết quả tư vấn."
        )
    return redact_text_for_log(cleaned)


class ReviewStore:
    """Persistent review sessions in an app-owned SQLite DB (separate from dataset)."""

    def __init__(self, db_path: Path | str) -> None:
        self._db_path = str(db_path)
        conn = self._connect()
        try:
            conn.executescript(SCHEMA_SQL)
            cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(review_sessions)").fetchall()
            }
            if "approved_revision" not in cols:
                conn.execute("ALTER TABLE review_sessions ADD COLUMN approved_revision INTEGER")
            conn.commit()
        finally:
            conn.close()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def create_session(
        self,
        sme_id: str,
        created_by: str,
        analysis_payload: dict[str, Any],
        scenario: dict[str, Any] | None = None,
    ) -> ReviewSessionOut:
        """Create a session in draft with revision 1 holding the analysis snapshot."""
        normalized_sme = sme_id.strip()
        session_id = f"RS-{uuid.uuid4().hex[:10]}"
        revision_id = f"RV-{uuid.uuid4().hex[:10]}"
        now = _now()
        payload = {"analysis": analysis_payload, "overrides": {}, "scenario": scenario}
        conn = self._connect()
        try:
            conn.execute(
                "INSERT INTO review_sessions "
                "(session_id, sme_id, status, current_revision, approved_revision, "
                "published_revision, created_by, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (session_id, normalized_sme, "draft", 1, None, None, created_by.strip(), now),
            )
            conn.execute(
                "INSERT INTO review_revisions VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    revision_id,
                    session_id,
                    1,
                    json.dumps(payload, ensure_ascii=False),
                    "",
                    created_by.strip(),
                    now,
                ),
            )
            self._log(conn, session_id, 1, created_by.strip(), "create", "")
            conn.commit()
        finally:
            conn.close()
        return self.get_session(session_id)

    def list_sessions_for_sme(self, sme_id: str) -> list[ReviewSessionOut]:
        """List all review sessions belonging strictly to sme_id."""
        normalized_sme = sme_id.strip()
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT session_id FROM review_sessions WHERE sme_id = ? "
                "ORDER BY created_at DESC, session_id DESC",
                (normalized_sme,),
            ).fetchall()
        finally:
            conn.close()
        return [self.get_session(str(r["session_id"])) for r in rows]

    def get_session(self, session_id: str, expected_sme_id: str | None = None) -> ReviewSessionOut:
        """Load a session with all revisions and its audit trail."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM review_sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            if row is None:
                raise ReviewWorkflowError(f"Không tìm thấy phiên review '{session_id}'")

            actual_sme = str(row["sme_id"])
            if expected_sme_id is not None and actual_sme != expected_sme_id.strip():
                raise CrossCustomerAccessError(session_id, expected_sme_id.strip(), actual_sme)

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
                sme_id=actual_sme,
                status=str(row["status"]),  # type: ignore[arg-type]
                current_revision=int(row["current_revision"]),
                approved_revision=(
                    int(row["approved_revision"]) if row["approved_revision"] is not None else None
                ),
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
                state_token=self._sign_state(conn, row),
            )
        finally:
            conn.close()

    # ---------- Stateless rehydration (serverless instances) ----------

    @staticmethod
    def _sign_state(conn: sqlite3.Connection, row: sqlite3.Row) -> str:
        """Sign a compact replay of the session; analysis snapshots are recomputed."""
        session_id = str(row["session_id"])
        revisions = []
        for r in conn.execute(
            "SELECT * FROM review_revisions WHERE session_id = ? ORDER BY revision_no",
            (session_id,),
        ).fetchall():
            payload = json.loads(str(r["payload"]))
            revisions.append(
                [
                    str(r["revision_id"]),
                    int(r["revision_no"]),
                    str(r["note"]),
                    str(r["created_by"]),
                    str(r["created_at"]),
                    payload.get("overrides") or {},
                    payload.get("scenario"),
                ]
            )
        audit = [
            [
                str(a["actor"]),
                str(a["action"]),
                str(a["reason"]),
                int(a["revision_no"]),
                str(a["created_at"]),
            ]
            for a in conn.execute(
                "SELECT * FROM review_audit_log WHERE session_id = ? ORDER BY id", (session_id,)
            ).fetchall()
        ]
        return sign_state(
            REVIEW_STATE_KIND,
            {
                "id": session_id,
                "sme": str(row["sme_id"]),
                "st": str(row["status"]),
                "cur": int(row["current_revision"]),
                "apr": row["approved_revision"],
                "pub": row["published_revision"],
                "by": str(row["created_by"]),
                "at": str(row["created_at"]),
                "rev": revisions,
                "aud": audit,
            },
        )

    def rehydrate(self, header_value: str | None, build_analysis: AnalysisBuilder) -> int:
        """Import sessions from signed state tokens when this instance lacks them.

        A token replaces the local copy only when it carries a longer audit trail, so a
        stale token can never roll a session back. Returns the number of imported sessions.
        """
        if not header_value:
            return 0
        imported = 0
        for raw in header_value.split(",")[:MAX_REVIEW_STATE_TOKENS]:
            if not raw.strip():
                continue
            try:
                state = verify_state(raw, REVIEW_STATE_KIND)
                if self._import_state(state, build_analysis):
                    imported += 1
            except (InvalidStateToken, KeyError, TypeError, ValueError):
                continue
        return imported

    def _import_state(self, state: dict[str, Any], build_analysis: AnalysisBuilder) -> bool:
        session_id = str(state["id"])
        audit = list(state["aud"])
        conn = self._connect()
        try:
            local_count = conn.execute(
                "SELECT COUNT(*) FROM review_audit_log WHERE session_id = ?", (session_id,)
            ).fetchone()[0]
            if local_count >= len(audit):
                return False
            analyses: dict[str, dict[str, Any]] = {}
            revision_rows = []
            for rev_id, rev_no, note, by, at, overrides, scenario in state["rev"]:
                key = json.dumps(scenario, sort_keys=True)
                if key not in analyses:
                    analyses[key] = build_analysis(str(state["sme"]), scenario)
                payload = {"analysis": analyses[key], "overrides": overrides, "scenario": scenario}
                revision_rows.append(
                    (
                        rev_id,
                        session_id,
                        int(rev_no),
                        json.dumps(payload, ensure_ascii=False),
                        note,
                        by,
                        at,
                    )
                )
            conn.execute("DELETE FROM review_sessions WHERE session_id = ?", (session_id,))
            conn.execute("DELETE FROM review_revisions WHERE session_id = ?", (session_id,))
            conn.execute("DELETE FROM review_audit_log WHERE session_id = ?", (session_id,))
            conn.execute(
                "INSERT INTO review_sessions "
                "(session_id, sme_id, status, current_revision, approved_revision, "
                "published_revision, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    session_id,
                    str(state["sme"]),
                    str(state["st"]),
                    int(state["cur"]),
                    state.get("apr"),
                    state.get("pub"),
                    str(state["by"]),
                    str(state["at"]),
                ),
            )
            conn.executemany(
                "INSERT INTO review_revisions VALUES (?, ?, ?, ?, ?, ?, ?)", revision_rows
            )
            conn.executemany(
                "INSERT INTO review_audit_log "
                "(session_id, revision_no, actor, action, reason, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (session_id, int(no), actor, action, reason, at)
                    for actor, action, reason, no, at in audit
                ],
            )
            conn.commit()
            return True
        except Exception:
            conn.rollback()
            raise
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
        *,
        expected_sme_id: str | None = None,
        analysis_payload: dict[str, Any] | None = None,
        scenario: dict[str, Any] | None = None,
    ) -> ReviewSessionOut:
        """Apply a state-machine action with mandatory audit logging."""
        session = self.get_session(session_id, expected_sme_id=expected_sme_id)
        allowed = _ALLOWED_TRANSITIONS.get(action, {})
        if session.status not in allowed:
            raise ReviewWorkflowError(
                f"Không thể '{action}' khi phiên đang ở trạng thái '{session.status}'"
            )

        clean_actor = actor.strip()
        clean_reason = _validate_and_scrub_text(reason, "Lý do")
        clean_note = _validate_and_scrub_text(note, "Ghi chú RM")

        if action == "return" and not clean_reason:
            raise ReviewWorkflowError("Hành động 'return' bắt buộc ghi rõ lý do")
        if action == "publish" and session.approved_revision != session.current_revision:
            raise ReviewWorkflowError("Chỉ được xuất bản revision đã được RM duyệt (approved).")

        new_status = sorted(allowed[session.status])[0]
        conn = self._connect()
        try:
            revision_no = session.current_revision
            approved_revision = session.approved_revision
            published_revision = session.published_revision
            audit_reason = clean_reason

            if action == "approve":
                approved_revision = revision_no
            elif action == "publish":
                published_revision = revision_no
            elif action in {"edit", "scenario_change"}:
                revision_no = session.current_revision + 1
                approved_revision = None
                base_payload: dict[str, Any] = dict(session.current_payload)
                if action == "edit":
                    base_payload["overrides"] = overrides or {}
                    rev_note = clean_note
                    audit_reason = clean_reason or clean_note
                else:
                    if analysis_payload is not None:
                        base_payload["analysis"] = analysis_payload
                    base_payload["scenario"] = scenario
                    base_payload["overrides"] = {}
                    rev_note = clean_reason or clean_note

                conn.execute(
                    "INSERT INTO review_revisions VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        f"RV-{uuid.uuid4().hex[:10]}",
                        session_id,
                        revision_no,
                        json.dumps(base_payload, ensure_ascii=False),
                        rev_note,
                        clean_actor,
                        _now(),
                    ),
                )

            conn.execute(
                "UPDATE review_sessions SET status = ?, current_revision = ?, "
                "approved_revision = ?, published_revision = ? WHERE session_id = ?",
                (
                    new_status,
                    revision_no,
                    approved_revision,
                    published_revision,
                    session_id,
                ),
            )
            self._log(conn, session_id, revision_no, clean_actor, action, audit_reason)
            conn.commit()
        finally:
            conn.close()
        return self.get_session(session_id)

    def get_approved_revision_for_export(
        self, session_id: str, expected_sme_id: str | None = None
    ) -> tuple[ReviewSessionOut, str, int, str, dict[str, Any]]:
        """Return the approved/published revision strictly; block unapproved revisions."""
        session = self.get_session(session_id, expected_sme_id=expected_sme_id)
        if session.status not in {"approved", "published"}:
            raise ReviewWorkflowError(
                f"Chỉ được xuất bản tư vấn khi phiên ở trạng thái 'approved' hoặc 'published' "
                f"(hiện tại: '{session.status}')."
            )
        if (
            session.approved_revision is None
            or session.approved_revision != session.current_revision
        ):
            raise ReviewWorkflowError(
                "Revision hiện tại chưa được RM phê duyệt sau khi chỉnh sửa/đổi kịch bản."
            )

        conn = self._connect()
        try:
            rev_row = conn.execute(
                "SELECT revision_id, revision_no, note, payload "
                "FROM review_revisions WHERE session_id = ? AND revision_no = ?",
                (session_id, session.approved_revision),
            ).fetchone()
        finally:
            conn.close()

        if rev_row is None:
            raise ReviewWorkflowError(
                f"Không tìm thấy dữ liệu revision {session.approved_revision} "
                f"của phiên '{session_id}'."
            )
        return (
            session,
            str(rev_row["revision_id"]),
            int(rev_row["revision_no"]),
            str(rev_row["note"]),
            json.loads(str(rev_row["payload"])),
        )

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
