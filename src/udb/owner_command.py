"""Owner CLI lifecycle implementation behind the public udb command.

Local readiness is not proof that a ChatGPT session has refreshed its connection.
Owner opt-in is delegated to an attended console in the EXE, never an MCP setter.
"""

from __future__ import annotations

import contextlib
import ctypes
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from ._version import VERSION
from .build_identity import runtime_identity
from .config import manager_options
from .launcher import worker_command
from .owner_cli import parse_args, render_report, report_healthy


class CommandError(Exception):
    pass


def regular(path: Path) -> Path:
    """Reject symlinks and Windows reparse points along a selected path."""
    for item in (path, *path.parents):
        if item.is_symlink() or (
            item.exists() and getattr(item.lstat(), "st_file_attributes", 0) & 0x400
        ):
            raise CommandError("Linked installation/state paths are not supported.")
    return path


def read_text(path: Path, limit: int) -> str:
    regular(path)
    # Bound the read itself, including files changed between stat and open.
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise CommandError("A local state file exceeds its size limit.")
    return data.decode("utf-8-sig")


def read_object(path: Path, limit: int = 131072) -> dict:
    value = json.loads(read_text(path, limit))
    if not isinstance(value, dict):
        raise CommandError("Invalid local state format.")
    return value


def executable(home: Path) -> Path:
    regular(home)
    if getattr(sys, "frozen", False):
        # The standalone manager is embedded in this executable. Legacy
        # installation metadata must not make its lifecycle depend on an old EXE.
        return regular(Path(sys.executable))
    metadata = home / "installation.json"
    if metadata.exists():
        info = read_object(metadata)
        active = info.get("active", "")
        digest = info.get("sha256", "")
        if (
            not isinstance(active, str)
            or not re.fullmatch(r"[0-9A-Za-z.-]{1,90}", active)
            or active in (".", "..")
            or not isinstance(digest, str)
            or not re.fullmatch(r"[a-fA-F0-9]{64}", digest)
        ):
            raise CommandError("Invalid installed release metadata.")
        target = regular(home / "releases" / active / "UniversalDesktopBridge.exe")
        if not target.is_file():
            raise CommandError("The installed application is missing.")
        sha = hashlib.sha256()
        with target.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                sha.update(block)
        if sha.hexdigest() != digest.lower():
            raise CommandError("Installed EXE integrity check failed.")
        return target
    target = regular(home / "UniversalDesktopBridge.exe")
    if not target.is_file():
        return Path(sys.executable)
    return target


def process_image(pid: int) -> str | None:
    if os.name != "nt":
        return None
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buffer))
        if kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return buffer.value
    finally:
        kernel.CloseHandle(handle)
    return None


