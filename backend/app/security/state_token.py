"""Signed, compact state tokens for stateless (serverless) deployments.

Vercel/serverless instances each have their own ``/tmp`` app database, so a consent
or review session recorded on one instance is invisible to the next instance that
serves the browser. The server therefore hands the browser an HMAC-signed token that
carries the minimum state needed to rebuild the record on any instance.

The token is ``<base64url(zlib(json))>.<base64url(hmac_sha256)>``. It is integrity
protected (not encrypted), so it must never carry PII: consent tokens hold only IDs,
scopes and timestamps; review tokens hold IDs, masked RM notes and overrides.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import time
import zlib
from typing import Any

logger = logging.getLogger(__name__)

_DEV_SECRET = "h4b-sandbox-dev-secret-change-me"
_MAX_INFLATED_BYTES = 256 * 1024
_warned = False


class InvalidStateToken(ValueError):
    """Raised when a token is malformed, tampered with, expired or of another kind."""


def _secret() -> bytes:
    global _warned
    secret = os.environ.get("H4B_STATE_SECRET", "").strip()
    if not secret:
        if not _warned:
            logger.warning(
                "H4B_STATE_SECRET chưa được cấu hình; dùng khóa sandbox mặc định. "
                "Thiết lập biến này trên môi trường deploy."
            )
            _warned = True
        secret = _DEV_SECRET
    return secret.encode("utf-8")


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign_state(kind: str, data: dict[str, Any], ttl_seconds: int | None = None) -> str:
    """Return a signed token of ``kind`` wrapping ``data`` (optionally expiring)."""
    body: dict[str, Any] = {"k": kind, "d": data, "iat": int(time.time())}
    if ttl_seconds:
        body["exp"] = body["iat"] + int(ttl_seconds)
    raw = zlib.compress(
        json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9
    )
    payload = _b64e(raw)
    sig = _b64e(hmac.new(_secret(), payload.encode("ascii"), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def verify_state(token: str, kind: str) -> dict[str, Any]:
    """Verify signature, kind and expiry; return the wrapped data."""
    try:
        payload, sig = token.strip().split(".", 1)
        expected = _b64e(hmac.new(_secret(), payload.encode("ascii"), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            raise InvalidStateToken("Chữ ký token không hợp lệ.")
        inflater = zlib.decompressobj()
        raw = inflater.decompress(_b64d(payload), _MAX_INFLATED_BYTES)
        if inflater.unconsumed_tail:
            raise InvalidStateToken("Token vượt kích thước cho phép.")
        body = json.loads(raw.decode("utf-8"))
    except InvalidStateToken:
        raise
    except Exception as exc:  # noqa: BLE001 - any decoding failure is an invalid token
        raise InvalidStateToken("Token không đúng định dạng.") from exc
    if body.get("k") != kind:
        raise InvalidStateToken("Token không đúng loại.")
    exp = body.get("exp")
    if exp is not None and int(exp) < int(time.time()):
        raise InvalidStateToken("Token đã hết hạn.")
    data = body.get("d")
    if not isinstance(data, dict):
        raise InvalidStateToken("Token không có dữ liệu.")
    return data
