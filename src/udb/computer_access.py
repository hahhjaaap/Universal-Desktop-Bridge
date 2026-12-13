"""Optional current-user computer access, issued only after attended local confirmation.

No MCP tool exposes the setter. Broad command execution is NOT a sandbox and
cannot preserve a promise that arbitrary commands cannot access protected data.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
import uuid

from .core import PolicyError, reject_links

NAME = "computer-access.dpapi"
ENTROPY = b"UDB/current-user-computer-access/v1"
CAPABILITIES = ("files", "execute", "desktop")
DEFAULT_TTL_SECONDS = 8 * 60 * 60
MAX_TTL_SECONDS = 24 * 60 * 60
MAX_CLOCK_SKEW_SECONDS = 5 * 60
_EXPIRED = (
    "Computer access expired. The owner must run udb --access computer locally. "
    "AI cannot grant permission."
)
_ACTIVATE = "Run udb --access computer in your own local terminal; no MCP tool can grant this access."


def identity():
    import win32api
    import win32con
    import win32security

    token = win32security.OpenProcessToken(
        win32api.GetCurrentProcess(), win32con.TOKEN_QUERY
    )
    try:
        return win32security.ConvertSidToStringSid(
            win32security.GetTokenInformation(token, win32security.TokenUser)[0]
        )
    finally:
        token.Close()


def _grant_state(agent, unprotect=None, sid=None):
    try:
        path = agent.state / NAME
        reject_links(path)
        with path.open("rb") as stream:
            blob = stream.read(16385)
        if len(blob) > 16384:
            return None, 0
        if unprotect is None:
            import win32crypt

            def default_unprotect(blob: bytes) -> bytes:
                return win32crypt.CryptUnprotectData(blob, ENTROPY, None, None, 1)[1]

            unprotect = default_unprotect
        data = json.loads(unprotect(blob))
        # Perpetual legacy receipts are invalid until the owner consents again.
        issued = data.get("issued") if isinstance(data, dict) else None
        expires_at = data.get("expires_at") if isinstance(data, dict) else None
        now = time.time()
        if (
            type(issued) not in (int, float)
            or type(expires_at) not in (int, float)
            or not math.isfinite(issued)
            or not math.isfinite(expires_at)
            or issued > now + MAX_CLOCK_SKEW_SECONDS
            or not 0 < expires_at - issued <= MAX_TTL_SECONDS
        ):
            return None, 0
        if (
            not isinstance(data, dict)
            or data.get("policy") != 1
            or data.get("home") != str(agent.home.resolve())
            or data.get("sid") != (identity() if sid is None else sid)
            or data.get("capabilities") != list(CAPABILITIES)
            or not isinstance(data.get("id"), str)
            or len(data["id"]) != 32
            or data.get("acknowledged_unsandboxed") is not True
        ):
            return None, 0
        return data, max(0, math.ceil(expires_at - now))
    except Exception:
        # Never echo DPAPI payloads, OS credential exceptions or identity details.
        return None, 0


def load(agent, unprotect=None, sid=None):
    record, remaining = _grant_state(agent, unprotect, sid)
    return record if remaining else None


def summary(agent):
    record, remaining = _grant_state(agent)
    enabled = remaining > 0
    return dict(
        enabled=enabled,
        capabilities=list(CAPABILITIES) if enabled else [],
        scope="current_windows_user" if enabled else "disabled",
        elevated_by_udb=False,
        sandboxed=False,
        activation=_EXPIRED if record and not enabled else _ACTIVATE,
        **(
            {"expires_at": record["expires_at"], "remaining_seconds": remaining}
            if enabled
            else {}
        ),
    )


def require(agent):
    record, remaining = _grant_state(agent)
    if remaining:
        return record["id"]
    if record:
        raise PolicyError(_EXPIRED)
    raise PolicyError(
        "Computer access is disabled. The owner must run udb --access computer locally. AI cannot grant permission."
    )


def enable_local(
    agent, input_stream=None, output_stream=None, *, ttl_seconds=DEFAULT_TTL_SECONDS
):
    if type(ttl_seconds) is not int or not 0 < ttl_seconds <= MAX_TTL_SECONDS:
        raise PolicyError("Computer access duration must be 1 to 86400 seconds.")
    incoming = sys.stdin if input_stream is None else input_stream
    outgoing = sys.stdout if output_stream is None else output_stream
    # Never turn redirected stdin into a console read. PowerShell may pipe only
    # stdout in an attended terminal; that case may reopen console OUTPUT only.
    if not incoming or not incoming.isatty():
        raise PolicyError(
            "Computer access requires an attended Windows terminal, never redirected input or an MCP request."
        )
    if (
        os.name == "nt"
        and input_stream is None
        and output_stream is None
        and (not outgoing or not outgoing.isatty())
    ):
        try:
            with open("CONOUT$", "w", encoding="utf-8") as console_out:
                return enable_local(
                    agent, incoming, console_out, ttl_seconds=ttl_seconds
                )
        except OSError:
            raise PolicyError(
                "Computer access requires your own attended Windows console; no console was available."
            ) from None
    if (
        os.name != "nt"
        or not incoming
        or not outgoing
        or not incoming.isatty()
        or not outgoing.isatty()
    ):
        raise PolicyError(
            "Computer access requires an attended Windows terminal, never redirected input or an MCP request."
        )
    renewing = load(agent) is not None
    outgoing.write(
        ("Renew" if renewing else "Enable")
        + " UDB computer access for this Windows account?\n"
        "This permits file changes, program/shell execution, screenshots and real mouse/keyboard input.\n"
        "Commands are not sandboxed and can access data your account can access, including protected folders.\n"
        "Windows/UAC restrictions remain. Revoke later with: udb revoke-access\n"
        f"This access expires after {ttl_seconds / 3600:g} hours (maximum 24).\n"
        "Type ALLOW COMPUTER to confirm, or press Enter to cancel: "
    )
    outgoing.flush()
    if incoming.readline().strip() != "ALLOW COMPUTER":
        raise PolicyError(
            "Computer access was not renewed."
            if renewing
            else "Computer access was not enabled."
        )
    return _issue(agent, ttl_seconds)


def _issue(agent, ttl_seconds):
    """Write the same expiring, user-bound receipt for either local confirmation."""
    import win32crypt

    if type(ttl_seconds) is not int or not 0 < ttl_seconds <= MAX_TTL_SECONDS:
        raise PolicyError("Computer access duration must be 1 to 86400 seconds.")
    issued = time.time()
    record = dict(
        policy=1,
        id=uuid.uuid4().hex,
        home=str(agent.home.resolve()),
        sid=identity(),
        issued=issued,
        expires_at=issued + ttl_seconds,
        capabilities=list(CAPABILITIES),
        acknowledged_unsandboxed=True,
    )
    blob = win32crypt.CryptProtectData(
        json.dumps(record).encode(), "UDB owner computer access", ENTROPY, None, None, 1
    )
    target = agent.state / NAME
    reject_links(target)
    tmp = target.with_name(target.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with tmp.open("xb") as stream:
            stream.write(blob)
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)
    agent.audit("computer_access_enabled_locally", {"scope": "current_windows_user"})
    return summary(agent)


def revoke_local(agent):
    path = agent.state / NAME
    reject_links(path)
    path.unlink(missing_ok=True)
    agent.audit("computer_access_revoked_locally", {})
    return dict(enabled=False)
