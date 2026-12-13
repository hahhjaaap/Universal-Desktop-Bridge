"""Native batch/capture boundaries, including uncertain mutation recovery."""

import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from udb import browser_batch as batches
from udb import browser_capture as capture
from udb import host_client
from udb.browser_click_postcondition import GuardedClickPhaseError
from udb.core import Agent, PolicyError
from udb.host_service import HostService
from udb.resources import Governor

SID = "a" * 32


@pytest.fixture
def engine(tmp_path):
    h = HostService.__new__(HostService)
    h.agent = Agent(tmp_path / "home")
    host_client.atomic_json(h.agent.state / "host-settings.json", {"enabled": True})
    h.folder = h.agent.state / "host"
    h.folder.mkdir()
    h.stop_event = threading.Event()
    h.resource = Governor().update(
        dict(
            at=time.time(),
            cpu_percent=10,
            ram_percent=30,
            available_mib=6000,
            commit_percent=30,
        )
    )
    browser = SimpleNamespace(
        visible=False,
        frozen=False,
        deadline=time.monotonic() + 20,
        sid=Mock(return_value="owned"),
        screenshot=Mock(return_value="cG5n"),
    )
    h.sessions = {SID: dict(kind="browser", object=browser, expires=time.time() + 900)}
    return h


def args(steps=None, rid="test-1"):
    return dict(
        session_id=SID,
        tab_id="tab",
        request_id=rid,
        steps=steps or [{"action": "click", "selector": "#submit"}, {"action": "read"}],
    )


def test_batch_uses_one_dispatch_and_never_replays_after_result_eviction(
    engine, monkeypatch
):
    dispatch = Mock(return_value={"ok": True})
    monkeypatch.setattr(batches, "dispatch_browser", dispatch)
    payload = args()
    first = engine.dispatch("browser", dict(payload, action="batch"))
    assert first["state"] == "completed" and first["completed_steps"] == 2
    assert dispatch.call_count == 2
    assert engine.dispatch("browser", dict(payload, action="batch"))["cached_result"]
    engine.batches = batches.BatchRunner()  # Simulates lost in-memory output.
    receipt = engine.dispatch("browser", dict(payload, action="batch"))
    assert receipt["result_available"] is False and not receipt["outcome_unknown"]
    assert dispatch.call_count == 2
    with pytest.raises(PolicyError, match="different actions"):
        engine.dispatch("browser", dict(args([{"action": "reload"}]), action="batch"))
    assert (
        "submit"
        not in next((engine.folder / "batches" / SID).glob("*.json")).read_text()
    )


@pytest.mark.parametrize(
    "steps",
    [
        [],
        [{"action": "batch"}],
        [{"action": "click", "session_id": "other"}],
        [{"action": "upload"}],
        [{"action": "read"}] * 13,
    ],
)
def test_batch_rejects_entire_structure_before_page_input(engine, monkeypatch, steps):
    dispatch = Mock()
    monkeypatch.setattr(batches, "dispatch_browser", dispatch)
    with pytest.raises(PolicyError):
        batches.BatchRunner().run(
            engine, engine.sessions[SID]["object"], dict(args(), steps=steps)
        )
    dispatch.assert_not_called()


@pytest.mark.parametrize(
    "failure",
    [
        RuntimeError("private page detail"),
        {"ok": False},
        {"navigation_timed_out": True},
    ],
)
def test_batch_stops_on_failure_and_retry_does_not_resubmit(
    engine, monkeypatch, failure
):
    dispatch = (
        Mock(side_effect=failure)
        if isinstance(failure, Exception)
        else Mock(return_value=failure)
    )
    monkeypatch.setattr(batches, "dispatch_browser", dispatch)
    runner = batches.BatchRunner()
    result = runner.run(engine, engine.sessions[SID]["object"], args())
    assert result["ok"] is False and result["completed_steps"] == 0
    assert result["failed_index"] == 0 and dispatch.call_count == 1
    runner.run(engine, engine.sessions[SID]["object"], args())
    assert dispatch.call_count == 1 and "private page detail" not in json.dumps(result)


