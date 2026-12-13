"""Public tunnel identifiers and console input normalization; no authentication."""

from __future__ import annotations

import hashlib
import re
from urllib.parse import urlsplit


def _binding(pairing):
    relay, device_id = pairing
    return hashlib.sha256(f"{relay}\n{device_id}".encode()).hexdigest()


def connection_options(home, pairing):
    """Non-secret preferences tied to one pairing. Never evidence of authorization."""
    from .owner_command import CommandError, read_object

    if pairing:
        try:
            value = read_object(home / "state/setup-connection.json", 512)
            if (
                value.get("schema") == 1
                and value.get("binding") == _binding(pairing)
                and set(value) == {"schema", "binding", "fleet", "reconnect"}
                and type(value["fleet"]) is bool
                and (value["reconnect"] is None or type(value["reconnect"]) is bool)
            ):
                return value
        except (OSError, ValueError, CommandError):
            pass
    return {}


def remember_route(home, pairing, fleet, *, reconnect=None):
    from .host_client import atomic_json
    from .onboarding import paired_cloud

    if paired_cloud(home) != pairing:
        raise ValueError("Device pairing changed during setup")
    current = connection_options(home, pairing)
    value = {
        "schema": 1,
        "binding": _binding(pairing),
        "fleet": fleet,
        "reconnect": current.get("reconnect") if reconnect is None else reconnect,
    }
    if current != value:
        path = home / "state/setup-connection.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(path, value)


def cloud_mcp_url(home):
    """Build the one public UDB endpoint from validated, non-secret pairing."""
    from .cloud_agent import load_pairing

    relay, device_id, _ = load_pairing(home)
    if connection_options(home, (relay, device_id)).get("fleet"):
        return f"{relay.rstrip('/')}/v1/account/mcp"
    return f"{relay.rstrip('/')}/v1/devices/{device_id}/mcp"


_TUNNEL_ID = re.compile(r"tunnel_(?:[a-z0-9]{4}_)?[a-z0-9]{32}")


def is_tunnel_id(value):
    return isinstance(value, str) and _TUNNEL_ID.fullmatch(value) is not None


def normalize_tunnel_id(value):
    """Accept an ID or the official MCP URL, preserving namespace aliases."""
    if not isinstance(value, str) or len(value) > 512:
        raise ValueError("Invalid tunnel ID or MCP URL.")
    text = value.strip()
    if is_tunnel_id(text):
        return text
    try:
        url = urlsplit(text)
        if (
            url.scheme == "https"
            and url.hostname == "api.openai.com"
            and url.port in (None, 443)
            and not url.username
            and not url.password
            and not url.query
            and not url.fragment
        ):
            match = re.fullmatch(r"/v1/mcp/([^/]+)/?", url.path)
            if match and is_tunnel_id(match[1]):
                return match[1]
    except ValueError:
        pass
    # Never put pasted values in an exception: an owner may paste a key by mistake.
    raise ValueError(
        "Invalid tunnel ID or MCP URL. Paste the full tunnel_ ID or its "
        "https://api.openai.com/v1/mcp/... URL."
    )
