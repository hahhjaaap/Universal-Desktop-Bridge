"""Owner-gated Stable Audio via a separately started, loopback-only ComfyUI.

No shell, caller-selected model path, URL, custom graph, or arbitrary file read.
The owner starts the GPU runtime outside the constrained Windows Jobs pool.
"""

from __future__ import annotations

import http.client
import json
import re
import threading
import uuid

from .core import PolicyError
from .local_ai import get_json

MODEL = "stable_audio_3_medium.safetensors"
ENCODER = "t5gemma_b_b_ul2.safetensors"
ACTIONS = ("models", "status", "generate", "list", "read", "cancel", "unload")
MAX_RESPONSE = 1024 * 1024
MAX_RECEIPTS = 128


def request(path, payload=None):
    conn = http.client.HTTPConnection("127.0.0.1", 8190, timeout=5)
    try:
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        conn.request(
            "GET" if payload is None else "POST",
            path,
            body=body,
            headers={"Content-Type": "application/json", "Connection": "close"},
        )
        response = conn.getresponse()
        if response.status != 200:
            raise PolicyError("Audio service rejected request")
        raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise PolicyError("Audio service response exceeds limit")
        result = json.loads(raw or b"{}")
        if not isinstance(result, dict):
            raise PolicyError("Invalid audio service response")
        return result
    except (OSError, ValueError, http.client.HTTPException):
        raise PolicyError("Audio service unavailable or invalid response") from None
    finally:
        conn.close()


def graph(prompt, seconds, steps, seed, token):
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": MODEL}},
        "2": {
            "class_type": "CLIPLoader",
            "inputs": {"clip_name": ENCODER, "type": "stable_audio", "device": "cpu"},
        },
        "3": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": f"{prompt} Length: {seconds} seconds", "clip": ["2", 0]},
        },
        "4": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["2", 0]}},
        "5": {
            "class_type": "EmptyLatentAudio",
            "inputs": {"seconds": seconds, "batch_size": 1},
        },
        "6": {
            "class_type": "KSampler",
            "inputs": {
                "model": ["1", 0],
                "seed": seed,
                "steps": steps,
                "cfg": 1,
                "sampler_name": "lcm",
                "scheduler": "simple",
                "positive": ["3", 0],
                "negative": ["4", 0],
                "latent_image": ["5", 0],
                "denoise": 1,
            },
        },
        "7": {
            "class_type": "VAEDecodeAudio",
            "inputs": {"samples": ["6", 0], "vae": ["1", 2]},
        },
        "8": {
            "class_type": "SaveAudio",
            "inputs": {"audio": ["7", 0], "filename_prefix": "audio/udb/" + token},
        },
    }


def _ids(queue, key):
    rows = queue.get(key)
    if not isinstance(rows, list) or any(
        not isinstance(r, list) or len(r) < 2 or not isinstance(r[1], str) for r in rows
    ):
        raise PolicyError("Unknown audio queue state")
    return {r[1] for r in rows}


