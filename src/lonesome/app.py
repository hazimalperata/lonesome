"""Wires the pieces together: settings, media, volume, the window and the tray."""

from __future__ import annotations

import logging
import queue
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import QLockFile, QObject, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from . import APP_ID, APP_NAME, config
from .media.service import MediaService
from .media.volume import AppVolume
from .platform import win32
from .ui.tray import Tray
from .ui.window import WidgetWindow

log = logging.getLogger(__name__)

SAVE_DELAY_MS = 400
VOLUME_POLL_MS = 2000
VOLUME_ECHO_GUARD_S = 0.6
SYSTEM_MOTION_TTL_S = 5.0


class VolumeBridge(QObject):
    """Runs volume calls off the GUI thread; looking up the audio session can take tens of ms."""

    changed = Signal(object)  # float | None

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._pending: float | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="volume-worker", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        if self._thread is not None:
            self._queue.put(None)
            self._thread.join(1.0)
            self._thread = None

    def refresh(self) -> None:
        if self._queue.empty():
            self._queue.put("get")

    def set(self, value: float) -> None:
        self._pending = value
        self._queue.put("set")

    def _run(self) -> None:
        volume = AppVolume()
        while True:
            command = self._queue.get()
            if command is None:
                return
            try:
                if command == "set":
                    value, self._pending = self._pending, None
                    if value is not None:  # None: an earlier "set" already applied the latest value
                        volume.set(value)
                else:
                    self.changed.emit(volume.get())
            except Exception:  # never let one bad call end the worker
                log.exception("volume worker call failed")


class Controller(QObject):
    def __init__(self, app: QApplication) -> None:
        super().__init__(app)
        self._app = app
        self._settings = config.load()
        self._settings.autostart = win32.autostart_enabled()  # the registry is the truth
        self._system_motion = (0.0, False)

        self._media = MediaService(self._settings.source, self)
        self._volume = VolumeBridge(self)
        self._window = WidgetWindow(self._settings, self.motion_reduced)
        self._tray = Tray(self._settings, self)
        self._last_volume_set = 0.0

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self._save)

        self._volume_timer = QTimer(self)
        self._volume_timer.setInterval(VOLUME_POLL_MS)
        self._volume_timer.timeout.connect(self._poll_volume)

        self._media.snapshot_changed.connect(self._window.set_snapshot)
        self._media.cover_changed.connect(self._window.set_cover)
        self._volume.changed.connect(self._on_volume)

        window = self._window
        window.play_pause_requested.connect(self._media.play_pause)
        window.next_requested.connect(self._media.next)
        window.previous_requested.connect(self._media.previous)
        window.seek_requested.connect(self._media.seek)
        window.volume_requested.connect(self._set_volume)
        window.form_changed.connect(self._on_form)
        window.position_changed.connect(self._on_position)
        window.menu_requested.connect(self._tray.popup)

        tray = self._tray
        tray.visibility_toggled.connect(self._window.setVisible)
        tray.form_selected.connect(self._window.set_form)
        tray.always_on_top_toggled.connect(self._on_always_on_top)
        tray.source_selected.connect(self._on_source)
        tray.reduce_motion_selected.connect(self._on_reduce_motion)
        tray.autostart_toggled.connect(self._on_autostart)
        tray.reset_position_requested.connect(self._on_reset_position)
        tray.quit_requested.connect(app.quit)

    # ------------------------------------------------------------------ lifecycle

    def start(self) -> None:
        self._window.show()
        self._tray.show()
        self._media.start()
        self._volume.start()
        self._volume.refresh()
        self._volume_timer.start()

    def reveal(self) -> None:
        """Someone started the app again: bring a hidden widget back."""
        self._tray.set_shown(True)

    def shutdown(self) -> None:
        self._volume_timer.stop()
        if self._save_timer.isActive():
            self._save_timer.stop()
            self._save()
        self._media.stop()
        self._volume.stop()
        self._tray.hide()

    # ------------------------------------------------------------------ motion gate

    def motion_reduced(self) -> bool:
        """The single place that decides whether animations run."""
        mode = self._settings.reduce_motion
        if mode != "system":
            return mode == "on"
        checked_at, value = self._system_motion
        now = time.monotonic()
        if now - checked_at > SYSTEM_MOTION_TTL_S:
            value = win32.system_reduced_motion()
            self._system_motion = (now, value)
        return value

    # ------------------------------------------------------------------ handlers

    def _touch(self) -> None:
        self._save_timer.start()

    def _save(self) -> None:
        try:
            config.save(self._settings)
        except OSError:
            log.exception("could not save settings")

    def _poll_volume(self) -> None:
        if self._window.isVisible():
            self._volume.refresh()

    def _on_volume(self, value: float | None) -> None:
        if time.monotonic() - self._last_volume_set > VOLUME_ECHO_GUARD_S:
            self._window.set_volume(value)

    def _set_volume(self, value: float) -> None:
        self._last_volume_set = time.monotonic()
        self._volume.set(value)

    def _on_form(self, form: str) -> None:
        self._settings.form = form
        self._tray.set_form(form)
        self._touch()

    def _on_position(self, x: int, y: int) -> None:
        self._settings.x, self._settings.y = x, y
        self._touch()

    def _on_always_on_top(self, enabled: bool) -> None:
        self._settings.always_on_top = enabled
        self._window.set_always_on_top(enabled)
        self._touch()

    def _on_source(self, source: str) -> None:
        self._settings.source = source
        self._media.set_source(source)
        self._touch()

    def _on_reduce_motion(self, mode: str) -> None:
        self._settings.reduce_motion = mode
        self._window.refresh_motion()
        self._touch()

    def _on_autostart(self, enabled: bool) -> None:
        try:
            win32.set_autostart(enabled, launch_command())
        except OSError:
            log.exception("could not change the autostart entry")
            return
        self._settings.autostart = enabled
        self._touch()

    def _on_reset_position(self) -> None:
        self._settings.x = self._settings.y = None
        self._window.reset_position()
        self._touch()


def launch_command() -> str:
    """Command line that starts the app without a console window."""
    executable = Path(sys.executable)
    if getattr(sys, "frozen", False):
        return f'"{executable}"'
    windowless = executable.with_name("pythonw.exe")
    return f'"{windowless if windowless.exists() else executable}" -m {__package__}'


def _setup_logging() -> None:
    handlers: list[logging.Handler] = []
    try:
        path = config.config_path().with_name("app.log")
        path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(path, maxBytes=256_000, backupCount=1, encoding="utf-8"))
    except OSError:
        pass
    if sys.stderr is not None:  # None under pythonw
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=handlers
    )


def _ask_running_instance_to_show() -> None:
    socket = QLocalSocket()
    socket.connectToServer(APP_ID)
    if socket.waitForConnected(500):
        socket.disconnectFromServer()


def run(argv: list[str]) -> int:
    _setup_logging()
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)

    lock = QLockFile(str(config.config_path().with_name("instance.lock")))
    lock.setStaleLockTime(0)
    if not lock.tryLock(50):
        log.info("already running; asking that instance to show itself")
        _ask_running_instance_to_show()
        return 0

    controller = Controller(app)
    # A connection is the whole message; nothing is read from it.
    server = QLocalServer(app)
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    server.newConnection.connect(lambda: (server.nextPendingConnection().close(), controller.reveal()))
    if not server.listen(APP_ID):
        log.warning("cannot listen for later launches: %s", server.errorString())
    controller.start()
    try:
        return app.exec()
    finally:
        controller.shutdown()
        lock.unlock()