@pytest.mark.parametrize(
    "boundary", ["cancel", "revoke", "handoff", "expired", "stop", "malformed_cancel"]
)
def test_batch_rechecks_owner_state_between_steps(engine, monkeypatch, boundary):
    def first(*_):
        if boundary == "cancel":
            assert batches.cancel(engine.folder, SID, "test-1")[
                "cancellation_requested"
            ]
        elif boundary == "revoke":
            host_client.atomic_json(
                engine.agent.state / "host-settings.json", {"enabled": False}
            )
        elif boundary == "handoff":
            engine.sessions[SID]["object"].visible = True
        elif boundary == "expired":
            engine.sessions[SID]["expires"] = time.time() - 1
        elif boundary == "stop":
            engine.stop_event.set()
        else:
            host_client.atomic_json(
                batches.receipt_path(engine.folder, SID, "test-1").with_suffix(
                    ".cancel"
                ),
                {"expires": "bad"},
            )
        return {"ok": True}

    dispatch = Mock(side_effect=first)
    monkeypatch.setattr(batches, "dispatch_browser", dispatch)
    # Expiry calls native owned cleanup; no actual process exists in this fixture.
    engine._close = Mock()
    result = batches.BatchRunner().run(engine, engine.sessions[SID]["object"], args())
    assert (
        dispatch.call_count == 1 and not result["ok"] and result["completed_steps"] == 1
    )


def test_persisted_running_receipt_reports_uncertainty_without_replay(
    engine, monkeypatch
):
    path = batches.receipt_path(engine.folder, SID, "test-1")
    path.parent.mkdir(parents=True)
    _, digest = batches.prepare(args())
    host_client.atomic_json(
        path, dict(request_id="test-1", digest=digest, state="running")
    )
    dispatch = Mock()
    monkeypatch.setattr(batches, "dispatch_browser", dispatch)
    result = batches.BatchRunner().run(engine, engine.sessions[SID]["object"], args())
    assert result["outcome_unknown"] and not result["result_available"]
    dispatch.assert_not_called()


def test_batch_status_and_cancel_bypass_worker_queue_but_check_live_inventory(
    engine, monkeypatch
):
    path = batches.receipt_path(engine.folder, SID, "test-1")
    path.parent.mkdir(parents=True)
    host_client.atomic_json(
        path, dict(request_id="test-1", state="running", digest="hidden")
    )
    inventory = dict(
        enabled=True,
        worker_ready=True,
        sessions=[dict(session_id=SID, kind="browser", expires=time.time() + 30)],
    )
    monkeypatch.setattr(host_client, "status", lambda _: inventory)
    result = host_client.command(
        engine.agent, "browser", action="batch_status", **args()
    )
    assert result["state"] == "running" and "digest" not in result
    assert host_client.command(
        engine.agent, "browser", action="batch_cancel", **args()
    )["cancellation_requested"]
    inventory["sessions"] = []
    with pytest.raises(PolicyError):
        host_client.command(engine.agent, "browser", action="batch_cancel", **args())


def test_capture_cadence_and_cached_reads_do_not_take_new_screenshots(
    engine, monkeypatch
):
    clock = [100.0]
    monkeypatch.setattr(capture.time, "monotonic", lambda: clock[0])
    cache = capture.CaptureCache()
    cache.start(engine, SID, "tab")
    browser = engine.sessions[SID]["object"]
    original_deadline = browser.deadline
    for _ in range(10):
        cache.tick(engine)
        assert cache.get(SID, "tab")["cached"]
    assert browser.screenshot.call_count == 1
    clock[0] += 1
    cache.tick(engine)
    assert browser.screenshot.call_count == 2 and browser.deadline == original_deadline
    cache.streams[(SID, "tab")]["frame"]["captured_at"] -= 10
    with pytest.raises(PolicyError, match="stale"):
        cache.get(SID, "tab")


@pytest.mark.parametrize(
    "boundary", ["visible", "frozen", "paused", "revoked", "oversized"]
)
def test_capture_stops_serving_frames_when_control_or_capacity_changes(
    engine, boundary
):
    cache = capture.CaptureCache()
    cache.start(engine, SID, "tab")
    row = cache.streams[(SID, "tab")]
    row["next"] = 0
    browser = engine.sessions[SID]["object"]
    if boundary in ("visible", "frozen"):
        setattr(browser, boundary, True)
    elif boundary == "paused":
        engine.resource["admission_ready"] = False
    elif boundary == "revoked":
        host_client.atomic_json(
            engine.agent.state / "host-settings.json", {"enabled": False}
        )
    else:
        browser.screenshot.return_value = "x" * (4 * 1048576 + 1)
    cache.tick(engine)
    with pytest.raises(PolicyError):
        cache.get(SID, "tab")
    if boundary != "oversized":
        assert browser.screenshot.call_count == 1


