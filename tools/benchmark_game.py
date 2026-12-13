"""Offline deterministic card table, perspective room and scheduler. No live controls."""

import base64
import io
import json
import math
import random
import statistics
import sys
import time

from PIL import Image, ImageChops, ImageDraw, ImageStat

from udb import _native


def fixtures(w=1280, h=720):
    board = Image.new("RGB", (w, h), "#125b40")
    draw = ImageDraw.Draw(board)
    for col in range(7):
        for depth in range(col + 1):
            x, y = 35 + col * 160, 92 + depth * 50
            draw.rounded_rectangle((x, y, x + 113, y + 158), 7, "white", "#1b1b1b", 2)
            draw.text((x + 5, y + 5), str(2 + depth), "#aa1818", font_size=24)
            draw.polygon(
                [
                    (x + 55, y + 50),
                    (x + 77, y + 78),
                    (x + 55, y + 106),
                    (x + 33, y + 78),
                ],
                "#aa1818",
            )
    yield "cards", board
    # Perspective floor and ray intersections with a textured back wall.
    room = Image.new("RGB", (w, h))
    dst = room.load()
    for y in range(h):
        z = h / max(1, 2 * y - h)
        for x in range(w):
            u = 2 * x / w - 1
            wall = 3 / (1 + 0.4 * u)
            if z < wall:
                value = (
                    90 + int(z * 12) + 65 * ((int((u + 2) * z * 7) ^ int(z * 7)) & 1)
                )
                dst[x, y] = (value, value - 30, value - 50)
            else:
                shade = (
                    int(120 / wall) + ((int((u + 1) * wall * 12) + y // 42) % 2) * 40
                )
                dst[x, y] = (shade, shade + 30, shade + 80)
    yield "room", room
    yield (
        "noise",
        Image.frombytes("RGB", (w, h), random.Random(12).randbytes(w * h * 3)),
    )
    tile = Image.frombytes(
        "RGB", (2, 2), bytes([255, 255, 255, 0, 0, 0, 0, 0, 0, 255, 255, 255])
    )
    yield (
        "checker",
        Image.frombytes(
            "RGB",
            (w, h),
            (tile.tobytes()[:6] * (w // 2) + tile.tobytes()[6:] * (w // 2)) * (h // 2),
        ),
    )


def metrics(seq):
    data = sorted(seq)
    return {
        f"p{p}": round(data[math.ceil(len(seq) * p / 100) - 1], 3) for p in (50, 95, 99)
    }


def sustained(desk, ptr, box, data, shifted):
    # Fixed-size, two-state pan. Include the entire local capture, PNG and
    # base64 path, with an external 60 Hz producer and no physical input.
    start = time.perf_counter()
    cpu = time.process_time()
    elapsed = []
    for i in range(1800):
        delay = start + i / 60 - time.perf_counter()
        if delay > 0:
            time.sleep(delay)
        ctypes.memmove(ptr, data if i % 2 else shifted, len(data))
        before = time.perf_counter()
        desk.capture(box)
        elapsed.append(1000 * (time.perf_counter() - before))
    return dict(
        ms=metrics(elapsed),
        late=sum(dt > 1000 / 60 for dt in elapsed),
        cpu_s=round(time.process_time() - cpu, 3),
        seconds=round(time.perf_counter() - start, 3),
    )


def benchmark():
    out = {}
    times = []

    def emit(*args):
        times.append(time.perf_counter_ns())

    _native.run_timeline([([], 1500, -800, 2000, False)], emit)
    out["camera"] = {
        "packets": len(times),
        "interval_ms": metrics(
            [(b - a) / 1e6 for a, b in zip(times, times[1:], strict=False)]
        ),
    }
    if sys.platform == "win32":
        from udb.computer_desktop import Desktop

        for name, image in fixtures():
            w, h = image.size
            data = image.tobytes("raw", "BGRX")
            with synthetic_dc(data, w, h) as ptr:
                desk = Desktop.__new__(Desktop)
                for label, width, change in [
                    ("idle", 1920, False),
                    ("moving", 1920, True),
                    ("half", 640, True),
                    ("pan", 1920, True),
                ]:
                    if label == "pan" and name not in {"room", "noise"}:
                        continue
                    shifted = ImageChops.offset(image, 13, 7).tobytes("raw", "BGRX")
                    ctypes.memmove(ptr, data, len(data))
                    box = (0, 0, w, h)
                    desk.capture(box, width)
                    ms = []
                    cpu = time.process_time_ns()
                    for i in range(101):
                        if label == "pan":
                            ctypes.memmove(ptr, shifted if i % 2 else data, len(data))
                        elif change:
                            ctypes.memset(ptr, i, 4)
                        start = time.perf_counter_ns()
                        result = desk.capture(box, width)
                        ms.append((time.perf_counter_ns() - start) / 1e6)
                    cpu_ms = (time.process_time_ns() - cpu) / 1e6 / len(ms)
                    raw = base64.b64decode(result["png_base64"])
                    actual = Image.open(io.BytesIO(raw)).convert("RGB")
                    reference = image.copy()
                    if change and label != "pan":
                        reference.putpixel((0, 0), (100, 100, 100))
                    target = reference.resize(actual.size, Image.Resampling.BOX)
                    error = ImageStat.Stat(ImageChops.difference(actual, target)).rms
                    out[name + "_" + label] = dict(
                        ms=metrics(ms),
                        size=actual.size,
                        bytes=len(raw),
                        rms=round(statistics.mean(error), 3),
                        cpu_ms=round(cpu_ms, 2),
                    )
                if name == "room" and "--sustain" in sys.argv:
                    out["sustained"] = sustained(desk, ptr, box, data, shifted)
                desk.close()
    print(json.dumps(out, indent=2))


if sys.platform == "win32":
    import ctypes
    from contextlib import contextmanager
    from ctypes import wintypes as w
    from unittest.mock import patch

    import win32gui

    from udb.desktop_guest import BitmapHeader

    g = ctypes.WinDLL("gdi32", use_last_error=True)
    g.CreateCompatibleDC.argtypes = [w.HDC]
    g.CreateCompatibleDC.restype = w.HDC
    g.CreateDIBSection.argtypes = [
        w.HDC,
        ctypes.c_void_p,
        w.UINT,
        ctypes.POINTER(ctypes.c_void_p),
        w.HANDLE,
        w.DWORD,
    ]
    g.CreateDIBSection.restype = w.HBITMAP
    g.SelectObject.argtypes = [w.HDC, w.HGDIOBJ]
    g.SelectObject.restype = w.HGDIOBJ
    g.DeleteObject.argtypes = [w.HGDIOBJ]
    g.GetObjectType.argtypes = [w.HGDIOBJ]
    g.DeleteDC.argtypes = [w.HDC]

    @contextmanager
    def synthetic_dc(pixels, width, height):
        header = BitmapHeader(
            ctypes.sizeof(BitmapHeader),
            width,
            -height,
            1,
            32,
            0,
            len(pixels),
            0,
            0,
            0,
            0,
        )
        ptr = ctypes.c_void_p()
        bitmap = g.CreateDIBSection(
            None, ctypes.byref(header), 0, ctypes.byref(ptr), None, 0
        )
        assert bitmap and ptr.value
        ctypes.memmove(ptr, pixels, len(pixels))
        selected = {}

        def acquire(window):
            assert window is None
            dc = g.CreateCompatibleDC(None)
            assert g.GetObjectType(dc) == 10
            selected[dc] = g.SelectObject(dc, bitmap)
            assert selected[dc]
            return dc

        def release(window, dc):
            prev = selected.pop(dc)
            if g.GetObjectType(dc) == 10:
                assert g.SelectObject(dc, prev)
                assert g.DeleteDC(dc)
            return 1

        try:
            with (
                patch.object(win32gui, "GetDC", acquire),
                patch.object(win32gui, "ReleaseDC", release),
            ):
                yield ptr
        finally:
            assert not selected and g.DeleteObject(bitmap)


if __name__ == "__main__":
    benchmark()
