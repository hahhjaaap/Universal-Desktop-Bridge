"""Bounded worker IPC. Buffer reads only, keeping writes and shutdown independent."""

import io


def line_reader(stream):
    # FileIO.readline() otherwise makes a system call per byte. Keep a single
    # reader per pipe so prefetched bytes stay available for the next frame.
    if isinstance(stream, io.FileIO):
        return io.BufferedReader(stream, buffer_size=64 * 1024)
    return stream


def write_all(stream, data):
    view = memoryview(data)
    while view:
        count = stream.write(view)
        if not count or count < 0 or count > len(view):
            raise BrokenPipeError("Worker pipe closed during write")
        view = view[count:]
