import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from udb.local_ai_router import ALIAS, Router, server, upstream


@contextmanager
def running(httpd):
    worker = threading.Thread(target=httpd.serve_forever, daemon=True)
    worker.start()
    try:
        yield httpd.server_port
    finally:
        httpd.shutdown()
        httpd.server_close()
        worker.join()


class FakeBackend(BaseHTTPRequestHandler):
    def do_GET(self):
        self.reply({"data": [{"id": self.server.model, "max_context": 4096}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.reply(
            {
                "model": body["model"],
                "received": self.server.model,
                "protocol": self.path,
            }
        )

    def reply(self, data):
        self.send_response(200)
        self.send_header(
            "Content-Type", getattr(self.server, "content_type", "application/json")
        )
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def log_message(self, *_args):
        pass


def call(port, key, path, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    conn, response = upstream(
        {"port": port, "key": key}, path, body=data, headers=headers
    )
    try:
        return response.status, json.load(response)
    finally:
        conn.close()


@pytest.mark.parametrize("path", ["/v1/chat/completions", "/v1/messages"])
def test_pair_and_switch_at_fixed_endpoint_without_replaying(tmp_path, path):
    first = ThreadingHTTPServer(("127.0.0.1", 0), FakeBackend)
    second = ThreadingHTTPServer(("127.0.0.1", 0), FakeBackend)
    first.model, second.model = "first/model:quant", "second-model"
    router = Router(tmp_path)
    with running(first) as a, running(second) as b, running(server(router, 0)) as port:
        key = router.client_key
        owner = router.owner_key
        for name, upstream_port in (("a", a), ("b", b)):
            body = {"name": name, "port": upstream_port, "kind": "openai"}
            assert call(port, key, "/_owner/pair", body)[0] == 401
            assert call(port, owner, "/_owner/pair", body)[0] == 200
        before = call(port, key, "/v1/status")[1]
        assert call(port, key, "/v1/models")[1]["data"][0]["id"] == ALIAS
        assert call(port, key, path, {"model": ALIAS})[1]["model"] == first.model
        assert call(port, owner, "/_owner/use", {"name": "b"})[0] == 200
        assert call(port, key, "/v1/models")[1]["data"][0]["id"] == ALIAS
        assert call(port, key, path, {"model": ALIAS})[1]["model"] == second.model
        assert (
            call(
                port,
                key,
                path,
                {"model": ALIAS},
                {"X-Local-Route": str(before["revision"])},
            )[0]
            == 409
        )
        assert call(port, key, "/v1/unload", {"model": ALIAS})[0] == 501
        assert Router(tmp_path).list()["active"] == "b"


def test_pairing_changes_are_refused_during_a_request(tmp_path):
    target = ThreadingHTTPServer(("127.0.0.1", 0), FakeBackend)
    target.model = "first"
    router = Router(tmp_path)
    with running(target) as a, running(server(router, 0)) as port:
        owner = router.owner_key
        assert (
            call(
                port, owner, "/_owner/pair", {"name": "a", "port": a, "kind": "openai"}
            )[0]
            == 200
        )
        router.begin(None)
        try:
            assert call(port, owner, "/_owner/use", {"name": "a"})[0] == 409
        finally:
            router.finish()


@pytest.mark.parametrize(
    ("upstream_type", "expected"),
    [
        ("Text/Event-Stream; charset=utf-8", "text/event-stream"),
        ("application/json; charset=utf-8", "application/json"),
        ("text/plain", "application/json"),
    ],
)
def test_router_emits_only_supported_upstream_media_types(
    tmp_path, upstream_type, expected
):
    backend = ThreadingHTTPServer(("127.0.0.1", 0), FakeBackend)
    backend.model = "fixture"
    backend.content_type = upstream_type
    router = Router(tmp_path)
    with running(backend) as upstream_port, running(server(router, 0)) as port:
        pair = {"name": "a", "port": upstream_port, "kind": "openai"}
        assert call(port, router.owner_key, "/_owner/pair", pair)[0] == 200
        conn, response = upstream(
            {"port": port, "key": router.client_key},
            "/v1/chat/completions",
            body=b"{}",
        )
        try:
            assert response.status == 200
            assert response.getheader("Content-Type") == expected
            assert json.load(response)["received"] == backend.model
        finally:
            conn.close()
