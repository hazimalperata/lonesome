import pytest
from PySide6.QtCore import QPointF, QRectF

from lonesome.ui import scene

SCREEN = QRectF(0, 0, 1920, 1040)
CANVAS = QRectF(0, 0, scene.CANVAS_W, scene.CANVAS_H)


def test_body_sizes_for_the_three_states():
    assert scene.body_size(0, 0) == (scene.PILL_W, scene.PILL_H)
    assert scene.body_size(1, 0) == (scene.PILL_HOVER_W, scene.PILL_H)
    assert scene.body_size(0, 1) == (scene.OPEN_W, scene.OPEN_H)
    # hover makes no difference once fully open
    assert scene.body_size(1, 1) == (scene.OPEN_W, scene.OPEN_H)


@pytest.mark.parametrize("ax", [0.0, 0.5, 1.0])
@pytest.mark.parametrize("ay", [0.0, 1.0])
@pytest.mark.parametrize("state", [(0, 0), (1, 0), (0, 1), (0.5, 0.5)])
def test_body_always_fits_the_canvas(ax, ay, state):
    assert CANVAS.contains(scene.body_rect(*state, ax, ay))


def test_anchored_edge_stays_put_while_growing():
    left = [scene.body_rect(h, o, 0.0, 0.0) for h, o in ((0, 0), (1, 0), (0, 1))]
    assert len({(r.left(), r.top()) for r in left}) == 1
    right = [scene.body_rect(h, o, 1.0, 1.0) for h, o in ((0, 0), (1, 0), (0, 1))]
    assert len({(r.right(), r.bottom()) for r in right}) == 1
    centre = [scene.body_rect(h, o, 0.5, 0.0) for h, o in ((0, 0), (1, 0), (0, 1))]
    assert len({r.center().x() for r in centre}) == 1


def test_small_overshoot_stays_inside_the_canvas():
    assert CANVAS.contains(scene.body_rect(0, 1.06, 0.5, 0.0))
    assert CANVAS.contains(scene.body_rect(1.08, 0, 1.0, 1.0))


def test_hovered_pill_fits_its_text_up_to_the_open_width():
    assert scene.pill_hover_width(40) == scene.PILL_HOVER_W
    assert scene.pill_hover_width(5000) == scene.OPEN_W
    width = scene.pill_hover_width(230)
    body = scene.body_rect(1, 0, 0.5, 0.0, width)
    assert scene.pill_layout(body, 1).text.width() >= 230
    assert CANVAS.contains(scene.body_rect(1.08, 0, 0.0, 0.0, scene.OPEN_W))


def test_resting_text_stops_before_the_equalizer():
    layout = scene.pill_layout(scene.body_rect(0, 0, 0.5, 0.0), 0)
    assert layout.text.right() <= layout.eq.left()


def test_alignment_follows_screen_position():
    assert scene.alignment_for(QPointF(100, 30), SCREEN) == (0.0, 0.0)
    assert scene.alignment_for(QPointF(960, 30), SCREEN) == (0.5, 0.0)
    assert scene.alignment_for(QPointF(1800, 30), SCREEN) == (1.0, 0.0)
    assert scene.alignment_for(QPointF(1800, 1000), SCREEN) == (1.0, 1.0)


def test_canvas_origin_round_trips():
    origin = scene.canvas_origin_for_body(QPointF(500, 300), 0, 0, 1.0, 1.0)
    local = scene.body_rect(0, 0, 1.0, 1.0)
    assert (origin.x() + local.x(), origin.y() + local.y()) == (500, 300)


def test_snap_to_edges_and_centre():
    width, height = scene.PILL_W, scene.PILL_H
    top_left = scene.snap(QRectF(5, 3, width, height), SCREEN)
    assert (top_left.x(), top_left.y()) == (scene.SNAP_GAP, scene.SNAP_GAP)

    near_right = QRectF(SCREEN.right() - width - 4, 400, width, height)
    snapped = scene.snap(near_right, SCREEN)
    assert snapped.x() == SCREEN.right() - scene.SNAP_GAP - width
    assert snapped.y() == 400

    near_centre = QRectF(SCREEN.center().x() - width / 2 + 9, 400, width, height)
    assert scene.snap(near_centre, SCREEN).x() == SCREEN.center().x() - width / 2

    far = QRectF(700, 400, width, height)
    snapped = scene.snap(far, SCREEN)
    assert (snapped.x(), snapped.y()) == (700, 400)


def test_keep_inside_pulls_an_offscreen_body_back():
    point = scene.keep_inside(QRectF(5000, -200, scene.PILL_W, scene.PILL_H), SCREEN)
    assert point.x() == SCREEN.right() - scene.PILL_W
    assert point.y() == SCREEN.top()


def test_layout_parts_stay_inside_their_body():
    pill = scene.body_rect(1, 0, 0.5, 0.0)
    layout = scene.pill_layout(pill, 1)
    for rect in (layout.cover, layout.text, layout.prev, layout.play, layout.next):
        assert pill.contains(rect)
    assert layout.text.right() <= layout.prev.left()

    body = scene.body_rect(0, 1, 0.5, 0.0)
    open_ = scene.open_layout(body)
    for rect in (
        open_.title,
        open_.artist,
        open_.seek_hit,
        open_.prev,
        open_.play,
        open_.next,
        open_.volume_hit,
        open_.time_now,
        open_.time_total,
    ):
        assert body.contains(rect)
    assert body.contains(open_.mute)
    assert not open_.next.intersects(open_.mute)
    assert not open_.mute.intersects(open_.volume_hit)
    assert not open_.seek_hit.intersects(open_.volume_hit)
    assert not open_.seek_hit.intersects(open_.play)
