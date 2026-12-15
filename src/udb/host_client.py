"""Bounded, expiring RPC to the GUI's single host worker. Never retries writes."""

from __future__ import annotations

import json
import math
import re
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path
from time import perf_counter_ns

from . import hyperspeed_perf as perf
from .core import PolicyError, reject_links
from .host_inbox_wake import InboxWake
from .resources import LIMITS


class HostNotReady(PolicyError):
    """Local preflight refused a call before any command was published.

    Only the readiness check in command() raises this exception. Errors
    returned by a worker or after publishing a request remain PolicyError:
    their outcome may be unknown and must not be retried automatically.
    """


def _read_json(path, limit, encoding="utf-8"):
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Host JSON exceeds its size limit")

    def invalid_constant(value):
        raise ValueError("Non-finite host JSON number")

    try:
        return json.loads(raw.decode(encoding), parse_constant=invalid_constant)
    except (RecursionError, OverflowError) as exc:
        raise ValueError("Invalid host JSON structure") from exc


def _validate_health(result, *, now=None):
    if not isinstance(result, dict) or not isinstance(result.get("resources"), dict):
        raise ValueError("invalid health object")
    if type(result.get("worker_ready", False)) is not bool:
        raise ValueError("invalid worker state")
    resource = result["resources"]
    stamp = resource["at"]
    observed_at = time.time() if now is None else now
    if type(stamp) not in (int, float) or not -2 <= observed_at - stamp <= 6:
        raise ValueError("stale or invalid health timestamp")
    if type(resource.get("admission_ready", False)) is not bool:
        raise ValueError("invalid admission state")
    sessions = result.get("sessions", [])
    if not isinstance(sessions, list) or len(sessions) > LIMITS["max_sessions"]:
        raise ValueError("invalid session inventory")
    for session in sessions:
        if not isinstance(session, dict):
            raise ValueError("invalid session")
        sid, tabs = session.get("session_id"), session.get("tabs", 0)
        if (
            not isinstance(sid, str)
            or not re.fullmatch("[a-f0-9]{32}", sid)
            or session.get("kind") not in ("browser", "workspace")
            or type(tabs) is not int
            or tabs < 0
            or not isinstance(session.get("task", ""), str)
            or session.get("presentation", "background")
            not in ("visible", "background")
            or type(session.get("closing", False)) is not bool
        ):
            raise ValueError("invalid session fields")
        expires = session.get("expires")
        if type(expires) not in (int, float) or not math.isfinite(expires):
            raise ValueError("invalid session expiry")
    result["worker_ready"] = result.get("worker_ready", False)
    result["sessions"] = sessions
    return result


def atomic_json(path, value):
    path = Path(path)
    reject_links(path)
    # Avoid exceeding MAX_PATH when finalizing a SHA-256-named FastPath receipt.
    tmp = path.with_name(uuid.uuid4().hex + ".tmp")
    try:
        tmp.write_text(json.dumps(value, ensure_ascii=True), encoding="utf-8")
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def read_background_enabled(state):
    p = state / "host-settings.json"
    reject_links(p)
    value = _read_json(p, 4096, "utf-8-sig")
    if not isinstance(value, dict):
        raise ValueError("Invalid background settings")
    return value.get("enabled") is True


def enabled(agent):
    try:
        return read_background_enabled(agent.state)
    except PolicyError:
        raise
    except (OSError, ValueError):
        return False


def read_health(state, *, now=None):
    p = state / "host" / "status.json"
    reject_links(p)
    return _validate_health(_read_json(p, 128 * 1024), now=now)


def status(agent):
    try:
        result = read_health(agent.state)
        result["enabled"] = enabled(agent)
        return result
    except PolicyError:
        raise
    except (OSError, ValueError, KeyError, OverflowError):
        return dict(
            enabled=enabled(agent),
            worker_ready=False,
            sessions=[],
            resources=dict(
                at=0,
                cpu_percent=None,
                ram_percent=None,
                available_mib=0,
                admission_ready=False,
                paused=True,
                reason="monitor_unavailable",
            ),
        )


