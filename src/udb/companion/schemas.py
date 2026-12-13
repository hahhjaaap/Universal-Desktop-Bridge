"""Companion MCP schemas; importing the catalog does not patch runtime classes."""

from __future__ import annotations

from typing import Any

from .extensions import EXTENSION_TOOLS
from .features import TOOLS as FEATURE_TOOLS
from .tool_schema import INTEGER, S, legacy

TOOLS: list[dict[str, Any]] = [
    legacy(
        "terminal_start",
        "Start a process inside an approved project and return PASS/RUNNING/ERROR. No GUI.",
        ["program"],
        program=S,
        arguments={"type": "array", "items": {"type": "string"}},
        cwd=S,
        wait_ms=INTEGER,
        timeout_seconds=INTEGER,
        memory_mib=INTEGER,
        mode={"type": "string", "enum": ["pipe", "conpty"]},
        columns=INTEGER,
        rows=INTEGER,
    ),
    legacy(
        "terminal_read",
        "Read command output and exit state by session ID and offset.",
        ["session_id"],
        session_id=S,
        offset=INTEGER,
        wait_ms=INTEGER,
    ),
    legacy(
        "terminal_send",
        "Write text/REPL input to a managed terminal session.",
        ["session_id", "text"],
        session_id=S,
        text=S,
    ),
    legacy(
        "terminal_stop",
        "Stop only a process started by this companion.",
        ["session_id"],
        session_id=S,
    ),
    legacy("file_list", "List readable project files.", path=S, limit=INTEGER),
    legacy(
        "file_read",
        "Read UTF-8 file with offset, limit and SHA256.",
        ["path"],
        path=S,
        offset=INTEGER,
        limit=INTEGER,
    ),
    legacy(
        "file_write",
        "Atomic write; NEW for create, SHA256 for replacing existing file.",
        ["path", "content"],
        path=S,
        content=S,
        expected_sha256=S,
    ),
    legacy(
        "file_replace",
        "Atomic guarded exact replacement with recovery copy.",
        ["path", "old", "new", "expected_sha256"],
        path=S,
        old=S,
        new=S,
        expected_sha256=S,
        occurrences=INTEGER,
    ),
    legacy(
        "file_search",
        "Search files in project by glob and optional text.",
        path=S,
        pattern=S,
        text=S,
        limit=INTEGER,
    ),
]

TOOLS.extend(EXTENSION_TOOLS)
TOOLS.extend(FEATURE_TOOLS)
