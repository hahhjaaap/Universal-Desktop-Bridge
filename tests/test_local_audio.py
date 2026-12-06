from unittest.mock import Mock, call

import pytest

from udb.core import PolicyError
from udb.local_audio import ENCODER, MODEL, LocalAudio, PromptRejected, request

JOB = "c59f2bd8-3653-4830-b7da-05eceeb74b2c"


def service():
    def call(path, payload=None):
        if path == "/object_info/CheckpointLoaderSimple":
            return {
                "CheckpointLoaderSimple": {
                    "input": {"required": {"ckpt_name": [[MODEL]]}}
                }
            }
        if path == "/object_info/CLIPLoader":
            return {"CLIPLoader": {"input": {"required": {"clip_name": [[ENCODER]]}}}}
        if path == "/queue":
            return {"queue_running": [], "queue_pending": []}
        if path == "/prompt":
            return {"prompt_id": JOB}
        if path == "/history/" + JOB:
            return {}
        raise AssertionError(path)

    qwen = Mock(
        side_effect=lambda p: (
            {"status": "ok", "service": "strata", "loaded": False}
            if p == "/health"
            else {"activity": {"in_flight": 0}}
        )
    )
    return LocalAudio(Mock(side_effect=call), qwen)


def generate(a, grant="owner", **kwargs):
    return a.dispatch(
        grant, "generate", prompt="shield", request_id="audio-test-1", **kwargs
    )


def test_generate_replay_and_grant_isolation():
    a = service()
    result = generate(a)
    assert result["job_id"] == JOB
    assert "spec" not in result and "digest" not in result
    assert generate(a)["receipt"] is True
    assert len([c for c in a.call.call_args_list if c.args[0] == "/prompt"]) == 1
    assert a.dispatch("other", "list") == {"jobs": []}
    with pytest.raises(PolicyError):
        a.dispatch("other", "read", job_id=JOB)
    with pytest.raises(PolicyError):
        generate(a, seconds=6)


def test_limits_and_busy_qwen():
    a = service()
    with pytest.raises(PolicyError):
        generate(a, seconds=31)
    a.qwen = Mock(return_value={"status": "ok", "service": "strata", "loaded": True})
    with pytest.raises(PolicyError):
        generate(a)
    a.qwen.assert_called_once_with("/health")
    assert not any(c.args[0] == "/prompt" for c in a.call.call_args_list)


@pytest.mark.parametrize("extension", [".flac", "_.flac"])
def test_read_scopes_output(extension):
    a = service()
    generate(a)
    prefix = a.call.call_args.args[1]["prompt"]["8"]["inputs"]["filename_prefix"]
    filename = prefix.rsplit("/", 1)[-1] + "_00001" + extension
    h = {
        "status": {"status_str": "success"},
        "outputs": {
            "8": {
                "audio": [
                    {
                        "filename": filename,
                        "subfolder": "audio/udb",
                        "type": "output",
                    }
                ]
            }
        },
    }
    a.call = Mock(return_value={JOB: h})
    result = a.dispatch("owner", "read", job_id=JOB)
    assert result["status"] == "success"
    assert result["files"] == ["audio/udb/" + filename]


def test_reject_unexpected_output():
    a = service()
    generate(a)
    h = {
        "status": {"status_str": "success"},
        "outputs": {
            "8": {
                "audio": [
                    {
                        "filename": "../secret.flac",
                        "subfolder": "audio/udb",
                        "type": "output",
                    }
                ]
            }
        },
    }
    a.call = Mock(return_value={JOB: h})
    with pytest.raises(PolicyError):
        a.dispatch("owner", "read", job_id=JOB)


def test_unknown_submission_not_replayed():
    a = service()
    old = a.call.side_effect

    def fail(path, payload=None):
        if path == "/prompt":
            raise PolicyError("network")
        return old(path, payload)

    a.call.side_effect = fail
    with pytest.raises(PolicyError):
        generate(a)
    assert generate(a)["status"] == "submission_unknown"


def test_common_paths_skip_unneeded_discovery_requests():
    a = service()
    assert a.dispatch("owner", "models") == {
        "models": [{"id": MODEL, "encoder": ENCODER}]
    }
    assert a.call.call_args_list == [
        call("/object_info/CheckpointLoaderSimple"),
        call("/object_info/CLIPLoader"),
    ]
    a.call.reset_mock()
    generate(a)
    assert [entry.args[0] for entry in a.call.call_args_list] == ["/queue", "/prompt"]
    assert a.qwen.call_args_list == [call("/health"), call("/v1/status")]


def test_lost_submit_response_recovers_from_job_id_without_resending():
    a = service()
    original = a.call.side_effect
    jobs = set()

    def runtime(path, payload=None):
        if path == "/prompt":
            jobs.add(payload["prompt_id"])
            raise PolicyError("connection lost")
        if path.startswith("/history/"):
            return {}
        if path == "/queue":
            return {"queue_running": [[0, jid] for jid in jobs], "queue_pending": []}
        return original(path, payload)

    a.call.side_effect = runtime
    with pytest.raises(PolicyError, match="connection lost"):
        generate(a)
    receipt = a.dispatch("owner", "list")["jobs"][0]
    assert receipt["status"] == "submission_unknown"
    assert receipt["job_id"] in jobs
    assert a.dispatch("owner", "read", job_id=receipt["job_id"])["status"] == "running"
    assert generate(a)["status"] == "running"
    assert sum(entry.args[0] == "/prompt" for entry in a.call.call_args_list) == 1


def test_explicit_validation_rejection_can_be_retried(monkeypatch):
    connection = Mock()
    connection.getresponse.return_value.status = 400
    connection.getresponse.return_value.read.return_value = (
        b'{"error":{"type":"prompt_outputs_failed_validation"},"node_errors":{}}'
    )
    monkeypatch.setattr(
        "udb.local_audio.http.client.HTTPConnection", Mock(return_value=connection)
    )
    a = service()
    original = a.call.side_effect
    a.call.side_effect = lambda path, payload=None: (
        request(path, payload) if path == "/prompt" else original(path, payload)
    )
    with pytest.raises(PromptRejected):
        generate(a)
    connection.close.assert_called_once()
    assert a.dispatch("owner", "list") == {"jobs": []}
    a.call.side_effect = original
    assert generate(a)["status"] == "queued"


def test_pending_cancel_retains_uncertain_outcome_without_duplicate_delete():
    a = service()
    generate(a)
    pending = [[0, JOB]]

    def runtime(path, payload=None):
        if path == "/queue":
            if payload is None:
                return {"queue_running": [], "queue_pending": pending}
            assert payload == {"delete": [JOB]}
            pending.clear()
            return {}
        assert path == "/history/" + JOB
        return {}

    a.call.side_effect = runtime
    result = a.dispatch("owner", "cancel", job_id=JOB)
    assert result["status"] == "outcome_unknown"
    assert result["cancel_requested"] and not result["cancel_verified"]
    assert a.dispatch("owner", "cancel", job_id=JOB) == result
    assert a.call.call_args_list.count(call("/queue", {"delete": [JOB]})) == 1
