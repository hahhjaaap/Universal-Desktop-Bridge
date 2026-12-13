"""Recovery, diagnostics and local lifecycle tests without real credentials."""

import contextlib
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from udb import autostart, cli, maintenance, onboarding, owner_command
from udb.config import Settings
from udb.desktop import DesktopController
from udb.owner_command import CommandError


@pytest.fixture(autouse=True)
def isolated_startup_helper(tmp_path, monkeypatch):
    monkeypatch.setattr(autostart, "script_path", lambda _: tmp_path / "startup.ps1")


@pytest.fixture
def controller(tmp_path, monkeypatch):
    ctl = DesktopController(tmp_path / "bridge", monitor=False)
    child = SimpleNamespace(live=True)
    child.poll = lambda: None if child.live else 0
    ctl.children["tunnel"] = child
    ctl.tunnel_wanted = True
    monkeypatch.setattr(owner_command, "tunnel_ready", lambda *a: False)
    original_stop = ctl.stop_process

    def stop(name):
        child.live = False
        original_stop(name)

    monkeypatch.setattr(ctl, "stop_process", stop)
    yield ctl
    ctl.close()


def test_live_unready_tunnel_recovers_once_after_grace(controller):
    for now in range(0, 91, 10):
        controller._monitor_once(None, now)
    assert not controller.alive("tunnel")
    assert controller.tunnel_wanted and controller._recovery_count == 1
    assert controller._retry_at > 0
    assert controller._last_recovery == "tunnel_unready"


def test_short_outage_and_sleep_grace_do_not_restart(controller, monkeypatch):
    controller._monitor_once(None, 0)
    controller._monitor_once(None, 15)
    controller._monitor_once(None, 4000)  # Resume gets a new full grace period.
    controller._monitor_once(None, 4010)
    assert controller.alive("tunnel") and controller._recovery_count == 0
    monkeypatch.setattr(owner_command, "tunnel_ready", lambda *a: True)
    controller._monitor_once(None, 4011)
    assert controller.ready and controller._unready_since is None


def test_late_ready_response_cannot_mark_a_replaced_child_ready(
    controller, monkeypatch
):
    def response(*a):
        controller.children["tunnel"] = SimpleNamespace(poll=lambda: None)
        return True

    monkeypatch.setattr(owner_command, "tunnel_ready", response)
    controller._monitor_once(None, 0)
    assert not controller.ready
    controller.children["tunnel"].poll = lambda: 0


def test_stop_during_health_check_cancels_recovery(controller, monkeypatch):
    def response(*a):
        controller.stop_process("tunnel")
        return False

    monkeypatch.setattr(owner_command, "tunnel_ready", response)
    controller._monitor_once(None, 1000)
    assert not controller.tunnel_wanted and not controller._recovery_count


class Registry:
    HKEY_CURRENT_USER = 1
    REG_SZ = 1
    KEY_SET_VALUE = 2

    def __init__(self):
        self.values = {}

    def OpenKey(self, *a):
        return contextlib.nullcontext(self)

    CreateKeyEx = OpenKey

    def QueryValueEx(self, key, name):
        if name not in self.values:
            raise FileNotFoundError()
        return self.values[name]

    def SetValueEx(self, key, name, reserved, kind, value):
        self.values[name] = (value, kind)

    def DeleteValue(self, key, name):
        if name not in self.values:
            raise FileNotFoundError()
        del self.values[name]


def test_autostart_is_optional_idempotent_and_never_grants(tmp_path, monkeypatch):
    settings = Settings(tmp_path / "home", tmp_path / "work")
    registry = Registry()
    monkeypatch.setattr(autostart, "startup_command", lambda _: "safe-test-command")
    assert not autostart.status(settings, registry)["enabled"]
    with pytest.raises(CommandError, match="setup"):
        autostart.run(settings, "enable", backend=registry)
    assert not settings.home.exists()
    onboarding.save_mode(settings, "offline")
    registry.values["Unrelated"] = ("leave alone", registry.REG_SZ)
    for _ in range(2):
        assert autostart.run(settings, "enable", backend=registry) == 0
        assert autostart.status(settings, registry)["matches_current"]
    assert not (settings.home / "state/computer-access.dpapi").exists()
    for _ in range(2):
        autostart.run(settings, "disable", backend=registry)
    assert registry.values == {"Unrelated": ("leave alone", registry.REG_SZ)}