def manager_running(home: Path, exe: Path, image=process_image) -> bool:
    try:
        first = read_text(home / "state" / "manager.lock", 4096).splitlines()[0]
        if not re.fullmatch(r"[0-9]{1,10}", first):
            return False
        pid = int(first)
        if not 0 < pid <= 0xFFFFFFFF:
            return False
        actual = image(pid)
        if not actual:
            return False

        def normalized(path: str | Path) -> str:
            return os.path.normcase(os.path.abspath(path))

        # Windows virtual environments can redirect to the base interpreter.
        # An interpreter image alone never identifies an owned manager.
        base = getattr(sys, "_base_executable", sys.executable)
        interpreters = {normalized(sys.executable), normalized(base)}
        # uv can put a version junction in the venv's base path. Windows
        # reports the final image path. Resolve only our own interpreter.
        if not getattr(sys, "frozen", False) and normalized(actual) not in interpreters:
            interpreters.add(normalized(os.path.realpath(base)))
        if normalized(actual) in interpreters:
            return headless_state(home) is not None
        if normalized(actual) == normalized(exe):
            return True
        # Live upgrades retain mapped images until the attended manager exits.
        # Only a sibling image explicitly recorded by the updater AND still
        # matching its SHA256 can satisfy the existing lock/PID check.
        candidate = Path(actual)
        if normalized(candidate.parent) != normalized(home):
            return False
        if not re.fullmatch(
            r"UniversalDesktopBridge\.[A-Za-z0-9-]+\.running\.exe", candidate.name
        ):
            return False
        hashes = read_object(home / "UDB-Command" / "running-images.json", 4096)
        expected = hashes.get(candidate.name)
        if not isinstance(expected, str) or not re.fullmatch("[a-f0-9]{64}", expected):
            return False
        candidate = regular(candidate)
        if not candidate.is_file() or candidate.stat().st_size > 128 * 1024 * 1024:
            return False
        digest = hashlib.sha256()
        with candidate.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest() == expected
    except (OSError, ValueError, IndexError, CommandError):
        return False


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def tunnel_ready(home: Path, opener=None) -> bool:
    try:
        base = read_text(home / "state" / "tunnel-health.url", 128).strip()
        match = re.fullmatch(r"http://127\.0\.0\.1:([0-9]{1,5})", base)
        if not match or not 1 <= int(match[1]) <= 65535:
            return False
        opener = opener or urllib.request.build_opener(
            urllib.request.ProxyHandler({}), NoRedirect()
        )
        with opener.open(base + "/readyz", timeout=0.6) as reply:
            return reply.status == 200
    except (OSError, ValueError, CommandError):
        return False


def background_state(home: Path, now=None) -> str:
    from .host_client import read_background_enabled, read_health

    state = home / "state"
    try:
        enabled = read_background_enabled(state)
    except FileNotFoundError:
        return "disabled"
    except (OSError, ValueError):
        return "invalid_settings"
    if not enabled:
        return "disabled"
    try:
        health = read_health(state, now=now)
    except (OSError, ValueError, KeyError, OverflowError):
        return "unavailable"
    if health["worker_ready"] is not True:
        return "unavailable"
    resource = health["resources"]
    if resource.get("paused") is True:
        return "paused"
    if resource.get("admission_ready") is True and resource.get("paused") is False:
        return "ready"
    return "unavailable"


