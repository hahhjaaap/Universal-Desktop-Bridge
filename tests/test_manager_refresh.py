"""The compatibility constructor must use the same full window and lifecycle."""

import pytest


def test_main_window_uses_the_unified_workspace_refresh():
    pytest.importorskip("PySide6.QtCore")
    from udb.manager import MainWindow
    from udb.workspace_window import Workspace

    assert issubclass(MainWindow, Workspace)
    assert MainWindow.refresh is Workspace.refresh
    assert MainWindow.closeEvent is Workspace.closeEvent
