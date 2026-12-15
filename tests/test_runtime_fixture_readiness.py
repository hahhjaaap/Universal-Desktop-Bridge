"""Disposable Windows host fixture waits for an actual ready heartbeat."""

import pytest

from tools import check_runtime_scenarios as scenarios
from udb import host_client
from udb.core import Agent, PolicyError


class FakeProcess:
    def __init__(self, exit_code=None):
        self.exit_code = exit_code

    def poll(self):
        return self.exit_code


def test_waits_for_matching_session_and_enabled_host(monkeypatch):
    session_id = "a" * 32
    replies = iter(
        [
            {"worker_ready": False, "enabled": True, "sessions": []},
            {
                "worker_ready": True,
                "enabled": True,
                "sessions": [{"session_id": "b" * 32, "kind": "browser"}],
            },
            {
                "worker_ready": True,
                "enabled": False,
                "sessions": [{"session_id": session_id, "kind": "browser"}],
            },
            {
                "worker_ready": True,
                "enabled": True,
                "sessions": [{"session_id": session_id, "kind": "browser"}],
            },
        ]
    )
    seen = []
    monkeypatch.setattr(
        scenarios, "host_status", lambda agent: (seen.append(agent), next(replies))[1]
    )
    monkeypatch.setattr(scenarios.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        scenarios, "host_command", lambda *_a, **_kw: pytest.fail("Unexpected RPC")
    )
    agent = object()
    scenarios._wait_for_fixture_host(agent, FakeProcess(), session_id, timeout=5)
    assert seen == [agent] * 4


def test_fixture_worker_exit_does_not_attempt_a_browser_mutation(monkeypatch):
    monkeypatch.setattr(
        scenarios,
        "host_status",
        lambda *_: pytest.fail("Should not check exited worker"),
    )
    with pytest.raises(RuntimeError, match="exited before host readiness"):
        scenarios._wait_for_fixture_host(object(), FakeProcess(7), "a" * 32)


def test_fixture_timeout_is_bounded_without_rpc_replay(monkeypatch):
    monkeypatch.setattr(
        scenarios, "host_command", lambda *_a, **_kw: pytest.fail("Unexpected RPC")
    )
    with pytest.raises(RuntimeError, match="heartbeat did not become ready"):
        scenarios._wait_for_fixture_host(object(), FakeProcess(), "a" * 32, timeout=0)


def test_not_ready_is_distinct_from_any_post_publication_error(tmp_path, monkeypatch):
    agent = Agent(tmp_path / "host-home")
    monkeypatch.setattr(
        host_client, "status", lambda _: {"worker_ready": False, "enabled": True}
    )

    def unexpected(*_args, **_kwargs):
        pytest.fail("A failed preflight must not publish a command")

    monkeypatch.setattr(host_client, "atomic_json", unexpected)
    monkeypatch.setattr(host_client, "InboxWake", unexpected)
    with pytest.raises(host_client.HostNotReady, match="start the background agent"):
        host_client.command(agent, "browser", action="click", selector="#next")
    assert not (agent.state / "host" / "inbox").exists()


def test_qa_recovers_only_from_preflight_refusal(monkeypatch):
    session_id = "a" * 32
    args = {"session_id": session_id, "action": "click", "selector": "#next"}
    calls = []
    published = []

    def command(agent, op, **kw):
        calls.append((agent, op, kw))
        if len(calls) == 1:
            raise host_client.HostNotReady("unavailable before publishing")
        published.append(kw)
        return {"ok": True}

    status_reads = []
    monkeypatch.setattr(scenarios, "host_command", command)

    def status(agent):
        status_reads.append(agent)
        return {
            "worker_ready": True,
            "enabled": True,
            "sessions": [{"session_id": session_id, "kind": "browser"}],
        }

    monkeypatch.setattr(scenarios, "host_status", status)
    agent = object()
    assert scenarios._fixture_command(FakeProcess(), agent, "browser", **args) == {
        "ok": True
    }
    assert calls == [(agent, "browser", args)] * 2
    assert status_reads == [agent]
    assert published == [args]


@pytest.mark.parametrize(
    "message",
    [
        "Run udb to start the background agent first",
        "Host operation timed out; inspect host status before retrying a write",
    ],
)
def test_qa_never_replays_generic_policy_error(monkeypatch, message):
    calls = []

    def command(*args, **kwargs):
        calls.append((args, kwargs))
        raise PolicyError(message)

    monkeypatch.setattr(scenarios, "host_command", command)
    monkeypatch.setattr(
        scenarios, "host_status", lambda *_: pytest.fail("Unknown outcome")
    )
    with pytest.raises(PolicyError) as exc:
        scenarios._fixture_command(
            FakeProcess(), object(), "browser", session_id="a" * 32, action="click"
        )
    assert type(exc.value) is PolicyError
    assert str(exc.value) == message
    assert len(calls) == 1


def test_qa_does_not_resubmit_after_worker_exit(monkeypatch):
    calls = []

    def command(*args, **kwargs):
        calls.append((args, kwargs))
        raise host_client.HostNotReady("unavailable before publishing")

    monkeypatch.setattr(scenarios, "host_command", command)
    monkeypatch.setattr(
        scenarios, "host_status", lambda *_: pytest.fail("Worker already exited")
    )
    with pytest.raises(RuntimeError, match="exited before host readiness"):
        scenarios._fixture_command(
            FakeProcess(7), object(), "browser", session_id="a" * 32, action="click"
        )
    assert len(calls) == 1


def test_qa_repeated_preflight_refusals_remain_bounded(monkeypatch):
    calls = []
    waits = []

    def command(*args, **kwargs):
        calls.append((args, kwargs))
        raise host_client.HostNotReady("unavailable before publishing")

    monkeypatch.setattr(scenarios, "host_command", command)
    monkeypatch.setattr(
        scenarios, "_wait_for_fixture_host", lambda *args: waits.append(args)
    )
    with pytest.raises(host_client.HostNotReady):
        scenarios._fixture_command(
            FakeProcess(), object(), "browser", session_id="a" * 32, action="click"
        )
    assert len(calls) == 3
    assert len(waits) == 2