def background_command(home: Path, operation: str, *, as_json=False) -> int:
    if operation == "status":
        state = background_state(home)
        print(
            json.dumps({"background": state})
            if as_json
            else f"UDB background: {state}."
        )
        return 0

    from .core import reject_links
    from .host_client import atomic_json
    from .onboarding import attended_console

    if not attended_console():
        raise ValueError(
            "Changing background access requires your own local Windows terminal."
        )
    enable = operation == "enable"
    if enable:
        print(
            "Allow UDB to open private browser and workspace sessions on this machine."
        )
        try:
            confirmed = input("Type ALLOW BACKGROUND to confirm, or Enter to cancel: ")
        except (EOFError, KeyboardInterrupt):
            confirmed = ""
        if confirmed.strip() != "ALLOW BACKGROUND":
            print("UDB: Background access was not changed.", file=sys.stderr)
            return 2
    path = home / "state" / "host-settings.json"
    reject_links(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(path, {"enabled": enable})
    print(
        "UDB background access enabled."
        if enable
        else "UDB background access disabled."
    )
    return 0


def headless_state(home: Path) -> dict | None:
    try:
        data = read_object(home / "state" / "headless-status.json")
        if (
            data.get("mode") != "headless"
            or data.get("phase") != "running"
            or not isinstance(data.get("instance"), str)
            or not re.fullmatch(r"[a-f0-9]{32}", data["instance"])
        ):
            return None
        age = time.time() - data["at"]
        pid = read_text(home / "state" / "manager.lock", 4096).splitlines()[0]
        if not -2 <= age <= 6 or str(data.get("pid")) != pid:
            return None
        return data
    except (OSError, ValueError, TypeError, IndexError, KeyError, CommandError):
        return None


def cloudflare_pairing_configured(home: Path) -> bool:
    """Validate non-secret Cloudflare pairing metadata, not live connectivity.

    The Manager can intentionally run --no-connect while a separate Cloud Agent
    serves remote MCP requests. Never inspect device tokens or OAuth credentials.
    """
    try:
        from .cloud_agent import load_pairing

        load_pairing(home)
        return True
    except (OSError, ValueError, TypeError, KeyError):
        return False


def inspect(home: Path, exe: Path, running=manager_running, ready=tunnel_ready) -> dict:
    active = running(home, exe)
    cloud_pairing = cloudflare_pairing_configured(home)
    hidden = headless_state(home) if active else None
    mode = (hidden or {}).get("connection_mode", "unknown")
    connected = active and mode == "online" and ready(home)
    cloud_running = mode == "cloudflare" and (hidden or {}).get("cloud_running") is True
    count = (hidden or {}).get("recovery_count", 0)
    count = count if type(count) is int and 0 <= count <= 10**9 else 0
    reason = (hidden or {}).get("last_recovery", "")
    reason = reason if reason in ("", "tunnel_unready") else ""
    return dict(
        companion_version=VERSION,
        build=runtime_identity(),
        manager_running=active,
        manager_mode=(
            "headless" if hidden else "legacy_or_unknown" if active else "stopped"
        ),
        local_tunnel_ready=connected,
        cloud_agent_running=cloud_running,
        cloudflare_pairing_configured=cloud_pairing,
        background=background_state(home),
        connection_mode=hidden.get("connection_mode", "online")
        if hidden
        else "unknown",
        chatgpt_connection_verified=False,
        tunnel_recovery={
            "count": count,
            "last_reason": reason,
            "replays_tool_calls": False,
        },
        next_action=(
            "Cloud Agent process started. Verify bridge_status from ChatGPT."
            if cloud_running
            else "Cloud Agent stopped. Run udb reconnect or inspect Cloudflare pairing."
            if mode == "cloudflare"
            else "Run udb setup on this Windows computer to connect through Cloudflare."
            if mode == "online"
            else (
                "The local Manager is offline; Cloudflare uses a separate "
                "Cloud Agent. Run udb doctor --cloud and call bridge_status "
                "in ChatGPT to verify the remote session."
                if cloud_pairing
                else "The local agent is running offline. Run udb setup to connect."
            )
            if hidden and hidden.get("connection_mode") == "offline"
            else "The background agent is retrying. Run udb doctor to inspect local readiness."
            if hidden
            else "Close the legacy UDB window once, then run udb to use headless mode."
            if active
            else "Run udb to open the existing installation."
        ),
    )


def remote_session_action(report: dict, *, paired: bool) -> str:
    """Guide Cloudflare troubleshooting without claiming to observe ChatGPT."""
    if not paired:
        return "Run udb setup on the original Windows computer to pair with Cloudflare."
    if report.get("cloud_agent_running") is not True:
        return (
            "Cloudflare is paired. Run udb start to start the Cloud Agent, "
            "or use udb doctor --cloud to check the Worker."
        )
    return (
        "The Cloud Agent is running. ChatGPT tool access is unverified. "
        "From the other device call bridge_status. If the plugin shows "
        "Connected yet calls fail with 'Session terminated', reconnect or "
        "refresh the ChatGPT plugin/session and verify bridge_status again. "
        "Do not replay a command whose outcome is uncertain."
    )


def doctor(
    home: Path, report: dict, *, cloud=False, cloud_auth_mode="cloudflare-access"
) -> list[dict]:
    from .config import effective
    from .onboarding import paired_cloud

    checks = []
    if cloud:
        from .cloud_preflight import paired_report

        public = paired_report(home, auth_mode=cloud_auth_mode)
        report["cloud_preflight"] = public
        passed = public["result"] == "passed_public_preflight"
        checks.append(
            dict(
                check="cloud_public_preflight",
                ok=passed,
                action="Public health, project-read capability and unauthenticated OAuth denial passed."
                if passed
                else "Public preflight failed ("
                + public["reason"]
                + "). "
                + public.get(
                    "next_action",
                    "Inspect local pairing and the deployed OAuth configuration.",
                ),
            )
        )
        checks.append(
            dict(
                check="cloud_authenticated_read",
                ok=None,
                action="Not tested. In ChatGPT verify bridge_status and a granted staging fixture read; keep credentials out of chat.",
            )
        )
    settings = effective(home)
    pair_path = home / "cloud-pairing.json"
    has_pairing = pair_path.exists() or pair_path.is_symlink()
    cloud_paired = False
    if has_pairing:
        try:
            cloud_paired = paired_cloud(home) is not None
        except (OSError, ValueError, KeyError, TypeError):
            # Keep diagnostics read-only. A corrupt or linked pairing must not
            # be treated as a working device or silently fall back to Tunnel.
            pass
    checks.append(
        dict(
            check="connection_configuration",
            ok=cloud_paired if has_pairing else None,
            action="Cloudflare pairing metadata valid; OAuth, grants and live MCP not verified."
            if cloud_paired
            else "Cloudflare pairing invalid; inspect it on the original Windows computer."
            if has_pairing
            else "Run udb setup to pair this Windows computer with Cloudflare.",
        )
    )
    checks.append(
        dict(
            check="manager",
            ok=report["manager_running"],
            action="Running." if report["manager_running"] else "Run udb.",
        )
    )
    from .components import runtime_report

    try:
        runtime = runtime_report()
        checks.append(
            dict(
                check="runtime_integrity", ok=True, action="Runtime inventory verified."
            )
        )
        checks.append(
            dict(
                check="office_modules",
                ok=all(runtime["office_modules"].values()),
                action="Install the complete standalone release for document tools."
                if not all(runtime["office_modules"].values())
                else "Document modules available.",
            )
        )
    except (OSError, ValueError, TypeError, KeyError):
        checks.append(
            dict(
                check="runtime_integrity",
                ok=False,
                action="Runtime integrity failed. Reinstall the official standalone release.",
            )
        )
    try:
        from .autostart import status

        startup = status(settings)
        checks.append(
            dict(
                check="autostart",
                ok=False
                if startup["enabled"] and not startup["matches_current"]
                else None,
                action="Startup entry needs repair: run udb autostart enable."
                if startup["enabled"] and not startup["matches_current"]
                else "Enabled for this Windows user."
                if startup["enabled"]
                else "Optional: udb autostart enable; undo with udb autostart disable.",
            )
        )
        from .maintenance import installation

        managed = installation()
        checks.append(
            dict(
                check="installation",
                ok=True if managed else None,
                action="Managed installation: udb update --check; udb rollback restores the retained previous release."
                if managed
                else "Portable/source installation. The one-command installer enables update and rollback.",
            )
        )
    except (OSError, ValueError, CommandError):
        checks.append(
            dict(
                check="installation",
                ok=False,
                action="Installation metadata is invalid. Re-run the official installer.",
            )
        )
    state = headless_state(home)
    if report["manager_running"]:
        checks.append(
            dict(
                check="agent_heartbeat",
                ok=state is not None,
                action="Headless agent responds."
                if state
                else "Agent heartbeat is stale. Run udb status; close a legacy window before restarting.",
            )
        )
    checks.append(
        dict(
            check="credentials",
            ok=None,
            action="Cloudflare device tokens and OAuth credentials are not inspected by doctor.",
        )
    )
    checks.append(
        dict(
            check="chatgpt_session",
            ok=None,
            action=remote_session_action(report, paired=cloud_paired),
        )
    )
    return checks


@contextlib.contextmanager
def launch_gate(home: Path, timeout=40):
    # Per-user temporary directory and installation; no state/grant files changed.
    identity = str(home).casefold() if os.name == "nt" else str(home)
    token = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    root = Path(tempfile.gettempdir()) / (
        "udb-command-" + (str(os.getuid()) if hasattr(os, "getuid") else "user")
    )
    root.mkdir(mode=0o700, exist_ok=True)
    path = regular(root / (token + ".lock"))
    with path.open("a+b") as stream:
        stream.seek(0, 2)
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        until = time.monotonic() + timeout
        acquired = False
        while not acquired:
            try:
                stream.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
            except OSError:
                if time.monotonic() >= until:
                    raise CommandError(
                        "Another udb startup is still running. Try again shortly."
                    ) from None
                time.sleep(0.1)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def cloud_agent_lease_held(home: Path) -> bool:
    """Check the existing Cloud Agent lifecycle lease without inspecting credentials."""
    try:
        with launch_gate(home / "cloud-agent", timeout=0):
            return False
    except CommandError:
        return True


def start(
    home: Path,
    exe: Path,
    wait=30,
    snapshot=inspect,
    spawn=subprocess.Popen,
    clock=time.monotonic,
    pause=time.sleep,
    connect=True,
) -> dict:
    with launch_gate(home):
        report = snapshot(home, exe)
        if report["manager_running"] and (
            (connect and report.get("connection_mode") in {"offline", "online"})
            or (
                not connect
                and report.get("connection_mode") in {"online", "cloudflare"}
            )
        ):
            raise CommandError(
                "The agent is already running in another connection mode. Run udb stop first."
            )
        if not report["manager_running"]:
            from .config import effective, prepare_workspace

            prepare_workspace(effective(home))
            child_env = os.environ.copy()
            if getattr(sys, "frozen", False):
                # The manager outlives this short-lived onefile CLI. It needs
                # its own extraction directory, owned by its own bootloader.
                child_env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
            spawn(
                worker_command(
                    "core",
                    [
                        "--home",
                        str(home),
                        "--headless",
                        *manager_options(home),
                        *([] if connect else ["--no-connect"]),
                    ],
                ),
                cwd=str(home),
                env=child_env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                shell=False,
            )
        deadline = clock() + wait
        while True:
            report = snapshot(home, exe)
            if (
                (connect and report.get("cloud_agent_running") is True)
                or (
                    not connect
                    and report["manager_running"]
                    and report.get("connection_mode") == "offline"
                )
                or clock() >= deadline
            ):
                return report
            pause(min(0.3, max(0, deadline - clock())))


def stop(
    home: Path,
    exe: Path,
    wait=30,
    snapshot=inspect,
    clock=time.monotonic,
    pause=time.sleep,
):
    with launch_gate(home):
        report = snapshot(home, exe)
        if not report["manager_running"]:
            return report
        state = headless_state(home)
        if not state:
            raise CommandError(
                "Only the headless agent can be stopped with udb stop. Close the legacy UDB window once."
            )
        target = regular(home / "state" / "headless-stop.json")
        tmp = regular(
            target.with_name(target.name + "." + os.urandom(8).hex() + ".tmp")
        )
        try:
            with tmp.open("x", encoding="utf-8") as stream:
                json.dump(
                    dict(instance=state["instance"], expires=time.time() + 45), stream
                )
            tmp.replace(target)
        finally:
            tmp.unlink(missing_ok=True)
        deadline = clock() + wait
        while True:
            report = snapshot(home, exe)
            if not report["manager_running"] or clock() >= deadline:
                return report
            pause(min(0.3, max(0, deadline - clock())))


def reconnect(
    home, exe, wait=30, *, snapshot=inspect, clock=time.monotonic, pause=time.sleep
):
    """Restart the owned Cloud Agent without restarting the host worker."""
    from .host_client import atomic_json

    with launch_gate(home):
        state = headless_state(home)
        if not state or state.get("connection_mode") != "cloudflare":
            raise CommandError(
                "Reconnect requires a headless Cloudflare agent started by udb start."
            )
        rid = os.urandom(16).hex()
        target = regular(home / "state" / "headless-reconnect.json")
        atomic_json(
            target,
            {
                "instance": state["instance"],
                "request_id": rid,
                "expires": time.time() + 45,
            },
        )
        deadline = clock() + wait
        while True:
            result = snapshot(home, exe)
            current = headless_state(home) or {}
            acknowledged = current.get("reconnect_request") == rid
            if (
                acknowledged
                and not current.get("reconnect_pending", False)
                and result.get("cloud_agent_running") is True
            ) or clock() >= deadline:
                return dict(
                    result,
                    reconnect_requested=True,
                    request_id=rid,
                    reconnect_acknowledged=acknowledged,
                    reconnect_pending=current.get("reconnect_pending", False),
                )
            pause(min(0.3, max(0, deadline - clock())))


def main(argv=None):
    args = parse_args(argv)
    try:
        regular(args.home.absolute())
        home = args.home.resolve()
        if (args.follow or args.detach) and args.action != "start":
            raise CommandError("--detach/--follow apply only to start.")
        if args.follow and args.as_json:
            raise CommandError("--follow cannot be combined with --json.")
        if args.cloud and args.action != "doctor":
            raise CommandError("--cloud applies only to doctor.")
        if args.cloud_auth_mode and (not args.cloud or args.action != "doctor"):
            raise CommandError("--cloud-auth-mode requires doctor --cloud.")
        exe = executable(home)
        if args.offline and args.action != "start":
            raise CommandError("--offline applies only to start.")
        if args.access:
            if args.action != "start" or args.as_json:
                raise CommandError(
                    "Use udb --access computer in your own interactive terminal."
                )
            result = subprocess.run(
                worker_command(
                    "core", ["--owner-computer-access", "--home", str(home)]
                ),
                shell=False,
            )
            if result.returncode:
                return result.returncode
        if args.action == "revoke-access":
            return subprocess.run(
                worker_command(
                    "core", ["--revoke-computer-access", "--home", str(home)]
                ),
                shell=False,
            ).returncode
        if args.action == "test":
            if os.name != "nt":
                raise CommandError("The installed-agent test requires Windows.")
            report = start(
                home, exe, args.wait, connect=cloudflare_pairing_configured(home)
            )
            if not report["manager_running"]:
                raise CommandError("Run udb before testing the installed agent.")
            return subprocess.run(
                worker_command("core", ["--probe", "--home", str(home)]), shell=False
            ).returncode
        if os.name != "nt" and args.action == "start":
            raise CommandError("Starting the Windows application requires Windows.")
        if args.action == "start":
            report = start(home, exe, args.wait, connect=not args.offline)
        elif args.action == "stop":
            report = stop(home, exe, args.wait)
        elif args.action == "reconnect":
            report = reconnect(home, exe, args.wait)
        else:
            report = inspect(home, exe)
        if args.action == "doctor":
            report["checks"] = doctor(
                home,
                report,
                cloud=args.cloud,
                cloud_auth_mode=args.cloud_auth_mode or "cloudflare-access",
            )
        render_report(report, as_json=args.as_json)
        healthy = report_healthy(args.action, report)
        if (
            healthy
            and args.action == "start"
            and not args.as_json
            and not args.detach
            and (args.follow or (sys.stdin.isatty() and sys.stdout.isatty()))
        ):
            from .activity import watch

            return watch(home, details=True)
        return 0 if healthy else 2
    except (OSError, ValueError, CommandError) as exc:
        # Do not echo raw state contents, credential errors, or process output.
        message = (
            str(exc)
            if isinstance(exc, CommandError)
            else "Cannot inspect/start this installation. Check its path, integrity and local state."
        )
        if args.as_json:
            print(json.dumps(dict(error=message, chatgpt_connection_verified=False)))
        else:
            print("UDB: " + message, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