class LocalAudio:
    def __init__(self, call=request, qwen=get_json):
        self.call = call
        self.qwen = qwen
        self.lock = threading.RLock()
        self.receipts = {}

    def queue(self):
        queue = self.call("/queue")
        return _ids(queue, "queue_running"), _ids(queue, "queue_pending")

    def status(self):
        try:
            models = self.call("/object_info/CheckpointLoaderSimple")
            names = models["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"][
                0
            ]
            encoders = self.call("/object_info/CLIPLoader")
            enc = encoders["CLIPLoader"]["input"]["required"]["clip_name"][0]
        except (KeyError, IndexError, TypeError):
            raise PolicyError("Expected Stable Audio ComfyUI on port 8190") from None
        running, pending = self.queue()
        return {
            "online": True,
            "model": MODEL,
            "available": MODEL in names and ENCODER in enc,
            "running": len(running),
            "pending": len(pending),
        }

    def _require_qwen_idle(self):
        h = self.qwen("/health")
        s = self.qwen("/v1/status")
        if (
            h.get("status") != "ok"
            or h.get("service") != "strata"
            or h.get("loaded") is not False
            or s.get("activity", {}).get("in_flight") != 0
        ):
            raise PolicyError("Unload Qwen4 and verify no inference is active first")

    def _read(self, row):
        if row["status"] not in ("queued", "running"):
            return dict(row)
        jid = row["job_id"]
        h = self.call("/history/" + jid).get(jid)
        if h is None:
            running, pending = self.queue()
            if jid in running:
                return dict(row, status="running")
            if jid in pending:
                return dict(row, status="queued")
            return dict(row, status="outcome_unknown")
        if not isinstance(h, dict):
            raise PolicyError("Invalid audio history")
        state = h.get("status", {})
        if state.get("status_str") != "success":
            row.update(
                status="failed",
                error="Audio execution failed; inspect local runtime log",
            )
            return dict(row)
        out = h.get("outputs", {}).get("8", {}).get("audio", [])
        files = []
        for f in out:
            name = f.get("filename", "")
            sub = f.get("subfolder", "").replace("\\", "/")
            if (
                f.get("type") != "output"
                or sub != "audio/udb"
                or not re.fullmatch(re.escape(row["token"]) + r"_\d+\.flac", name)
            ):
                raise PolicyError("Unexpected audio result path")
            files.append("audio/udb/" + name)
        if not files:
            raise PolicyError("No audio output in result")
        row.update(status="success", files=files, output_root="ComfyUI/output")
        return dict(row)

    def dispatch(
        self,
        grant,
        action,
        prompt="",
        request_id="",
        seconds=5,
        steps=8,
        seed=20261205,
        job_id="",
    ):
        if action not in ACTIONS:
            raise PolicyError("Unknown local audio action")
        with self.lock:
            if action in ("status", "models"):
                s = self.status()
                return (
                    s
                    if action == "status"
                    else {
                        "models": [{"id": MODEL, "encoder": ENCODER}]
                        if s["available"]
                        else []
                    }
                )
            if action == "list":
                return {
                    "jobs": [
                        dict(row) for (g, _), row in self.receipts.items() if g == grant
                    ]
                }
            if action == "unload":
                running, pending = self.queue()
                if running or pending:
                    raise PolicyError("Audio service is busy")
                self.call("/free", {"unload_models": True, "free_memory": True})
                return {"status": "unload_requested", "memory_release_verified": False}
            if action in ("read", "cancel"):
                row = next(
                    (
                        r
                        for (g, _), r in self.receipts.items()
                        if g == grant and r.get("job_id") == job_id and job_id
                    ),
                    None,
                )
                if row is None:
                    raise PolicyError("Unknown audio job for current owner grant")
                if action == "read":
                    return self._read(row)
                running, pending = self.queue()
                if job_id in running:
                    raise PolicyError(
                        "Running job cannot be safely canceled; wait for completion"
                    )
                if job_id not in pending:
                    return self._read(row)
                self.call("/queue", {"delete": [job_id]})
                running, pending = self.queue()
                if job_id in running or job_id in pending:
                    return dict(row, cancel_verified=False)
                # Queue removal can race execution; never claim completed cancellation.
                result = self._read(row)
                return dict(result, cancel_requested=True, cancel_verified=False)
            if not isinstance(request_id, str) or not re.fullmatch(
                r"[A-Za-z0-9_-]{8,80}", request_id
            ):
                raise PolicyError(
                    "generate requires stable request_id (8..80 safe characters)"
                )
            if (
                not isinstance(prompt, str)
                or not prompt.strip()
                or "\0" in prompt
                or len(prompt.encode("utf-8")) > 8000
            ):
                raise PolicyError("Prompt must contain 1..8000 UTF-8 bytes")
            if type(seconds) is not int or not 1 <= seconds <= 30:
                raise PolicyError("seconds must be 1..30")
            if type(steps) is not int or not 1 <= steps <= 16:
                raise PolicyError("steps must be 1..16")
            if type(seed) is not int or not 0 <= seed < 2**53:
                raise PolicyError("seed must be 0..2^53-1")
            key = (grant, request_id)
            spec = (prompt, seconds, steps, seed)
            prior = self.receipts.get(key)
            if prior is not None:
                if prior["spec"] != spec:
                    raise PolicyError(
                        "Request ID already used with different arguments"
                    )
                return dict(prior, receipt=True)
            if len(self.receipts) >= MAX_RECEIPTS:
                raise PolicyError(
                    "Audio receipt limit reached; owner must restart bridge"
                )
            if any(r["status"] == "submission_unknown" for r in self.receipts.values()):
                raise PolicyError(
                    "Prior submission outcome unknown; inspect local audio service"
                )
            self._require_qwen_idle()
            state = self.status()
            if not state["available"] or state["running"] or state["pending"]:
                raise PolicyError("Audio model unavailable or runtime busy")
            token = uuid.uuid4().hex
            row = {
                "request_id": request_id,
                "status": "submission_unknown",
                "spec": spec,
                "token": token,
            }
            self.receipts[key] = row
            response = self.call(
                "/prompt",
                {
                    "prompt": graph(prompt, seconds, steps, seed, token),
                    "client_id": "udb-local-audio",
                },
            )
            jid = response.get("prompt_id")
            if not isinstance(jid, str) or not re.fullmatch(
                r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", jid
            ):
                raise PolicyError("Audio submission outcome unknown; do not replay")
            row.update(job_id=jid, status="queued")
            return dict(row)
