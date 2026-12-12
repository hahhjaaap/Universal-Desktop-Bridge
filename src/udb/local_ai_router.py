"""Owner-operated localhost pairing and selection for local inference servers."""

from __future__ import annotations

import argparse
import hmac
import http.client
import json
import os
import re
import secrets
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

HOST = "127.0.0.1"
PORT = 8107
ALIAS = "local-active"
SERVICE = "udb-local-router"
MAX_BODY = 4 * 1024 * 1024
NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/+@-]{0,191}")
KEY = re.compile(r"[A-Za-z0-9._~-]{16,256}")
INFERENCE = {
    "/v1/chat/completions",
    "/v1/messages",
    "/v1/messages/count_tokens",
}


class RouteError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def atomic_json(path, data):
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(data, file, indent=2)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def home_dir():
    parent = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    return parent / "UDBLocalAI"


def load_key(root, name):
    path = root / name
    try:
        with path.open("x", encoding="ascii") as handle:
            handle.write(secrets.token_urlsafe(32) + "\n")
    except FileExistsError:
        pass
    token = path.read_text(encoding="ascii").strip()
    if not KEY.fullmatch(token):
        raise ValueError(f"Invalid key file: {name}")
    return token


def upstream(profile, path, *, body=None, headers=None, timeout=5):
    connection = http.client.HTTPConnection(HOST, profile["port"], timeout=timeout)
    forwarded = {"Connection": "close", "Content-Type": "application/json"}
    forwarded.update(headers or {})
    if profile["key"]:
        forwarded["Authorization"] = "Bearer " + profile["key"]
        forwarded["x-api-key"] = profile["key"]
    try:
        method = "POST" if body is not None else "GET"
        connection.request(method, path, body=body, headers=forwarded)
        return connection, connection.getresponse()
    except (OSError, http.client.HTTPException):
        connection.close()
        raise RouteError(503, "Paired backend unavailable") from None


def upstream_json(profile, path, *, body=None, timeout=5):
    connection, response = upstream(profile, path, body=body, timeout=timeout)
    try:
        if response.status != 200:
            status = response.status if response.status in (401, 403, 409) else 502
            raise RouteError(status, f"Paired backend returned HTTP {response.status}")
        raw = response.read(MAX_BODY + 1)
        if len(raw) > MAX_BODY:
            raise ValueError
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError
        return result
    except (OSError, ValueError, http.client.HTTPException):
        raise RouteError(502, "Invalid response from paired backend") from None
    finally:
        connection.close()


def discover(profile):
    if profile["kind"] == "strata":
        health = upstream_json(profile, "/health")
        if health.get("service") != "strata" or type(health.get("loaded")) is not bool:
            raise RouteError(502, "Paired backend did not report PolyStrata health")
        model = health.get("model")
        context = health.get("max_context")
        loaded = health["loaded"]
    else:
        models = upstream_json(profile, "/v1/models").get("data")
        if not isinstance(models, list):
            raise RouteError(502, "Paired backend returned an invalid model list")
        entries = {
            row.get("id"): row
            for row in models
            if isinstance(row, dict) and isinstance(row.get("id"), str)
        }
        model = profile["model"]
        if not model and len(entries) == 1:
            model = next(iter(entries))
        if model not in entries:
            raise RouteError(409, "Select one model when pairing a multi-model backend")
        entry = entries[model]
        context = entry.get("max_context_length") or entry.get("max_context")
        loaded = True
    if not isinstance(model, str) or not MODEL.fullmatch(model):
        raise RouteError(502, "Paired backend did not report a valid model ID")
    if profile["model"] and profile["model"] != model:
        raise RouteError(409, "The paired model differs from the active backend model")
    return {
        "model": model,
        "loaded": loaded,
        "max_context": context if type(context) is int and context > 0 else None,
    }


