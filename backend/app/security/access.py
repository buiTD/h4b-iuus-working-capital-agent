"""Server-side identities and case assignments for the RM workspace."""

from __future__ import annotations

import hashlib
import os
import secrets
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field

from app.runtime_db import RuntimeStore, application_database_location

Role = Literal["rm", "reviewer", "admin"]
DEMO_CASES = ("SME0009", "SME1091", "SME0007", "SME1305", "SME1339")
SCHEMA = """
CREATE TABLE IF NOT EXISTS workspace_users (
    username TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('rm', 'reviewer', 'admin'))
);
CREATE TABLE IF NOT EXISTS workspace_logins (
    token_hash TEXT PRIMARY KEY,
    username TEXT NOT NULL REFERENCES workspace_users(username),
    expires_at BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS workspace_assignments (
    username TEXT NOT NULL REFERENCES workspace_users(username),
    sme_id TEXT NOT NULL,
    PRIMARY KEY (username, sme_id)
);
"""


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=1, max_length=128)


class Assignment(BaseModel):
    username: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    sme_id: str = Field(pattern=r"^SME[0-9A-Z_]{1,26}$")


@dataclass(frozen=True)
class Identity:
    username: str
    role: Role


def _password_hash(password: str, salt: bytes) -> str:
    value = hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024**2)
    return value.hex()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class AccessStore:
    def __init__(self, location: str) -> None:
        self._db = RuntimeStore(location, SCHEMA)

    def create_user(self, credentials: Credentials, role: Role) -> bool:
        salt = secrets.token_bytes(16)
        digest = salt.hex() + "." + _password_hash(credentials.password, salt)
        with self._db.transaction() as conn:
            return bool(
                conn.execute(
                    "INSERT INTO workspace_users VALUES (?, ?, ?) ON CONFLICT(username) DO NOTHING",
                    (credentials.username.lower(), digest, role),
                ).rowcount
            )

    def login(self, credentials: Credentials) -> str | None:
        username = credentials.username.lower()
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT password_hash FROM workspace_users WHERE username = ?", (username,)
            ).fetchone()
        salt, expected = row[0].split(".") if row else ("00" * 16, "0" * 128)
        candidate = _password_hash(credentials.password, bytes.fromhex(salt))
        if row is None or not secrets.compare_digest(expected, candidate):
            return None
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM workspace_logins WHERE expires_at <= ?", (now,))
            conn.execute(
                "INSERT INTO workspace_logins VALUES (?, ?, ?)",
                (_token_hash(token), username, now + 8 * 3600),
            )
        return token

    def identify(self, token: str) -> Identity | None:
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT u.username, u.role FROM workspace_logins a "
                "JOIN workspace_users u ON u.username = a.username "
                "WHERE a.token_hash = ? AND a.expires_at > ?",
                (_token_hash(token), int(time.time())),
            ).fetchone()
        return Identity(*row) if row else None

    def logout(self, token: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM workspace_logins WHERE token_hash = ?", (_token_hash(token),))

    def cases(self, username: str) -> list[str]:
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT sme_id FROM workspace_assignments WHERE username = ? ORDER BY sme_id",
                (username,),
            ).fetchall()
        return [row[0] for row in rows]

    def assign(self, assignment: Assignment) -> bool:
        username = assignment.username.lower()
        with self._db.transaction() as conn:
            if not conn.execute(
                "SELECT 1 FROM workspace_users WHERE username = ? AND role IN ('rm', 'reviewer')",
                (username,),
            ).fetchone():
                return False
            conn.execute(
                "INSERT INTO workspace_assignments VALUES (?, ?) "
                "ON CONFLICT(username, sme_id) DO NOTHING",
                (username, assignment.sme_id),
            )
            return True


@lru_cache(maxsize=8)
def _access_store(location: str) -> AccessStore:
    return AccessStore(location)


def access_store() -> AccessStore:
    return _access_store(application_database_location())


def auth_required() -> bool:
    return os.getenv("H4B_AUTH_MODE", "sandbox").strip().lower() != "sandbox"


def bearer_token(request: Request) -> str:
    prefix, _, token = request.headers.get("Authorization", "").partition(" ")
    return token if prefix.lower() == "bearer" and 32 <= len(token) <= 128 else ""


def require_identity(request: Request) -> None:
    if not auth_required() or request.url.path in {"/health", "/api/v1/auth/config"}:
        return
    if request.method == "POST" and request.url.path == "/api/v1/auth/session":
        return
    token = bearer_token(request)
    identity = access_store().identify(token) if token else None
    if identity is None:
        raise HTTPException(401, "Vui lòng đăng nhập lại.", headers={"WWW-Authenticate": "Bearer"})
    request.state.identity = identity
    if "session_id" in request.path_params and not request.query_params.get("sme_id", "").strip():
        raise HTTPException(422, "Cần mã hồ sơ để đối chiếu quyền của phiên tư vấn.")
    for role_scope in request.path_params.get("sme_id"), request.query_params.get("sme_id"):
        if role_scope:
            require_case_access(request, role_scope.strip())


def require_case_access(request: Request, sme_id: str) -> None:
    identity: Identity | None = getattr(request.state, "identity", None)
    if identity and (
        identity.role == "admin" or sme_id not in access_store().cases(identity.username)
    ):
        raise HTTPException(403, "Hồ sơ chưa được phân công cho tài khoản này.")


def action_actor(request: Request, submitted_actor: str, role: Role) -> str:
    identity: Identity | None = getattr(request.state, "identity", None)
    if identity is None:
        return submitted_actor
    if identity.role != role:
        raise HTTPException(403, "Vai trò của bạn chưa được cấp quyền thực hiện thao tác này.")
    return identity.username


def assigned_cases(request: Request) -> list[str]:
    identity: Identity | None = getattr(request.state, "identity", None)
    return access_store().cases(identity.username) if identity else list(DEMO_CASES)
