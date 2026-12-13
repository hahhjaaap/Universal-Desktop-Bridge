"""Paired synthetic Python/Rust timings. No live capture, input or network."""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import platform
import random
import statistics
import time
from types import SimpleNamespace

from udb import _accelerate as fast
from udb.computer_capture import _encode_bgrx_png
from udb.computer_desktop import Desktop, InputEvent
from udb.fileops import _source_hits
from udb.transport import compact_json


def compare(task, samples, loops):
    module = fast.native
    elapsed = [[], []]
    try:
        fast.native = None
        reference = task()
        fast.native = module
        if task() != reference:
            raise ValueError("Native and Python fixtures differ")
        del reference
        for index in range(samples):
            for mode in (0, 1) if index % 2 == 0 else (1, 0):
                fast.native = module if mode else None
                start = time.perf_counter_ns()
                for _ in range(loops):
                    task()
                elapsed[mode].append((time.perf_counter_ns() - start) / (1000 * loops))
    finally:
        fast.native = module
    result = {}
    for name, timings in zip(("python", "rust"), elapsed, strict=True):
        result[name] = {
            "p50_us": round(statistics.median(timings), 3),
            "p95_us": round(sorted(timings)[math.ceil(0.95 * samples) - 1], 3),
        }
    result["speedup"] = round(
        statistics.median(elapsed[0]) / statistics.median(elapsed[1]), 2
    )
    return result


def screen_task(rng, noisy):
    # Exercise the same 640 KiB decision and reduced retry as Desktop.capture.
    # The faux DIBs are built once, outside all timed regions.
    if noisy:
        full = rng.randbytes(1920 * 1080 * 4)
    else:
        line = b"".join(rng.randbytes(4) * 32 for _ in range(60))
        full = b"".join(
            line[:x] + b"\xc0\xff\xee\0" * 5 + line[x + 20 :]
            for x in (i % 400 * 4 for i in range(1080))
        )
    small = rng.randbytes(512 * 288 * 4)
    desktop = Desktop.__new__(Desktop)

    def readback(box, width, height):
        data, rows = (full, 1080) if width == 1920 else (small, 288)
        return _encode_bgrx_png(data, width, rows, 640 * 1024), width, rows

    desktop._capture_png = readback
    return lambda: desktop.capture((0, 0, 1920, 1080))


def run(samples):
    if fast.native is None:
        raise RuntimeError(
            "Run python tools/build_native.py with this interpreter first"
        )
    rng = random.Random(42)
    data = rng.randbytes(640 * 1024)
    b64 = fast.base64_text(data)
    reply = {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"content": [{"type": "image", "data": b64}]},
    }
    steps = [{"action": "type", "text": "abc" * 10 + "🙂"} for _ in range(12)]
    source = (
        b"    def Empty_transaction(a, b, c, **options):\r\n" * 10900 + b"return NEEDLE"
    )
    results = {
        "ui_1080p_png_base64": compare(screen_task(rng, False), samples, 1),
        "noise_1080p_retry_png_base64": compare(screen_task(rng, True), samples, 1),
        "base64_640_kib": compare(lambda: fast.base64_text(data), samples, 4),
        "frame_sha256": compare(
            lambda: fast.frame_digest(b"metadata", b64), samples, 4
        ),
        "source_miss": compare(lambda: _source_hits(source, "missing"), samples, 3),
        "source_match_last_line": compare(
            lambda: _source_hits(source, "needle"), samples, 3
        ),
        "image_json_line": compare(lambda: compact_json(reply), samples, 2),
        "relay_image_ascii": compare(lambda: fast.ascii_json(reply), samples, 2),
        "relay_unicode_batch": compare(
            lambda: fast.ascii_json({"steps": steps}), samples, 300
        ),
        "batch_json_line": compare(
            lambda: compact_json({"steps": steps}), samples, 300
        ),
    }
    if os.name == "nt" and fast.native.INPUT_SIZE == ctypes.sizeof(InputEvent):
        desktop = Desktop.__new__(Desktop)
        desktop.resolve = lambda *args, **kw: 1
        desktop._check_physical_target = lambda hwnd: None
        desktop.u = SimpleNamespace(
            GetAsyncKeyState=lambda vk: 0, SendInput=lambda n, events, size: n
        )

        def mouse():
            events = desktop._mouse_events([(2, 0), (4, 0)] * 2)
            desktop.send(1, events)

        def batch():
            value = desktop.batch("fixture", steps)
            if value["completed_steps"] != len(steps):
                raise ValueError("Synthetic batch did not finish")
            return value

        results["mouse_double_click_pack"] = compare(mouse, samples, 500)
        results["type_batch_12_mocked"] = compare(batch, samples, 5)
    return {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "processor": platform.processor(),
        "samples": samples,
        "results": results,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=25)
    args = parser.parse_args()
    if not 5 <= args.samples <= 500:
        parser.error("--samples must be 5..500")
    print(json.dumps(run(args.samples), indent=2))