class Router:
    def __init__(self, root):
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = root / "pairings.json"
        self.config = (
            json.loads(self.path.read_text(encoding="utf-8"))
            if self.path.exists()
            else {"active": None, "profiles": {}}
        )
        self.client_key = load_key(root, "client.key")
        self.owner_key = load_key(root, "owner.key")
        self.lock = threading.Lock()
        self.in_flight = 0
        self.requests = 0

    def selection(self):
        name = self.config["active"]
        if not name:
            raise RouteError(503, "Pair a local backend first")
        return name, self.config["profiles"][name]

    def status(self):
        with self.lock:
            name, profile = self.selection()
            activity = {"in_flight": self.in_flight, "requests": self.requests}
            model = discover(profile)
            return dict(
                model,
                service=SERVICE,
                status="ok",
                profile=name,
                alias=ALIAS,
                revision=self.config.get("revision", 0),
                activity=activity,
                can_unload=profile["kind"] == "strata",
            )

    def bind(self, action, body):
        name = body.get("name")
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise RouteError(
                400, "Pairing name must contain lowercase letters, digits or dashes"
            )
        with self.lock:
            if self.in_flight:
                raise RouteError(
                    409, "Wait for the current local request before changing pairings"
                )
            profiles = dict(self.config["profiles"])
            active = self.config["active"]
            if action == "pair":
                port = body.get("port")
                kind = body.get("kind")
                model = body.get("model") or ""
                key = body.get("key") or ""
                if type(port) is not int or not 1024 <= port <= 65535 or port == PORT:
                    raise RouteError(400, "Pair a separate localhost port above 1023")
                if kind not in ("strata", "openai"):
                    raise RouteError(400, "Unknown upstream protocol")
                if model and (not isinstance(model, str) or not MODEL.fullmatch(model)):
                    raise RouteError(400, "Invalid paired model ID")
                if key and (not isinstance(key, str) or not KEY.fullmatch(key)):
                    raise RouteError(400, "Invalid paired API key")
                profiles[name] = {
                    "port": port,
                    "kind": kind,
                    "model": model,
                    "key": key,
                }
                active = active or name
            else:
                if name not in profiles:
                    raise RouteError(404, "Pair this backend before selecting it")
                discover(profiles[name])
                active = name
            next_config = {
                "active": active,
                "profiles": profiles,
                "revision": self.config.get("revision", 0) + 1,
            }
            atomic_json(self.path, next_config)
            self.config = next_config
        return self.list()

    def list(self):
        with self.lock:
            return {
                "active": self.config["active"],
                "profiles": [
                    {**{k: v for k, v in value.items() if k != "key"}, "name": name}
                    for name, value in sorted(self.config["profiles"].items())
                ],
            }

    def begin(self, revision):
        with self.lock:
            if revision is not None and revision != str(self.config.get("revision", 0)):
                raise RouteError(409, "The active pairing changed before submission")
            if self.in_flight:
                raise RouteError(409, "The local runtime already has a request")
            _, profile = self.selection()
            model = discover(profile)
            self.in_flight = 1
            self.requests += 1
            return profile, model

    def finish(self):
        with self.lock:
            self.in_flight = 0


