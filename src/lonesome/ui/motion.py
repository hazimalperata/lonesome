"""Animation primitives: easing curves, tweened values and the shared frame clock.

Everything here is plain arithmetic driven by a timestamp, so it can be unit tested without a
running event loop. Only `Clock` touches Qt, and it stops its timer whenever nothing moves, which
is what keeps an idle widget at zero CPU.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer

Curve = Callable[[float], float]


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return low if value < low else high if value > high else value


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def cubic_bezier(x1: float, y1: float, x2: float, y2: float) -> Curve:
    """CSS-style cubic-bezier easing. y may leave [0, 1], which is how overshoot is expressed."""

    def sample(a1: float, a2: float, t: float) -> float:
        inv = 1.0 - t
        return 3 * inv * inv * t * a1 + 3 * inv * t * t * a2 + t * t * t

    def slope(a1: float, a2: float, t: float) -> float:
        inv = 1.0 - t
        return 3 * inv * inv * a1 + 6 * inv * t * (a2 - a1) + 3 * t * t * (1 - a2)

    def curve(x: float) -> float:
        if x <= 0.0:
            return 0.0
        if x >= 1.0:
            return 1.0
        t = x
        for _ in range(8):  # Newton-Raphson; converges in a handful of steps for sane curves
            d = slope(x1, x2, t)
            if abs(d) < 1e-6:
                break
            t -= (sample(x1, x2, t) - x) / d
        t = clamp(t)
        return sample(y1, y2, t)

    return curve


def linear(t: float) -> float:
    return t


# Named curves used across the widget. Opening motions may overshoot slightly; closing ones never do,
# because an element that swings past its resting place on the way out reads as a glitch.
EASE = cubic_bezier(0.2, 0.0, 0.0, 1.0)
EASE_OUT = cubic_bezier(0.05, 0.7, 0.1, 1.0)
EASE_IN = cubic_bezier(0.3, 0.0, 0.8, 0.15)
OVERSHOOT_HOVER = cubic_bezier(0.34, 1.3, 0.5, 1.0)
OVERSHOOT_OPEN = cubic_bezier(0.3, 1.25, 0.5, 1.0)


class Tween:
    """A value that animates from where it currently is towards a target.

    Retargeting mid-flight starts from the current value, so interrupted transitions never jump.
    """

    __slots__ = ("_curve", "_delay", "_duration", "_from", "_start", "_to", "value")

    def __init__(self, value: float = 0.0) -> None:
        self.value = value
        self._from = value
        self._to = value
        self._start = 0.0
        self._duration = 0.0
        self._delay = 0.0
        self._curve: Curve = linear

    @property
    def target(self) -> float:
        return self._to

    @property
    def active(self) -> bool:
        return self._duration > 0.0

    def set(self, value: float) -> None:
        """Jump to a value with no animation."""
        self.value = self._from = self._to = value
        self._duration = 0.0

    def to(
        self,
        target: float,
        duration: float,
        curve: Curve = EASE,
        delay: float = 0.0,
        now: float | None = None,
    ) -> None:
        if target == self._to and (self.active or self.value == target):
            return
        self._from = self.value
        self._to = target
        self._start = time.monotonic() if now is None else now
        self._duration = max(duration, 0.0)
        self._delay = max(delay, 0.0)
        self._curve = curve
        if self._duration == 0.0 and self._delay == 0.0:
            self.set(target)

    def step(self, now: float) -> bool:
        """Advance to `now`. Returns True while the tween still needs frames."""
        if self._duration <= 0.0:
            return False
        elapsed = now - self._start - self._delay
        if elapsed <= 0.0:
            return True
        t = elapsed / self._duration
        if t >= 1.0:
            self.set(self._to)
            return False
        self.value = lerp(self._from, self._to, self._curve(t))
        return True


def ping_pong(now: float, period: float, phase: float = 0.0) -> float:
    """Smooth 0..1..0 oscillation; one full there-and-back takes `2 * period` seconds."""
    return 0.5 - 0.5 * math.cos(math.pi * (now / period + phase))


MARQUEE_SPEED = 28.0  # px per second
MARQUEE_REST_S = 1.2  # time to read each end before moving on


def marquee_offset(elapsed: float, overflow: float) -> float:
    """How far a line that is `overflow` px too long has slid: rest, slide, rest, slide back."""
    if overflow <= 0.0 or elapsed <= 0.0:
        return 0.0
    travel = max(overflow / MARQUEE_SPEED, 0.6)
    t = elapsed % (2 * (MARQUEE_REST_S + travel))
    if t < MARQUEE_REST_S:
        return 0.0
    t -= MARQUEE_REST_S
    if t < travel:
        return overflow * ping_pong(t, travel)
    t -= travel
    if t < MARQUEE_REST_S:
        return overflow
    return overflow * ping_pong(t - MARQUEE_REST_S + travel, travel)


class Clock(QObject):
    """One timer for every animation in the app.

    Callers register a callback that returns True while it still has motion to show. When every
    callback reports False the timer stops; `kick()` restarts it.
    """

    INTERVAL_MS = 16
    AMBIENT_MS = 33  # slow drift (glow, equalizer) looks the same at half the rate

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setInterval(self.INTERVAL_MS)
        self._timer.timeout.connect(self._tick)
        self._callbacks: list[Callable[[float], bool]] = []

    def add(self, callback: Callable[[float], bool]) -> None:
        self._callbacks.append(callback)

    def kick(self) -> None:
        self.relax(False)
        if not self._timer.isActive():
            self._timer.start()

    def relax(self, ambient_only: bool) -> None:
        """Drop to the slow rate while nothing but ambient motion is on screen."""
        interval = self.AMBIENT_MS if ambient_only else self.INTERVAL_MS
        if self._timer.interval() != interval:
            self._timer.setInterval(interval)

    @property
    def running(self) -> bool:
        return self._timer.isActive()

    def _tick(self) -> None:
        now = time.monotonic()
        busy = False
        for callback in self._callbacks:
            busy = callback(now) or busy
        if not busy:
            self._timer.stop()