def test_cloudflare_autostart_requires_pairing_and_attended_console(
    tmp_path, monkeypatch
):
    settings = Settings(tmp_path / "home", tmp_path / "work")
    registry = Registry()
    monkeypatch.setattr(autostart, "startup_command", lambda _: "safe-test-command")
    with pytest.raises(CommandError, match="Pair"):
        autostart.run(settings, "enable", backend=registry, cloud_agent=True)
    assert not registry.values
    settings.home.mkdir()
    (settings.home / "cloud-pairing.json").write_text(
        json.dumps(
            {
                "relay": "https://staging.example.workers.dev",
                "device_id": "a" * 32,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(onboarding, "attended_console", lambda: False)
    with pytest.raises(CommandError, match="attended"):
        autostart.run(settings, "enable", backend=registry, cloud_agent=True)
    assert not registry.values
    monkeypatch.setattr(onboarding, "attended_console", lambda: True)
    assert autostart.run(settings, "enable", backend=registry, cloud_agent=True) == 0
    report = autostart.status(settings, registry)
    assert report["matches_current"] and report["cloud_agent_enabled"]
    script = autostart.script_path(settings).read_text(encoding="utf-8-sig")
    assert "'--offline'" in script and "'cloud-agent'" in script
    assert "'--disable-terminal'" in script and "'--access'" not in script
    assert script.count("cloud-agent") >= 1
    autostart.run(settings, "disable", backend=registry)
    assert not autostart.status(settings, registry)["enabled"]


def test_cloudflare_pairing_without_cloud_agent_flag_only_starts_local_manager(
    tmp_path, monkeypatch
):
    settings = Settings(tmp_path / "home", tmp_path / "work")
    settings.home.mkdir()
    (settings.home / "cloud-pairing.json").write_text(
        json.dumps(
            {
                "relay": "https://staging.example.workers.dev",
                "device_id": "b" * 32,
            }
        ),
        encoding="utf-8",
    )
    registry = Registry()
    monkeypatch.setattr(autostart, "startup_command", lambda _: "safe-test-command")
    assert autostart.run(settings, "enable", backend=registry) == 0
    report = autostart.status(settings, registry)
    assert report["matches_current"] and not report["cloud_agent_enabled"]
    assert "'cloud-agent'" not in autostart.script_path(settings).read_text(
        encoding="utf-8-sig"
    )


def test_reject_cloud_agent_with_terminal_enabled_and_disable_flag(
    tmp_path, monkeypatch
):
    settings = Settings(tmp_path / "home", tmp_path / "work", enable_terminal=True)
    settings.home.mkdir()
    (settings.home / "cloud-pairing.json").write_text(
        json.dumps(
            {
                "relay": "https://staging.example.workers.dev",
                "device_id": "c" * 32,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(onboarding, "attended_console", lambda: True)
    registry = Registry()
    with pytest.raises(CommandError, match="terminal"):
        autostart.run(settings, "enable", backend=registry, cloud_agent=True)
    with pytest.raises(CommandError, match="only applies"):
        autostart.run(settings, "disable", backend=registry, cloud_agent=True)
    assert registry.values == {}


def test_startup_arguments_are_literals_and_background_only(tmp_path, monkeypatch):
    settings = Settings(tmp_path / "owner's $home; echo injected", tmp_path / "work")
    monkeypatch.setattr(autostart, "installation", lambda: None)
    monkeypatch.setattr(
        autostart, "system_executable", lambda _: r"C:\Windows\powershell.exe"
    )
    value = autostart.startup_command(settings)
    script = autostart.script_text(settings)
    assert "owner''s $home; echo injected" in script
    assert "'--detach'" in script and "'--access'" not in script
    assert "-W Hidden" in value and len(value) <= 260
    assert str(settings.project_root) in script


@pytest.mark.skipif(os.name != "nt", reason="Windows registry")
def test_registry_round_trip_in_isolated_nonstartup_key(tmp_path, monkeypatch):
    import uuid
    import winreg

    key = "Software\\UDB-Test-" + uuid.uuid4().hex
    monkeypatch.setattr(autostart, "RUN_KEY", key)
    settings = Settings(tmp_path / "home", tmp_path / "work")
    onboarding.save_mode(settings, "offline")
    try:
        autostart.run(settings, "enable")
        assert autostart.status(settings)["matches_current"]
        from udb.launcher import command
        from udb.windows_paths import system_executable

        try:
            result = subprocess.run(
                [
                    system_executable("powershell.exe"),
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(autostart.script_path(settings)),
                ],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=90,
            )
            assert result.returncode == 0, result.stdout + result.stderr
            state = owner_command.headless_state(settings.home)
            assert state and state["connection_mode"] == "offline"
            assert not (settings.home / "state/computer-access.dpapi").exists()
        finally:
            subprocess.run(
                command(
                    ["--home", str(settings.home), "stop", "--wait", "60", "--json"]
                ),
                capture_output=True,
                timeout=90,
            )
        autostart.run(settings, "disable")
        assert not autostart.status(settings)["enabled"]
        assert not autostart.script_path(settings).exists()
    finally:
        with contextlib.suppress(FileNotFoundError):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)


def managed(tmp_path):
    root = tmp_path / "install"
    digest = "a" * 64
    exe = root / "releases" / digest[:24] / "udb.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"synthetic-not-an-executable")
    record = dict(
        product="UniversalDesktopBridge",
        schema=1,
        version="0.10.0",
        exe=str(exe),
        home=str(tmp_path / "home"),
        archive_sha256=digest,
    )
    (root / "install.json").write_text(json.dumps(record))
    return root, record, exe


def test_installation_only_matches_its_active_image(tmp_path):
    root, record, exe = managed(tmp_path)
    assert maintenance.installation(exe) == (root, record)
    assert maintenance.installation(tmp_path / "portable/udb.exe") is None
    record["exe"] = str(tmp_path / "unrelated.exe")
    (root / "install.json").write_text(json.dumps(record))
    with pytest.raises(CommandError):
        maintenance.installation(exe)


@pytest.mark.parametrize("tag", ["v0.10.1", "v1.0.0"])
def test_update_check_only_reads_public_metadata(tmp_path, monkeypatch, capsys, tag):
    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def read(self, size):
            return json.dumps({"tag_name": tag}).encode()

    def open_url(req, timeout):
        assert (
            req.full_url
            == f"https://api.github.com/repos/{maintenance.REPOSITORY}/releases/latest"
        )
        assert not req.has_header("Authorization")
        return Reply()

    monkeypatch.setattr(maintenance.urllib.request, "urlopen", open_url)
    monkeypatch.setattr(maintenance, "installation", lambda: None)
    monkeypatch.setattr(
        maintenance.subprocess,
        "run",
        lambda *a, **k: pytest.fail("check must not mutate"),
    )
    assert (
        maintenance.run(
            "update", Settings(tmp_path, tmp_path), check=True, as_json=True
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["latest"] == tag[1:]


def test_update_error_does_not_echo_server_or_child_output(
    tmp_path, monkeypatch, capsys
):
    def fail(*a, **k):
        raise OSError("SYNTHETIC_PRIVATE")

    monkeypatch.setattr(maintenance.urllib.request, "urlopen", fail)
    with pytest.raises(CommandError) as error:
        maintenance.latest_release()
    assert "SYNTHETIC_PRIVATE" not in str(error.value)


def test_rollback_delegates_fixed_installer_and_preserves_home(
    tmp_path, monkeypatch, capsys
):
    root, record, exe = managed(tmp_path)
    monkeypatch.setattr(maintenance, "installation", lambda: (root, record))
    monkeypatch.setattr(
        maintenance, "installer_script", lambda: tmp_path / "install.ps1"
    )
    from udb import windows_paths

    monkeypatch.setattr(
        windows_paths, "system_executable", lambda _: "absolute-powershell.exe"
    )

    def run(args, **kwargs):
        assert "-Rollback" in args and "-NoPath" in args and "-NoStart" in args
        assert record["home"] in args and kwargs["shell"] is False
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(maintenance.subprocess, "run", run)
    assert (
        maintenance.run(
            "rollback", Settings(Path(record["home"]), tmp_path), as_json=True
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["home_preserved"]


def test_doctor_offline_is_useful_without_credentials(tmp_path, monkeypatch):
    settings = Settings(tmp_path, tmp_path / "work")
    onboarding.save_mode(settings, "offline")
    monkeypatch.setattr(owner_command, "headless_state", lambda _: {})
    from udb import credentials

    monkeypatch.setattr(
        credentials, "load_key", lambda: pytest.fail("doctor must never read keys")
    )
    report = dict(
        manager_running=True,
        local_tunnel_ready=False,
        connection_mode="offline",
        next_action="local",
    )
    checks = owner_command.doctor(tmp_path, report)
    assert all(c["ok"] is not False for c in checks)
    assert next(c for c in checks if c["check"] == "credentials")["ok"] is None


def test_explicit_online_start_requires_cloudflare_pairing(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(owner_command, "main", lambda args: calls.append(args) or 0)
    monkeypatch.setattr(onboarding, "attended_console", lambda: False)
    onboarding.save_mode(Settings(tmp_path, tmp_path / "work"), "offline")
    assert cli.main(["start", "--home", str(tmp_path), "--online", "--json"]) == 2
    assert not calls


def test_unready_stop_failure_keeps_reconnect_intent(controller, monkeypatch):
    def fail(name):
        controller.tunnel_wanted = False
        raise subprocess.TimeoutExpired("synthetic-stop", 15)

    monkeypatch.setattr(controller, "stop_process", fail)
    controller._recover_unready(controller._generation)
    assert controller.tunnel_wanted and not controller._recovery_count
    assert controller.alive("tunnel")
    monkeypatch.setattr(controller, "stop_process", lambda name: None)


def test_diagnostic_recovery_fields_are_bounded_not_raw_state(tmp_path, monkeypatch):
    monkeypatch.setattr(
        owner_command,
        "headless_state",
        lambda _: {
            "recovery_count": "SYNTHETIC_PRIVATE",
            "last_recovery": "SYNTHETIC_PRIVATE",
        },
    )
    report = owner_command.inspect(
        tmp_path, Path("unused"), running=lambda *a: True, ready=lambda *a: False
    )
    assert report["tunnel_recovery"] == {
        "count": 0,
        "last_reason": "",
        "replays_tool_calls": False,
    }
    assert "SYNTHETIC_PRIVATE" not in json.dumps(report)


def test_cloudflare_setup_does_not_require_retired_tunnel_runtime(
    tmp_path, monkeypatch
):
    from udb import components

    monkeypatch.setattr(
        components,
        "runtime_report",
        lambda: pytest.fail("Cloudflare setup must not require tunnel-client"),
    )
    monkeypatch.setattr(onboarding, "setup_cloud", lambda _: 0)
    selected = Settings(tmp_path / "unused", tmp_path / "work")
    args = SimpleNamespace(json=False, access=None, offline=False, online=False)
    assert cli._run_setup(args, selected) == 0
    assert not selected.home.exists()


def test_timed_out_update_reports_unknown_outcome_without_retry(tmp_path, monkeypatch):
    root, record, exe = managed(tmp_path)
    monkeypatch.setattr(maintenance, "installation", lambda: (root, record))
    monkeypatch.setattr(
        maintenance, "installer_script", lambda: tmp_path / "install.ps1"
    )
    from udb import windows_paths

    monkeypatch.setattr(
        windows_paths, "system_executable", lambda _: "absolute-powershell.exe"
    )
    calls = []

    def timeout(args, **kwargs):
        calls.append(args)
        raise subprocess.TimeoutExpired("synthetic-installer", 900)

    monkeypatch.setattr(maintenance.subprocess, "run", timeout)
    with pytest.raises(CommandError, match="outcome is unknown"):
        maintenance.run("rollback", Settings(Path(record["home"]), tmp_path))
    assert len(calls) == 1


def test_updater_refuses_to_stop_its_own_ancestor(tmp_path, monkeypatch):
    from udb.companion.system_processes import ProcessCatalog

    monkeypatch.setattr(owner_command, "headless_state", lambda _: {"pid": 99})
    monkeypatch.setattr(
        maintenance, "os", SimpleNamespace(name="nt", getpid=lambda: 101)
    )
    monkeypatch.setattr(
        ProcessCatalog,
        "_windows",
        lambda _: [{"pid": 101, "parent_pid": 100}, {"pid": 100, "parent_pid": 99}],
    )
    with pytest.raises(CommandError, match="outside UDB"):
        maintenance.require_external_updater(tmp_path)
    monkeypatch.setattr(
        ProcessCatalog, "_windows", lambda _: [{"pid": 101, "parent_pid": 2}]
    )
    maintenance.require_external_updater(tmp_path)


def test_gui_logon_can_be_rolled_back_without_replacing_existing_startup(
    tmp_path, monkeypatch
):
    settings = Settings(tmp_path / "home", tmp_path / "work")
    registry = Registry()
    monkeypatch.setattr(autostart, "startup_command", lambda _: "safe-test-command")
    autostart.set_gui_startup(settings, True, registry)
    assert autostart.status(settings, registry)["gui_enabled"]
    text = autostart.script_path(settings).read_text(encoding="utf-8-sig")
    assert "'gui'" in text and "'--disable-terminal'" in text
    assert "cloud-agent" not in text and "--access" not in text
    autostart.set_gui_startup(settings, False, registry)
    assert not registry.values and not autostart.script_path(settings).exists()
    onboarding.save_mode(settings, "offline")
    autostart.run(settings, "enable", backend=registry)
    previous = autostart.script_path(settings).read_bytes()
    with pytest.raises(CommandError):
        autostart.set_gui_startup(settings, True, registry)
    assert autostart.script_path(settings).read_bytes() == previous


def test_agent_refusal_reports_setup_needed_without_retry(controller):
    controller.children["cloud"] = SimpleNamespace(poll=lambda: 2)
    result = controller.status()
    assert result["cloud_start_refused"]
    assert not result["cloud_running"]


@pytest.mark.parametrize("cloud", [False, True])
def test_gui_startup_can_explicitly_convert_only_a_verified_owned_entry(
    tmp_path, monkeypatch, cloud
):
    settings = Settings(tmp_path / "home", tmp_path / "work")
    registry = Registry()
    monkeypatch.setattr(autostart, "startup_command", lambda _: "safe-test-command")
    monkeypatch.setattr(autostart, "installation", lambda: None)
    settings.home.mkdir()
    pair = dict(relay="https://staging.example.workers.dev", device_id="a" * 32)
    (settings.home / "cloud-pairing.json").write_text(json.dumps(pair))
    state = settings.home / "state"
    state.mkdir()
    preference = state / "setup-connection.json"
    before = b'{"reconnect":false,"synthetic":"preserve"}'
    preference.write_bytes(before)
    autostart.write_script(settings, cloud_agent=cloud)
    name = autostart.identity(settings.home)
    registry.values[name] = ("safe-test-command", registry.REG_SZ)
    original = autostart.script_path(settings).read_bytes()
    with pytest.raises(CommandError, match="preserved"):
        autostart.set_gui_startup(settings, True, registry)
    with pytest.raises(CommandError, match="preserved"):
        autostart.set_gui_startup(settings, False, registry, replace_owned=True)
    assert autostart.script_path(settings).read_bytes() == original
    autostart.set_gui_startup(settings, True, registry, replace_owned=True)
    assert autostart.status(settings, registry)["gui_enabled"]
    assert preference.read_bytes() == before
    assert not (state / "computer-access.dpapi").exists()
    assert registry.values[name] == ("safe-test-command", registry.REG_SZ)
    autostart.set_gui_startup(settings, False, registry)
    assert not registry.values


def test_gui_startup_conversion_preserves_custom_entry(tmp_path, monkeypatch):
    settings = Settings(tmp_path / "home", tmp_path / "work")
    registry = Registry()
    monkeypatch.setattr(autostart, "startup_command", lambda _: "safe-test-command")
    monkeypatch.setattr(autostart, "installation", lambda: None)
    autostart.write_script(settings)
    helper = autostart.script_path(settings)
    before = helper.read_bytes()
    name = autostart.identity(settings.home)
    registry.values[name] = ("custom-command", registry.REG_SZ)
    with pytest.raises(CommandError, match="preserved"):
        autostart.set_gui_startup(settings, True, registry, replace_owned=True)
    assert registry.values[name][0] == "custom-command"
    assert helper.read_bytes() == before


def test_new_windows_gui_defaults_and_opt_out(tmp_path, monkeypatch):
    settings = Settings(tmp_path / "home", tmp_path / "work")
    registry = Registry()
    monkeypatch.setattr(autostart, "startup_command", lambda _: "test helper")
    monkeypatch.setattr(autostart, "installation", lambda: None)
    assert autostart.fresh_profile(settings.home)
    autostart.enable_new_gui(settings, registry)
    helper = autostart.script_path(settings)
    text = helper.read_text(encoding="utf-8-sig")
    assert "'gui'" in text and "'--disable-terminal'" in text
    assert "cloud-agent" not in text and "--detach" not in text
    assert autostart.status(settings, registry)["gui_enabled"]
    ctl = DesktopController(settings.home, monitor=False)
    ctl.close()
    autostart.set_gui_startup(settings, False, registry)
    assert not registry.values and not helper.exists()
    assert not autostart.fresh_profile(settings.home)


def test_startup_preserves_existing_user_entries_and_helpers(tmp_path, monkeypatch):
    settings = Settings(tmp_path / "home", tmp_path / "work")
    registry = Registry()
    monkeypatch.setattr(autostart, "startup_command", lambda _: "test helper")
    monkeypatch.setattr(autostart, "installation", lambda: None)
    name = autostart.identity(settings.home)
    registry.values[name] = ("custom command", registry.REG_SZ)
    autostart.enable_new_gui(settings, registry)
    assert registry.values[name][0] == "custom command"
    with pytest.raises(CommandError, match="preserved"):
        autostart.set_gui_startup(settings, False, registry)
    registry.values.clear()
    autostart.write_script(settings)
    before = autostart.script_path(settings).read_bytes()
    autostart.enable_new_gui(settings, registry)
    assert not registry.values
    assert autostart.script_path(settings).read_bytes() == before
