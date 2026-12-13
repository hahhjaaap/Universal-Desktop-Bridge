"""FastPath safety and transport tests. No live desktop, grant or physical input."""

import asyncio
import base64
import ctypes
import json
import struct
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from udb import desktop_timeline as timeline
from udb.computer_desktop import Desktop
from udb.core import PolicyError
from udb.desktop_fastpath_receipts import run_once

DOWN = {"action": "key_down", "key": "SHIFT+W"}
UP = {"action": "key_up", "key": "SHIFT+W"}
LOOK = {"action": "observe", "max_width": 512}


@pytest.mark.parametrize(
    "bad",
    [
        [UP],
        [DOWN, DOWN],
        [DOWN, UP, UP],
        [DOWN, {"action": "key_up", "key": "S"}],
        [DOWN, {"action": "key_hold", "key": "CTRL+ESC", "duration_ms": 50}],
        [DOWN, {"action": "key_down", "key": "WIN+L"}],
        [DOWN, {"action": "mouse_up", "button": "right"}],
        [DOWN, {"action": "wait", "duration_ms": True}],
        [DOWN, {"action": "key_hold", "key": "A+A", "duration_ms": 20}],
        [
            DOWN,
            {"action": "wait", "duration_ms": 5000},
            {"action": "wait", "duration_ms": 1},
        ],
        [DOWN, {"action": "mouse_move_relative", "dx": -4097}],
        [DOWN, {"action": "mouse_move_relative", "dy": 0.5}],
        [DOWN, {"action": "invoke"}],
        [LOOK, DOWN],
        [DOWN, {"action": "observe", "max_width": 0}],
        [DOWN, {"action": "wait", "duration_ms": 2, "window_id": "other"}],
        [DOWN] * 13,
    ],
)
def test_reject_whole_plan_before_resolution(bad):
    d = Desktop.__new__(Desktop)
    d.resolve = Mock()
    result = d._dispatch("fastpath", "observed", steps=bad)
    assert not result["ok"] and not result["outcome_unknown"]
    d.resolve.assert_not_called()
    with pytest.raises(PolicyError):
        d._dispatch("batch", "observed", steps=bad)


def test_target_bound_receipt_does_not_repeat_or_cache_images(tmp_path):
    invoke = Mock(return_value=dict(ok=True, completed_steps=2, png_base64="private"))
    args = tmp_path, "b" * 32, "id1", [DOWN, LOOK], invoke
    assert run_once(*args, target="A")["png_base64"] == "private"
    retry = run_once(*args, target="A")
    assert retry["cached_result"] and "png_base64" not in retry
    with pytest.raises(PolicyError, match="different"):
        run_once(*args, target="B")
    invoke.assert_called_once()
    data = next(tmp_path.rglob("*.json")).read_text()
    assert "private" not in data and "SHIFT" not in data


def test_scheduler_exact_deltas_and_packed_chord():
    native = pytest.importorskip("udb._native")
    out = []
    plan = [([16, 87], 0, 0, 3, True), ([], -27, 8, 25, False)]
    native.run_timeline(plan, lambda *args: out.append(args))
    signals = [(r[1], r[-1]) for r in out if r[1]]
    assert signals == [([16, 87], False), ([-87, -16], True)]
    assert sum(r[2] for r in out) == -27 and sum(r[3] for r in out) == 8
    assert len(out[0][4]) == 2 * native.INPUT_SIZE
    offset = 8 if native.INPUT_SIZE == 40 else 4
    assert struct.unpack_from("<HHI", out[0][4], offset) == (16, 0, 0)
    assert struct.unpack_from("<HHI", out[1][4], offset) == (87, 0, 2)
    for _, _, x, y, packet, _ in out[2:]:
        assert struct.unpack_from("<iiII", packet, offset) == (x, y, 0, 1)
    with pytest.raises(ValueError):
        native.run_timeline([([87], 0, 0, 5001, True)], print)


@pytest.fixture
def desktop(monkeypatch):
    native = pytest.importorskip("udb._native")
    d = Desktop.__new__(Desktop)
    d.control = Mock()
    d.gui = Mock()
    d.gui.GetForegroundWindow.return_value = 85
    d.gui.GetClientRect.return_value = (0, 0, 100, 100)
    d.gui.ScreenToClient.return_value = (30, 30)
    d.resolve = Mock(return_value=85)
    d.visible_window_box = Mock(return_value=(0, 0, 100, 100))
    d.checked_point = Mock()
    d._check_input_desktop = Mock()
    d._check_physical_target = Mock()
    d.screenshot = Mock(return_value={"png_base64": "YWJj"})
    d.events = []
    d.u = Mock()
    d.u.GetAsyncKeyState.return_value = 0
    monkeypatch.setitem(
        sys.modules, "win32api", SimpleNamespace(GetCursorPos=lambda: (30, 30))
    )
    offset = 8 if native.INPUT_SIZE == 40 else 4
    if ctypes.sizeof(timeline.InputEvent) != native.INPUT_SIZE:
        # On Unix wintypes.LONG is 64 bits. Model only the wire layout for mocks.
        raw = ctypes.c_ubyte * native.INPUT_SIZE
        monkeypatch.setattr(timeline, "InputEvent", raw)

        def key(vk, flags):
            data = raw()
            data[0] = 1
            struct.pack_into("<HHI", data, offset, vk, 0, flags)
            return data

        d.key = key
        d._mouse_events = lambda pairs: [
            raw.from_buffer_copy(native.mouse_events(pairs))
        ]

    def send(n, array, size):
        assert size == native.INPUT_SIZE
        accepted = d.accept(n)
        events = []
        for value in list(array)[:accepted]:
            data = bytes(value)
            if data[0]:
                key, _, flags = struct.unpack_from("<HHI", data, offset)
                events.append(-key if flags & 2 else key)
            else:
                events.append(struct.unpack_from("<iiII", data, offset))
        d.events.append(events)
        return accepted

    d.accept = lambda n: n
    d.u.SendInput.side_effect = send
    return d


