"""Bounded, owner-gated inference against the local PolyStrata service.

No caller-selected URL, executable, file path, API key, shell or tool execution.
Inference runs in the existing supervised Windows Jobs pool. Model output is
untrusted data. The local service must already be running.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import threading
from pathlib import Path

from .config import checked, default_home
from .core import PolicyError

HOST = "127.0.0.1"
PORT = 8097
MODEL = "qwen4-35b-a3b-poly"
MODELS = (MODEL, "qwen4-35b-a3b-compact")
MAX_RESPONSE = 256 * 1024
MAX_PROMPT_BYTES = 12000
MAX_RECEIPTS = 128
ACTIONS = ("models", "status", "chat", "list", "read", "cancel", "unload")


def _local_credential():
    """Read an optional owner-provisioned, single-purpose curl header."""
    try:
        path = checked(default_home() / "local-ai.header")
        if not path.exists():
            return None, None
        if not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError
        with path.open("rb") as stream:
            raw = stream.read(512)
        match = re.fullmatch(
            rb"Authorization: Bearer ([A-Za-z0-9._~-]{16,256})\r?\n?", raw
        )
        if match is None:
            raise ValueError
        return path, "Bearer " + match[1].decode("ascii")
    except (OSError, ValueError):
        raise PolicyError("Invalid owner local AI credential file") from None


def get_json(path):
    if path not in ("/health", "/v1/status", "/unload"):
        raise PolicyError("Unknown local AI endpoint")
    unload = path == "/unload"
    conn = http.client.HTTPConnection(HOST, PORT, timeout=15 if unload else 3)
    try:
        _, auth = _local_credential()
        headers = {"Connection": "close", "Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = auth
        conn.request(
            "POST" if unload else "GET",
            "/v1/unload" if unload and auth else path,
            body="{}" if unload else None,
            headers=headers,
        )
        response = conn.getresponse()
        if unload and response.status == 409:
            raise PolicyError("Local AI became busy before unload")
        if response.status != 200:
            raise PolicyError("Local AI endpoint unavailable")
        raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise PolicyError("Local AI status exceeds response limit")
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise PolicyError("Invalid local AI status")
        return result
    except (OSError, ValueError, http.client.HTTPException):
        raise PolicyError(
            "Local AI unavailable or invalid response; inspect server"
        ) from None
    finally:
        conn.close()


def _metrics(value, keys):
    if not isinstance(value, dict):
        return {}
    return {key: value[key] for key in keys if type(value.get(key)) in (int, float)}


class LocalAI:
    def __init__(self, jobs, files, request=get_json):
        self.jobs = jobs
        self.files = files
        self.request = request
        self.lock = threading.RLock()
        self.receipts = {}

    def release_project_receipt(self, grant, request_id, job_id):
        """The orchestrator calls this after storing the result in its journal."""
        key = (grant, "project", request_id)
        with self.lock:
            row = self.receipts.get(key)
            if row is not None and row["result"].get("job_id") == job_id:
                del self.receipts[key]

    def _model_health(self):
        health = self.request("/health")
        if (
            health.get("status") != "ok"
            or type(health.get("loaded")) is not bool
            or health.get("model") not in MODELS
            or health.get("service") != "strata"
        ):
            raise PolicyError(
                "Expected an allowlisted PolyStrata Qwen4 model on loopback port 8097"
            )
        return {
            "id": health["model"],
            "loaded": health["loaded"],
            "max_context": health.get("max_context")
            if type(health.get("max_context")) is int
            else None,
        }

    def status(self):
        model = self._model_health()
        status = self.request("/v1/status")
        return {
            "model": model["id"],
            "loaded": model["loaded"],
            "max_context": model["max_context"],
            "activity": _metrics(status.get("activity"), ("requests", "in_flight")),
            "last_timings": _metrics(
                status.get("last_timings"),
                (
                    "cache_n",
                    "prompt_n",
                    "prompt_per_second",
                    "predicted_n",
                    "predicted_per_second",
                    "draft_n",
                    "draft_n_accepted",
                ),
            ),
        }

    def _require_no_pending_job(self):
        for row in self.receipts.values():
            result = row["result"]
            jid = result.get("job_id")
            if result.get("status") == "outcome_unknown":
                raise PolicyError(
                    "Previous AI launch uncertain; inspect before starting"
                )
            if jid:
                try:
                    observed = self.jobs.process("read", jid, 0)
                except PolicyError:
                    # Jobs evicts completed records only.
                    continue
                if observed.get("status") in ("running", "cleanup_failed"):
                    raise PolicyError("A local AI job is still active")

    def _idle_status(self):
        self._require_no_pending_job()
        state = self.status()
        if state["activity"].get("in_flight") != 0:
            raise PolicyError("Local AI busy or activity unknown; do not interrupt")
        return state

    def dispatch(
        self,
        grant,
        action,
        prompt="",
        request_id="",
        max_tokens=1024,
        timeout_seconds=600,
        job_id="",
        offset=0,
        *,
        namespace="chat",
        before_launch=None,
    ):
        if action not in ACTIONS:
            raise PolicyError("Unknown local AI action")
        if action == "status":
            return self.status()
        if action == "models":
            model = self._model_health()
            model.pop("loaded")
            return {"models": [model]}
        with self.lock:
            if action == "unload":
                state = self._idle_status()
                if state["loaded"]:
                    self.request("/unload")
                    state = self._idle_status()
                    if state["loaded"]:
                        raise PolicyError("Local AI unload was not verified")
                return dict(state, memory_release_verified=False)
            if action == "list":
                return {
                    "jobs": [
                        dict(request_id=key[2], **row["result"])
                        for key, row in self.receipts.items()
                        if key[:2] == (grant, namespace)
                    ]
                }
            if action in ("read", "cancel"):
                if not job_id or not any(
                    key[:2] == (grant, namespace)
                    and row["result"].get("job_id") == job_id
                    for key, row in self.receipts.items()
                ):
                    raise PolicyError("Unknown local AI job for current owner grant")
                if action == "read":
                    return self.jobs.process("read", job_id, offset, utf8_chunks=True)
                result = self.jobs.process("stop", job_id)
                return dict(result, server_cancel_verified=False)
            if not isinstance(request_id, str) or not re.fullmatch(
                r"[A-Za-z0-9_-]{8,80}", request_id
            ):
                raise PolicyError(
                    "chat requires a stable request_id (8..80 safe characters)"
                )
            if (
                not isinstance(prompt, str)
                or not prompt.strip()
                or "\0" in prompt
                or len(prompt.encode("utf-8")) > MAX_PROMPT_BYTES
            ):
                raise PolicyError("Prompt must contain 1..12000 UTF-8 bytes")
            if type(max_tokens) is not int or not 1 <= max_tokens <= 4096:
                raise PolicyError("max_tokens must be 1..4096")
            if type(timeout_seconds) is not int or not 5 <= timeout_seconds <= 900:
                raise PolicyError("timeout_seconds must be 5..900")
            params = {
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": max_tokens,
                "stream": False,
                "temperature": 0.2,
                "reasoning_effort": "low",
            }
            digest = hashlib.sha256(
                (
                    json.dumps(params, ensure_ascii=False) + "\n" + str(timeout_seconds)
                ).encode("utf-8")
            ).hexdigest()
            key = (grant, namespace, request_id)
            prior = self.receipts.get(key)
            if prior is not None:
                if prior["digest"] != digest:
                    raise PolicyError(
                        "Request ID already used with different arguments"
                    )
                return dict(prior["result"], replayed=False, receipt=True)
            if len(self.receipts) >= MAX_RECEIPTS:
                raise PolicyError(
                    "Local AI receipt limit reached; owner must restart bridge"
                )
            state = self._idle_status()
            if not state["loaded"]:
                raise PolicyError("Load Qwen4 locally before submitting inference")
            payload = json.dumps(
                dict(model=state["model"], **params), ensure_ascii=False
            )
            if len(payload) > 18000:
                raise PolicyError("Encoded prompt exceeds Windows job argument budget")
            # Fixed system executable, not PATH lookup or a shell. The existing
            # Jobs manager validates the executable and supervises its process.
            root = os.environ.get("SystemRoot")
            if not root:
                raise PolicyError("Windows SystemRoot is unavailable")
            curl = Path(root) / "System32" / "curl.exe"
            if not curl.is_absolute() or not curl.is_file():
                raise PolicyError("Windows system curl.exe is unavailable")
            cwd = str(self.files.path(str(Path.home())))
            args = [
                "--disable",
                "--silent",
                "--show-error",
                "--fail-with-body",
                "--noproxy",
                "*",
                "--proto",
                "=http",
                "--connect-timeout",
                "3",
                "--max-time",
                str(timeout_seconds),
                "--header",
                "Content-Type: application/json",
                "--data-binary",
                payload,
                f"http://{HOST}:{PORT}/v1/chat/completions",
            ]
            header_path, _ = _local_credential()
            if header_path:
                args[1:1] = ["--header", "@" + str(header_path)]
            # Record after admission checks, directly before launching curl.
            row = {
                "digest": digest,
                "result": {"status": "outcome_unknown", "replay_safe": False},
            }

            def remember_launch():
                if before_launch is not None:
                    before_launch()
                self.receipts[key] = row

            row["result"] = self.jobs.start(
                program=str(curl),
                arguments=args,
                cwd=cwd,
                timeout_seconds=timeout_seconds + 5,
                grant=grant,
                before_launch=remember_launch,
            )
            return dict(row["result"], model=state["model"])
