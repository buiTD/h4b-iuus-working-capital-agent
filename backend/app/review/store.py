"""SQLite-backed review session store with state machine and audit trail."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.llm.guardrails import contains_banned_phrase
from app.review.models import AuditEntry, ReviewSessionOut, ReviewSnapshot, RevisionOut
from app.runtime_db import connect, shared_database
from app.security.consent import CrossCustomerAccessError
from app.security.pii import redact_text_for_log
from app.security.state_token import InvalidStateToken, sign_state, verify_state

REVIEW_STATE_HEADER = "X-H4B-Review-State"
REVIEW_STATE_KIND = "review"
MAX_REVIEW_STATE_TOKENS = 5

AnalysisBuilder = Callable[[str, dict[str, Any] | None], dict[str, Any]]


def _revision_out(row: sqlite3.Row) -> RevisionOut:
    payload = json.loads(str(row["payload"]))
    analysis = payload.get("analysis") or {}
    forecast = analysis.get("forecast") or {}
    overrides = payload.get("overrides") or {}
    original = analysis.get("top_option") or {}
    product_id = overrides.get("ma_san_pham") or original.get("ma_san_pham")
    option = original
    if product_id != original.get("ma_san_pham"):
        option = next(
            (
                item
                for item in analysis.get("ranked_options", [])
                if item.get("ma_san_pham") == product_id
            ),
            {},
        )
    amount = overrides.get("amount_vnd", option.get("amount_vnd"))
    amount_changed = amount != option.get("amount_vnd")
    scenario = analysis.get("scenario") or {}
    assumptions = payload.get("scenario") or {}
    return RevisionOut(
        revision_id=str(row["revision_id"]),
        revision_no=int(row["revision_no"]),
        note=str(row["note"]),
        overrides=overrides,
        created_by=str(row["created_by"]),
        created_at=str(row["created_at"]),
        snapshot=ReviewSnapshot(
            decision=analysis.get("decision"),
            funding_need_vnd=forecast.get("funding_need_26w_vnd"),
            safety_buffer_vnd=forecast.get("safety_buffer_vnd"),
            product_id=product_id,
            amount_vnd=amount,
            estimated_cost_vnd=None if amount_changed else option.get("estimated_cost_vnd"),
            payoff_date=None if amount_changed else option.get("payoff_date"),
            ready=None if amount_changed else option.get("ready"),
            invoice_id=scenario.get("invoice_id") or assumptions.get("invoice_id"),
            delay_days=scenario.get("delay_days") or assumptions.get("delay_days"),
            original_collection_date=scenario.get("original_date"),
            revised_collection_date=scenario.get("revised_date"),
            non_credit=assumptions.get("non_credit"),
            non_credit_actions=analysis.get("non_credit_actions") or [],
            missing_documents=analysis.get("missing_credit_docs") or [],
        ),
    )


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
CREATE INDEX IF NOT EXISTS review_sessions_pending ON review_sessions(sme_id, status);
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
    """Raised when a review action violates the state machine or content guardrails.

    ``reason_code`` lets the UI pick an accurate title while the public error code
    stays ``REVIEW_WORKFLOW_ERROR`` for API compatibility.
    """

    def __init__(self, message: str, reason_code: str = "INVALID_STATE") -> None:
        super().__init__(message)
        self.reason_code = reason_code


def four_eyes_required() -> bool:
    """Opt-in maker-checker: approver must differ from the RM who submitted."""
    return os.environ.get("H4B_REVIEW_FOUR_EYES", "").strip().lower() in {"1", "true", "yes"}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _validate_and_scrub_text(text: str, field_label: str) -> str:
    """Reject approval-implying phrases and mask any accidental PII."""
    cleaned = text.strip()
    banned = contains_banned_phrase(cleaned)
    if banned:
        raise ReviewWorkflowError(
            f"{field_label} chứa ngôn từ ngụ ý phê duyệt khoản vay bị cấm ('{banned}'). "
            "Vui lòng diễn giải trung lập theo kết quả tư vấn.",
            reason_code="BANNED_PHRASE",
        )
    return redact_text_for_log(cleaned)


class ReviewStore:
    """Persistent review sessions in an app-owned SQLite DB (separate from dataset)."""

    def __init__(self, db_path: Path | str) -> None:
        self._db_path = str(db_path)
        self.shared = shared_database(self._db_path)
        conn = self._connect()
        try:
            conn.executescript(SCHEMA_SQL)
            if not self.shared:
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
        return connect(self._db_path, named_rows=True)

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

    def pending_review_cases(self, sme_ids: list[str]) -> set[str]:
        if not sme_ids:
            return set()
        parameters = ", ".join("?" for _ in sme_ids)
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT DISTINCT sme_id FROM review_sessions "
                f"WHERE sme_id IN ({parameters}) AND status = 'in_review'",
                tuple(sme_ids),
            ).fetchall()
            return {row["sme_id"] for row in rows}
        finally:
            conn.close()

    def get_session(self, session_id: str, expected_sme_id: str | None = None) -> ReviewSessionOut:
        """Load a session with all revisions and its audit trail."""
        conn = self._connect()
        try:
            if self.shared:
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            else:
                conn.execute("BEGIN")
            row = conn.execute(
                "SELECT * FROM review_sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            if row is None:
                raise ReviewWorkflowError(
                    f"Không tìm thấy phiên review '{session_id}'", reason_code="NOT_FOUND"
                )

            actual_sme = str(row["sme_id"])
            if expected_sme_id is not None and actual_sme != expected_sme_id.strip():
                raise CrossCustomerAccessError(session_id, expected_sme_id.strip(), actual_sme)

            revisions = [
                _revision_out(r)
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
                state_token=(
                    None
                    if self.shared or os.getenv("H4B_AUTH_MODE", "sandbox") != "sandbox"
                    else self._sign_state(conn, row)
                ),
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
        expected_revision: int | None = None,
        analysis_payload: dict[str, Any] | None = None,
        scenario: dict[str, Any] | None = None,
        missing_documents: list[str] | None = None,
    ) -> ReviewSessionOut:
        """Apply a state-machine action with mandatory audit logging."""
        session = self.get_session(session_id, expected_sme_id=expected_sme_id)
        if expected_revision is not None and session.current_revision != expected_revision:
            raise ReviewWorkflowError(
                "Phiên đã đổi bản. Vui lòng tải lại và kiểm tra bản hiện tại."
            )
        allowed = _ALLOWED_TRANSITIONS.get(action, {})
        if session.status not in allowed:
            raise ReviewWorkflowError(
                f"Không thể '{action}' khi phiên đang ở trạng thái '{session.status}'"
            )

        clean_actor = actor.strip()
        clean_reason = _validate_and_scrub_text(reason, "Lý do")
        clean_note = _validate_and_scrub_text(note, "Ghi chú RM")

        if action == "return" and not clean_reason:
            raise ReviewWorkflowError(
                "Hành động 'return' bắt buộc ghi rõ lý do", reason_code="REASON_REQUIRED"
            )
        if action == "publish" and session.approved_revision != session.current_revision:
            raise ReviewWorkflowError("Chỉ được xuất bản revision đã được RM duyệt (approved).")
        if action == "approve" and four_eyes_required():
            submitter = next(
                (
                    e.actor
                    for e in reversed(session.audit_trail)
                    if e.action == "submit" and e.revision_no == session.current_revision
                ),
                None,
            )
            if submitter and submitter.casefold() == clean_actor.casefold():
                raise ReviewWorkflowError(
                    "Người phê duyệt phải khác RM đã gửi duyệt (nguyên tắc bốn mắt).",
                    reason_code="FOUR_EYES",
                )
        if action == "edit":
            current_overrides = session.current_payload.get("overrides") or {}
            if (overrides or {}) == current_overrides and not clean_note:
                raise ReviewWorkflowError(
                    "Chỉnh sửa không thay đổi số tiền, sản phẩm hay ghi chú "
                    "nên không tạo revision.",
                    reason_code="NO_CHANGE",
                )
        if action == "scenario_change" and scenario == session.current_payload.get("scenario"):
            raise ReviewWorkflowError(
                "Kịch bản stress giống revision hiện tại nên không tạo revision mới.",
                reason_code="NO_CHANGE",
            )

        new_status = sorted(allowed[session.status])[0]
        conn = self._connect()
        try:
            revision_no = session.current_revision
            approved_revision = session.approved_revision
            published_revision = session.published_revision
            audit_reason = clean_reason

            new_revision = None
            if action == "approve":
                approved_revision = revision_no
                if missing_documents:
                    acknowledged = "RM duyệt khi hồ sơ còn thiếu: " + "; ".join(missing_documents)
                    audit_reason = (
                        f"{audit_reason} · {acknowledged}" if audit_reason else acknowledged
                    )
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
                    # Keep the RM's amount/product overrides: a new scenario must not
                    # silently discard a figure the RM chose (the UI flags the gap).
                    base_payload["overrides"] = dict(session.current_payload.get("overrides") or {})
                    rev_note = clean_reason or clean_note

                new_revision = (
                    f"RV-{uuid.uuid4().hex[:10]}",
                    session_id,
                    revision_no,
                    json.dumps(base_payload, ensure_ascii=False),
                    rev_note,
                    clean_actor,
                    _now(),
                )

            updated = conn.execute(
                "UPDATE review_sessions SET status = ?, current_revision = ?, "
                "approved_revision = ?, published_revision = ? "
                "WHERE session_id = ? AND status = ? AND current_revision = ?",
                (
                    new_status,
                    revision_no,
                    approved_revision,
                    published_revision,
                    session_id,
                    session.status,
                    session.current_revision,
                ),
            )
            if updated.rowcount != 1:
                raise ReviewWorkflowError("Phiên đã thay đổi. Vui lòng tải lại và thử lại.")
            if new_revision is not None:
                conn.execute(
                    "INSERT INTO review_revisions VALUES (?, ?, ?, ?, ?, ?, ?)", new_revision
                )
            self._log(conn, session_id, revision_no, clean_actor, action, audit_reason)
            conn.commit()
        finally:
            conn.close()
        return self.get_session(session_id)

    @staticmethod
    def customer_note_for(session: ReviewSessionOut, revision_no: int) -> str:
        """Customer-facing RM note: the latest *edit* note up to ``revision_no``.

        Scenario-change reasons are internal audit text and are never shown to the SME.
        """
        edit_revisions = {e.revision_no for e in session.audit_trail if e.action == "edit"}
        notes = [
            r.note
            for r in session.revisions
            if r.revision_no <= revision_no and r.revision_no in edit_revisions and r.note
        ]
        return notes[-1] if notes else ""

    def get_approved_revision_for_export(
        self,
        session_id: str,
        expected_sme_id: str | None = None,
        *,
        published: bool = False,
        revision_no: int | None = None,
    ) -> tuple[ReviewSessionOut, str, int, str, dict[str, Any]]:
        """Return the approved/published revision strictly; block unapproved revisions.

        With ``published=True`` the last revision already sent to the SME is returned,
        even if the RM has since opened a new draft revision.
        """
        session = self.get_session(session_id, expected_sme_id=expected_sme_id)
        if published or revision_no is not None:
            target_revision = revision_no if revision_no is not None else session.published_revision
            if target_revision is None or not any(
                entry.action == "publish" and entry.revision_no == target_revision
                for entry in session.audit_trail
            ):
                raise ReviewWorkflowError(
                    "Phiên bản này chưa được chốt để chia sẻ.", reason_code="NOT_PUBLISHED"
                )
        else:
            if session.status not in {"approved", "published"}:
                raise ReviewWorkflowError(
                    "Chỉ được xuất bản tư vấn khi phiên ở trạng thái 'approved' hoặc "
                    f"'published' (hiện tại: '{session.status}')."
                )
            if (
                session.approved_revision is None
                or session.approved_revision != session.current_revision
            ):
                raise ReviewWorkflowError(
                    "Revision hiện tại chưa được RM phê duyệt sau khi chỉnh sửa/đổi kịch bản."
                )
            target_revision = session.approved_revision

        conn = self._connect()
        try:
            rev_row = conn.execute(
                "SELECT revision_id, revision_no, note, payload "
                "FROM review_revisions WHERE session_id = ? AND revision_no = ?",
                (session_id, target_revision),
            ).fetchone()
        finally:
            conn.close()

        if rev_row is None:
            raise ReviewWorkflowError(
                f"Không tìm thấy dữ liệu revision {target_revision} của phiên '{session_id}'.",
                reason_code="NOT_FOUND",
            )
        rev_no = int(rev_row["revision_no"])
        return (
            session,
            str(rev_row["revision_id"]),
            rev_no,
            self.customer_note_for(session, rev_no),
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
