"""Customer data & CIC consent tracking isolated per sme_id."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from app.security.pii import redact_text_for_log

ConsentScope = Literal["cic", "core_banking", "e_invoice"]
ALL_CONSENT_SCOPES: tuple[ConsentScope, ...] = ("cic", "core_banking", "e_invoice")


class ConsentRequiredError(PermissionError):
    """Raised when accessing protected customer data without active consent."""

    def __init__(self, sme_id: str, required_scope: ConsentScope) -> None:
        self.sme_id = sme_id
        self.required_scope = required_scope
        super().__init__(
            f"Chưa có xác nhận đồng ý (consent) phạm vi '{required_scope}' cho hồ sơ {sme_id}."
        )


class SMENotFoundError(LookupError):
    """Raised when the requested sme_id does not exist in the dataset."""

    def __init__(self, sme_id: str) -> None:
        self.sme_id = sme_id
        super().__init__(f"Không tìm thấy hồ sơ doanh nghiệp '{sme_id}' trong bộ dữ liệu.")


class CrossCustomerAccessError(PermissionError):
    """Raised when attempting to access another customer's review session."""

    def __init__(self, session_id: str, expected_sme_id: str, actual_sme_id: str) -> None:
        self.session_id = session_id
        self.expected_sme_id = expected_sme_id
        self.actual_sme_id = actual_sme_id
        super().__init__(
            f"Từ chối truy cập chéo khách hàng: phiên '{session_id}' không thuộc hồ sơ "
            f"'{expected_sme_id}'."
        )


class ConsentRecord(BaseModel):
    """Immutable audit record of customer/RM data-access consent."""

    consent_id: str
    sme_id: str
    scopes: list[ConsentScope]
    granted_by: str
    channel: str
    granted_at_utc: str
    revoked: bool = False
    note: str = ""


class ConsentRequest(BaseModel):
    """Payload to record consent for an SME."""

    sme_id: str = Field(..., min_length=1, max_length=32)
    scopes: list[ConsentScope] = Field(default_factory=lambda: list(ALL_CONSENT_SCOPES))
    granted_by: str = Field(default="chu_doanh_nghiep", min_length=1, max_length=100)
    channel: str = Field(default="sandbox_ui", min_length=1, max_length=64)
    note: str = Field(default="", max_length=500)


class ConsentStore:
    """Consent history in the app database, with an in-memory option for fixtures."""

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        self._lock = Lock()
        if str(db_path) != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS consent_records (
                seq INTEGER PRIMARY KEY,
                consent_id TEXT NOT NULL UNIQUE,
                sme_id TEXT NOT NULL,
                payload TEXT NOT NULL,
                revoked_at_utc TEXT
            );
            CREATE INDEX IF NOT EXISTS consent_records_sme_seq
                ON consent_records(sme_id, seq);
        """)

    def record_consent(
        self,
        sme_id: str,
        scopes: list[ConsentScope] | tuple[ConsentScope, ...] = ALL_CONSENT_SCOPES,
        granted_by: str = "chu_doanh_nghiep",
        channel: str = "sandbox_ui",
        note: str = "",
    ) -> ConsentRecord:
        """Record a new active consent entry for a specific sme_id."""
        normalized_sme = sme_id.strip()
        unique_scopes = list(dict.fromkeys(scopes))
        if not unique_scopes:
            raise ValueError("Danh sách scopes không được để trống.")

        record = ConsentRecord(
            consent_id=f"CNS-{normalized_sme}-{uuid4().hex.upper()}",
            sme_id=normalized_sme,
            scopes=unique_scopes,
            granted_by=redact_text_for_log(granted_by.strip()),
            channel=redact_text_for_log(channel.strip()),
            granted_at_utc=datetime.now(UTC).isoformat(),
            revoked=False,
            note=redact_text_for_log(note.strip()),
        )
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO consent_records(consent_id, sme_id, payload) VALUES (?, ?, ?)",
                (record.consent_id, normalized_sme, record.model_dump_json()),
            )
        return record

    def get_active_consent(self, sme_id: str, scope: ConsentScope) -> ConsentRecord | None:
        """Return the latest non-revoked consent for sme_id covering the scope."""
        return next(
            (
                record
                for record in reversed(self.list_consents(sme_id))
                if not record.revoked and scope in record.scopes
            ),
            None,
        )

    def has_consent(self, sme_id: str, scope: ConsentScope) -> bool:
        """Return True iff sme_id has an active consent for the given scope."""
        return self.get_active_consent(sme_id, scope) is not None

    def list_consents(self, sme_id: str) -> list[ConsentRecord]:
        """Return all consent records belonging strictly to sme_id."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload, revoked_at_utc FROM consent_records WHERE sme_id = ? ORDER BY seq",
                (sme_id.strip(),),
            ).fetchall()
        return [
            ConsentRecord.model_validate_json(payload).model_copy(
                update={"revoked": revoked is not None}
            )
            for payload, revoked in rows
        ]

    def revoke_consent(self, sme_id: str, consent_id: str) -> bool:
        """Revoke an existing consent record owned by sme_id."""
        with self._lock, self._conn:
            updated = self._conn.execute(
                "UPDATE consent_records SET revoked_at_utc = COALESCE(revoked_at_utc, ?) "
                "WHERE sme_id = ? AND consent_id = ?",
                (datetime.now(UTC).isoformat(), sme_id.strip(), consent_id),
            )
            return updated.rowcount > 0

    def revoke_all(self, sme_id: str) -> int:
        """Revoke every active scope for this case in one transaction."""
        with self._lock, self._conn:
            updated = self._conn.execute(
                "UPDATE consent_records SET revoked_at_utc = ? "
                "WHERE sme_id = ? AND revoked_at_utc IS NULL",
                (datetime.now(UTC).isoformat(), sme_id.strip()),
            )
            return updated.rowcount

    def clear(self) -> None:
        """Reset all stored consent records (for tests)."""
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM consent_records")


def collect_consent_ids(
    store: ConsentStore, sme_id: str, scopes: tuple[ConsentScope, ...]
) -> list[str]:
    """Verify given scopes and return the active records for exactly one case."""
    records = [record for record in reversed(store.list_consents(sme_id)) if not record.revoked]
    ids: list[str] = []
    for scope in scopes:
        record = next((record for record in records if scope in record.scopes), None)
        if record is None:
            raise ConsentRequiredError(sme_id, scope)
        if record.consent_id not in ids:
            ids.append(record.consent_id)
    return ids


def require_consents(store: ConsentStore, sme_id: str, scopes: tuple[ConsentScope, ...]) -> None:
    collect_consent_ids(store, sme_id, scopes)
