"""Geometry of the widget: where the body and everything inside it sits for a given state.

Pure functions of a few progress values. The window is a fixed transparent canvas; the visible
body is drawn inside it and grows by animation, which measured cheaper and smoother than resizing
the real window every frame.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF

from .motion import lerp

PILL_W = 232.0
PILL_HOVER_W = 344.0  # at least; it widens further when the text needs it
PILL_H = 40.0
PILL_RADIUS = 20.0
PILL_TEXT_LEFT = 43.0
PILL_TEXT_RIGHT = 39.0  # room for the equalizer
PILL_TEXT_HOVER_RIGHT = 100.0  # room for the three buttons
OPEN_W = 404.0
OPEN_H = 116.0
OPEN_RADIUS = 30.0

# Room around the largest body for the soft shadow and for transitions that overshoot.
MARGIN = 28.0
CANVAS_W = OPEN_W + 2 * MARGIN
CANVAS_H = OPEN_H + 2 * MARGIN

SNAP_DISTANCE = 12.0
SNAP_GAP = 10.0
CENTER_SNAP_DISTANCE = 16.0


def pill_hover_width(text_width: float) -> float:
    """Width the hovered pill needs to show a line of text next to its buttons."""
    needed = PILL_TEXT_LEFT + text_width + PILL_TEXT_HOVER_RIGHT
    return min(max(needed, PILL_HOVER_W), OPEN_W)


def body_size(hover: float, open_: float, hover_w: float = PILL_HOVER_W) -> tuple[float, float]:
    width = lerp(lerp(PILL_W, hover_w, hover), OPEN_W, open_)
    height = lerp(PILL_H, OPEN_H, open_)
    return width, height


def body_radius(open_: float) -> float:
    return lerp(PILL_RADIUS, OPEN_RADIUS, min(max(open_, 0.0), 1.0))


def body_rect(hover: float, open_: float, ax: float, ay: float, hover_w: float = PILL_HOVER_W) -> QRectF:
    """The visible body in canvas coordinates.

    `ax`/`ay` say which side stays put while the body grows: 0 keeps the left/top edge fixed,
    1 the right/bottom edge, 0.5 the centre. That keeps a widget parked in a screen corner from
    growing off the screen.
    """
    width, height = body_size(hover, open_, hover_w)
    x = MARGIN + (OPEN_W - width) * ax
    y = MARGIN + (OPEN_H - height) * ay
    return QRectF(x, y, width, height)


def alignment_for(center: QPointF, screen: QRectF) -> tuple[float, float]:
    """Pick the growth anchor from where the body sits on its screen."""
    third = screen.width() / 3.0
    if center.x() < screen.left() + third:
        ax = 0.0
    elif center.x() > screen.right() - third:
        ax = 1.0
    else:
        ax = 0.5
    ay = 1.0 if center.y() > screen.center().y() else 0.0
    return ax, ay


def canvas_origin_for_body(
    body_top_left: QPointF,
    hover: float,
    open_: float,
    ax: float,
    ay: float,
    hover_w: float = PILL_HOVER_W,
) -> QPointF:
    """Screen position of the canvas that puts the body's top-left at `body_top_left`."""
    local = body_rect(hover, open_, ax, ay, hover_w)
    return QPointF(body_top_left.x() - local.x(), body_top_left.y() - local.y())


def snap(body: QRectF, area: QRectF) -> QPointF:
    """Top-left the body should settle at after a drag: stick to nearby edges and the centre line."""
    x, y = body.x(), body.y()
    if abs(body.left() - area.left()) < SNAP_DISTANCE + SNAP_GAP:
        x = area.left() + SNAP_GAP
    elif abs(area.right() - body.right()) < SNAP_DISTANCE + SNAP_GAP:
        x = area.right() - SNAP_GAP - body.width()
    elif abs(body.center().x() - area.center().x()) < CENTER_SNAP_DISTANCE:
        x = area.center().x() - body.width() / 2.0
    if abs(body.top() - area.top()) < SNAP_DISTANCE + SNAP_GAP:
        y = area.top() + SNAP_GAP
    elif abs(area.bottom() - body.bottom()) < SNAP_DISTANCE + SNAP_GAP:
        y = area.bottom() - SNAP_GAP - body.height()
    return QPointF(x, y)


