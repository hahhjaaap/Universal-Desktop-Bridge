"""Differential tests for the optional accelerator. No live input or owner state."""

from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import math
import os
import random
import struct
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from udb import _accelerate as fast
from udb.computer_capture import _encode_bgrx_png, encode_bgrx_png
from udb.computer_desktop import Desktop, InputEvent, PartialInputAccepted
from udb.core import PolicyError
from udb.fileops import _source_hits
from udb.transport import compact_json

native = pytest.importorskip("udb._native")


@pytest.mark.parametrize("width,height", [(1, 1), (7, 111), (193, 453), (1920, 1440)])
def test_png_bytes_crc_and_limit_match_python(width, height, monkeypatch):
    size = width * height * 4
    raw = random.Random(41).randbytes(min(size, 65536))
    data = bytearray((raw * math.ceil(size / len(raw)))[:size])
    with monkeypatch.context() as patch:
        patch.setattr(fast, "native", None)
        expected = encode_bgrx_png(data, width, height)
    assert encode_bgrx_png(memoryview(data), width, height) == expected
    assert _encode_bgrx_png(data, width, height, len(expected)) == expected
    assert _encode_bgrx_png(data, width, height, len(expected) - 1) is None
    data[3::4] = b"\xff" * (size // 4)
    assert encode_bgrx_png(data, width, height) == expected


def test_readback_retries_only_a_too_large_image():
    desk = Desktop.__new__(Desktop)
    sizes = []

    def readback(box, width, height):
        sizes.append((width, height))
        data = ctypes.create_string_buffer(
            random.Random(42).randbytes(width * height * 4), width * height * 4
        )
        return _encode_bgrx_png(data, width, height, 640 * 1024), width, height

    desk._capture_png = readback
    result = desk.capture((-20, 0, 1900, 1440))
    assert sizes == [(1920, 1440), (512, 384)]
    assert result["scale_x"] == result["scale_y"] == 3.75
    assert len(base64.b64decode(result["png_base64"], validate=True)) <= 640 * 1024


@pytest.mark.parametrize(
    "width,height", [(True, 1), (1, False), (0, 1), (1, 1441), (1921, 1)]
)
def test_png_bounds_before_allocation(width, height):
    with pytest.raises(ValueError, match="dimensions"):
        encode_bgrx_png(None, width, height)


def test_native_buffer_length_and_strides_are_checked():
    with pytest.raises(ValueError, match="buffer"):
        native.encode_bgrx_png(memoryview(b"abc"), 1, 1, 0)
    with pytest.raises(ValueError, match="dimensions"):
        native.encode_bgrx_png(memoryview(b"abcd"), 0, 1, 0)
    with pytest.raises(TypeError):
        encode_bgrx_png(memoryview(b"abcdefgh")[::2], 1, 1)


def test_concurrent_independent_frames_keep_hashes_and_data(monkeypatch):
    def encode(data):
        prefix = b"synthetic-window:"
        value = fast.base64_text(encode_bgrx_png(data, 512, 192))
        return value, fast.frame_digest(prefix, value)

    inputs = [random.Random(i).randbytes(512 * 192 * 4) for i in range(8)]
    with monkeypatch.context() as patch:
        patch.setattr(fast, "native", None)
        expected = list(map(encode, inputs))
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(encode, inputs)) == expected


def test_binary_and_frame_hash_match_python():
    for size in (0, 1, 2, 3, 33, 4095, 65536, 1048576):
        data = random.Random(42).randbytes(size)
        expected = base64.b64encode(data)
        assert fast.base64_text(data) == expected.decode("ascii")
        assert (
            fast.frame_digest(b"meta", expected.decode())
            == hashlib.sha256(b"meta" + expected).hexdigest()
        )
    with pytest.raises(UnicodeEncodeError):
        fast.frame_digest(b"", "é")


def test_input_layout_for_both_pointer_widths():
    size = native.INPUT_SIZE
    assert size == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)
    offset = 8 if size == 40 else 4
    text = "A\x00ệ😀".encode("utf-16-le")
    expected = bytearray(size * len(text))
    for i, (unit,) in enumerate(struct.iter_unpack("<H", text)):
        for j, flag in enumerate((4, 6)):
            at = (i * 2 + j) * size
            struct.pack_into("<I", expected, at, 1)
            struct.pack_into("<HHI", expected, at + offset, 0, unit, flag)
    assert native.unicode_events(text) == expected
    flags = [(2, 0), (4, 0), (0x800, -120 & 0xFFFFFFFF), (0x1000, 240)]
    mouse = bytearray(size * len(flags))
    for i, (flag, data) in enumerate(flags):
        struct.pack_into("<II", mouse, i * size + offset + 8, data, flag)
    assert native.mouse_events(flags) == mouse
    for invalid in [b"", b"a", bytes(66)]:
        with pytest.raises(ValueError):
            native.unicode_events(invalid)
    with pytest.raises(ValueError):
        native.mouse_events(flags * 2)


@pytest.mark.skipif(os.name != "nt", reason="ctypes Win32 DWORD sizes")
def test_native_win32_records_are_identical_to_ctypes(monkeypatch):
    desk = Desktop.__new__(Desktop)
    assert native.INPUT_SIZE == ctypes.sizeof(InputEvent)
    assert fast.native is native
    for values, pack in [
        ([(2, 0), (4, 0)] * 2, desk._mouse_events),
        ([(0x800, 0xFFFFFF88)], desk._mouse_events),
        (bytes(range(64)), desk._unicode_events),
    ]:
        with monkeypatch.context() as patch:
            patch.setattr(fast, "native", None)
            events = pack(values)
            expected = bytes((InputEvent * len(events))(*events))
        array = pack(values)
        assert isinstance(array, ctypes.Array)
        assert bytes(array) == expected


