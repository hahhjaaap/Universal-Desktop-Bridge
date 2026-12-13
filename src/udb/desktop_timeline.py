"""Bounded foreground-only FastPath sequences. No input ownership between RPCs."""

from __future__ import annotations

import ctypes
import threading
import time

from . import _accelerate
from .core import PolicyError
from .desktop_guest import InputEvent

_KEYS = {
    **{chr(vk): vk for vk in (*range(48, 58), *range(65, 91))},
    "SHIFT": 16,
    "CTRL": 17,
    "SPACE": 32,
    "ENTER": 13,
    "ESC": 27,
    "TAB": 9,
    "LEFT": 37,
    "UP": 38,
    "RIGHT": 39,
    "DOWN": 40,
}
_BUTTONS = {"left": 1, "right": 2, "middle": 4}
_BUTTON_UP = {1: 4, 2: 16, 4: 64}
_ACTIONS = (
    "key_down",
    "key_up",
    "key_hold",
    "mouse_down",
    "mouse_up",
    "mouse_hold",
    "mouse_move_relative",
    "click_at",
    "drag_drop",
    "wait",
    "observe",
)


def is_timeline(steps):
    return isinstance(steps, list) and any(
        isinstance(row, dict) and row.get("action") in _ACTIONS for row in steps
    )


def _region(row):
    if "region" not in row:
        return None
    r = row["region"]
    if not isinstance(r, list) or len(r) != 4 or any(type(v) is not int for v in r):
        raise PolicyError("Expected a physical [left, top, right, bottom] region")
    w, h = r[2] - r[0], r[3] - r[1]
    if not (1 <= w <= 1920 and 1 <= h <= 1440 and w * h <= 210000):
        raise PolicyError("Verification region must fit 1920x1440 and 210000 pixels")
    return r


def _points(row):
    dst = row.get("x"), row.get("y")
    if row["action"] == "drag_drop":
        return ((row.get("from_x"), row.get("from_y")), dst)
    return (dst,)


def _compile(steps):
    if not isinstance(steps, list) or not 1 <= len(steps) <= 12:
        raise PolicyError("Timed FastPath needs 1..12 steps")
    plan, held = [], set()
    duration = width = 0
    for index, row in enumerate(steps):
        if not isinstance(row, dict) or row.get("action") not in _ACTIONS:
            raise PolicyError("Cannot mix timed FastPath and ordinary desktop actions")
        action = row["action"]
        if action == "observe":
            width = row.get("max_width", 1920)
            if (
                index != len(steps) - 1
                or set(row) - {"action", "max_width", "region"}
                or (_region(row) and "max_width" in row)
                or type(width) is not int
                or not 320 <= width <= 1920
            ):
                raise PolicyError("observe must be last with max_width 320..1920")
            continue
        codes = []
        x = y = 0
        point = action in ("click_at", "drag_drop")
        hold = action.endswith("_hold") or point
        move = action == "mouse_move_relative"
        fields = {"action"}
        ms = 0
        if hold or move or action == "wait":
            fields.add("duration_ms")
            ms = row.get(
                "duration_ms", {"click_at": 40, "drag_drop": 250}.get(action, 0)
            )
            if type(ms) is not int or not (0 if move else 1) <= ms <= 5000:
                raise PolicyError("Expected a bounded integer duration_ms")
            duration += ms
            if duration > 5000:
                raise PolicyError("Timed FastPath exceeds 5000 ms")
        if point:
            fields.update(("x", "y"))
            points = _points(row)
            if any(type(v) is not int or abs(v) > 2**30 for p in points for v in p):
                raise PolicyError("Expected physical integer coordinates")
            if action == "drag_drop":
                fields.update(("from_x", "from_y"))
                x, y = points[1][0] - points[0][0], points[1][1] - points[0][1]
                if ms < 40 or max(abs(x), abs(y)) > 4096 or not (x or y):
                    raise PolicyError("Drag needs 40+ ms and 1..4096 pixels")
            if index == 0 and "expected_frame" in row:
                from .computer_desktop import _FRAME_ID

                fields.update(("expected_frame", "region"))
                token = row["expected_frame"]
                if not isinstance(token, str) or not _FRAME_ID.fullmatch(token):
                    raise PolicyError("Invalid expected_frame")
                _region(row)
        if move:
            fields.update(("dx", "dy"))
            x, y = row.get("dx", 0), row.get("dy", 0)
            if any(type(v) is not int or abs(v) > 4096 for v in (x, y)) or not (x or y):
                raise PolicyError(
                    "Relative movement requires integer deltas within +/-4096"
                )
        elif action != "wait":
            if action.startswith("key_"):
                fields.add("key")
                if action != "key_up":
                    fields.add("scan_code")
                    if type(row.get("scan_code", False)) is not bool:
                        raise PolicyError("scan_code must be boolean")
                key = row.get("key")
                names = (
                    key.upper().split("+")
                    if isinstance(key, str) and key.isascii()
                    else []
                )
                if not 1 <= len(names) <= 4 or any(k not in _KEYS for k in names):
                    raise PolicyError("Unsupported timed key chord")
                codes = [_KEYS[k] for k in names]
            if not codes or "button" in row:
                fields.add("button")
                button = row.get("button", "left" if point else None)
                if not isinstance(button, str) or button not in _BUTTONS:
                    raise PolicyError("Expected mouse button left/right/middle")
                codes.append(_BUTTONS[button])
            keys = set(codes)
            if len(keys) != len(codes):
                raise PolicyError("Duplicate timed input")
            if action.endswith("_up"):
                if not keys <= held:
                    raise PolicyError("Can only release inputs held by this sequence")
                held -= keys
                codes = [-vk for vk in reversed(codes)]
            else:
                if (
                    keys & held
                    or len(held | keys) > 7
                    or {17, 27} <= (held | keys)
                    or (point and held.intersection(_BUTTON_UP))
                ):
                    raise PolicyError("Overlapping or unsupported held input")
                if not hold:
                    held |= keys
        if row.keys() - fields:
            raise PolicyError("Unexpected timed FastPath field")
        plan.append((codes, x, y, ms, hold))
    return plan, duration, width


