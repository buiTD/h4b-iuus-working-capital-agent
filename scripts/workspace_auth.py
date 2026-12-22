"""Optional role authentication for the advisory verification scripts."""

from __future__ import annotations

import os
from contextlib import contextmanager

import httpx


@contextmanager
def workspace_headers(client: httpx.Client, *roles: str):
    config = client.get("/api/v1/auth/config")
    config.raise_for_status()
    headers: dict[str, dict[str, str]] = {role: {} for role in roles}
    if not config.json()["login_required"]:
        yield headers
        return

    try:
        for role in roles:
            prefix = f"H4B_E2E_{role.upper()}"
            username = os.getenv(f"{prefix}_USERNAME")
            password = os.getenv(f"{prefix}_PASSWORD")
            if not username or not password:
                raise RuntimeError(f"Set {prefix}_USERNAME and {prefix}_PASSWORD for this test.")
            reply = client.post(
                "/api/v1/auth/session", json={"username": username, "password": password}
            )
            if reply.status_code != 200:
                raise RuntimeError(
                    f"Workspace sign-in for {role} returned HTTP {reply.status_code}."
                )
            session = reply.json()
            headers[role] = {"Authorization": f"Bearer {session['token']}"}
            if session["identity"]["role"] != role:
                raise RuntimeError(f"Test account must have the {role} workspace role.")
        yield headers
    finally:
        for auth in headers.values():
            if auth:
                try:
                    client.delete("/api/v1/auth/session", headers=auth)
                except httpx.HTTPError:
                    pass  # Preserve any verification failure if the test server has stopped.
