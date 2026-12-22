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
CREATE INDEX IF NOT EXISTS workspace_logins_expiry ON workspace_logins(expires_at);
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


class AssignedAccount(BaseModel):
    username: str
    role: Literal["rm", "reviewer"]
    cases: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class Identity:
    username: str
    role: Role
    cases: tuple[str, ...]


class WorkspaceIdentityOut(BaseModel):
    username: str
    role: Role | Literal["sandbox"]
    cases: list[str]
    workspace_storage: Literal["shared", "temporary", "local"]


class WorkspaceLoginOut(BaseModel):
    token: str
    identity: WorkspaceIdentityOut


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

    def login(self, credentials: Credentials) -> tuple[str, Identity] | None:
        username = credentials.username.lower()
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT password_hash, role FROM workspace_users WHERE username = ?", (username,)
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
            cases = conn.execute(
                "SELECT sme_id FROM workspace_assignments WHERE username = ? ORDER BY sme_id",
                (username,),
            ).fetchall()
        return token, Identity(username, row[1], tuple(case[0] for case in cases))

    def identify(self, token: str) -> Identity | None:
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT u.username, u.role, c.sme_id FROM workspace_logins a "
                "JOIN workspace_users u ON u.username = a.username "
                "LEFT JOIN workspace_assignments c ON c.username = u.username "
                "WHERE a.token_hash = ? AND a.expires_at > ? ORDER BY c.sme_id",
                (_token_hash(token), int(time.time())),
            ).fetchall()
        if not rows:
            return None
        return Identity(rows[0][0], rows[0][1], tuple(row[2] for row in rows if row[2]))

    def logout(self, token: str) -> bool:
        with self._db.transaction() as conn:
            return bool(
                conn.execute(
                    "DELETE FROM workspace_logins WHERE token_hash = ? AND expires_at > ?",
                    (_token_hash(token), int(time.time())),
                ).rowcount
            )

    def assignments(self) -> list[AssignedAccount]:
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT u.username, u.role, a.sme_id FROM workspace_users u "
                "LEFT JOIN workspace_assignments a ON a.username = u.username "
                "WHERE u.role IN ('rm', 'reviewer') ORDER BY u.username, a.sme_id"
            ).fetchall()
        users: dict[str, AssignedAccount] = {}
        for username, role, sme_id in rows:
            if username not in users:
                users[username] = AssignedAccount(username=username, role=role)
            if sme_id:
                users[username].cases.append(sme_id)
        return list(users.values())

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


def sign_in_required() -> HTTPException:
    return HTTPException(401, "Vui lòng đăng nhập lại.", headers={"WWW-Authenticate": "Bearer"})


def require_identity(request: Request) -> None:
    if not auth_required() or request.url.path in {"/health", "/api/v1/auth/config"}:
        return
    if request.method in {"POST", "DELETE"} and request.url.path == "/api/v1/auth/session":
        return
    token = bearer_token(request)
    identity = access_store().identify(token) if token else None
    if identity is None:
        raise sign_in_required()
    request.state.identity = identity
    if "session_id" in request.path_params and not request.query_params.get("sme_id", "").strip():
        raise HTTPException(422, "Cần mã hồ sơ để đối chiếu quyền của phiên tư vấn.")
    for role_scope in request.path_params.get("sme_id"), request.query_params.get("sme_id"):
        if role_scope:
            require_case_access(request, role_scope.strip())


def require_case_access(request: Request, sme_id: str) -> None:
    identity: Identity | None = getattr(request.state, "identity", None)
    if identity and (identity.role == "admin" or sme_id not in identity.cases):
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
    return list(identity.cases if identity else DEMO_CASES)
