"""Resumable v2 private enrollment; all recovery secrets stay in Credential Manager."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
import uuid
from urllib.request import build_opener

from . import cloud_secrets, credentials
from .cloud_pair import NoRedirect, validate_origin
from .config import checked
from .onboarding import paired_cloud
from .private_enrollment import (
    FLEET_TEST_RELAY,
    PRIVATE_RELAY,
    _request_json,
    setup_relay,
)


class EnrollmentError(ValueError):
    pass


def missing_credential(error):
    return (
        isinstance(error, FileNotFoundError)
        or getattr(error, "winerror", None) == 1168
        or bool(error.args and error.args[0] == 1168)
    )


class PendingStore:
    def __init__(self, home):
        identity = str(checked(home)).casefold()
        self.target = (
            "UniversalDesktopBridge/Enrollment/"
            + hashlib.sha256(identity.encode()).hexdigest()
        )

    def load(self):
        try:
            encoded = credentials.load_key(target=self.target)
        except Exception as error:
            if missing_credential(error):
                return None
            raise
        try:
            value = json.loads(base64.urlsafe_b64decode(encoded).decode("ascii"))
            if (
                not isinstance(value, dict)
                or set(value) != {"id", "proof", "token", "relay"}
                or value["relay"] not in (PRIVATE_RELAY, FLEET_TEST_RELAY)
                or len(value["proof"]) != 64
                or any(c not in "0123456789abcdef" for c in value["proof"])
            ):
                raise EnrollmentError()
            validate_origin(value["relay"], value["id"])
            cloud_secrets.validate_token(value["token"])
            return value
        except (ValueError, TypeError, KeyError, UnicodeError):
            raise EnrollmentError(
                "Saved enrollment recovery is invalid; owner repair required"
            ) from None

    def save_new(self, value):
        if self.load() is not None:
            raise EnrollmentError("An enrollment is already pending; resume it instead")
        encoded = base64.urlsafe_b64encode(
            json.dumps(value, separators=(",", ":")).encode("ascii")
        ).decode("ascii")
        credentials.save_key(encoded, target=self.target)


def commit_pairing(home, pending):
    """Never replace or delete an existing device credential or pairing file."""
    home = checked(home)
    pair = home / "cloud-pairing.json"
    if pair.exists():
        if paired_cloud(home) != (pending["relay"], pending["id"]):
            raise EnrollmentError("Existing pairing differs; refusing to overwrite")
    try:
        if (
            not cloud_secrets.on_windows()
            and not cloud_secrets.token_file(home).exists()
        ):
            existing = None
        else:
            existing = cloud_secrets.load_device_token(home, pending["id"])
    except Exception as error:
        if not missing_credential(error):
            raise
        existing = None
    if existing is not None and existing != pending["token"]:
        raise EnrollmentError(
            "Existing device credential differs; owner repair required"
        )
    if existing is None:
        cloud_secrets.save_device_token(home, pending["id"], pending["token"])
    if pair.exists():
        return
    home.mkdir(parents=True, exist_ok=True)
    temporary = checked(home / (".pairing-" + uuid.uuid4().hex + ".tmp"))
    try:
        with temporary.open("x", encoding="ascii") as stream:
            json.dump({"relay": pending["relay"], "device_id": pending["id"]}, stream)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        # Atomic no-replace publication on Windows and Linux. Recovery retains
        # the same credential even if publication fails or the process dies.
        os.link(temporary, pair)
    finally:
        temporary.unlink(missing_ok=True)


def prepare_pending(home, *, store=None):
    """Stage one recoverable device identity; no network call or pairing commit."""
    home = checked(home)
    if paired_cloud(home):
        raise EnrollmentError("Already paired; enrollment must not run")
    if cloud_secrets.token_file(home).exists():
        raise EnrollmentError(
            "Existing legacy credential detected; owner repair required"
        )
    store = store or PendingStore(home)
    selected_relay = setup_relay()
    pending = store.load()
    if pending is None:
        pending = {
            "id": secrets.token_hex(16),
            "proof": secrets.token_hex(32),
            "token": secrets.token_urlsafe(48),
            "relay": selected_relay,
        }
        store.save_new(pending)  # BEFORE any network side effect.
    elif pending["relay"] != selected_relay:
        raise EnrollmentError(
            "Pending enrollment belongs to another relay. Restore the original "
            "UDB_SETUP_RELAY to resume without rotating credentials."
        )
    return pending


def enroll(
    home,
    *,
    opener=None,
    store=None,
    browser=None,
    pause=time.sleep,
    clock=time.monotonic,
    wait=600,
    notify=print,
):
    pending = prepare_pending(home, store=store)
    opener = opener or build_opener(NoRedirect())
    relay, device_id = pending["relay"], pending["id"]
    fingerprint = hashlib.sha256(pending["proof"].encode("ascii")).hexdigest()
    # Expose only a non-secret request ID, even when relay enrollment is off.
    # This allows a staging operator to pin this exact machine before opening
    # the one-owner approval flow; never print proof or device token.
    notify("Enrollment device ID: " + device_id)
    status, result = _request_json(
        opener,
        relay + "/v1/setup/enrollments",
        method="POST",
        data={
            "request_id": device_id,
            "request_secret_sha256": fingerprint,
            "device_token_sha256": hashlib.sha256(
                pending["token"].encode("ascii")
            ).hexdigest(),
            "device_name": "Windows UDB",
        },
    )
    if (
        status != 201
        or not isinstance(result, dict)
        or result.get("device_id") != device_id
    ):
        raise EnrollmentError("Enrollment response did not match the saved request")
    if result.get("state") == "pending":
        notify("Approve this Windows device in your browser.")
    notify("Device: " + device_id + "  Fingerprint: " + fingerprint[:10].upper())
    approval_url = (
        relay
        + "/v1/setup/enrollments/"
        + device_id
        + "/approval?code="
        + fingerprint[:10].upper()
    )
    if result.get("state") == "pending" and browser and not browser(approval_url):
        notify("Open the owner approval page: " + approval_url)
    deadline = clock() + wait
    while clock() < deadline:
        _, state = _request_json(
            opener,
            relay + "/v1/setup/enrollments/" + device_id + "/status",
            proof=pending["proof"],
        )
        if not isinstance(state, dict) or state.get("device_id") != device_id:
            raise EnrollmentError("Enrollment status did not match this Windows device")
        if state.get("state") == "approved":
            commit_pairing(home, pending)
            return device_id
        if state.get("state") == "rejected":
            raise EnrollmentError(
                "Owner rejected this device; no pairing or permission was saved"
            )
        if state.get("state") not in ("pending", "registering"):
            raise EnrollmentError("Unexpected enrollment state; saved request retained")
        pause(min(4, max(0, deadline - clock())))
    raise TimeoutError("Approval is still pending. Run udb setup again to resume.")


class FleetLinkStore:
    """Separate, durable owner-confirmation challenge; never stores a device token."""

    def __init__(self, home):
        identity = str(checked(home)).casefold()
        self.target = (
            "UniversalDesktopBridge/FleetLink/"
            + hashlib.sha256(identity.encode()).hexdigest()
        )

    def load(self):
        try:
            encoded = credentials.load_key(target=self.target)
        except Exception as error:
            if missing_credential(error):
                return None
            raise
        try:
            value = json.loads(base64.urlsafe_b64decode(encoded).decode("ascii"))
            if (
                not isinstance(value, dict)
                or set(value) != {"id", "proof", "device_id", "relay"}
                or len(value["id"]) != 32
                or len(value["proof"]) != 64
                or any(
                    char not in "0123456789abcdef"
                    for char in value["id"] + value["proof"]
                )
            ):
                raise ValueError()
            validate_origin(value["relay"], value["device_id"])
            return value
        except (ValueError, TypeError, KeyError, UnicodeError):
            raise EnrollmentError(
                "Saved fleet linking challenge is invalid; owner repair required"
            ) from None

    def save_new(self, value):
        if self.load() is not None:
            raise EnrollmentError("Fleet linking is already pending; resume it")
        encoded = base64.urlsafe_b64encode(
            json.dumps(value, separators=(",", ":")).encode("ascii")
        ).decode("ascii")
        credentials.save_key(encoded, target=self.target)


def link_existing(
    home,
    relay,
    device_id,
    token,
    *,
    opener=None,
    store=None,
    browser=None,
    pause=time.sleep,
    clock=time.monotonic,
    wait=600,
    notify=print,
):
    """Link an existing token after attended Access approval; no re-pairing."""

    home = checked(home)
    validate_origin(relay, device_id)
    cloud_secrets.validate_token(token)
    if paired_cloud(home) != (relay, device_id):
        raise EnrollmentError("Existing pairing changed; refusing fleet link")
    store = store or FleetLinkStore(home)
    opener = opener or build_opener(NoRedirect())
    pending = store.load()
    if pending is None:
        pending = {
            "id": secrets.token_hex(16),
            "proof": secrets.token_hex(32),
            "device_id": device_id,
            "relay": relay,
        }
        store.save_new(pending)
    if pending["relay"] != relay or pending["device_id"] != device_id:
        raise EnrollmentError(
            "Saved fleet link belongs to another device; owner repair required"
        )
    fingerprint = hashlib.sha256(pending["proof"].encode("ascii")).hexdigest()
    _, result = _request_json(
        opener,
        relay + "/v1/setup/enrollments",
        method="POST",
        proof=token,
        data={
            "mode": "link",
            "request_id": pending["id"],
            "request_secret_sha256": fingerprint,
            "device_id": device_id,
            "device_name": "Windows UDB",
        },
    )
    if result.get("device_id") != pending["id"] or result.get("state") not in {
        "pending",
        "registering",
        "approved",
        "rejected",
    }:
        raise EnrollmentError("Fleet link response did not match saved challenge")
    approval_url = (
        relay
        + "/v1/setup/enrollments/"
        + pending["id"]
        + "/approval?code="
        + fingerprint[:10].upper()
    )
    if result["state"] == "pending":
        notify("Approve linking this existing Windows pairing to your fleet.")
        notify("Device: " + device_id + "  Fingerprint: " + fingerprint[:10].upper())
        if browser and not browser(approval_url):
            notify("Open the owner approval page: " + approval_url)
    deadline = clock() + wait
    while clock() < deadline:
        _, state = _request_json(
            opener,
            relay + "/v1/setup/enrollments/" + pending["id"] + "/status",
            proof=pending["proof"],
        )
        if state.get("device_id") != pending["id"]:
            raise EnrollmentError("Fleet link status did not match saved challenge")
        if state.get("state") == "approved":
            return device_id
        if state.get("state") == "rejected":
            raise EnrollmentError(
                "Owner rejected fleet linking; existing pairing retained"
            )
        if state.get("state") not in {"pending", "registering"}:
            raise EnrollmentError("Unexpected fleet link state; recovery retained")
        pause(min(4, max(0, deadline - clock())))
    raise TimeoutError("Fleet linking is pending. Run udb setup again to resume.")
