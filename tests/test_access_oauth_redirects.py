"""No-network tests for the Access Managed OAuth redirect allowlist tool."""

import copy
import io
import json

import pytest

from tools import access_oauth_redirects as tool

ACCOUNT = "a" * 32
APP = "11111111-2222-3333-4444-555555555555"
CHATGPT = tool.OFFICIAL_CALLBACKS["chatgpt"]
CLAUDE = tool.OFFICIAL_CALLBACKS["claude"]
TOKEN = "test-token-value-not-real"


def app(allowed=(CHATGPT,), enabled=True):
    return {
        "id": APP,
        "name": "UDB Staging MCP",
        "domain": "udb-example-staging.example.workers.dev/v1/account/mcp",
        "aud": "aud-tag",
        "policies": [{"id": "p1", "decision": "allow"}],
        "oauth_configuration": {
            "enabled": enabled,
            "dynamic_client_registration": {
                "enabled": enabled,
                "allowed_uris": list(allowed),
                "allow_any_on_localhost": False,
                "allow_any_on_loopback": False,
            },
            "grant": {"access_token_lifetime": "15m", "session_duration": "336h"},
        },
    }


class Resp(io.BytesIO):
    def __init__(self, status, doc):
        super().__init__(json.dumps(doc).encode())
        self.status = status


class Stub:
    def __init__(self, current):
        self.current = current
        self.calls = []

    def open(self, req, timeout):
        assert req.headers["Authorization"] == "Bearer " + TOKEN
        body = json.loads(req.data) if req.data else None
        self.calls.append((req.get_method(), req.full_url, body))
        if req.get_method() == "PUT":
            self.current = body
        result = (
            [self.current] if req.full_url.endswith("per_page=100") else self.current
        )
        return Resp(200, {"success": True, "result": result})


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", TOKEN)


def test_dry_run_changes_nothing_and_writes_no_backup(tmp_path, capsys):
    stub = Stub(app())
    backup = tmp_path / "b.json"
    code = tool.main(
        [
            "add",
            "--account-id",
            ACCOUNT,
            "--app-id",
            APP,
            "--client",
            "claude",
            "--backup",
            str(backup),
        ],
        opener=stub,
    )
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["dry_run"] is True
    assert out["after"]["allowed_uris"] == [CHATGPT, CLAUDE]
    assert [c[0] for c in stub.calls] == ["GET"]
    assert not backup.exists()
    assert TOKEN not in json.dumps(out)


def test_apply_adds_only_claude_callback_and_preserves_everything_else(tmp_path):
    original = app()
    stub = Stub(copy.deepcopy(original))
    backup = tmp_path / "b.json"
    out = tool.add(stub, ACCOUNT, APP, CLAUDE, str(backup), True)
    assert out["changed"] is True
    method, url, body = stub.calls[-1]
    assert method == "PUT" and url.endswith(f"/accounts/{ACCOUNT}/access/apps/{APP}")
    expected = copy.deepcopy(original)
    expected["oauth_configuration"]["dynamic_client_registration"]["allowed_uris"] = [
        CHATGPT,
        CLAUDE,
    ]
    assert body == expected
    saved = json.loads(backup.read_text())
    assert saved == {"account_id": ACCOUNT, "app": original}
    assert TOKEN not in backup.read_text()


def test_idempotent_when_already_allowed(tmp_path):
    stub = Stub(app(allowed=(CHATGPT, CLAUDE)))
    out = tool.add(stub, ACCOUNT, APP, CLAUDE, str(tmp_path / "b.json"), True)
    assert out["changed"] is False
    assert [c[0] for c in stub.calls] == ["GET"]


@pytest.mark.parametrize(
    "uri",
    [
        "https://claude.ai/*",
        "http://localhost:3000/callback",
        "https://claude.ai/api/mcp/auth_callback/x",
        "https://evil.example/cb",
    ],
)
def test_rejects_non_official_or_wildcard_uris(uri):
    with pytest.raises(tool.ToolError):
        tool.with_callback(app(), uri)


def test_refuses_when_managed_oauth_dcr_disabled():
    with pytest.raises(tool.ToolError, match="not enabled"):
        tool.with_callback(app(enabled=False), CLAUDE)


def test_existing_backup_is_never_overwritten(tmp_path):
    backup = tmp_path / "b.json"
    backup.write_text("{}")
    stub = Stub(app())
    with pytest.raises(tool.ToolError, match="Backup file exists"):
        tool.add(stub, ACCOUNT, APP, CLAUDE, str(backup), True)
    assert [c[0] for c in stub.calls] == ["GET"]


def test_restore_puts_back_original_oauth_configuration(tmp_path):
    original = app()
    stub = Stub(copy.deepcopy(original))
    backup = tmp_path / "b.json"
    tool.add(stub, ACCOUNT, APP, CLAUDE, str(backup), True)
    out = tool.restore(stub, str(backup), True)
    assert out["changed"] is True
    assert stub.current == original


def test_invalid_ids_rejected_before_network():
    stub = Stub(app())
    with pytest.raises(tool.ToolError):
        tool.add(stub, "../x", APP, CLAUDE, "unused", False)
    assert stub.calls == []


def test_show_filters_by_exact_host(capsys):
    stub = Stub(app())
    assert (
        tool.main(
            [
                "show",
                "--account-id",
                ACCOUNT,
                "--host",
                "udb-example-staging.example.workers.dev",
            ],
            opener=stub,
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)[0]["id"] == APP
    assert (
        tool.main(
            ["show", "--account-id", ACCOUNT, "--host", "example.workers.dev"],
            opener=stub,
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out) == []


def test_missing_token_fails_closed(monkeypatch, capsys):
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN")
    assert (
        tool.main(["show", "--account-id", ACCOUNT, "--host", "x"], opener=Stub(app()))
        == 2
    )
    assert "CLOUDFLARE_API_TOKEN" in capsys.readouterr().out