def test_capture_stream_limit_and_explicit_cleanup(engine):
    cache = capture.CaptureCache()
    for n in range(4):
        cache.start(engine, SID, str(n))
    with pytest.raises(PolicyError, match="four"):
        cache.start(engine, SID, "extra")
    assert cache.stop(SID)["stopped"] and not cache.streams


@pytest.mark.parametrize(
    "steps",
    [
        [
            {
                "action": "click",
                "selector": "#a",
                "observe_after": "read",
                "click_navigation_observe_ms": 100,
            },
            {"action": "fill", "selector": "#b", "value": "must_not_write"},
        ],
        [
            {
                "action": "click",
                "selector": "#a",
                "observe_after": "none",
                "click_navigation_observe_ms": 100,
            }
        ],
        [
            {
                "action": "click",
                "selector": "#a",
                "observe_after": "read",
                "click_navigation_observe_ms": True,
            }
        ],
        [
            {"action": "click", "selector": "#a", "observe_after": "snapshot"},
            {"action": "read"},
        ],
        [
            {
                "action": "click",
                "selector": "#a",
                "observe_after": "untrusted",
                "click_navigation_observe_ms": 100,
            }
        ],
    ],
)
def test_terminal_fast_click_rejects_bad_batch_before_any_input(
    engine, monkeypatch, steps
):
    dispatch = Mock()
    monkeypatch.setattr(batches, "dispatch_browser", dispatch)
    runner = batches.BatchRunner()
    with pytest.raises(PolicyError):
        runner.run(
            engine,
            engine.sessions[SID]["object"],
            args(steps, rid="bad-terminal-fast"),
        )
    dispatch.assert_not_called()
    assert not (engine.folder / "batches" / SID).exists()


def test_fastpath_rejects_short_click_fields_before_any_input(engine, monkeypatch):
    dispatch = Mock()
    monkeypatch.setattr(batches, "dispatch_browser", dispatch)
    plan = [
        {
            "action": "click",
            "step_id": "finish",
            "selector": "#confirm",
            "observe_after": "read",
            "click_navigation_observe_ms": 100,
        }
    ]
    with pytest.raises(PolicyError, match="FastPath does not support"):
        batches.BatchRunner().run(
            engine,
            engine.sessions[SID]["object"],
            dict(args(plan, rid="fastpath-short"), action="fastpath"),
        )
    dispatch.assert_not_called()


def test_terminal_short_click_returns_redacted_observation_without_replay(
    engine, monkeypatch
):
    browser = engine.sessions[SID]["object"]
    browser.snapshot = Mock(return_value={"title": "Panel shown", "elements": []})
    dispatch = Mock(
        side_effect=[
            {"ok": True, "state": "visible"},
            {
                "ok": True,
                "clicked": True,
                "replay_safe": False,
                "navigation_completed": False,
                "navigation_observation_limited": True,
                "navigation_observed_ms": 100,
            },
        ]
    )
    monkeypatch.setattr(batches, "dispatch_browser", dispatch)
    steps = [
        {"action": "wait_for", "selector": "#panel-toggle", "state": "visible"},
        {
            "action": "click",
            "selector": "#panel-toggle",
            "observe_after": "snapshot",
            "click_navigation_observe_ms": 100,
        },
    ]
    payload = args(steps, rid="short-click-good")
    runner = batches.BatchRunner()
    first = runner.run(engine, browser, payload)
    assert first["ok"] and first["state"] == "completed"
    assert dispatch.call_count == 2
    assert browser.snapshot.call_count == 1
    last = first["results"][-1]["result"]
    assert last["clicked"] and last["replay_safe"] is False
    assert last["navigation_observation_limited"] is True
    assert last["observation"]["title"] == "Panel shown"
    assert last["observe_after"] == "snapshot"
    assert runner.run(engine, browser, payload)["cached_result"]
    assert dispatch.call_count == 2
    assert browser.snapshot.call_count == 1


