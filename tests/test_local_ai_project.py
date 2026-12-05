import json
import shutil
import subprocess
import sys
from unittest.mock import Mock

import pytest

from udb.core import Agent, PolicyError
from udb.local_ai_project import ProjectOrchestrator


def response(old, new):
    return json.dumps(
        {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {
                        "content": json.dumps({"old": old, "new": new}),
                    },
                }
            ]
        }
    )


@pytest.fixture
def workflow(tmp_path, monkeypatch):
    agent = Agent(tmp_path / "bridge")
    project = tmp_path / "project"
    project.mkdir()
    (project / "app.py").write_bytes(b"def answer():\n    return 1\n")
    (project / "tests").mkdir()
    (project / "tests" / "test_app.py").write_text(
        "import unittest\nfrom app import answer\n"
        "class TestApp(unittest.TestCase):\n"
        "    def test_answer(self):\n        self.assertEqual(answer(), 2)\n",
        encoding="utf-8",
    )
    agent.register_local("fixture", str(project), writable=True)
    monkeypatch.setattr("udb.sandbox.available", lambda: True)
    inference = Mock()
    output = response("return 1", "return 2")

    def reply(grant, action, *, namespace, offset=0, **kwargs):
        assert grant == "owner" and namespace == "project"
        if action == "chat":
            assert "return 1" in kwargs["prompt"]
            return {"job_id": "ai", "status": "running"}
        return {
            "output": output[offset:],
            "next_offset": len(output),
            "status": "exited",
            "exit_code": 0,
        }

    inference.dispatch.side_effect = reply
    return agent, project, ProjectOrchestrator(agent, inference)


def start(orchestrator, **options):
    return orchestrator.dispatch(
        "owner", "start", "request-1", "fixture", "app.py", "Fix answer", **options
    )


def act(orchestrator, action):
    return orchestrator.dispatch("owner", action, "request-1")


@pytest.mark.parametrize("test_runner", ["unittest", "pytest"])
def test_project_workflow_runs_fixed_validation_and_proposes_one_write(
    workflow, tmp_path, monkeypatch, test_runner
):
    agent, project, orchestrator = workflow
    assert start(orchestrator, test_runner=test_runner)["state"] == "generating"
    assert start(orchestrator, test_runner=test_runner)["state"] == "generating"
    assert orchestrator.inference.dispatch.call_count == 1
    reviewed = act(orchestrator, "status")
    assert (
        reviewed["state"] == "candidate_ready" and "+    return 2" in reviewed["diff"]
    )
    with pytest.raises(PolicyError, match="Successful Sandbox tests"):
        act(orchestrator, "propose")

    submitted = act(orchestrator, "validate")
    request_id = submitted["validation_request_id"]
    assert act(orchestrator, "validate")["validation_request_id"] == request_id
    assert agent.request_status(request_id)["status"] == "pending"

    def guest(job_id, payload):
        snapshot = tmp_path / "guest-snapshot"
        shutil.copytree(project, snapshot)
        script = tmp_path / "task.py"
        script.write_text(payload["script"], encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-I", "-B", script],
            cwd=snapshot,
            capture_output=True,
            check=True,
        )
        expected = b"Ran 1 test" if test_runner == "unittest" else b"1 passed"
        assert expected in result.stdout + result.stderr
        assert "return 1" in (project / "app.py").read_text("utf-8")
        return {"job_id": job_id}

    monkeypatch.setattr(agent, "start_job", guest)
    agent.decide_local(request_id, True)
    monkeypatch.setattr(
        agent,
        "job_status",
        lambda job_id: {
            "status": "completed",
            "info": {"result": {"exit_code": 0}},
        },
    )
    assert act(orchestrator, "status")["state"] == "validated"

    other = project / "other.py"
    other.write_text("new_file = True", encoding="utf-8")
    with pytest.raises(PolicyError, match="Project source changed after tests"):
        act(orchestrator, "propose")
    other.unlink()

    write = act(orchestrator, "propose")
    write_id = write["write_request_id"]
    assert write["state"] == "write_submitted"
    assert act(orchestrator, "propose")["write_request_id"] == write_id
    assert "return 1" in (project / "app.py").read_text("utf-8")
    agent.decide_local(write_id, True)
    assert act(orchestrator, "status")["state"] == "applied"
    assert "return 2" in (project / "app.py").read_text("utf-8")
    assert (agent.state / "backups" / f"{write_id}.bak").is_file()


def test_project_workflow_rejects_changed_scope_or_source(workflow):
    agent, project, orchestrator = workflow
    with pytest.raises(PolicyError, match="application source"):
        orchestrator.dispatch(
            "owner",
            "start",
            "request-0",
            "fixture",
            "tests/test_app.py",
            "Change tests",
        )
    start(orchestrator)
    with pytest.raises(PolicyError, match="Unknown workflow"):
        orchestrator.dispatch("other-owner", "status", "request-1")
    with pytest.raises(PolicyError, match="different task"):
        orchestrator.dispatch(
            "owner", "start", "request-1", "fixture", "app.py", "Different task"
        )
    assert act(orchestrator, "status")["state"] == "candidate_ready"
    (project / "app.py").write_text("changed = True", encoding="utf-8")
    with pytest.raises(PolicyError, match="Source changed"):
        act(orchestrator, "validate")
    assert agent.pending_local() == []


def test_invalid_model_edit_cannot_schedule_sandbox_or_write(workflow):
    agent, _, orchestrator = workflow
    start(orchestrator)
    invalid = response("return 1", "return ???")
    orchestrator.inference.dispatch.side_effect = lambda *args, offset=0, **kwargs: {
        "status": "exited",
        "exit_code": 0,
        "output": invalid[offset:],
        "next_offset": len(invalid),
    }
    assert act(orchestrator, "status")["state"] == "invalid_candidate"
    with pytest.raises(PolicyError, match="valid candidate"):
        act(orchestrator, "validate")
    assert agent.pending_local() == []
