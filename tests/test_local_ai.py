"""Local inference routing, bounds, grant isolation and no replay (no GPU)."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from udb.core import PolicyError
from udb.local_ai import MODEL, LocalAI


@pytest.fixture
def ai(tmp_path, monkeypatch):
    root = tmp_path / "Windows"
    (root / "System32").mkdir(parents=True)
    (root / "System32" / "curl.exe").touch()
    monkeypatch.setenv("SystemRoot", str(root))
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
