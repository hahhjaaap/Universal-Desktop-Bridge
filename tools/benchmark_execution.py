"""Synthetic dispatch costs. Run with PYTHONPATH pointing at the revision's src."""

import json
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import timeit
import tracemalloc
from pathlib import Path
from types import SimpleNamespace

from udb import browser_batch
from udb.computer_desktop import Desktop
from udb.core import Agent
from udb.desktop_guest import validate_steps
from udb.protocol import annotate
from udb.proxy import normalized_output


def measure(fn, count=120):
    fn()
    runs = timeit.repeat(fn, number=count, repeat=7)
    tracemalloc.start()
    try:
        fn()
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    return {
        "median_us": round(statistics.median(runs) * 1e6 / count, 2),
        "peak_traced_bytes": peak,
    }


def benchmark(folder):
    agent = Agent(folder / "idle")

    def idle():
        agent.pump_sandbox_queue_local()
        agent.pump_media_queue_local()

    desktop = Desktop.__new__(Desktop)
    steps = [{"action": "control_status"} for _ in range(12)]
    guest = [{"action": "type", "text": "Thử nghiệm" * 30} for _ in range(12)]
    sid, rid = "a" * 32, "benchmark"
    request = dict(
        action="fastpath",
        session_id=sid,
        request_id=rid,
        steps=[
            {"action": "read", "verify": {"field": "ok", "equals": True}}
            for _ in range(12)
        ],
    )
    _, digest = browser_batch.prepare(request)
    path = browser_batch.receipt_path(folder, sid, rid)
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(dict(request_id=rid, state="completed", digest=digest)),
        encoding="utf-8",
    )
    runner = browser_batch.BatchRunner()
    (agent.state / "host-settings.json").write_text('{"enabled":true}', encoding="utf8")
    browser = SimpleNamespace(read=lambda tab: {"ok": True})
    service = SimpleNamespace(
        folder=folder,
        agent=agent,
        stop_event=threading.Event(),
        resource=dict(available_mib=8192, admission_ready=True),
        _session=lambda sid, kind: {"object": browser},
    )
    ids = iter(range(200))

    def browser_actions():
        # Exercise all per-step permission, resource, verification and receipt I/O.
        service.resource["at"] = time.time()
        browser.deadline = time.monotonic() + 20
        result = runner.run(
            service, browser, dict(request, request_id=f"batch-{next(ids)}")
        )
        if result["completed_steps"] != 12:
            raise ValueError(result["state"])

    report = dict(
        content=[dict(type="text", text="snapshot")],
        structuredContent={
            "controls": [
                {"name": str(i), "bounds": [0, 0, 200, 80]} for i in range(200)
            ]
        },
    )
    assert desktop.batch("", steps)["completed_steps"] == 12
    assert runner.run(service, None, request)["state"] == "completed"
    metrics = {
        "idle_queue_poll": measure(getattr(agent, "pump_queues_local", idle), 30),
        "desktop_status_batch": measure(lambda: desktop.batch("", steps)),
        "browser_receipt_lookup": measure(
            lambda: runner.run(service, None, request), 30
        ),
        "browser_read_batch": measure(browser_actions, 3),
        "guest_validate": measure(lambda: validate_steps(guest)),
        "proxy_snapshot": measure(
            lambda: annotate(normalized_output("computer_desktop", report))
        ),
        "version_process": measure(
            lambda: subprocess.run(
                [sys.executable, "-m", "udb", "--version"],
                check=True,
                stdout=subprocess.DEVNULL,
            ),
            1,
        ),
    }

    # Tracing the parent would only measure subprocess bookkeeping.
    del metrics["version_process"]["peak_traced_bytes"]
    if sys.platform.startswith("linux"):
        import resource

        metrics["process"] = {
            "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        }
    return metrics


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        print(json.dumps(benchmark(Path(directory)), indent=2))
