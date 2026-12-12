"""Local inference routing, bounds, grant isolation and no replay (no GPU)."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from udb.core import PolicyError
from udb.local_ai import LocalAI

MODEL = "qwen4-35b-a3b-poly"


@pytest.fixture
def ai(tmp_path, monkeypatch):
    root = tmp_path / "Windows"
    (root / "System32").mkdir(parents=True)
    (root / "System32" / "curl.exe").touch()
    monkeypatch.setenv("SystemRoot", str(root))
    monkeypatch.setenv("UDB_HOME", str(tmp_path))
    jobs = Mock()

    def launch(*, before_launch, **kwargs):
        before_launch()
        return {"job_id": "owned", "status": "running", "replay_safe": False}

    jobs.start.side_effect = launch
    jobs.process.return_value = {"status": "exited", "exit_code": 0}
    request = Mock(
        side_effect=lambda path: (
            {
                "status": "ok",
                "loaded": True,
                "model": MODEL,
                "service": "strata",
                "max_context": 65536,
            }
            if path == "/health"
            else {
                "activity": {"in_flight": 0},
                "last_timings": {"predicted_per_second": 25},
            }
        )
    )
    return LocalAI(jobs, SimpleNamespace(path=Path), request)


def test_chat_uses_fixed_loopback_and_owned_job(ai):
    result = ai.dispatch(
        "grant", "chat", prompt="test --url https://invalid", request_id="test-0001"
    )
    assert result["job_id"] == "owned"
    args = ai.jobs.start.call_args.kwargs
    assert args["program"].endswith("curl.exe")
    assert args["arguments"][0] == "--disable"
    assert args["arguments"][-1] == "http://127.0.0.1:8097/v1/chat/completions"
    assert args["grant"] == "grant"
    assert "--noproxy" in args["arguments"]
    assert ai.dispatch(
        "grant", "chat", prompt="test --url https://invalid", request_id="test-0001"
    )["receipt"]
    assert ai.jobs.start.call_count == 1
    with pytest.raises(PolicyError, match="different arguments"):
        ai.dispatch("grant", "chat", prompt="different", request_id="test-0001")


def test_model_listing_uses_only_model_health(ai):
    assert ai.dispatch("grant", "models") == {
        "models": [{"id": MODEL, "max_context": 65536}]
    }
    ai.request.assert_called_once_with("/health")


def test_compact_routes_chat_and_unloads_only_after_idle(ai):
    model = "qwen4-35b-a3b-compact"
    loaded = True

    def request(path, **options):
        nonlocal loaded
        if path == "/health":
            return {
                "model": model,
                "loaded": loaded,
                "status": "ok",
                "service": "strata",
            }
        if path == "/unload":
            assert options == {"model": model}
            loaded = False
            return {}
        return {"activity": {"in_flight": 0}}

    ai.request.side_effect = request
    ai.dispatch("grant", "chat", prompt="test", request_id="compact-001")
    args = ai.jobs.start.call_args.kwargs["arguments"]
    assert json.loads(args[args.index("--data-binary") + 1])["model"] == model
    ai.jobs.process.return_value = {"status": "running"}
    with pytest.raises(PolicyError, match="still active"):
        ai.dispatch("grant", "unload")
    ai.jobs.process.return_value = {"status": "exited"}
    assert ai.dispatch("grant", "unload")["loaded"] is False
    assert ai.dispatch("grant", "status")["model"] == model
    assert ai.dispatch("grant", "unload")["memory_release_verified"] is False
    assert sum(call.args == ("/unload",) for call in ai.request.call_args_list) == 1
    assert ai.dispatch("grant", "chat", prompt="test", request_id="compact-001")[
        "receipt"
    ]
    with pytest.raises(PolicyError, match="Load a model"):
        ai.dispatch("grant", "chat", prompt="test", request_id="compact-002")


def test_model_switch_uses_new_id_and_preserves_existing_receipt(ai):
    model = "experimental/first:quant"

    def request(path):
        if path == "/health":
            return {"status": "ok", "service": "strata", "model": model, "loaded": True}
        return {"model": model, "activity": {"in_flight": 0}}

    ai.request.side_effect = request
    assert (
        ai.dispatch("grant", "chat", prompt="test", request_id="switch-001")["model"]
        == model
    )
    model = "experimental-second"
    assert (
        ai.dispatch("grant", "chat", prompt="test", request_id="switch-001")["model"]
        == "experimental/first:quant"
    )
    assert (
        ai.dispatch("grant", "chat", prompt="test", request_id="switch-002")["model"]
        == model
    )
    args = ai.jobs.start.call_args.kwargs["arguments"]
    assert json.loads(args[args.index("--data-binary") + 1])["model"] == model
    assert ai.jobs.start.call_count == 2


def test_model_change_during_status_does_not_launch(ai):
    ai.request.side_effect = [
        {"status": "ok", "service": "strata", "model": "first", "loaded": True},
        {"model": "second", "activity": {"in_flight": 0}},
    ]
    with pytest.raises(PolicyError, match="changed models"):
        ai.dispatch("grant", "chat", prompt="test", request_id="switch-003")
    ai.jobs.start.assert_not_called()


@pytest.mark.parametrize("model", [None, "", "with\nnewline", "x" * 193])
def test_invalid_model_discovery_is_refused(ai, model):
    ai.request.side_effect = None
    ai.request.return_value = {
        "status": "ok",
        "service": "strata",
        "model": model,
        "loaded": True,
    }
    with pytest.raises(PolicyError, match="PolyStrata model health"):
        ai.dispatch("grant", "models")


def test_owner_header_passed_by_filename_without_token_on_command_line(ai, tmp_path):
    token = "placeholder-testing-token-0001"
    header = tmp_path / "local-ai.header"
    header.write_text(f"Authorization: Bearer {token}\n", encoding="ascii")
    ai.dispatch("grant", "chat", prompt="test", request_id="compact-001")
    args = ai.jobs.start.call_args.kwargs["arguments"]
    assert "@" + str(header) in args
    assert all(token not in argument for argument in args)


def test_project_receipt_is_reserved_before_launch_and_can_be_released(ai):
    reserve = Mock(side_effect=PolicyError("already reserved"))
    args = dict(prompt="A change", request_id="project-01", namespace="project")
    with pytest.raises(PolicyError, match="already reserved"):
        ai.dispatch("grant", "chat", before_launch=reserve, **args)
    assert ai.dispatch("grant", "list", namespace="project") == {"jobs": []}
    reserve.side_effect = None
    created = ai.dispatch("grant", "chat", before_launch=reserve, **args)
    ai.release_project_receipt("other-grant", "project-01", created["job_id"])
    assert ai.dispatch("grant", "list", namespace="project")["jobs"]
    ai.release_project_receipt("grant", "project-01", created["job_id"])
    assert ai.dispatch("grant", "list", namespace="project") == {"jobs": []}


def test_no_other_grant_or_foreign_job(ai):
    ai.dispatch("one", "chat", prompt="hello", request_id="test-0002")
    assert ai.dispatch("two", "list") == {"jobs": []}
    for action in ("read", "cancel"):
        with pytest.raises(PolicyError, match="Unknown local AI job"):
            ai.dispatch("two", action, job_id="owned")
        with pytest.raises(PolicyError, match="Unknown local AI job"):
            ai.dispatch("one", action, job_id="foreign")
    assert (
        ai.dispatch("one", "cancel", job_id="owned")["server_cancel_verified"] is False
    )


def test_busy_and_invalid_limits_do_not_launch(ai):
    ai.request.side_effect = lambda path: (
        {"status": "ok", "loaded": True, "model": MODEL, "service": "strata"}
        if path == "/health"
        else {"activity": {"in_flight": 1}}
    )
    with pytest.raises(PolicyError, match="busy"):
        ai.dispatch("one", "chat", prompt="hello", request_id="test-0003")
    with pytest.raises(PolicyError, match="max_tokens"):
        ai.dispatch(
            "one", "chat", prompt="hello", request_id="test-0004", max_tokens=True
        )
    with pytest.raises(PolicyError, match="Prompt"):
        ai.dispatch("one", "chat", prompt="x" * 12001, request_id="test-0005")
    ai.jobs.start.assert_not_called()


def test_uncertain_launch_not_replayed(ai):
    def uncertain(*, before_launch, **kwargs):
        before_launch()
        raise OSError("unknown launch outcome")

    ai.jobs.start.side_effect = uncertain
    with pytest.raises(OSError):
        ai.dispatch("one", "chat", prompt="hello", request_id="test-0006")
    assert (
        ai.dispatch("one", "chat", prompt="hello", request_id="test-0006")["status"]
        == "outcome_unknown"
    )
    with pytest.raises(PolicyError, match="uncertain"):
        ai.dispatch("one", "chat", prompt="hello", request_id="test-0007")
    assert ai.jobs.start.call_count == 1


def test_prelaunch_rejection_leaves_request_retryable(ai):
    launch = ai.jobs.start.side_effect
    ai.jobs.start.side_effect = PolicyError("Maximum 10 commands")
    with pytest.raises(PolicyError, match="Maximum 10"):
        ai.dispatch("grant", "chat", prompt="hello", request_id="test-0008")
    assert ai.dispatch("grant", "list") == {"jobs": []}
    ai.jobs.start.side_effect = launch
    result = ai.dispatch("grant", "chat", prompt="hello", request_id="test-0008")
    assert result["job_id"] == "owned"