def command(agent, op, **args):
    if hasattr(agent, "state"):
        perf.configure(agent.state)
    s = status(agent)
    if op == "computer" and args.get("mode") == "status" and not s.get("worker_ready"):
        from .computer import status_report

        return status_report(
            agent,
            worker_ready=False,
            brief=args.get("arguments", {}).get("brief") is True,
        )
    if not s.get("worker_ready") and op not in ("close", "stop_all"):
        raise HostNotReady("Run udb to start the background agent first")
    if op == "computer":
        mode = args.get("mode")
        arguments = args.get("arguments", {})
        if mode != "status" and not (
            mode == "process" and arguments.get("action") == "stop"
        ):
            from .computer_access import require

            require(agent)
    elif not s["enabled"] and op not in ("close", "stop_all"):
        raise PolicyError("Host background mode is disabled locally")
    if op == "browser" and args.get("action") in {"batch_status", "batch_cancel"}:
        # Read/cancel a running batch without waiting behind its serial action
        # worker. Cancellation is checked between steps, never input replay.
        from .browser_batch import cancel, inspect_receipt

        sid = args.get("session_id", "")
        if not any(
            row["session_id"] == sid
            and row["kind"] == "browser"
            and row["expires"] > time.time()
            and not row.get("closing")
            for row in s["sessions"]
        ):
            raise PolicyError("Unknown or expired owned browser session")
        operation = cancel if args["action"] == "batch_cancel" else inspect_receipt
        return operation(agent.state / "host", sid, args.get("request_id", ""))
    folder = agent.state / "host"
    inbox = folder / "inbox"
    replies = folder / "replies"
    reject_links(inbox)
    reject_links(replies)
    if not inbox.is_dir() or not replies.is_dir():
        raise PolicyError("Host worker is not running")
    if len(list(inbox.iterdir())) >= 8:
        raise PolicyError("Host command queue full; retry later")
    rid = uuid.uuid4().hex
    mailbox_started = perf_counter_ns()
    until = time.time() + 25
    wait_deadline = time.monotonic() + 27
    payload = dict(id=rid, expires=until, op=op, args=args)
    if len(json.dumps(payload, ensure_ascii=True).encode()) > 16 * 1048576:
        raise PolicyError("Command payload exceeds 16 MiB")
    result_path = replies / (rid + ".json")
    # Subscribe before publishing the request. The atomic reply rename
    # otherwise can occur between enqueue and the first watcher wait.
    with closing(InboxWake(replies)) as wake:
        atomic_json(inbox / (rid + ".json"), payload)
        fallback_wait = threading.Event()
        while time.monotonic() < wait_deadline:
            if result_path.exists():
                reject_links(result_path)
                try:
                    result = _read_json(result_path, 12 * 1048576)
                except (OSError, ValueError) as exc:
                    raise PolicyError(
                        "Invalid host reply; outcome unknown, inspect host status before retrying"
                    ) from exc
                result_path.unlink(missing_ok=True)
                if not isinstance(result, dict) or type(result.get("ok")) is not bool:
                    raise PolicyError(
                        "Invalid host reply; outcome unknown, inspect host status"
                    )
                if result["ok"] is False:
                    message = result.get("error")
                    raise PolicyError(
                        message[:500]
                        if isinstance(message, str)
                        else "Host operation failed; inspect status"
                    )
                if "result" not in result:
                    raise PolicyError(
                        "Invalid host reply; outcome unknown, inspect host status"
                    )
                perf.interval(
                    "host.mailbox",
                    "observation",
                    mailbox_started,
                    rpc_id=rid,
                )
                return result["result"]
            wake.wait(0.04, fallback_wait)
        raise PolicyError(
            "Host operation timed out; inspect host status before retrying a write"
        )
