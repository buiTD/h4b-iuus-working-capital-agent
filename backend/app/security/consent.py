"""Customer data & CIC consent tracking isolated per sme_id."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from app.runtime_db import RuntimeStore, shared_database
from app.security.pii import redact_text_for_log
from app.security.state_token import InvalidStateToken, sign_state, verify_state

ConsentScope = Literal["cic", "core_banking", "e_invoice"]
ALL_CONSENT_SCOPES: tuple[ConsentScope, ...] = ("cic", "core_banking", "e_invoice")

CONSENT_TOKEN_HEADER = "X-H4B-Consent"
CONSENT_TOKEN_KIND = "consent"
CONSENT_TOKEN_TTL_SECONDS = 12 * 60 * 60
MAX_PRESENTED_TOKENS = 8

# Consent tokens presented with the current HTTP request (see ``presented_consents``).
_presented: ContextVar[tuple[ConsentRecord, ...]] = ContextVar("h4b_presented_consents", default=())


def consent_mode() -> str:
    """``store``: app DB is authoritative (single process, default).

    ``token``: only consents presented as signed tokens count; the app DB keeps the
    audit copy and revocation tombstones. Used on serverless deployments where each
    instance has its own ``/tmp`` database.
    """
    mode = os.environ.get("H4B_CONSENT_MODE", "store").strip().lower()
    restricted = os.getenv("H4B_AUTH_MODE", "sandbox").strip().lower() != "sandbox"
    return "token" if mode == "token" and not shared_database() and not restricted else "store"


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


class ConsentGrantOut(ConsentRecord):
    """Consent record plus the signed token the client sends back on later requests."""

    consent_token: str
    consent_token_expires_in: int = CONSENT_TOKEN_TTL_SECONDS
    consent_token_header: str = CONSENT_TOKEN_HEADER


def issue_consent_token(record: ConsentRecord) -> str:
    """Sign the PII-free consent record so any instance can verify it."""
    return sign_state(
        CONSENT_TOKEN_KIND,
        {
            "id": record.consent_id,
            "sme": record.sme_id,
            "sc": list(record.scopes),
            "by": record.granted_by,
            "ch": record.channel,
            "at": record.granted_at_utc,
        },
        ttl_seconds=CONSENT_TOKEN_TTL_SECONDS,
    )


def parse_consent_tokens(header_value: str | None) -> tuple[ConsentRecord, ...]:
    """Parse a comma-separated header of consent tokens; invalid tokens are ignored."""
    if not header_value:
        return ()
    records: list[ConsentRecord] = []
    for raw in header_value.split(",")[:MAX_PRESENTED_TOKENS]:
        if not raw.strip():
            continue
        try:
            data = verify_state(raw, CONSENT_TOKEN_KIND)
            scopes = [scope for scope in data.get("sc", []) if scope in ALL_CONSENT_SCOPES]
            if not scopes:
                continue
            records.append(
                ConsentRecord(
                    consent_id=str(data["id"]),
                    sme_id=str(data["sme"]).strip(),
                    scopes=scopes,
                    granted_by=str(data.get("by", "")),
                    channel=str(data.get("ch", "token")),
                    granted_at_utc=str(data.get("at", "")),
                )
            )
        except (InvalidStateToken, KeyError, ValueError):
            continue
    return tuple(records)


@contextmanager
def presented_consents(records: tuple[ConsentRecord, ...]) -> Iterator[None]:
    """Bind consent tokens presented with the current request."""
    reset = _presented.set(records)
    try:
        yield
    finally:
        _presented.reset(reset)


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
        self._db = RuntimeStore(
            db_path,
            """
            CREATE TABLE IF NOT EXISTS consent_records (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                consent_id TEXT NOT NULL UNIQUE,
                sme_id TEXT NOT NULL,
                payload TEXT NOT NULL,
                revoked_at_utc TEXT
            );
            CREATE INDEX IF NOT EXISTS consent_records_sme_seq
                ON consent_records(sme_id, seq);
        """,
        )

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
        with self._db.transaction() as conn:
            conn.execute(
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
        normalized = sme_id.strip()
        return self.consents_for([normalized])[normalized]

    def consents_for(self, sme_ids: list[str]) -> dict[str, list[ConsentRecord]]:
        """Read a page of cases together while preserving each case's consent history."""
        records: dict[str, list[ConsentRecord]] = {sme_id: [] for sme_id in sme_ids}
        if not records:
            return records
        parameters = ", ".join("?" for _ in records)
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT sme_id, payload, revoked_at_utc FROM consent_records "
                f"WHERE sme_id IN ({parameters}) ORDER BY seq",
                tuple(records),
            ).fetchall()
        for sme_id, payload, revoked in rows:
            records[sme_id].append(
                ConsentRecord.model_validate_json(payload).model_copy(
                    update={"revoked": revoked is not None}
                )
            )
        if shared_database(self._db.location):
            return records
        return {sme_id: self._merge_presented(sme_id, local) for sme_id, local in records.items()}

    @staticmethod
    def _merge_presented(normalized: str, local: list[ConsentRecord]) -> list[ConsentRecord]:
        known = {record.consent_id: record for record in local}
        token_mode = consent_mode() == "token"
        merged = [record for record in local if record.revoked or not token_mode]
        for record in _presented.get():
            if record.sme_id != normalized:
                continue
            existing = known.get(record.consent_id)
            if existing is not None and existing.revoked:
                continue  # tombstone already listed; revocation always wins
            if existing is not None and not token_mode:
                continue  # already listed from the app DB
            merged.append(record)
        merged.sort(key=lambda record: record.granted_at_utc)
        return merged

    def _tombstone_presented(self, sme_id: str, consent_id: str | None = None) -> int:
        """Persist revocation for tokens presented with this request (cross-instance)."""
        now = datetime.now(UTC).isoformat()
        count = 0
        if shared_database(self._db.location):
            return 0
        with self._db.transaction() as conn:
            for record in _presented.get():
                if record.sme_id != sme_id or (consent_id and record.consent_id != consent_id):
                    continue
                inserted = conn.execute(
                    "INSERT INTO consent_records"
                    "(consent_id, sme_id, payload, revoked_at_utc) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(consent_id) DO NOTHING",
                    (record.consent_id, sme_id, record.model_dump_json(), now),
                )
                count += inserted.rowcount
        return count

    def revoke_consent(self, sme_id: str, consent_id: str) -> bool:
        """Revoke an existing consent record owned by sme_id."""
        if self._tombstone_presented(sme_id.strip(), consent_id):
            return True
        with self._db.transaction() as conn:
            updated = conn.execute(
                "UPDATE consent_records SET revoked_at_utc = COALESCE(revoked_at_utc, ?) "
                "WHERE sme_id = ? AND consent_id = ?",
                (datetime.now(UTC).isoformat(), sme_id.strip(), consent_id),
            )
            return updated.rowcount > 0

    def revoke_all(self, sme_id: str) -> int:
        """Revoke every active scope for this case (local rows and presented tokens)."""
        tombstoned = self._tombstone_presented(sme_id.strip())
        with self._db.transaction() as conn:
            updated = conn.execute(
                "UPDATE consent_records SET revoked_at_utc = ? "
                "WHERE sme_id = ? AND revoked_at_utc IS NULL",
                (datetime.now(UTC).isoformat(), sme_id.strip()),
            )
            return updated.rowcount + tombstoned

    def clear(self) -> None:
        """Reset all stored consent records (for tests)."""
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM consent_records")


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
