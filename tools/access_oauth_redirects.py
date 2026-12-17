"""Operator tool: allow an official MCP client callback on an Access app.

Cloudflare Access Managed OAuth only registers dynamic (DCR) clients whose
redirect URIs match ``oauth_configuration.dynamic_client_registration
.allowed_uris`` of the protecting Access application. This tool adds exactly
one reviewed, official callback (never a wildcard, localhost or arbitrary
URI) and nothing else.

Safety:
- Dry run by default; ``--apply`` is required to change Cloudflare.
- Before any change the full current application is written to a local
  backup file, which ``restore`` can put back.
- The API token is read from CLOUDFLARE_API_TOKEN and is never printed.
  Use a token limited to "Access: Apps and Policies Write" on one account.
- Policies, audiences, domains, token lifetimes and every other setting are
  sent back unchanged, as Cloudflare's PUT requires the full object.
"""

import argparse
import copy
import json
import os
import re
import sys
from urllib import error, request

API = "https://api.cloudflare.com/client/v4"
OFFICIAL_CALLBACKS = {
    "claude": "https://claude.ai/api/mcp/auth_callback",
    "chatgpt": "https://chatgpt.com/connector_platform_oauth_redirect",
}
ID = re.compile(r"[A-Za-z0-9-]{8,64}\Z")
TIMEOUT = 20


class ToolError(Exception):
    pass


def _token():
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "")
    if not token or len(token) > 512 or token.strip() != token:
        raise ToolError("Set CLOUDFLARE_API_TOKEN (Access apps write, one account)")
    return token


def api(opener, method, path, body=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = request.Request(
        API + path,
        data=data,
        method=method,
        headers={
            "Authorization": "Bearer " + _token(),
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "UDB-Access-OAuth-Redirects/1.0",
        },
    )
    try:
        response = opener.open(req, timeout=TIMEOUT)
    except error.HTTPError as exc:
        response = exc
    with response:
        try:
            doc = json.loads(response.read(1024 * 1024))
        except ValueError:
            doc = {}
    if response.status != 200 or not doc.get("success"):
        codes = [e.get("code") for e in doc.get("errors", []) if isinstance(e, dict)]
        raise ToolError(
            f"Cloudflare API {method} failed: HTTP {response.status} {codes}"
        )
    return doc["result"]


def _check_ids(account_id, app_id=None):
    if not ID.fullmatch(account_id or "") or (
        app_id is not None and not ID.fullmatch(app_id)
    ):
        raise ToolError("Invalid account or application ID")


def find_apps(opener, account_id, host):
    _check_ids(account_id)
    apps = api(opener, "GET", f"/accounts/{account_id}/access/apps?per_page=100")
    found = []
    for app in apps:
        domains = (
            [app.get("domain") or ""]
            + [
                d.get("uri", "") if isinstance(d, dict) else str(d)
                for d in app.get("destinations") or []
            ]
            + list(app.get("self_hosted_domains") or [])
        )
        if any(d.split("/", 1)[0] == host for d in domains if d):
            found.append(app)
    return found


def summary(app):
    oauth = app.get("oauth_configuration") or {}
    dcr = oauth.get("dynamic_client_registration") or {}
    return {
        "id": app.get("id"),
        "name": app.get("name"),
        "domain": app.get("domain"),
        "managed_oauth": oauth.get("enabled"),
        "dcr_enabled": dcr.get("enabled"),
        "allowed_uris": dcr.get("allowed_uris") or [],
        "allow_any_on_localhost": dcr.get("allow_any_on_localhost"),
        "allow_any_on_loopback": dcr.get("allow_any_on_loopback"),
    }


def with_callback(app, uri):
    if uri not in OFFICIAL_CALLBACKS.values():
        raise ToolError("Only an exact official MCP client callback may be added")
    oauth = app.get("oauth_configuration") or {}
    dcr = oauth.get("dynamic_client_registration") or {}
    if oauth.get("enabled") is not True or dcr.get("enabled") is not True:
        raise ToolError("Managed OAuth with DCR is not enabled on this application")
    allowed = list(dcr.get("allowed_uris") or [])
    if uri in allowed:
        return None
    updated = copy.deepcopy(app)
    updated["oauth_configuration"]["dynamic_client_registration"]["allowed_uris"] = (
        allowed + [uri]
    )
    return updated


def add(opener, account_id, app_id, uri, backup, apply):
    _check_ids(account_id, app_id)
    path = f"/accounts/{account_id}/access/apps/{app_id}"
    current = api(opener, "GET", path)
    updated = with_callback(current, uri)
    if updated is None:
        return {"changed": False, "reason": "already_allowed", "app": summary(current)}
    if not apply:
        return {
            "changed": False,
            "dry_run": True,
            "before": summary(current),
            "after": summary(updated),
        }
    if os.path.exists(backup):
        raise ToolError("Backup file exists; choose a new --backup path")
    with open(backup, "x", encoding="utf-8") as handle:
        json.dump({"account_id": account_id, "app": current}, handle, indent=2)
    result = api(opener, "PUT", path, updated)
    return {"changed": True, "backup": backup, "after": summary(result)}


def restore(opener, backup, apply):
    with open(backup, encoding="utf-8") as handle:
        saved = json.load(handle)
    account_id, app = saved.get("account_id"), saved.get("app") or {}
    _check_ids(account_id, app.get("id"))
    path = f"/accounts/{account_id}/access/apps/{app['id']}"
    current = api(opener, "GET", path)
    restored = copy.deepcopy(current)
    restored["oauth_configuration"] = app.get("oauth_configuration")
    if not apply:
        return {
            "changed": False,
            "dry_run": True,
            "before": summary(current),
            "after": summary(restored),
        }
    return {"changed": True, "after": summary(api(opener, "PUT", path, restored))}


def main(argv=None, opener=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    show = sub.add_parser("show", help="List Access apps protecting a host")
    show.add_argument("--account-id", required=True)
    show.add_argument("--host", required=True)
    allow = sub.add_parser("add", help="Allow one official client callback")
    allow.add_argument("--account-id", required=True)
    allow.add_argument("--app-id", required=True)
    allow.add_argument("--client", choices=sorted(OFFICIAL_CALLBACKS), required=True)
    allow.add_argument("--backup", required=True)
    allow.add_argument("--apply", action="store_true")
    back = sub.add_parser("restore", help="Restore oauth_configuration from backup")
    back.add_argument("--backup", required=True)
    back.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    opener = opener or request.build_opener()
    try:
        if args.command == "show":
            out = [summary(a) for a in find_apps(opener, args.account_id, args.host)]
        elif args.command == "add":
            out = add(
                opener,
                args.account_id,
                args.app_id,
                OFFICIAL_CALLBACKS[args.client],
                args.backup,
                args.apply,
            )
        else:
            out = restore(opener, args.backup, args.apply)
    except (ToolError, OSError, ValueError, KeyError) as exc:
        print(json.dumps({"result": "failed", "reason": str(exc)[:240]}))
        return 2
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