def run(d, steps):
    return d._dispatch("fastpath", "observed", steps=steps)


def test_combo_mouse_release_before_single_observation(desktop):
    d = desktop
    steps = [
        DOWN,
        {"action": "mouse_down", "button": "left"},
        {"action": "mouse_move_relative", "dx": 7, "dy": -5},
        {"action": "mouse_up", "button": "left"},
        UP,
        LOOK,
    ]
    result = run(d, steps)
    assert (
        result["ok"]
        and result["completed_steps"] == 6
        and result["png_base64"] == "YWJj"
    )
    assert d.events == [
        [16, 87],
        [(0, 0, 0, 2)],
        [(7, -5, 0, 1)],
        [(0, 0, 0, 4)],
        [-87, -16],
    ]
    assert all(c.kwargs["focus"] is False for c in d.resolve.call_args_list)
    d.screenshot.assert_called_once_with(85, "observed", max_width=512)


def test_partial_prefix_and_cleanup_failure(desktop):
    d = desktop
    d.accept = lambda n: 1
    assert run(d, [DOWN, LOOK])["outcome_unknown"]
    assert d.events == [[16], [-16]]
    d.screenshot.assert_not_called()
    d.events.clear()
    d.accept = lambda n: n if n == 2 else 0
    result = run(d, [DOWN, LOOK])
    assert result["outcome_unknown"] and "release" in result["error"]
    d.screenshot.assert_not_called()


@pytest.mark.parametrize("why", ["cancel", "foreground", "timeout", "guard", "note"])
def test_watchdog_releases_even_during_stalled_check(desktop, why):
    d = desktop
    cancelled = threading.Event()
    d.cancelled = cancelled.is_set

    def stall():
        if why == "note":
            raise OSError()
        if why == "guard":
            d._check_physical_target.side_effect = PolicyError("paused")
            return
        if why == "cancel":
            cancelled.set()
        if why == "foreground":
            d.gui.GetForegroundWindow.return_value = 99
        until = time.monotonic() + 1.5
        while len(d.events) < 3 and time.monotonic() < until:
            time.sleep(0.005)
        d.released_while_stalled = len(d.events) == 3

    d.control.note_injected.side_effect = stall
    result = run(d, [DOWN, {"action": "wait", "duration_ms": 25}, LOOK])
    assert not result["ok"] and result["outcome_unknown"]
    assert d.events == [[16, 87], [-87], [-16]]
    if why not in ("guard", "note"):
        assert d.released_while_stalled
    d.screenshot.assert_not_called()


def test_foreground_and_preheld_human_key_refused(desktop):
    d = desktop
    d.gui.GetForegroundWindow.return_value = 44
    assert not run(d, [DOWN])["ok"]
    d.gui.GetForegroundWindow.return_value = 85
    d.u.GetAsyncKeyState.side_effect = lambda vk: 0x8000 if vk == 87 else 0
    assert not run(d, [DOWN])["ok"]
    d.checked_point.side_effect = PolicyError("occluded")
    assert not run(d, [{"action": "mouse_down", "button": "right"}])["ok"]
    assert not d.events


def test_mcp_one_image_and_no_repeated_execution(tmp_path, monkeypatch):
    from udb import (
        computer_access,
        computer_desktop,
        desktop_control,
        host_client,
        resources,
    )
    from udb.core import Agent
    from udb.server import make_server

    d = Desktop.__new__(Desktop)
    d.resolve = Mock(return_value=85)
    d.screenshot = Mock(return_value=dict(png_base64=base64.b64encode(b"png").decode()))
    d.dispatch = d._dispatch
    monkeypatch.setattr(computer_access, "require", lambda agent: "a" * 32)
    monkeypatch.setattr(host_client, "status", lambda agent: {"resources": {}})
    monkeypatch.setattr(resources, "require_capacity", lambda *a: None)
    monkeypatch.setattr(desktop_control, "InputControl", Mock())
    monkeypatch.setattr(computer_desktop, "Desktop", Mock(return_value=d))
    mcp = make_server(Agent(tmp_path))
    args = dict(action="fastpath", window_id="a", request_id="sample", steps=[LOOK])
    result = asyncio.run(mcp.call_tool("computer_desktop", args))
    assert [c.type for c in result.content] == ["text", "image"]
    assert json.loads(result.content[0].text)["state"] == "completed"
    retry = asyncio.run(mcp.call_tool("computer_desktop", args))
    assert (
        len(retry.content) == 1 and json.loads(retry.content[0].text)["cached_result"]
    )
    d.screenshot.assert_called_once()


