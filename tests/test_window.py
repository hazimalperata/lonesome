"""Behaviour of the widget window, driven by synthetic Qt events. No media session is involved."""

import time

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QCursor, QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from lonesome.config import Settings
from lonesome.media.model import EMPTY, PlaybackSnapshot, Track
from lonesome.ui import scene
from lonesome.ui.window import IDLE_TITLE, SEEK_HOLD_S, WidgetWindow

LEFT = Qt.MouseButton.LeftButton
RIGHT = Qt.MouseButton.RightButton
NONE = Qt.MouseButton.NoButton


def playing(title="Song", position=30.0, is_playing=True, duration=200.0):
    return PlaybackSnapshot(
        track=Track(title, "Artist", "Album", duration),
        is_playing=is_playing,
        position=position,
        position_at=time.monotonic(),
        can_seek=True,
        can_next=True,
        can_previous=True,
    )


class Harness:
    def __init__(self, window):
        self.window = window
        self.events = []
        window.play_pause_requested.connect(lambda: self.events.append("play_pause"))
        window.next_requested.connect(lambda: self.events.append("next"))
        window.previous_requested.connect(lambda: self.events.append("previous"))
        window.seek_requested.connect(lambda s: self.events.append(("seek", s)))
        window.volume_requested.connect(lambda v: self.events.append(("volume", v)))
        window.position_changed.connect(lambda x, y: self.events.append(("position", x, y)))

    def settle(self):
        """Run every animation to its end without waiting for real time."""
        now = time.monotonic()
        self.window._tick(now)  # one frame mid-motion, as on a real clock
        now += 10.0
        for _ in range(3):
            self.window._tick(now)
            now += 1.0

    def _send(self, kind, pos, button, buttons, global_pos=None):
        where = global_pos or QPointF(self.window.pos()) + pos
        QCursor.setPos(where.toPoint())
        event = QMouseEvent(kind, pos, where, button, buttons, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(self.window, event)

    def move(self, pos, pressed=False, global_pos=None):
        self._send(QEvent.Type.MouseMove, pos, NONE, LEFT if pressed else NONE, global_pos)

    def press(self, pos):
        self._send(QEvent.Type.MouseButtonPress, pos, LEFT, LEFT)

    def release(self, pos, global_pos=None):
        self._send(QEvent.Type.MouseButtonRelease, pos, LEFT, NONE, global_pos)

    def click(self, pos):
        self.move(pos)
        self.press(pos)
        self.release(pos)

    def wheel(self, pos, notches):
        event = QWheelEvent(
            pos,
            QPointF(self.window.pos()) + pos,
            QPoint(0, 0),
            QPoint(0, 120 * notches),
            NONE,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(self.window, event)

    @property
    def body(self):
        return self.window._body()


@pytest.fixture
def make(qapp):
    created = []

    def build(reduced=False, **settings):
        window = WidgetWindow(Settings(**settings), lambda: reduced)
        window.show()
        created.append(window)
        harness = Harness(window)
        window.set_snapshot(playing())
        harness.settle()
        return harness

    yield build
    for window in created:
        window.close()
        window.deleteLater()


def test_never_asks_for_focus(make):
    window = make().window
    flags = window.windowFlags()
    assert flags & Qt.WindowType.WindowDoesNotAcceptFocus
    assert flags & Qt.WindowType.WindowStaysOnTopHint
    assert window.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert window.focusPolicy() == Qt.FocusPolicy.NoFocus


def test_hover_widens_the_pill_and_leaving_restores_it(make):
    h = make()
    assert h.body.width() == scene.PILL_W
    h.move(h.body.center())
    h.settle()
    assert h.body.width() == scene.PILL_HOVER_W
    QApplication.sendEvent(h.window, QEvent(QEvent.Type.Leave))
    h.settle()
    assert h.body.width() == scene.PILL_W


def test_buttons_are_inert_until_they_are_visible(make):
    h = make()
    hidden = scene.pill_layout(h.body, h.window._hover.value).play.center()
    assert h.window._hit(hidden) == "body"


def test_pill_buttons_send_the_right_requests(make):
    h = make()
    h.move(h.body.center())
    h.settle()
    layout = scene.pill_layout(h.body, h.window._hover.value)
    for rect in (layout.prev, layout.play, layout.next):
        h.click(rect.center())
    assert h.events == ["previous", "play_pause", "next"]
    assert h.window.form == "pill"


def test_clicking_the_body_toggles_the_form(make):
    h = make()
    spot = scene.pill_layout(h.body, h.window._hover.value).text.center()
    h.click(spot)
    h.settle()
    assert h.window.form == "open"
    assert (h.body.width(), h.body.height()) == (scene.OPEN_W, scene.OPEN_H)
    h.click(scene.open_layout(h.body).title.center())
    h.settle()
    assert h.window.form == "pill"
    assert h.events == []


def test_open_buttons_and_seek(make):
    h = make(form="open")
    layout = scene.open_layout(h.body)
    for rect in (layout.prev, layout.play, layout.next):
        h.click(rect.center())
    assert h.events == ["previous", "play_pause", "next"]
    h.events.clear()
    h.click(QPointF(layout.seek.left() + layout.seek.width() * 0.5, layout.seek.center().y()))
    assert h.events == [("seek", pytest.approx(100.0))]


def test_seek_holds_the_requested_spot_until_the_player_agrees(make):
    h = make(form="open")
    layout = scene.open_layout(h.body)
    h.click(QPointF(layout.seek.left() + layout.seek.width() * 0.5, layout.seek.center().y()))
    h.window.set_snapshot(playing(position=31.0))  # stale reading
    assert h.window._scrub == pytest.approx(0.5)
    h.window.set_snapshot(playing(position=100.2))
    assert h.window._scrub is None


def test_seek_hold_expires(make, monkeypatch):
    h = make(form="open")
    layout = scene.open_layout(h.body)
    h.click(QPointF(layout.seek.left() + 10, layout.seek.center().y()))
    assert h.window._scrub is not None
    h.window._scrub_until -= SEEK_HOLD_S + 0.1
    h.window.grab()
    assert h.window._scrub is None


def test_dragging_moves_the_window_and_does_not_click(make):
    h = make(x=300, y=300)
    start = h.window.pos()
    spot = h.body.center()
    origin = QPointF(start) + spot
    h.move(spot)
    h.press(spot)
    h.move(spot, pressed=True, global_pos=origin + QPointF(60, 40))
    assert h.window.pos() - start == QPoint(60, 40)
    h.release(spot, global_pos=origin + QPointF(60, 40))
    assert h.window.form == "pill"
    assert [e[0] for e in h.events] == ["position"]


def test_a_tiny_wobble_is_still_a_click(make):
    h = make(x=300, y=300)
    start = h.window.pos()
    spot = scene.pill_layout(h.body, h.window._hover.value).text.center()
    h.move(spot)
    h.press(spot)
    h.move(spot, pressed=True, global_pos=QPointF(start) + spot + QPointF(2, 1))
    h.release(spot)
    assert h.window.pos() == start
    assert h.window.form == "open"


def test_saved_position_round_trips(make):
    h = make(x=300, y=300)
    local = scene.body_rect(0, 0, h.window._ax, h.window._ay)
    assert h.window.x() + local.x() == 300
    assert h.window.y() + local.y() == 300


def test_wheel_changes_volume_only_over_the_body(make):
    h = make()
    h.wheel(h.body.center(), 1)
    assert h.events == []  # volume unknown: nothing to change
    h.window.set_volume(0.5)
    h.wheel(h.body.center(), 1)
    h.wheel(h.body.center(), -2)
    assert h.events == [("volume", pytest.approx(0.54)), ("volume", pytest.approx(0.46))]
    h.events.clear()
    h.wheel(QPointF(2, 2), 1)
    assert h.events == []


def test_volume_slider_follows_the_pointer(make):
    h = make(form="open")
    h.window.set_volume(0.5)
    bar = scene.open_layout(h.body).volume
    y = bar.center().y()
    h.move(QPointF(bar.left() + bar.width() * 0.25, y))
    h.press(QPointF(bar.left() + bar.width() * 0.25, y))
    h.move(QPointF(bar.left() + bar.width() * 0.75, y), pressed=True)
    h.window.set_volume(0.1)  # a late reading must not fight the drag
    h.move(QPointF(bar.right() + 200, y), pressed=True)
    h.release(QPointF(bar.right() + 200, y))
    values = [value for _, value in h.events]
    assert values == [pytest.approx(0.25), pytest.approx(0.75), 1.0]
    assert h.window.form == "open"


def test_mute_button_silences_and_restores(make):
    h = make(form="open")
    h.window.set_volume(0.63)
    spot = scene.open_layout(h.body).mute.center()
    h.click(spot)
    h.click(spot)
    assert h.events == [("volume", 0.0), ("volume", pytest.approx(0.63))]
    assert h.window.form == "open"


def test_wheel_on_the_pill_shows_the_level_for_a_moment(make):
    h = make()
    h.window.set_volume(0.5)
    h.wheel(h.body.center(), 1)
    h.settle()
    assert h.window._volume_hint.value == 1.0
    h.window.grab()
    h.window._hide_volume_hint()
    h.settle()
    assert h.window._volume_hint.value == 0.0


def test_right_click_asks_for_the_menu_only_on_the_body(make):
    h = make()
    asked = []
    h.window.menu_requested.connect(asked.append)
    for pos in (QPointF(3, 3), h.body.center()):
        h._send(QEvent.Type.MouseButtonPress, pos, RIGHT, RIGHT)
        h._send(QEvent.Type.MouseButtonRelease, pos, RIGHT, NONE)
    assert asked == [(QPointF(h.window.pos()) + h.body.center()).toPoint()]
    assert h.events == []
    assert h.window.form == "pill"


def test_hover_makes_room_for_the_artist(make):
    h = make()
    h.window.set_snapshot(playing(title="Dreaming Light in the Dark"))
    h.settle()
    needed = h.window._renderer.pill_text_width(h.window._title, h.window._artist)
    assert scene.pill_layout(h.body, 0).text.width() < needed
    h.move(h.body.center())
    h.settle()
    assert scene.pill_layout(h.body, 1).text.width() >= needed
    assert not h.window._sliding()


def test_text_that_never_fits_slides_only_while_hovered(make):
    h = make()
    h.window.set_snapshot(playing(title="A Title So Long " * 6, is_playing=False))
    h.settle()
    h.move(h.body.center())
    h.settle()
    assert h.body.width() == scene.OPEN_W
    assert h.window._sliding()
    assert h.window._tick(time.monotonic()) is True
    h.window.grab()
    QApplication.sendEvent(h.window, QEvent(QEvent.Type.Leave))
    h.settle()
    assert not h.window._sliding()
    assert h.window._tick(time.monotonic() + 100) is False


def test_long_text_does_not_slide_with_reduced_motion(make):
    h = make(reduced=True)
    h.window.set_snapshot(playing(title="A Title So Long " * 6))
    h.move(h.body.center())
    assert not h.window._sliding()
    assert h.window._slide() == 0.0


def test_buttons_stay_put_when_the_track_changes_under_the_pointer(make):
    h = make()
    h.move(h.body.center())
    h.settle()
    before = scene.pill_layout(h.body, 1).next
    h.move(before.center())
    h.window.set_snapshot(playing(title="Now Something With a Much Longer Name"))
    h.settle()
    assert scene.pill_layout(h.body, 1).next == before


def test_clicks_outside_the_body_do_nothing(make):
    h = make()
    h.click(QPointF(3, 3))
    assert h.events == []
    assert h.window.form == "pill"


def test_pill_collapses_when_closing_leaves_the_pointer_outside(make):
    h = make(form="open")
    # Below the pill's height, so the pointer is over nothing once the open form has closed.
    spot = scene.open_layout(h.body).next.center() + QPointF(60, 0)
    h.click(spot)
    h.settle()
    h.settle()
    assert h.window.form == "pill"
    assert h.body.width() == scene.PILL_W


def test_clock_stops_when_nothing_is_playing(make):
    h = make()
    now = time.monotonic() + 100
    assert h.window._tick(now) is True  # the glow keeps drifting while music plays
    h.window.set_snapshot(playing(is_playing=False))
    h.settle()
    assert h.window._tick(now + 100) is False


def test_reduced_motion_applies_changes_at_once(make):
    h = make(reduced=True)
    h.window.set_form("open")
    assert (h.body.width(), h.body.height()) == (scene.OPEN_W, scene.OPEN_H)
    assert h.window._tick(time.monotonic() + 1) is False


def test_empty_state_shows_the_idle_text(make):
    h = make()
    h.window.set_snapshot(EMPTY)
    assert h.window._title == IDLE_TITLE
    h.window.grab()  # painting without a track must not fail


def test_bad_cover_bytes_are_ignored(make):
    h = make()
    h.window.set_cover(b"not an image")
    h.window.set_cover(None)
    h.window.grab()
