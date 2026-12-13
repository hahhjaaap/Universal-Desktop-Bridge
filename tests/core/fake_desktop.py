"""Synthetic HWNDs shared by host FastPath and semantic control tests."""

from types import SimpleNamespace

from udb.computer_desktop import Desktop


class FakeGui:
    def __init__(self, rows, foreground):
        self.rows = rows
        self.foreground = foreground
        self.visits = 0

    def EnumWindows(self, callback, context):
        self.visits += 1
        for hwnd in tuple(self.rows):
            callback(hwnd, context)

    def IsWindowVisible(self, hwnd):
        return hwnd in self.rows

    def IsWindow(self, hwnd):
        return hwnd in self.rows

    def IsIconic(self, hwnd):
        return False

    def GetClassName(self, hwnd):
        return self.rows[hwnd]["class_name"]

    def GetWindowText(self, hwnd):
        return self.rows[hwnd]["title"]

    def GetForegroundWindow(self):
        return self.foreground


def fake_desktop(rows, foreground):
    d = Desktop.__new__(Desktop)
    d.gui = FakeGui(rows, foreground)
    d.windows = {}
    d.process = SimpleNamespace(
        GetWindowThreadProcessId=lambda hwnd: (0, d.gui.rows[hwnd]["pid"])
    )
    d.interactive = lambda: None
    d.is_cloaked = lambda hwnd: False
    return d
