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
    "wait",
    "observe",
)


def is_timeline(steps):
    return isinstance(steps, list) and any(
        isinstance(row, dict) and row.get("action") in _ACTIONS for row in steps
    )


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
                or set(row) - {"action", "max_width"}
                or type(width) is not int
                or not 320 <= width <= 1920
            ):
                raise PolicyError("observe must be last with max_width 320..1920")
            continue
        codes = []
        x = y = 0
        hold = action.endswith("_hold")
        move = action == "mouse_move_relative"
        fields = {"action"}
        ms = 0
        if hold or move or action == "wait":
            fields.add("duration_ms")
            ms = row.get("duration_ms", 0)
            if type(ms) is not int or not (0 if move else 1) <= ms <= 5000:
                raise PolicyError("Expected a bounded integer duration_ms")
            duration += ms
            if duration > 5000:
                raise PolicyError("Timed FastPath exceeds 5000 ms")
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
                key = row.get("key")
                names = (
                    key.upper().split("+")
                    if isinstance(key, str) and key.isascii()
                    else []
                )
                if not 1 <= len(names) <= 4 or any(k not in _KEYS for k in names):
                    raise PolicyError("Unsupported timed key chord")
                codes = [_KEYS[k] for k in names]
            else:
                fields.add("button")
                button = row.get("button")
                if not isinstance(button, str) or button not in _BUTTONS:
                    raise PolicyError("Expected mouse button left/right/middle")
                codes = [_BUTTONS[button]]
            keys = set(codes)
            if len(keys) != len(codes):
                raise PolicyError("Duplicate timed input")
            if action.endswith("_up"):
                if not keys <= held:
                    raise PolicyError("Can only release inputs held by this sequence")
                held -= keys
                codes = [-vk for vk in reversed(codes)]
            else:
                if keys & held or len(held | keys) > 7 or {17, 27} <= (held | keys):
                    raise PolicyError("Overlapping or unsupported held input")
                if not hold:
                    held |= keys
        if row.keys() - fields:
            raise PolicyError("Unexpected timed FastPath field")
        plan.append((codes, x, y, ms, hold))
    return plan, duration, width


class _Inputs:
    def __init__(self, desk, hwnd, duration, cancelled):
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
        for vk in self.held[::-1]:
            event = (
                self.desk._mouse_events([(_BUTTON_UP[vk], 0)])[0]
                if vk in _BUTTON_UP
                else self.desk.key(vk, flags=2 | int(33 <= vk <= 46))
            )
            try:
                sent = self.desk.u.SendInput(
                    1, (InputEvent * 1)(event), ctypes.sizeof(InputEvent)
                )
            except OSError:
                continue
            if sent == 1:
                self.held.remove(vk)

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
                for vk in (1, 2, 4, 16, 17, 18, 91, 92, *codes):
                    if (
                        vk > 0
                        and vk not in self.held
                        and desk.u.GetAsyncKeyState(vk) & 0x8000
                    ):
                        raise PolicyError("User input is active; timed input stopped")
                if dx or dy or any(c in _BUTTON_UP for c in codes):
                    import win32api

                    x, y = win32api.GetCursorPos()
                    desk.checked_point(self.hwnd, x, y)
                    left, top, right, bottom = desk.gui.GetClientRect(self.hwnd)
                    cx, cy = desk.gui.ScreenToClient(self.hwnd, (x, y))
                    if not (left <= cx < right and top <= cy < bottom):
                        raise PolicyError("Mouse outside foreground client area")
                count = len(codes) or 1
                array = (InputEvent * count).from_buffer_copy(packet)
                self.check()
                accepted = desk.u.SendInput(count, array, ctypes.sizeof(InputEvent))
                self.injected |= bool(accepted)
                for code in codes[:accepted]:
                    if code > 0:
                        self.held.append(code)
                    else:
                        self.held.remove(-code)
                if accepted != count:
                    raise PolicyError(
                        "Windows blocked or partially accepted timed input"
                    )
        if packet and desk.control:
            desk.control.note_injected()
        if done:
            self.completed = index + 1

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
            desk.visible_window_box(hwnd)
            desk.u.GetAsyncKeyState.argtypes = [ctypes.c_int]
            desk.u.GetAsyncKeyState.restype = ctypes.c_short
            inputs = _Inputs(desk, hwnd, duration, cancelled)
            inputs.run(plan)
        result = {}
        if width:
            if cancelled() or desk.resolve(window_id, focus=False) != hwnd:
                raise PolicyError("Observation cancelled or target changed")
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
