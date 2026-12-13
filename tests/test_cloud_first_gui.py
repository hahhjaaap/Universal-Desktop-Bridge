"""One Cloudflare-first connection path for an already-paired UDB owner."""

import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtWidgets import QApplication

from udb.manager import MainWindow
from udb.manager_dialogs import ConnectionDialog


@pytest.mark.parametrize(("paired", "route"), [(True, "cloud"), (False, "pair")])
def test_cloud_connection_routes_by_pairing(tmp_path, paired, route):
    if paired:
        (tmp_path / "cloud-pairing.json").write_text("{}", encoding="utf-8")
    called = []
    view = SimpleNamespace(
        agent=SimpleNamespace(home=tmp_path),
        toggle_cloud=lambda: called.append("cloud"),
        cloud_pair=lambda: called.append("pair"),
    )
    MainWindow.toggle_connection(view)
    assert called == [route]


def test_paired_cloud_dialog_never_requests_or_overwrites_tunnel_key(tmp_path):
    _app = QApplication.instance() or QApplication([])
    home = tmp_path / "home"
    home.mkdir()
    (home / "cloud-pairing.json").write_text("{}", encoding="utf-8")
    saved = []

    class Controller:
        agent = SimpleNamespace(home=home)

        def config(self):
            pytest.fail("Paired Cloudflare dialog must not read legacy Tunnel state")

        def settings(self):
            return {"motion": True, "autoconnect": False, "theme": "system"}

        def configure(self, *args):
            pytest.fail("Cloudflare must not alter the legacy Tunnel credential")

        def save_settings(self, settings):
            saved.append(settings)

    dialog = ConnectionDialog(Controller())
    try:
        dialog.show()
        _app.processEvents()
        assert "Cloudflare" in dialog.windowTitle()
        dialog.save()
        assert saved and dialog.result() == dialog.DialogCode.Accepted
    finally:
        dialog.close()