def keep_inside(body: QRectF, area: QRectF) -> QPointF:
    """Clamp a body position so it is fully on screen (used for stale saved positions)."""
    x = min(max(body.x(), area.left()), max(area.left(), area.right() - body.width()))
    y = min(max(body.y(), area.top()), max(area.top(), area.bottom() - body.height()))
    return QPointF(x, y)


@dataclass(frozen=True)
class PillLayout:
    cover: QRectF
    text: QRectF
    eq: QRectF
    prev: QRectF
    play: QRectF
    next: QRectF


@dataclass(frozen=True)
class OpenLayout:
    cover: QRectF  # the area the fading cover art occupies
    title: QRectF
    artist: QRectF
    eq: QRectF
    time_now: QRectF
    seek: QRectF  # the drawn bar
    seek_hit: QRectF  # the taller area that accepts clicks
    time_total: QRectF
    prev: QRectF
    play: QRectF
    next: QRectF
    mute: QRectF
    volume: QRectF
    volume_hit: QRectF


def pill_layout(body: QRectF, hover: float) -> PillLayout:
    """`hover` is how far the pill has widened; the text gives way to the buttons with it."""
    cy = body.center().y()
    text_right = lerp(PILL_TEXT_RIGHT, PILL_TEXT_HOVER_RIGHT, min(max(hover, 0.0), 1.0))
    text_left = body.left() + PILL_TEXT_LEFT
    button = 28.0
    right = body.right() - 6.0
    return PillLayout(
        cover=QRectF(body.left() + 6.0, cy - 14.0, 28.0, 28.0),
        text=QRectF(text_left, cy - 10.0, max(body.right() - text_right - text_left, 1.0), 20.0),
        eq=QRectF(body.right() - 13.0 - 16.0, cy - 7.0, 16.0, 14.0),
        prev=QRectF(right - 3 * button - 2.0, cy - button / 2, button, button),
        play=QRectF(right - 2 * button - 1.0, cy - button / 2, button, button),
        next=QRectF(right - button, cy - button / 2, button, button),
    )


def open_layout(body: QRectF) -> OpenLayout:
    left = body.left() + 148.0
    right = body.left() + OPEN_W - 18.0
    top = body.top() + 15.0
    seek_y = body.top() + 68.0
    row_y = body.top() + 91.0
    button = 28.0
    return OpenLayout(
        cover=QRectF(body.left(), body.top(), 196.0, OPEN_H),
        title=QRectF(left, top, right - left - 26.0, 22.0),
        artist=QRectF(left, top + 22.0, right - left - 26.0, 17.0),
        eq=QRectF(right - 16.0, top + 4.0, 16.0, 14.0),
        time_now=QRectF(left, seek_y - 7.0, 28.0, 14.0),
        seek=QRectF(left + 36.0, seek_y - 1.5, right - left - 72.0, 3.0),
        seek_hit=QRectF(left + 30.0, seek_y - 9.0, right - left - 60.0, 18.0),
        time_total=QRectF(right - 28.0, seek_y - 7.0, 28.0, 14.0),
        prev=QRectF(left - 4.0, row_y - button / 2, button, button),
        play=QRectF(left - 4.0 + button + 4.0, row_y - button / 2, button, button),
        next=QRectF(left - 4.0 + 2 * (button + 4.0), row_y - button / 2, button, button),
        mute=QRectF(right - 106.0, row_y - 13.0, 26.0, 26.0),
        volume=QRectF(right - 72.0, row_y - 1.5, 72.0, 3.0),
        volume_hit=QRectF(right - 78.0, row_y - 12.0, 84.0, 24.0),
    )