def test_every_utf16_chunk_rechecks_target_and_partial_send_is_not_repeated():
    desk = Desktop.__new__(Desktop)
    desk.resolve = lambda *args, **kw: 7
    checks, sends = [], []

    def guard(hwnd):
        checks.append(hwnd)
        if len(checks) == 2:
            raise PolicyError("revoked")

    def send(n, values, size):
        sends.append([(v.data.ki.wScan, v.data.ki.dwFlags) for v in values])
        return n if len(sends) == 1 else 1

    desk._check_physical_target = guard
    desk.u = SimpleNamespace(GetAsyncKeyState=lambda vk: 0, SendInput=send)
    with pytest.raises(PolicyError, match="revoked"):
        desk._dispatch("type", text="x" * 31 + "😀" + "y" * 32)
    assert checks == [7, 7]
    assert len(sends) == 1 and len(sends[0]) == 64
    assert sends[0][-2:] == [(0xD83D, 4), (0xD83D, 6)]
    with pytest.raises(PartialInputAccepted) as error:
        desk._dispatch("type", text="ab" * 500)
    assert error.value.accepted == 1
    assert len(sends) == 2


@pytest.mark.parametrize(
    "value",
    [
        {"id": 1, "data": [None, False, True, -0.0, 1e-7, 1e20, 1, -5, (), {}]},
        {"text": "".join(map(chr, range(256))) + "Việt 😀\u2028\u2029"},
        {"data": 'quotes" / \\ \n\t\r\b\f', "n": 2**63 - 1, "m": -(2**63)},
        {"result": {"content": [{"type": "image", "data": "a" * 800000}]}},
        {2: 3, False: 1},
        [math.inf, -math.inf, math.nan, 2**100],
    ],
)
def test_compact_wire_matches_cpython_bytes(value):
    def dumps(ascii_only):
        return json.dumps(value, ensure_ascii=ascii_only, separators=(",", ":"))

    assert compact_json(value) == (dumps(False) + "\n").encode()
    assert fast.ascii_json(value) == dumps(True)
    assert fast.json_line(value, ascii_only=True) == (dumps(True) + "\n").encode()


def test_ascii_relay_escapes_unicode_without_retrying_the_entire_frame():
    value = {"ảnh": "x" * 800000, "text": "Việt\x7f/\n🚀\U0010ffff"}
    expected = json.dumps(value, ensure_ascii=True, separators=(",", ":"))
    assert native.ascii_json(value) == expected
    assert native.json_line(value, True) == (expected + "\n").encode("ascii")


def test_wire_keeps_python_errors_and_does_not_call_custom_types_twice():
    cycle = []
    cycle.append(cycle)
    with pytest.raises(ValueError, match="Circular"):
        compact_json(cycle)
    with pytest.raises(TypeError):
        compact_json({"x": object()})
    with pytest.raises(UnicodeEncodeError):
        compact_json({"s": "\ud800"})
    assert fast.ascii_json("\ud800") == '"\\ud800"'
    calls = []

    class Custom(dict):
        def items(self):
            calls.append(1)
            return super().items()

    assert compact_json(Custom(a=1)) == b'{"a":1}\n'
    assert calls == [1]


@pytest.mark.parametrize(
    "data, needle",
    [
        (b"x\r\n\nSeArCh" + b"x" * 400 + b"\r\n" + b"SEARCH\n" * 20, "search"),
        (b"line\rfoo\fbar\vline\x1cfoo\x1dfoo\x1e", "foo"),
        (b"one\ntwo", "one\ntwo"),
        (b"first\nlast line", "missing"),
        ("\ufeffStraße\nx\u0085strasse".encode(), "strasse"),
        ("Tiếng Việt\u2028TEST\u2029tEsT".encode(), "tiếng"),
    ],
)
def test_source_matching_preserves_casefold_splitlines_and_limits(
    data, needle, monkeypatch
):
    with monkeypatch.context() as patch:
        patch.setattr(fast, "native", None)
        expected = _source_hits(data, needle)
    assert _source_hits(data, needle) == expected
    with pytest.raises(UnicodeDecodeError):
        _source_hits(data + b"\xff", needle)


def test_cached_frame_rechecks_all_pixels_and_budget():
    encoder = native.FrameEncoder()
    w, h = 512, 384
    raw = memoryview(bytearray(random.Random(57).randbytes(4 * w * h)))
    limit = 640 * 1024
    first = encoder.latest(raw, w, h, limit)
    assert first and len(first) <= limit
    raw[3] ^= 255
    assert encoder.latest(raw, w, h, limit) is first
    for offset in (0, 4 * w * 256 + 1, len(raw) - 2):
        raw[offset] ^= 1
        assert encoder.latest(raw, w, h, limit) != first
        raw[offset] ^= 1
        assert encoder.latest(raw, w, h, limit) == first
    assert encoder.latest(raw, w, h, 100) is None
    assert encoder.latest(raw, w, h, limit) == first
    assert encoder.latest(raw, h, w, limit) != first
    with pytest.raises(ValueError):
        encoder.latest(raw[:-1], w, h, limit)
    assert encoder.latest(raw, w, h, limit) == first
