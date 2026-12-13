import os
import sys

from udb.cli import main


def explorer_launch():
    """A private console from double-clicking the EXE. Preserve shells and workers."""
    if os.name != "nt" or len(sys.argv) != 1 or not getattr(sys, "frozen", False):
        return False
    import ctypes

    from udb.owner_command import process_image

    pids = (ctypes.c_ulong * 2)()
    count = ctypes.windll.kernel32.GetConsoleProcessList(pids, len(pids))
    # Onefile also has a bootloader in this console.
    if count == 1:
        return pids[0] == os.getpid()
    if count == 2 and set(pids) == {os.getpid(), os.getppid()}:
        return os.path.normcase(process_image(os.getppid()) or "") == os.path.normcase(
            sys.executable
        )
    return False


raise SystemExit(main(["gui"] if explorer_launch() else None))
