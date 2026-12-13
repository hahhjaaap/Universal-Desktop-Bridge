"""Lifecycle shared by the Orbit workspace and its advanced project window."""

import os

from PySide6.QtCore import QSignalBlocker, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox

from . import desktop_control, host_client, setup_gui
from .manager_widgets import Worker
from .ui_theme import apply_theme, current_theme, normalize_preference


class DesktopWindow(QMainWindow):
    def __init__(self, controller):
        super().__init__()
        self.controller = controller
        self.agent = controller.agent
        self.workspace = None
        self.advanced = None
        self.quick_controls = None
        self.worker = None
        self._closing = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)

    def preference(self, key, value):
        app = QApplication.instance()
        prefs = self.controller.settings()
        prefs.setdefault("motion", True)
        prefs["theme"] = normalize_preference(prefs.get("theme"))
        previous = prefs.get(key, app.property("udb_language"))
        try:
            self.controller.save_settings({**prefs, key: value})
        except Exception:
            self.sync_preference(key, previous)
            self.preference_error()
            return
        if key == "theme":
            apply_theme(app, value)
        elif key == "language":
            app.setProperty("udb_language", value)
            QTimer.singleShot(0, self.translate)
        else:
            app.setProperty("motion", value)
        owner = self.workspace or self
        owner.sync_preference(key, value)
        if owner.advanced:
            owner.advanced.sync_preference(key, value)

    def sync_preference(self, key, value):
        # Preferences are applied once. Mirroring a choice must not write it back.
        if key == "theme":
            self._update_window_chrome()
        if key in self.pickers:
            picker = self.pickers[key]
            with QSignalBlocker(picker):
                picker.setCurrentIndex(picker.findData(value))
        elif key == "motion":
            with QSignalBlocker(self.motion):
                self.motion.setChecked((value is not False) != self.reduced_motion)

    def shortcuts(self):
        for i in range(self.stack.count()):
            QShortcut(
                QKeySequence(f"Ctrl+{i + 1}"),
                self,
                activated=lambda index=i: self.navigate(index),
            )
        QShortcut(QKeySequence("Ctrl+Shift+L"), self, activated=self.open_live)

    @property
    def busy(self):
        return self.controller.busy

    @busy.setter
    def busy(self, value):
        self.controller.busy = value

    def run_background(self, fn, done=None):
        # The two views control one process owner. Serialize local actions
        # across windows even when the other window still shows an old state.
        if self.busy or self._closing:
            return
        owner = self.workspace or self
        self.worker = Worker(fn)
        self.busy = True

        def finish(result, error=None):
            self.worker = None
            self.busy = False
            self.refresh()
            if self is not owner:
                owner.refresh()
            if done:
                done(result)
            if error is not None:
                self.operation_error(error)

        try:
            self.worker.start(finish, lambda message: finish(None, message))
        except Exception as exc:
            finish(None, str(exc))
            return
        self.operation_started()

    def operation_error(self, message):
        QMessageBox.warning(self, "Không thực hiện được", message)

    def browser_presentation_local(self, visible):
        self.run_background(
            lambda: host_client.command(
                self.agent, "browser_presentation", visible=visible
            )
        )

    def pause_desktop_local(self, value):
        try:
            desktop_control.pause_local(self.agent, value)
        except Exception as exc:
            self.pause_error(exc)
        self.refresh()

    def pause_error(self, exc):
        self.operation_error(str(exc))

    def cloud_pair(self):
        if self.busy:
            return
        if self.workspace:
            return self.workspace.cloud_pair()
        dialog = setup_gui.SetupDialog(self.agent, self.controller, self)
        dialog.exec()
        language = "vi" if dialog.language.currentIndex() else "en"
        dialog.deleteLater()
        self.after_setup(language)
        self.refresh()

    def after_setup(self, language):
        pass

    def show_quick(self):
        if self.workspace:
            return self.workspace.show_quick()
        if not self.quick_controls:
            from .manager_quick import QuickControls

            self.quick_controls = QuickControls(self)
        self.quick_controls.show_panel()

    def _update_window_chrome(self):
        if os.name == "nt":
            try:
                import ctypes

                value = ctypes.c_int(1 if current_theme().name == "dark" else 0)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    int(self.winId()), 20, ctypes.byref(value), ctypes.sizeof(value)
                )
            except Exception:
                pass  # DWM styling is cosmetic and must never block the UI.

    def showEvent(self, event):
        super().showEvent(event)
        self._update_window_chrome()

    def closeEvent(self, event):
        if self.workspace:
            self.timer.stop()
            self.hide()
            self.workspace.refresh()
            event.ignore()
            return
        if getattr(self, "_keep_in_tray", False) and not getattr(
            self, "_quit_requested", False
        ):
            self.hide()
            event.ignore()
            return
        if self.busy:
            event.ignore()
            return
        if not self._closing:
            self._closing = True
            self.timer.stop()
            if self.advanced:
                self.advanced.timer.stop()
                self.advanced.hide()
            try:
                self.controller.close()
            except Exception as exc:
                self._closing = False
                self.timer.start()
                event.ignore()
                self.close_error(exc)
                return
        if self.quick_controls:
            self.quick_controls.hide()
            if self.quick_controls.tray:
                self.quick_controls.tray.hide()
        event.accept()

    def close_error(self, exc):
        QMessageBox.warning(self, "Chưa thể đóng UDB", str(exc))