def _map_keys(desk, steps, plan):
    # Only map already validated virtual keys. Match releases to the exact
    # make code from the down, even if the keyboard layout changes mid-hold.
    mapped = {}
    for row, (codes, _, _, _, hold) in zip(steps, plan, strict=False):
        for i, vk in enumerate(codes):
            if vk < 0:
                codes[i] = -mapped.pop(-vk, -vk)
            elif row.get("scan_code") and vk not in _BUTTON_UP:
                scan = desk.u.MapVirtualKeyW(vk, 0)
                if not 1 <= scan <= 127:
                    raise PolicyError("No supported scan code for this key")
                codes[i] = vk | (scan << 8)
                if not hold:
                    mapped[vk] = codes[i]


class _Inputs:
    def __init__(self, desk, hwnd, duration, cancelled, steps):
        self.steps = steps
        self.cursor = None
        self.desk, self.hwnd = desk, hwnd
        self.cancelled = cancelled
        self.deadline = time.monotonic() + (duration + 500) / 1000
        self.next_policy_check = 0.0
        self.held = []
        self.lock = threading.Lock()
        self.finished = threading.Event()
        self.stopped = False
        self.completed = 0
        self.injected = False

    def check(self):
        if (
            self.stopped
            or self.cancelled()
            or time.monotonic() >= self.deadline
            or self.desk.gui.GetForegroundWindow() != self.hwnd
        ):
            raise PolicyError(
                "Timed input stopped on cancellation, disconnect, timeout or foreground change"
            )

    def watch(self):
        # Independent of the timeline worker, including during a stalled policy check.
        while not self.finished.wait(0.008):
            try:
                self.check()
            except Exception:
                with self.lock:
                    self.stopped = True
                    self.release()
                return

    def release(self):
        # Cleanup must work even if the grant, desktop, or foreground has changed.
        # Only send ups for the prefix Windows acknowledged. Never resend a down.
        for code in self.held[::-1]:
            vk, scan = code & 255, code >> 8
            event = (
                self.desk._mouse_events([(_BUTTON_UP[vk], 0)])[0]
                if vk in _BUTTON_UP
                else self.desk.key(0, scan=scan, flags=10 | int(33 <= vk <= 46))
                if scan
                else self.desk.key(vk, flags=2 | int(33 <= vk <= 46))
            )
            try:
                sent = self.desk.u.SendInput(
                    1, (InputEvent * 1)(event), ctypes.sizeof(InputEvent)
                )
            except OSError:
                continue
            if sent == 1:
                self.held.remove(code)

    def client_point(self, point):
        self.desk.checked_point(self.hwnd, *point)
        left, top, right, bottom = self.desk.gui.GetClientRect(self.hwnd)
        x, y = self.desk.gui.ScreenToClient(self.hwnd, point)
        if not (left <= x < right and top <= y < bottom):
            raise PolicyError("Mouse outside foreground client area")

    def position(self, row, codes, dx, dy):
        import win32api

        if codes and codes[0] > 0:
            points = _points(row)
            for point in points:
                self.client_point(point)
            target = points[0]
        else:
            if win32api.GetCursorPos() != self.cursor:
                raise PolicyError("User moved pointer during timed action")
            target = self.cursor[0] + dx, self.cursor[1] + dy
            self.client_point(target)
        if not codes or codes[0] > 0:
            self.check()
            win32api.SetCursorPos(target)
            self.injected = True
            self.cursor = target
        if win32api.GetCursorPos() != target:
            raise PolicyError("Cursor did not reach the requested point")
        self.client_point(target)

    def emit(self, index, codes, dx, dy, packet, done):
        desk = self.desk
        self.check()
        # Keep cancellation responsive without decrypting the grant on every
        # idle tick. Every packet, including a release, still checks policy.
        now = time.monotonic()
        if not packet and not done and now < self.next_policy_check:
            return
        desk._check_input_desktop()
        desk._check_physical_target(self.hwnd)
        self.next_policy_check = now + 0.020
        with self.lock:
            self.check()
            if packet:
                owned = {c & 255 for c in self.held}
                for vk in (
                    1,
                    2,
                    4,
                    16,
                    17,
                    18,
                    91,
                    92,
                    *(c & 255 for c in codes if c > 0),
                ):
                    if vk not in owned and desk.u.GetAsyncKeyState(vk) & 0x8000:
                        raise PolicyError("User input is active; timed input stopped")
                row = self.steps[index]
                if row["action"] in ("click_at", "drag_drop"):
                    self.position(row, codes, dx, dy)
                    # SetCursorPos already delivered this delta. Never send
                    # an additional accelerated relative mouse event.
                elif dx or dy or any(c in _BUTTON_UP for c in codes):
                    import win32api

                    self.client_point(win32api.GetCursorPos())
                if codes or row["action"] != "drag_drop":
                    self.send(codes, packet)
        if packet and desk.control:
            desk.control.note_injected()
        if done:
            self.completed = index + 1

    def send(self, codes, packet):
        count = len(codes) or 1
        array = (InputEvent * count).from_buffer_copy(packet)
        self.check()
        accepted = self.desk.u.SendInput(count, array, ctypes.sizeof(InputEvent))
        self.injected |= bool(accepted)
        for code in codes[:accepted]:
            if code > 0:
                self.held.append(code)
            else:
                self.held.remove(-code)
        if accepted != count:
            raise PolicyError("Windows blocked or partially accepted timed input")

    def run(self, plan):
        watchdog = threading.Thread(
            target=self.watch, daemon=True, name="udb-input-watchdog"
        )
        watchdog.start()
        try:
            _accelerate.native.run_timeline(plan, self.emit)
            self.check()
        finally:
            self.finished.set()
            with self.lock:
                releasing = bool(self.held)
                self.release()
                if self.held:
                    self.release()
            watchdog.join()
            if self.held:
                raise PolicyError(
                    "Windows refused input release; check held keys and buttons locally"
                )
            if releasing and not self.stopped and self.desk.control:
                self.desk.control.note_injected()


