"""The widget window: input, state, and the tweens that turn state changes into motion.

One frameless window that never takes focus. It is a fixed transparent canvas; the visible body is
painted inside it (see `scene`), so morphing between forms costs a repaint rather than a resize.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QImage, QMouseEvent, QPainter, QWheelEvent
from PySide6.QtWidgets import QWidget

from ..config import Settings
from ..media.model import EMPTY, PlaybackSnapshot
from ..platform import win32
from . import scene
from .motion import EASE, EASE_OUT, OVERSHOOT_HOVER, OVERSHOOT_OPEN, Clock, Curve, Tween, clamp, lerp, linear
from .painter import Renderer, RenderState
from .palette import FALLBACK, Palette, extract_palette

BUTTON_KEYS = (
    "pill_prev",
    "pill_play",
    "pill_next",
    "open_prev",
    "open_play",
    "open_next",
    "open_mute",
)
DRAG_THRESHOLD = 4.0
VOLUME_STEP = 0.04
VOLUME_HINT_MS = 900
UNMUTE_FALLBACK = 0.5  # used when the player was already silent before the first mute click
SEEK_HOLD_S = 1.5
SEEK_AGREEMENT_S = 2.5
IDLE_TITLE = "Nothing playing"
IDLE_HINT = "Start something in Spotify"


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(
        int(lerp(a.red(), b.red(), t)), int(lerp(a.green(), b.green(), t)), int(lerp(a.blue(), b.blue(), t))
    )


class WidgetWindow(QWidget):
    play_pause_requested = Signal()
    next_requested = Signal()
    previous_requested = Signal()
    seek_requested = Signal(float)
    volume_requested = Signal(float)
    form_changed = Signal(str)
    position_changed = Signal(int, int)
    menu_requested = Signal(QPoint)

    def __init__(self, settings: Settings, reduce_motion: Callable[[], bool]) -> None:
        super().__init__(None)
        self._reduce_motion = reduce_motion
        self._hover_delay = settings.hover_delay_ms / 1000.0

        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.NoDropShadowWindowHint
        )
        if settings.always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setFixedSize(int(scene.CANVAS_W), int(scene.CANVAS_H))

        self._renderer = Renderer(self.devicePixelRatioF())
        self._clock = Clock(self)
        self._clock.add(self._tick)
        self._last_tick = time.monotonic()
        self._flow_time = 0.0
        self._was_busy = False
        self._was_moving = False

        # With motion reduced nothing drifts, but the progress bar still has to move.
        self._slow_timer = QTimer(self)
        self._slow_timer.setInterval(1000)
        self._slow_timer.timeout.connect(self._slow_tick)
        self._slow_timer.start()

        is_open = settings.form == "open"
        self._form = "open" if is_open else "pill"
        self._hover = Tween(0.0)
        self._open_geo = Tween(1.0 if is_open else 0.0)
        self._controls = Tween(0.0)
        self._pill_a = Tween(0.0 if is_open else 1.0)
        self._open_a = Tween(1.0 if is_open else 0.0)
        self._lava = Tween(0.0 if is_open else 1.0)
        self._stage = Tween(1.0 if is_open else 0.0)
        self._paused = Tween(1.0)
        self._title_swap = Tween(1.0)
        self._artist_swap = Tween(1.0)
        self._cover_swap = Tween(1.0)
        self._palette_t = Tween(1.0)
        self._seek_hot = Tween(0.0)
        self._slide_gain = Tween(0.0)
        self._volume_hot = Tween(0.0)
        self._volume_shown = Tween(0.0)
        self._volume_hint = Tween(0.0)
        self._win_x = Tween(0.0)
        self._win_y = Tween(0.0)
        self._highlight = {key: Tween(0.0) for key in BUTTON_KEYS}
        self._press = {key: Tween(0.0) for key in BUTTON_KEYS}
        self._tweens: list[Tween] = [
            self._hover,
            self._open_geo,
            self._controls,
            self._pill_a,
            self._open_a,
            self._lava,
            self._stage,
            self._paused,
            self._title_swap,
            self._artist_swap,
            self._cover_swap,
            self._palette_t,
            self._seek_hot,
            self._slide_gain,
            self._volume_hot,
            self._volume_shown,
            self._volume_hint,
            *self._highlight.values(),
            *self._press.values(),
        ]

        self._snapshot: PlaybackSnapshot = EMPTY
        self._title = IDLE_TITLE
        self._artist = IDLE_HINT
        self._previous_title = ""
        self._previous_artist = ""
        self._palette_from: Palette = FALLBACK
        self._palette_to: Palette = FALLBACK
        self._volume: float | None = None
        self._volume_before_mute = UNMUTE_FALLBACK
        self._hint_timer = QTimer(self)
        self._hint_timer.setSingleShot(True)
        self._hint_timer.setInterval(VOLUME_HINT_MS)
        self._hint_timer.timeout.connect(self._hide_volume_hint)
        self._scrub: float | None = None
        self._scrub_until = 0.0

        # Text that does not fit slides while the pointer is over the widget.
        self._hover_w = scene.PILL_HOVER_W
        self._slide_since: float | None = None
        self._slide_rest = 0.0
        self._previous_slide = 0.0
        self._text_overflows = False

        self._inside = False
        self._hot: str | None = None
        self._press_target: str | None = None
        self._press_global = QPointF()
        self._press_window = QPoint()
        self._dragging = False

        self._ax, self._ay = 0.5, 0.0
        self._place_initial(settings)

    # ------------------------------------------------------------------ public API

    @property
    def form(self) -> str:
        return self._form

    def set_snapshot(self, snapshot: PlaybackSnapshot) -> None:
        previous = self._snapshot
        self._snapshot = snapshot
        track = snapshot.track
        title = track.title if track and track.title else IDLE_TITLE
        artist = track.artist if track else IDLE_HINT
        if (title, artist) != (self._title, self._artist):
            self._previous_slide = self._slide()
            self._previous_title, self._previous_artist = self._title, self._artist
            self._title, self._artist = title, artist
            self._title_swap.set(0.0)
            self._artist_swap.set(0.0)
            self._go(self._title_swap, 1.0, 0.53, linear)
            self._go(self._artist_swap, 1.0, 0.53, linear, delay=0.06)
            self._restart_slide()
        if snapshot.is_playing != previous.is_playing or track is None:
            self._go(self._paused, 0.0 if snapshot.is_playing else 1.0, 0.35)
        if self._scrub is not None and self._press_target != "seek" and self._seek_confirmed(previous):
            self._scrub = None
        self._wake()

    def _seek_confirmed(self, previous: PlaybackSnapshot) -> bool:
        """Whether the latest snapshot reflects the last seek.

        Right after a seek the player may still report the old position once. The requested spot
        stays on screen until a reading agrees; paintEvent gives up on it after SEEK_HOLD_S.
        """
        track = self._snapshot.track
        if track is None or previous.track is None or track.key != previous.track.key:
            return True
        wanted = (self._scrub or 0.0) * track.duration
        return abs(self._snapshot.position_now() - wanted) < SEEK_AGREEMENT_S

    def set_cover(self, data: bytes | None) -> None:
        image = QImage.fromData(data) if data else QImage()
        valid = not image.isNull()
        current = self._palette()
        self._palette_from = Palette(current[0], current[1], self._palette_to.base)
        self._palette_to = extract_palette(image) if valid else FALLBACK
        self._palette_t.set(0.0)
        self._go(self._palette_t, 1.0, 0.6)
        self._renderer.set_cover(image if valid else None)
        self._cover_swap.set(0.0)
        self._go(self._cover_swap, 1.0, 0.45, linear)
        self._wake()

    def set_volume(self, value: float | None) -> None:
        if self._press_target == "volume":
            return
        if value == self._volume:
            return
        known = self._volume is not None
        self._volume = value
        if value is None:
            self.update()
        elif known:
            self._show_volume(value)
        else:
            self._volume_shown.set(value)
            self.update()

    def set_form(self, form: str) -> None:
        form = "open" if form == "open" else "pill"
        if form == self._form:
            return
        self._form = form
        self._restart_slide()
        if form == "open":
            self._go(self._open_geo, 1.0, 0.42, OVERSHOOT_OPEN)
            self._go(self._pill_a, 0.0, 0.1)
            self._go(self._controls, 0.0, 0.1)
            self._go(self._lava, 0.0, 0.35)
            self._go(self._stage, 1.0, 0.45, delay=0.08)
            self._go(self._open_a, 1.0, 0.3, EASE_OUT, delay=0.16)
        else:
            self._go(self._open_geo, 0.0, 0.45)
            self._go(self._stage, 0.0, 0.25)
            self._go(self._lava, 1.0, 0.35)
            self._go(self._open_a, 0.0, 0.12)
            self._go(self._pill_a, 1.0, 0.2, delay=0.18)
            self._apply_hover()
        self._wake()
        self.form_changed.emit(form)

    def set_always_on_top(self, enabled: bool) -> None:
        # Not setWindowFlags: that recreates the native window and would flash.
        win32.set_topmost(int(self.winId()), enabled)

    def set_hover_delay(self, milliseconds: int) -> None:
        self._hover_delay = milliseconds / 1000.0

    def refresh_motion(self) -> None:
        """Call after the reduce-motion setting changed."""
        self._wake()

    def reset_position(self) -> None:
        """Back to the default spot: top centre of the primary screen."""
        self._place_initial(Settings())
        self._wake()

    # ------------------------------------------------------------------ motion plumbing

    def _go(
        self, tween: Tween, target: float, duration: float, curve: Curve = EASE, delay: float = 0.0
    ) -> None:
        if self._reduce_motion():
            tween.set(target)
        else:
            tween.to(target, duration, curve, delay)

    def _wake(self) -> None:
        self._last_tick = time.monotonic()
        self._clock.kick()
        self.update()

    def _ambient(self) -> bool:
        """True while something moves on its own: the glow, the equalizer, the progress bar."""
        return self.isVisible() and self._snapshot.is_playing and not self._reduce_motion()

    def _tick(self, now: float) -> bool:
        dt = min(max(now - self._last_tick, 0.0), 0.1)
        self._last_tick = now
        active = False
        for tween in self._tweens:
            active = tween.step(now) or active
        moving = self._win_x.step(now)
        moving = self._win_y.step(now) or moving
        # A tween reports False on the very frame it lands, so the frame after the last "busy" one
        # still has to be applied and painted.
        if moving or self._was_moving:
            self.move(round(self._win_x.value), round(self._win_y.value))
        ambient = self._ambient()
        if ambient:
            self._flow_time += dt * (1.0 - self._paused.value)
        busy = active or moving
        if busy or self._was_busy:
            self.update()
        elif ambient:
            # The shadow does not change between these frames; repaint the body only.
            self.update(self._body().toAlignedRect())
        sliding = self._sliding()
        if sliding and not busy:
            self.update(self._body().toAlignedRect())
        self._clock.relax(not busy and not sliding)
        settled = self._was_busy and not busy
        self._was_moving = moving
        self._was_busy = busy
        if settled and self._inside and self._press_target is None:
            # The body may have shrunk away from a pointer that never moved.
            self._update_pointer(QPointF(self.mapFromGlobal(QCursor.pos())))
        return busy or ambient or sliding

    def _slow_tick(self) -> None:
        if self._reduce_motion() and self._snapshot.is_playing and self._form == "open" and self.isVisible():
            self.update()

    def _palette(self) -> tuple[QColor, QColor]:
        t = clamp(self._palette_t.value)
        return (
            _mix(self._palette_from.primary, self._palette_to.primary, t),
            _mix(self._palette_from.secondary, self._palette_to.secondary, t),
        )

    # ------------------------------------------------------------------ sliding text

    def _slide(self) -> float:
        if self._reduce_motion():
            return 0.0
        if self._slide_since is None:
            return self._slide_rest
        return time.monotonic() - self._slide_since

    def _sliding(self) -> bool:
        return (
            self._slide_since is not None
            and self._text_overflows
            and self.isVisible()
            and not self._reduce_motion()
        )

    def _restart_slide(self) -> None:
        """Show the text from its beginning; called when the text or the room for it changes."""
        if self._form == "open":
            layout = scene.open_layout(scene.body_rect(0.0, 1.0, self._ax, self._ay))
            title, artist = self._renderer.open_text_widths(self._title, self._artist)
            self._text_overflows = title > layout.title.width() or artist > layout.artist.width()
        else:
            body = scene.body_rect(1.0, 0.0, self._ax, self._ay, self._hover_w)
            room = scene.pill_layout(body, 1.0).text.width()
            self._text_overflows = self._renderer.pill_text_width(self._title, self._artist) > room
        self._slide_rest = 0.0
        if self._inside:
            self._slide_since = time.monotonic()
            self._slide_gain.set(1.0)

    def _stop_slide(self) -> None:
        self._slide_rest = self._slide()
        self._slide_since = None
        self._go(self._slide_gain, 0.0, 0.3)

    # ------------------------------------------------------------------ geometry

    def _body(self) -> QRectF:
        return scene.body_rect(self._hover.value, self._open_geo.value, self._ax, self._ay, self._hover_w)

    def _screen_area(self, point: QPointF) -> QRectF:
        screen = QGuiApplication.screenAt(point.toPoint()) or QGuiApplication.primaryScreen()
        return QRectF(screen.availableGeometry())

    def _place_initial(self, settings: Settings) -> None:
        primary = QRectF(QGuiApplication.primaryScreen().availableGeometry())
        if settings.x is None or settings.y is None:
            pill = QRectF(
                primary.center().x() - scene.PILL_W / 2,
                primary.top() + scene.SNAP_GAP,
                scene.PILL_W,
                scene.PILL_H,
            )
        else:
            pill = QRectF(settings.x, settings.y, scene.PILL_W, scene.PILL_H)
        area = self._screen_area(pill.center())
        pill.moveTopLeft(scene.keep_inside(pill, area))
        self._ax, self._ay = scene.alignment_for(pill.center(), area)
        origin = scene.canvas_origin_for_body(pill.topLeft(), 0.0, 0.0, self._ax, self._ay)
        self._win_x.set(origin.x())
        self._win_y.set(origin.y())
        self.move(round(origin.x()), round(origin.y()))

    def _settle_after_drag(self) -> None:
        """Snap to nearby edges, re-pick the growth anchor, and remember where the pill rests."""
        hover, open_ = self._hover.target, self._open_geo.target
        local = scene.body_rect(hover, open_, self._ax, self._ay, self._hover_w)
        body = QRectF(self.x() + local.x(), self.y() + local.y(), local.width(), local.height())
        area = self._screen_area(body.center())
        body.moveTopLeft(scene.keep_inside(body, area))
        target = QRectF(scene.snap(body, area), body.size())

        # Switch anchors at the body's current spot first, so only the snap itself is animated.
        self._ax, self._ay = scene.alignment_for(target.center(), area)
        grown = (hover, open_, self._ax, self._ay, self._hover_w)
        here = scene.canvas_origin_for_body(body.topLeft(), *grown)
        self._win_x.set(here.x())
        self._win_y.set(here.y())
        self.move(round(here.x()), round(here.y()))
        there = scene.canvas_origin_for_body(target.topLeft(), *grown)
        self._go(self._win_x, there.x(), 0.2, EASE_OUT)
        self._go(self._win_y, there.y(), 0.2, EASE_OUT)

        rest = scene.body_rect(0.0, 0.0, self._ax, self._ay)
        self.position_changed.emit(round(there.x() + rest.x()), round(there.y() + rest.y()))
        self._wake()

    # ------------------------------------------------------------------ hit testing

    def _hit(self, pos: QPointF) -> str | None:
        body = self._body()
        if not body.adjusted(-2, -2, 2, 2).contains(pos):
            return None
        if self._form == "open":
            if self._open_a.value > 0.5:
                layout = scene.open_layout(body)
                for key, rect in (
                    ("open_prev", layout.prev),
                    ("open_play", layout.play),
                    ("open_next", layout.next),
                ):
                    if rect.contains(pos):
                        return key
                if layout.mute.contains(pos) and self._volume is not None:
                    return "open_mute"
                if layout.seek_hit.contains(pos) and self._can_seek():
                    return "seek"
                if layout.volume_hit.contains(pos) and self._volume is not None:
                    return "volume"
            return "body"
        if self._controls.value > 0.5:
            layout = scene.pill_layout(body, self._hover.value)
            for key, rect in (
                ("pill_prev", layout.prev),
                ("pill_play", layout.play),
                ("pill_next", layout.next),
            ):
                if rect.contains(pos):
                    return key
        return "body"

    def _can_seek(self) -> bool:
        track = self._snapshot.track
        return bool(track and track.duration > 0 and self._snapshot.can_seek)

    def _fraction(self, rect: QRectF, pos: QPointF) -> float:
        return clamp((pos.x() - rect.left()) / max(rect.width(), 1.0))

    def _apply_hover(self) -> None:
        wide = self._inside and self._form == "pill" and not self._dragging
        if wide:
            if self._hover.value < 0.01:
                # Decided once per hover: if every new track changed the width, the buttons would
                # move out from under the pointer of someone skipping through songs.
                width = self._renderer.pill_text_width(self._title, self._artist)
                self._hover_w = scene.pill_hover_width(width)
            self._go(self._hover, 1.0, 0.42, OVERSHOOT_HOVER, delay=self._hover_delay)
            self._go(self._controls, 1.0, 0.2, EASE_OUT, delay=self._hover_delay + 0.14)
        else:
            self._go(self._hover, 0.0, 0.45)
            self._go(self._controls, 0.0, 0.1)
        self._wake()

    def _set_hot(self, hot: str | None) -> None:
        if hot == self._hot:
            return
        self._hot = hot
        for key, tween in self._highlight.items():
            self._go(tween, 1.0 if key == hot else 0.0, 0.15)
        self._go(self._seek_hot, 1.0 if hot == "seek" else 0.0, 0.18)
        self._go(self._volume_hot, 1.0 if hot == "volume" else 0.0, 0.18)
        clickable = hot is not None and hot != "body"
        self.setCursor(Qt.CursorShape.PointingHandCursor if clickable else Qt.CursorShape.ArrowCursor)
        self._wake()

    # ------------------------------------------------------------------ events

    def enterEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        self._update_pointer(event.position())

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self._press_target is None:
            self._set_inside(False)
            self._set_hot(None)

    def _set_inside(self, inside: bool) -> None:
        if inside == self._inside:
            return
        self._inside = inside
        self._apply_hover()
        if inside:
            self._restart_slide()
        else:
            self._stop_slide()

    def _update_pointer(self, pos: QPointF) -> None:
        hot = self._hit(pos)
        inside = hot is not None
        self._set_inside(inside)
        self._set_hot(hot)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position()
        target = self._hit(pos)
        if target is None:
            return
        self._press_target = target
        self._press_global = event.globalPosition()
        self._press_window = self.pos()
        self._dragging = False
        if target in self._press:
            self._go(self._press[target], 1.0, 0.12)
        elif target == "seek":
            self._scrub = self._fraction(scene.open_layout(self._body()).seek, pos)
            self._go(self._seek_hot, 1.0, 0.18)
        elif target == "volume":
            self._go(self._volume_hot, 1.0, 0.18)
            self._drag_volume(pos)
        self._wake()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        pos = event.position()
        if self._press_target is None:
            self._update_pointer(pos)
            return
        if self._press_target == "seek":
            self._scrub = self._fraction(scene.open_layout(self._body()).seek, pos)
            self.update()
            return
        if self._press_target == "volume":
            self._drag_volume(pos)
            return
        delta = event.globalPosition() - self._press_global
        if not self._dragging and max(abs(delta.x()), abs(delta.y())) > DRAG_THRESHOLD:
            self._dragging = True
            if self._press_target in self._press:
                self._go(self._press[self._press_target], 0.0, 0.12)
        if self._dragging:
            # Following the pointer is direct manipulation, not animation: no easing here.
            x = self._press_window.x() + round(delta.x())
            y = self._press_window.y() + round(delta.y())
            self._win_x.set(x)
            self._win_y.set(y)
            self.move(x, y)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.RightButton and self._press_target is None:
            if self._hit(event.position()) is not None:
                self.menu_requested.emit(event.globalPosition().toPoint())
            return
        if event.button() != Qt.MouseButton.LeftButton or self._press_target is None:
            return
        target, self._press_target = self._press_target, None
        if target in self._press:
            self._go(self._press[target], 0.0, 0.16)
        if self._dragging:
            self._dragging = False
            self._settle_after_drag()
        elif target == "seek":
            track = self._snapshot.track
            if track and self._scrub is not None:
                self._scrub_until = time.monotonic() + SEEK_HOLD_S
                self.seek_requested.emit(self._scrub * track.duration)
        elif target == "open_mute":
            self._toggle_mute()
        elif target == "body":
            self.set_form("pill" if self._form == "open" else "open")
        elif target.endswith("prev"):
            self.previous_requested.emit()
        elif target.endswith("next"):
            self.next_requested.emit()
        elif target.endswith("play"):
            self.play_pause_requested.emit()
        self._update_pointer(event.position())
        self._wake()

    def _drag_volume(self, pos: QPointF) -> None:
        value = self._fraction(scene.open_layout(self._body()).volume, pos)
        self._volume = value
        self._volume_shown.set(value)  # under the pointer: follow it exactly
        self.volume_requested.emit(value)
        self.update()

    def _show_volume(self, value: float) -> None:
        self._go(self._volume_shown, value, 0.15, EASE_OUT)
        self._wake()

    def _toggle_mute(self) -> None:
        if self._volume is None:
            return
        if self._volume > 0.0:
            self._volume_before_mute = self._volume
            self._volume = 0.0
        else:
            self._volume = self._volume_before_mute
        self._show_volume(self._volume)
        self.volume_requested.emit(self._volume)

    def _hide_volume_hint(self) -> None:
        self._go(self._volume_hint, 0.0, 0.25)
        self._wake()

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        if self._volume is None or self._hit(event.position()) is None:
            return
        steps = event.angleDelta().y() / 120.0
        if steps:
            self._volume = clamp(self._volume + steps * VOLUME_STEP)
            self.volume_requested.emit(self._volume)
            if self._form == "pill":  # no slider there, so show the level for a moment
                self._go(self._volume_hint, 1.0, 0.12)
                self._hint_timer.start()
            self._show_volume(self._volume)

    def showEvent(self, event) -> None:  # noqa: N802
        self._wake()

    def paintEvent(self, event) -> None:  # noqa: N802
        now = time.monotonic()
        self._renderer.set_dpr(self.devicePixelRatioF())
        track = self._snapshot.track
        duration = track.duration if track else 0.0
        if self._scrub is not None and self._press_target != "seek" and now > self._scrub_until:
            self._scrub = None
        if self._scrub is not None:
            position = self._scrub * duration
        else:
            position = self._snapshot.position_now(now) if track else 0.0
        primary, secondary = self._palette()

        state = RenderState(
            body=self._body(),
            radius=scene.body_radius(self._open_geo.value),
            primary=primary,
            secondary=secondary,
            hover=self._hover.value,
            controls=self._controls.value,
            pill=self._pill_a.value,
            open=self._open_a.value,
            lava=self._lava.value,
            stage=self._stage.value,
            paused=self._paused.value,
            flow_time=self._flow_time,
            title=self._title,
            artist=self._artist,
            previous_title=self._previous_title,
            previous_artist=self._previous_artist,
            slide=self._slide(),
            previous_slide=self._previous_slide,
            slide_gain=self._slide_gain.value,
            title_swap=self._title_swap.value,
            artist_swap=self._artist_swap.value,
            cover_swap=self._cover_swap.value,
            progress=position / duration if duration > 0 else 0.0,
            position=position,
            duration=duration,
            volume=None if self._volume is None else self._volume_shown.value,
            seek_hot=self._seek_hot.value,
            volume_hot=self._volume_hot.value,
            volume_hint=self._volume_hint.value,
            highlight={key: tween.value for key, tween in self._highlight.items()},
            press={key: tween.value for key, tween in self._press.items()},
        )
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(event.rect(), Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        self._renderer.paint(painter, state)
        painter.end()