def test_terminal_short_click_failed_observation_is_uncertain_no_replay(
    engine, monkeypatch
):
    browser = engine.sessions[SID]["object"]
    browser.read = Mock(side_effect=RuntimeError("private site detail"))
    dispatch = Mock(
        return_value={
            "ok": True,
            "clicked": True,
            "replay_safe": False,
            "navigation_observation_limited": True,
        }
    )
    monkeypatch.setattr(batches, "dispatch_browser", dispatch)
    steps = [
        {
            "action": "click",
            "selector": "#save",
            "observe_after": "read",
            "click_navigation_observe_ms": 100,
        }
    ]
    payload = args(steps, rid="short-click-uncertain")
    runner = batches.BatchRunner()
    first = runner.run(engine, browser, payload)
    assert first["ok"] is False
    assert first["state"] == "outcome_unknown"
    assert first["failed_index"] == 0
    assert first["results"][0]["result"]["observation_unavailable"] is True
    assert "private site detail" not in json.dumps(first)
    assert runner.run(engine, browser, payload)["cached_result"]
    assert dispatch.call_count == 1


def test_guarded_click_phase_is_returned_only_as_bounded_metadata_without_replay(
    engine, monkeypatch
):
    call = Mock(side_effect=GuardedClickPhaseError("input_dispatch"))
    monkeypatch.setattr(batches, "click_with_postcondition", call)
    steps = [
        {
            "action": "click",
            "step_id": "next",
            "selector": "#next",
            "click_postcondition": {
                "selector": "#page",
                "text": "Page 2",
                "timeout_ms": 1500,
            },
        }
    ]
    payload = dict(args(steps, rid="guarded-phase-275"), action="fastpath")
    runner = batches.BatchRunner()
    first = runner.run(engine, engine.sessions[SID]["object"], payload)
    assert not first["ok"] and first["state"] == "outcome_unknown"
    assert first["failed_index"] == 0 and first["completed_steps"] == 0
    assert first["results"][0]["error_phase"] == "input_dispatch"
    assert "secret" not in json.dumps(first)
    cached = runner.run(engine, engine.sessions[SID]["object"], payload)
    assert cached["replayed"] is False
    assert cached["state"] == "outcome_unknown"
    call.assert_called_once()


def test_fastpath_compiles_once_and_reads_one_receipt_after_eviction(
    engine, monkeypatch
):
    compile_once = Mock(wraps=batches.compile_plan)
    from udb import fastpath

    read = Mock(wraps=fastpath._read_json)
    dispatch = Mock(return_value={"ok": True})
    monkeypatch.setattr(batches, "compile_plan", compile_once)
    monkeypatch.setattr(fastpath, "_read_json", read)
    monkeypatch.setattr(batches, "dispatch_browser", dispatch)
    payload = dict(
        args([{"action": "click", "selector": "#submit"}]), action="fastpath"
    )
    result = engine.dispatch("browser", payload)
    assert result["completed_steps"] == 1 and compile_once.call_count == 1
    engine.batches.results.clear()
    read.reset_mock()
    receipt = engine.dispatch("browser", payload)
    assert not receipt["replayed"] and not receipt["result_available"]
    assert "digest" not in receipt and read.call_count == 1
    assert dispatch.call_count == 1


@pytest.mark.parametrize("invalid", ["null", "{", "[]"])
def test_unreadable_receipt_never_starts_browser_action(engine, monkeypatch, invalid):
    path = batches.receipt_path(engine.folder, SID, "test-1")
    path.parent.mkdir(parents=True)
    path.write_text(invalid)
    dispatch = Mock()
    monkeypatch.setattr(batches, "dispatch_browser", dispatch)
    with pytest.raises(ValueError):
        engine.dispatch("browser", dict(args(), action="batch"))
    dispatch.assert_not_called()
    assert path.read_text() == invalid


@pytest.mark.parametrize("mutate", [False, True])
def test_claim_is_closed_and_mutations_synced_before_first_step(
    engine, monkeypatch, mutate
):
    from udb import fastpath

    sync = Mock(wraps=fastpath.os.fsync)
    monkeypatch.setattr(fastpath.os, "fsync", sync)
    steps = [{"action": "read"}]
    if mutate:
        steps.append({"action": "click", "selector": "#submit"})
    path = batches.receipt_path(engine.folder, SID, "test-1")
    seen = []

    def dispatch(browser, step):
        seen.append((json.loads(path.read_text())["state"], sync.called))
        return {"ok": True}

    monkeypatch.setattr(batches, "dispatch_browser", dispatch)
    result = engine.dispatch("browser", dict(args(steps), action="fastpath"))
    assert result["state"] == "completed"
    assert seen == [("running", mutate)] * len(steps)
