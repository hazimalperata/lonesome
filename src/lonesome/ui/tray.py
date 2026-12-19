"""System tray icon and menu. This is the whole settings surface; there is no settings window."""

from __future__ import annotations

from PySide6.QtCore import QObject, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QIcon,
    QPainter,
    QPainterPath,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .. import APP_NAME
from ..config import Settings
from ..platform import win32

REDUCE_MOTION_LABELS = (("system", "Follow Windows"), ("on", "Always reduce"), ("off", "Never reduce"))
SOURCE_LABELS = (("spotify", "Spotify only"), ("any", "Any media player"))


def icon_pixmap(size: int) -> QPixmap:
    """The pill with its glow, drawn rather than shipped as an image file."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    body = QRectF(size * 0.04, size * 0.24, size * 0.92, size * 0.52)
    outline = QPainterPath()
    outline.addRoundedRect(body, body.height() / 2, body.height() / 2)
    p.fillPath(outline, QColor(8, 8, 10))
    p.setClipPath(outline)
    for cx, color in ((0.28, QColor(255, 92, 138)), (0.74, QColor(122, 92, 255))):
        glow = QRadialGradient(QPointF(size * cx, body.bottom()), size * 0.36)
        glow.setColorAt(0.0, color)
        color_out = QColor(color)
        color_out.setAlpha(0)
        glow.setColorAt(1.0, color_out)
        p.fillRect(body, glow)
    p.end()
    return pixmap


def make_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 24, 32, 48, 64):
        icon.addPixmap(icon_pixmap(size))
    return icon


class Tray(QObject):
    visibility_toggled = Signal(bool)
    form_selected = Signal(str)
    always_on_top_toggled = Signal(bool)
    source_selected = Signal(str)
    reduce_motion_selected = Signal(str)
    autostart_toggled = Signal(bool)
    reset_position_requested = Signal()
    quit_requested = Signal()

    def __init__(self, settings: Settings, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._menu = QMenu()
        self._icon = QSystemTrayIcon(make_icon(), self)
        self._icon.setToolTip(APP_NAME)

        self._show = self._check("Show", True, self.visibility_toggled)
        self._menu.addSeparator()

        self._forms = self._choices(
            self._menu, (("pill", "Compact"), ("open", "Expanded")), settings.form, self.form_selected
        )
        self._menu.addSeparator()

        self._check("Always on top", settings.always_on_top, self.always_on_top_toggled)
        source_menu = self._menu.addMenu("Follow")
        self._choices(source_menu, SOURCE_LABELS, settings.source, self.source_selected)
        motion_menu = self._menu.addMenu("Reduce motion")
        self._choices(motion_menu, REDUCE_MOTION_LABELS, settings.reduce_motion, self.reduce_motion_selected)
        self._check("Start with Windows", settings.autostart, self.autostart_toggled)
        self._menu.addSeparator()

        reset = self._menu.addAction("Reset position")
        reset.triggered.connect(self.reset_position_requested)
        quit_action = self._menu.addAction("Quit")
        quit_action.triggered.connect(self.quit_requested)

        self._return_focus_to = 0
        self._menu.aboutToHide.connect(self._menu_closed)
        self._icon.setContextMenu(self._menu)
        self._icon.activated.connect(self._activated)

    def show(self) -> None:
        self._icon.show()

    def hide(self) -> None:
        self._icon.hide()

    def popup(self, position: QPoint) -> None:
        """Open the same menu at the widget.

        A menu only closes on an outside click while its process is in the foreground, so it has
        to take focus for as long as it is open. It hands focus back when it closes.
        """
        self._return_focus_to = win32.foreground_window()
        self._menu.popup(position)
        win32.set_foreground(int(self._menu.winId()))

    def _menu_closed(self) -> None:
        target, self._return_focus_to = self._return_focus_to, 0
        if target:
            # Deferred: the menu is still the foreground window while this signal runs.
            QTimer.singleShot(0, lambda: win32.return_foreground(target))

    def set_shown(self, shown: bool) -> None:
        self._show.setChecked(shown)

    def set_form(self, form: str) -> None:
        action = self._forms.get(form)
        if action is not None and not action.isChecked():
            action.setChecked(True)

    def _check(self, label: str, checked: bool, signal) -> QAction:
        action = self._menu.addAction(label)
        action.setCheckable(True)
        action.setChecked(checked)
        action.toggled.connect(signal)
        return action

    def _choices(self, menu: QMenu, options, current: str, signal) -> dict[str, QAction]:
        group = QActionGroup(menu)
        group.setExclusive(True)
        actions: dict[str, QAction] = {}
        for value, label in options:
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(value == current)
            action.triggered.connect(lambda _checked=False, v=value: signal.emit(v))
            group.addAction(action)
            actions[value] = action
        return actions

    def _activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._show.toggle()
