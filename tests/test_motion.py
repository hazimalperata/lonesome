import pytest

from lonesome.ui.motion import (
    EASE,
    MARQUEE_REST_S,
    MARQUEE_SPEED,
    OVERSHOOT_OPEN,
    Tween,
    clamp,
    cubic_bezier,
    lerp,
    linear,
    marquee_offset,
    ping_pong,
)


def test_clamp_and_lerp():
    assert clamp(-1) == 0.0
    assert clamp(2) == 1.0
    assert clamp(5, 0, 10) == 5
    assert lerp(10, 20, 0.25) == 12.5


@pytest.mark.parametrize("curve", [EASE, OVERSHOOT_OPEN, cubic_bezier(0.42, 0, 0.58, 1)])
def test_curves_hit_their_endpoints(curve):
    assert curve(0.0) == 0.0
    assert curve(1.0) == 1.0
    assert curve(-0.5) == 0.0
    assert curve(1.5) == 1.0


def test_linear_bezier_is_identity():
    curve = cubic_bezier(1 / 3, 1 / 3, 2 / 3, 2 / 3)
    for x in (0.1, 0.37, 0.5, 0.9):
        assert curve(x) == pytest.approx(x, abs=1e-4)


def test_overshoot_curve_goes_past_one_and_ease_does_not():
    samples = [i / 100 for i in range(101)]
    assert max(OVERSHOOT_OPEN(x) for x in samples) > 1.0
    assert max(EASE(x) for x in samples) <= 1.0 + 1e-9


def test_ease_is_monotonic():
    values = [EASE(i / 200) for i in range(201)]
    assert all(b >= a - 1e-9 for a, b in zip(values, values[1:], strict=False))


def test_tween_runs_and_lands_exactly():
    tween = Tween(0.0)
    tween.to(10.0, 1.0, linear, now=100.0)
    assert tween.active
    assert tween.step(100.5) is True
    assert tween.value == pytest.approx(5.0)
    assert tween.step(101.0) is False
    assert tween.value == 10.0
    assert not tween.active
    assert tween.step(102.0) is False


def test_tween_waits_out_its_delay():
    tween = Tween(0.0)
    tween.to(1.0, 1.0, linear, delay=0.5, now=0.0)
    assert tween.step(0.4) is True
    assert tween.value == 0.0
    tween.step(1.0)
    assert tween.value == pytest.approx(0.5)


def test_retarget_starts_from_current_value():
    tween = Tween(0.0)
    tween.to(10.0, 1.0, linear, now=0.0)
    tween.step(0.5)
    tween.to(0.0, 1.0, linear, now=0.5)
    tween.step(0.5)
    assert tween.value == pytest.approx(5.0)
    tween.step(1.0)
    assert tween.value == pytest.approx(2.5)


def test_same_target_does_not_restart():
    tween = Tween(0.0)
    tween.to(10.0, 1.0, linear, now=0.0)
    tween.step(0.5)
    tween.to(10.0, 1.0, linear, now=0.5)
    tween.step(1.0)
    assert tween.value == 10.0


def test_set_cancels_animation():
    tween = Tween(0.0)
    tween.to(10.0, 1.0, linear, now=0.0)
    tween.set(3.0)
    assert not tween.active
    assert tween.value == tween.target == 3.0


def test_zero_duration_is_immediate():
    tween = Tween(0.0)
    tween.to(4.0, 0.0, now=0.0)
    assert tween.value == 4.0
    assert not tween.active


def test_marquee_rests_slides_rests_and_returns():
    overflow = 84.0
    travel = overflow / MARQUEE_SPEED
    assert marquee_offset(MARQUEE_REST_S * 0.9, overflow) == 0.0
    assert marquee_offset(MARQUEE_REST_S + travel / 2, overflow) == pytest.approx(overflow / 2)
    assert marquee_offset(MARQUEE_REST_S * 1.5 + travel, overflow) == overflow
    back = 2 * MARQUEE_REST_S + 1.5 * travel
    assert marquee_offset(back, overflow) == pytest.approx(overflow / 2)
    assert marquee_offset(5.0, 0.0) == 0.0
    steps = [marquee_offset(i / 60, overflow) for i in range(1200)]
    assert all(0.0 <= s <= overflow for s in steps)
    assert max(abs(b - a) for a, b in zip(steps, steps[1:], strict=False)) < 1.0  # never jumps


def test_ping_pong_range_and_period():
    assert ping_pong(0.0, 2.0) == pytest.approx(0.0)
    assert ping_pong(2.0, 2.0) == pytest.approx(1.0)
    assert ping_pong(4.0, 2.0) == pytest.approx(0.0)
    assert all(0.0 <= ping_pong(t / 10, 0.7, 0.3) <= 1.0 for t in range(100))
