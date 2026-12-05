from unittest.mock import Mock

import pytest

from udb.core import PolicyError
from udb.local_audio import ENCODER, MODEL, LocalAudio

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
    assert not any(c.args[0] == "/prompt" for c in a.call.call_args_list)


def test_read_scopes_output():
    a = service()
    row = generate(a)
    h = {
        "status": {"status_str": "success"},
        "outputs": {
            "8": {
                "audio": [
                    {
                        "filename": row["token"] + "_00001.flac",
                        "subfolder": "audio/udb",
                        "type": "output",
                    }
                ]
            }
        },
    }
    a.call = Mock(return_value={JOB: h})
    assert a.dispatch("owner", "read", job_id=JOB)["status"] == "success"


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
