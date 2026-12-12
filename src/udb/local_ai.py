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
from .local_ai_router import PORT as ROUTER_PORT
from .local_ai_router import SERVICE as ROUTER_SERVICE

HOST = "127.0.0.1"
PORT = 8097
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/+@-]{0,191}")
MAX_RESPONSE = 256 * 1024
MAX_PROMPT_BYTES = 12000
MAX_RECEIPTS = 128
ACTIONS = ("models", "status", "chat", "list", "read", "cancel", "unload")


def _local_credential(port=PORT):
    """Read an optional owner-provisioned, single-purpose curl header."""
    try:
        filename = (
            "local-ai-router.header" if port == ROUTER_PORT else "local-ai.header"
        )
        path = checked(default_home() / filename)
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


def get_json(path, *, model=None, revision=None, use_router=True):
    if path not in ("/health", "/v1/status", "/unload"):
        raise PolicyError("Unknown local AI endpoint")
    unload = path == "/unload"
    router_file, _ = _local_credential(ROUTER_PORT) if use_router else (None, None)
    port = ROUTER_PORT if router_file else PORT
    conn = http.client.HTTPConnection(HOST, port, timeout=15 if unload else 8)
    try:
        _, auth = _local_credential(port)
        headers = {"Connection": "close", "Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = auth
        if revision is not None:
            headers["X-Local-Route"] = str(revision)
        conn.request(
            "POST" if unload else "GET",
            "/v1/unload" if unload and auth else path,
            body=json.dumps({"model": model} if model else {}) if unload else None,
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
        model = health.get("model")
        if (
            health.get("status") != "ok"
            or type(health.get("loaded")) is not bool
            or not isinstance(model, str)
            or not MODEL_ID.fullmatch(model)
            or health.get("service") not in ("strata", ROUTER_SERVICE)
        ):
            raise PolicyError(
                "Expected PolyStrata model health or the paired local API"
            )
        return {
            "id": model,
            "service": health["service"],
            "revision": health.get("revision"),
            "loaded": health["loaded"],
            "max_context": health.get("max_context")
            if type(health.get("max_context")) is int
            else None,
        }

    def status(self):
        model = self._model_health()
        status = self.request("/v1/status")
        if isinstance(status.get("model"), str) and status["model"] != model["id"]:
            raise PolicyError("Local runtime changed models during the status check")
        paired = model["service"] == ROUTER_SERVICE
        if paired and (
            type(model["revision"]) is not int
            or status.get("revision") != model["revision"]
            or status.get("service") != ROUTER_SERVICE
        ):
            raise PolicyError("Local pairing changed during the status check")
        return {
            "model": model["id"],
            "service": model["service"],
            "revision": model["revision"],
            "can_unload": status.get("can_unload") if paired else True,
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
            return {
                "models": [{"id": model["id"], "max_context": model["max_context"]}]
            }
        with self.lock:
            if action == "unload":
                state = self._idle_status()
                if not state["can_unload"]:
                    raise PolicyError(
                        "Active paired runtime does not support managed unload"
                    )
                if state["loaded"]:
                    options = {"model": state["model"]}
                    if state["revision"] is not None:
                        options["revision"] = state["revision"]
                    self.request("/unload", **options)
                    after = self._idle_status()
                    if (
                        after["loaded"]
                        or after["model"] != state["model"]
                        or after["revision"] != state["revision"]
                    ):
                        raise PolicyError("Local AI unload was not verified")
                    state = after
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
                raise PolicyError("Load a model locally before submitting inference")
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
            port = ROUTER_PORT if state["service"] == ROUTER_SERVICE else PORT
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
                f"http://{HOST}:{port}/v1/chat/completions",
            ]
            header_path, _ = _local_credential(port)
            if header_path:
                args[1:1] = ["--header", "@" + str(header_path)]
            if port == ROUTER_PORT:
                args[1:1] = ["--header", f"X-Local-Route: {state['revision']}"]
            # Record after admission checks, directly before launching curl.
            row = {
                "digest": digest,
                "result": {
                    "status": "outcome_unknown",
                    "replay_safe": False,
                    "model": state["model"],
                },
            }

            def remember_launch():
                if before_launch is not None:
                    before_launch()
                self.receipts[key] = row

            result = self.jobs.start(
                program=str(curl),
                arguments=args,
                cwd=cwd,
                timeout_seconds=timeout_seconds + 5,
                grant=grant,
                before_launch=remember_launch,
            )
            row["result"] = dict(result, model=state["model"])
            return dict(row["result"])