def test_reusable_png_scratch_matches_bytes_across_sizes():
    n = pytest.importorskip("udb._native")
    encoder = n.FrameEncoder()
    for width, height in [(400, 300), (1, 1), (512, 288), (320, 240)]:
        buf = memoryview(b"bgrx" * (width * height))
        assert encoder.encode(buf, width, height, 12) is None
        assert encoder.encode(buf, width, height, 0) == n.encode_bgrx_png(
            buf, width, height, 0
        )


def test_mouse_and_key_released_together_on_cancel(desktop):
    d = desktop
    d.cancelled = lambda: len(d.events) >= 2
    result = run(
        d,
        [
            DOWN,
            {"action": "mouse_down", "button": "middle"},
            {"action": "wait", "duration_ms": 300},
            LOOK,
        ],
    )
    assert result["outcome_unknown"]
    assert d.events == [[16, 87], [(0, 0, 0, 32)], [(0, 0, 0, 64)], [-87], [-16]]
    d.screenshot.assert_not_called()


def test_timed_input_refuses_missing_extension(monkeypatch):
    monkeypatch.setattr(timeline._accelerate, "native", None)
    d = Desktop.__new__(Desktop)
    d.resolve = Mock()
    result = run(d, [DOWN])
    d.resolve.assert_not_called()
    assert not result["ok"] and "Rust" in result["error"]


def test_mcp_task_cancel_sets_worker_stop_flag():
    from mcp.server.mcpserver import MCPServer

    from udb.server_computer_tools import register_computer_tools

    mcp = MCPServer("timed-test")
    entered = threading.Event()
    stopped = threading.Event()

    def fake(mode, arguments, *, cancelled):
        entered.set()
        if cancelled.wait(2):
            stopped.set()
        return {"ok": False}

    register_computer_tools(mcp, fake, None)

    async def run_call():
        task = asyncio.create_task(
            mcp.call_tool(
                "computer_desktop",
                dict(
                    action="fastpath", window_id="w", request_id="sample", steps=[DOWN]
                ),
            )
        )
        assert await asyncio.to_thread(entered.wait, 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await asyncio.to_thread(stopped.wait, 1)

    asyncio.run(run_call())


@pytest.mark.parametrize("race", [False, True])
def test_proxy_stop_uses_only_dispatched_child_id(race):
    from udb.proxy import UnifiedProxy
    from udb.transport import StdioChild

    child = StdioChild("core", [], ".", None)
    child.notification = Mock()
    child.waiters[7] = Mock()
    p = UnifiedProxy(Mock(), Mock())
    p.pending_tools["outer"] = None
    if race:
        p._cancel_tool("outer")
    p._tool_sent("outer", child, 7)
    p._cancel_tool(7)
    p._cancel_tool("outer")
    child.notification.assert_called_once_with(
        {
            "jsonrpc": "2.0",
            "method": "notifications/cancelled",
            "params": {"requestId": 7},
        }
    )
    assert not child.waiters
    p.companion.notification.assert_not_called()


def test_cancel_ack_does_not_require_a_reply():
    from concurrent.futures import CancelledError

    from udb.transport import StdioChild

    child = StdioChild("core", [], ".", None)
    child._send = Mock()
    with pytest.raises(CancelledError):
        child.request(
            "tools/call", timeout=0.1, on_sent=lambda c, i: c.cancel_request(i)
        )
    assert not child.waiters
    assert child._send.call_count == 2


@pytest.mark.parametrize("timed", [True, False])
def test_relay_close_only_interrupts_timed_input(monkeypatch, timed):
    from udb import cloud_agent

    entered = threading.Event()
    stopped = threading.Event()

    class Worker:
        def __init__(self, settings):
            self.process = SimpleNamespace(stdin=SimpleNamespace(close=stopped.set))

        def call(self, rpc):
            entered.set()
            return stopped.wait(2 if timed else 0.05)

        def close(self):
            pass

    monkeypatch.setattr(cloud_agent, "LocalProxy", Worker)
    pool = cloud_agent.ParallelLocalProxies(SimpleNamespace())
    args = dict(action="fastpath", steps=[DOWN] if timed else [{"action": "snapshot"}])
    job = pool.submit(
        dict(
            method="tools/call",
            id=3,
            params=dict(name="computer_desktop", arguments=args),
        )
    )
    assert entered.wait(2)
    pool.close()
    assert job.result() is timed


def test_small_preview_fallback_does_not_exceed_requested_width():
    from udb.computer_desktop import Desktop

    desktop = object.__new__(Desktop)
    desktop._capture_png = Mock(side_effect=[(None, 320, 180), (b"ok", 320, 180)])
    result = desktop.capture((0, 0, 1920, 1080), 320)
    assert result["image_width"] == 320
    assert desktop._capture_png.call_args_list[1].args[1:] == (320, 240)