class Handler(BaseHTTPRequestHandler):
    def log_message(self, _format, *_args):
        pass

    def send_json(self, status, value):
        body = json.dumps(value).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError
            return body
        except (OSError, ValueError):
            raise RouteError(400, "Expected a bounded JSON object") from None

    def do_GET(self):
        self.handle_route("GET")

    def do_POST(self):
        self.handle_route("POST")

    def handle_route(self, method):
        self.connection.settimeout(15)
        path = urlsplit(self.path).path
        router = self.server.router
        key = router.owner_key if path.startswith("/_owner/") else router.client_key
        auth = self.headers.get("Authorization", "")
        given = self.headers.get("x-api-key", "")
        try:
            if self.headers.get("Origin") or not (
                hmac.compare_digest(auth.encode(), ("Bearer " + key).encode())
                or hmac.compare_digest(given.encode(), key.encode())
            ):
                raise RouteError(401, "Use the local pairing API credentials")
            if method == "GET" and path in ("/health", "/v1/status"):
                self.send_json(200, router.status())
            elif method == "GET" and path == "/v1/models":
                status = router.status()
                model = {
                    "id": ALIAS,
                    "object": "model",
                    "owned_by": "local",
                    "max_context_length": status["max_context"],
                }
                self.send_json(200, {"object": "list", "data": [model]})
            elif method == "GET" and path == "/_owner/list":
                self.send_json(200, router.list())
            elif method == "POST" and path in ("/_owner/pair", "/_owner/use"):
                self.send_json(
                    200, router.bind(path.rsplit("/", 1)[-1], self.read_json())
                )
            elif method == "POST" and path in INFERENCE | {"/v1/unload"}:
                self.forward(path, self.read_json())
            else:
                raise RouteError(404, "Unknown local pairing API route")
        except RouteError as exc:
            try:
                self.send_json(exc.status, {"error": {"message": str(exc)}})
            except OSError:
                pass
        except OSError:
            pass

    def forward(self, path, payload):
        router = self.server.router
        profile, state = router.begin(self.headers.get("X-Local-Route"))
        connection = None
        try:
            if payload.get("model", ALIAS) not in (ALIAS, state["model"]):
                raise RouteError(
                    409, "Use the active local alias or the currently paired model"
                )
            payload["model"] = state["model"]
            if path == "/v1/unload":
                if profile["kind"] != "strata":
                    raise RouteError(
                        501, "This paired runtime does not support managed unload"
                    )
                status = upstream_json(profile, "/v1/status")
                if status.get("activity", {}).get("in_flight") != 0:
                    raise RouteError(
                        409, "The paired backend is busy or its activity is unknown"
                    )
            elif not state["loaded"]:
                raise RouteError(409, "Load the model in the paired runtime first")
            headers = {
                key: self.headers[key]
                for key in ("anthropic-version", "anthropic-beta")
                if key in self.headers
            }
            connection, response = upstream(
                profile,
                path,
                body=json.dumps(payload).encode("utf-8"),
                headers=headers,
                timeout=300,
            )
            if 300 <= response.status < 400:
                raise RouteError(
                    502, "Paired backend attempted to redirect the request"
                )
            self.send_response(response.status)
            # Use fixed media types rather than relaying upstream header text.
            media_type = (
                response.getheader("Content-Type", "").partition(";")[0].strip().lower()
            )
            if media_type == "text/event-stream":
                self.send_header("Content-Type", "text/event-stream")
            else:
                self.send_header("Content-Type", "application/json")
            self.send_header("Connection", "close")
            self.end_headers()
            while chunk := response.read1(16384):
                self.wfile.write(chunk)
                self.wfile.flush()
        finally:
            if connection is not None:
                connection.close()
            router.finish()


def server(router, port=PORT):
    httpd = ThreadingHTTPServer((HOST, port), Handler)
    httpd.router = router
    return httpd


def owner_call(router, path, body=None):
    owner = {"port": PORT, "key": router.owner_key}
    data = json.dumps(body).encode("utf-8") if body is not None else None
    return upstream_json(owner, path, body=data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("serve")
    sub.add_parser("list")
    sub.add_parser("status")
    sub.add_parser("chat").add_argument("prompt", nargs="+")
    pair = sub.add_parser("pair")
    pair.add_argument("name")
    pair.add_argument("--port", required=True, type=int)
    pair.add_argument("--kind", choices=("strata", "openai"), default="openai")
    pair.add_argument("--model", default="")
    keys = pair.add_mutually_exclusive_group()
    keys.add_argument("--key-file", type=Path)
    keys.add_argument("--strata-preset", type=Path)
    sub.add_parser("use").add_argument("name")
    args = parser.parse_args()
    try:
        router = Router(home_dir())
        if args.action == "serve":
            with server(router) as httpd:
                print(f"Local AI pairing API at http://{HOST}:{PORT}", flush=True)
                httpd.serve_forever()
        elif args.action == "pair":
            key = ""
            if args.key_file:
                key = args.key_file.read_text(encoding="ascii").strip()
            if args.strata_preset:
                key = json.loads(args.strata_preset.read_text(encoding="utf-8"))[
                    "api_key"
                ]
            result = owner_call(
                router,
                "/_owner/pair",
                {
                    "name": args.name,
                    "port": args.port,
                    "kind": args.kind,
                    "model": args.model,
                    "key": key,
                },
            )
        elif args.action == "use":
            result = owner_call(router, "/_owner/use", {"name": args.name})
        elif args.action == "list":
            result = owner_call(router, "/_owner/list")
        elif args.action == "chat":
            body = {
                "model": ALIAS,
                "messages": [{"role": "user", "content": " ".join(args.prompt)}],
            }
            result = upstream_json(
                {"port": PORT, "key": router.client_key},
                "/v1/chat/completions",
                body=json.dumps(body).encode("utf-8"),
                timeout=180,
            )
            print(result["choices"][0]["message"]["content"])
            return 0
        else:
            result = upstream_json(
                {"port": PORT, "key": router.client_key}, "/v1/status"
            )
        if args.action != "serve":
            print(json.dumps(result, indent=2))
    except KeyboardInterrupt:
        return 0
    except (RouteError, OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
