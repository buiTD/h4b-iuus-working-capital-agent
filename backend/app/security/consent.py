"""Customer data & CIC consent tracking isolated per sme_id."""

from __future__ import annotations

from datetime import UTC, datetime
from threading import Lock
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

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
    """Thread-safe in-memory consent store strictly partitioned by sme_id."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._records_by_sme: dict[str, list[ConsentRecord]] = {}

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
            consent_id=f"CNS-{normalized_sme}-{uuid4().hex[:8].upper()}",
            sme_id=normalized_sme,
            scopes=unique_scopes,
            granted_by=granted_by.strip(),
            channel=channel.strip(),
            granted_at_utc=datetime.now(UTC).isoformat(),
            revoked=False,
            note=note.strip(),
        )
        with self._lock:
            self._records_by_sme.setdefault(normalized_sme, []).append(record)
        return record

    def get_active_consent(self, sme_id: str, scope: ConsentScope) -> ConsentRecord | None:
        """Return the latest non-revoked consent for sme_id covering the scope."""
        normalized_sme = sme_id.strip()
        with self._lock:
            records = self._records_by_sme.get(normalized_sme, [])
            for record in reversed(records):
                if not record.revoked and scope in record.scopes:
                    return record
        return None

    def has_consent(self, sme_id: str, scope: ConsentScope) -> bool:
        """Return True iff sme_id has an active consent for the given scope."""
        return self.get_active_consent(sme_id, scope) is not None

    def list_consents(self, sme_id: str) -> list[ConsentRecord]:
        """Return all consent records belonging strictly to sme_id."""
        normalized_sme = sme_id.strip()
        with self._lock:
            return list(self._records_by_sme.get(normalized_sme, []))

    def revoke_consent(self, sme_id: str, consent_id: str) -> bool:
        """Revoke an existing consent record owned by sme_id."""
        normalized_sme = sme_id.strip()
        with self._lock:
            records = self._records_by_sme.get(normalized_sme, [])
            for idx, record in enumerate(records):
                if record.consent_id == consent_id:
                    records[idx] = record.model_copy(update={"revoked": True})
                    return True
        return False

    def clear(self) -> None:
        """Reset all stored consent records (for tests)."""
        with self._lock:
            self._records_by_sme.clear()