def execute(desk, window_id, steps, cancelled):
    inputs = None
    try:
        plan, duration, width = _compile(steps)
        native = _accelerate.native
        if plan and (
            not hasattr(native, "run_timeline")
            or native.INPUT_SIZE != ctypes.sizeof(InputEvent)
        ):
            raise PolicyError(
                "Timed input requires the matching Windows Rust extension"
            )
        hwnd = desk.resolve(window_id, focus=False)
        if cancelled():
            raise PolicyError("Timed FastPath cancelled")
        if plan:
            bounds = desk.visible_window_box(hwnd)
            if width and (region := _region(steps[-1])):
                desk.check_region(bounds, region)
            _map_keys(desk, steps, plan)
            first = steps[0]
            if "expected_frame" in first:
                desk.verify_frame(
                    hwnd,
                    window_id,
                    first["expected_frame"],
                    _points(first),
                    region=_region(first),
                )
            desk.u.GetAsyncKeyState.argtypes = [ctypes.c_int]
            desk.u.GetAsyncKeyState.restype = ctypes.c_short
            inputs = _Inputs(desk, hwnd, duration, cancelled, steps)
            inputs.run(plan)
        result = {}
        if width:
            if cancelled() or desk.resolve(window_id, focus=False) != hwnd:
                raise PolicyError("Observation cancelled or target changed")
            if region := _region(steps[-1]):
                result = desk.screenshot(hwnd, window_id, region=region)
            else:
                result = desk.screenshot(hwnd, window_id, max_width=width)
            if cancelled():
                raise PolicyError("Observation cancelled")
        return dict(result, ok=True, completed_steps=len(steps), replay_safe=False)
    except Exception as exc:
        completed = inputs.completed if inputs else 0
        return dict(
            ok=False,
            completed_steps=completed,
            failed_index=min(completed, len(steps) - 1),
            outcome_unknown=bool(inputs and inputs.injected),
            replay_safe=False,
            error=str(exc)
            if isinstance(exc, PolicyError)
            else "Timed FastPath interrupted; inspect before retrying",
        )
