"""Render the README animation: the real widget window, driven by a script on a fake clock.

Usage: python scripts/render_demo.py OUTPUT.webp    (needs ffmpeg on PATH)

Nothing appears on screen and no media session is touched. Time is simulated, so every frame is exact
no matter how slow the machine is. Titles and covers are made up and safe to publish.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_SCALE_FACTOR"] = "2"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from artwork import LANTERNS, WINDOW  # noqa: E402
from PySide6.QtCore import QPointF, QRectF  # noqa: E402
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

FPS = 30
STAGE_W, STAGE_H = 520, 190
SCALE = 2


class FakeTime:
    now = 1000.0


time.monotonic = lambda: FakeTime.now  # patched before the app modules read the clock

from lonesome.config import Settings  # noqa: E402
from lonesome.media.model import PlaybackSnapshot, Track  # noqa: E402
from lonesome.ui import scene  # noqa: E402
from lonesome.ui.window import WidgetWindow  # noqa: E402


class Pointer:
    """Moves the window's idea of the pointer and remembers where to draw it."""

    def __init__(self, window: WidgetWindow) -> None:
        self.window = window
        self.pos = QPointF(STAGE_W + 30, STAGE_H - 20)
        self._from = self._to = self.pos
        self._start = self._length = 0.0

    def glide(self, target: QPointF, seconds: float) -> None:
        self._from, self._to = self.pos, target
        self._start, self._length = FakeTime.now, seconds

    def step(self) -> None:
        if self._length > 0.0:
            t = min((FakeTime.now - self._start) / self._length, 1.0)
            t = t * t * (3 - 2 * t)
            self.pos = self._from + (self._to - self._from) * t
            if t >= 1.0:
                self._length = 0.0
        self.window._update_pointer(self.pos - OFFSET)


OFFSET = QPointF((STAGE_W - scene.CANVAS_W) / 2, (STAGE_H - scene.CANVAS_H) / 2)


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    _app = QApplication([])
    window = WidgetWindow(Settings(), lambda: False)
    window._clock.add = lambda *_: None
    window.show()
    window._clock._timer.stop()

    def show_track(index: int) -> None:
        fake = (LANTERNS, WINDOW)[index]
        track = Track(fake.title, fake.artist, "", fake.duration)
        position = fake.position if index == 0 else 0.0
        window.set_snapshot(PlaybackSnapshot(track, True, position, FakeTime.now, True, True, True))
        window.set_cover(fake.png())

    show_track(0)
    window.set_volume(0.7)
    pointer = Pointer(window)

    def on_body(rect: QRectF) -> QPointF:
        return rect.center() + OFFSET

    def pill():
        return scene.pill_layout(scene.body_rect(1, 0, 0.5, 0.0), 1)

    def opened():
        return scene.open_layout(scene.body_rect(0, 1, 0.5, 0.0))

    def press(key: str, down: bool) -> None:
        window._go(window._press[key], 1.0 if down else 0.0, 0.12 if down else 0.16)

    def volume_at(fraction: float) -> QPointF:
        bar = opened().volume
        return QPointF(bar.left() + bar.width() * fraction, bar.center().y()) + OFFSET

    timeline = [
        (0.7, lambda: pointer.glide(on_body(pill().text) + QPointF(40, 4), 0.7)),
        (1.6, lambda: pointer.glide(on_body(pill().next), 0.45)),
        (2.2, lambda: press("pill_next", True)),
        (2.32, lambda: (press("pill_next", False), show_track(1))),
        (3.7, lambda: pointer.glide(on_body(pill().text), 0.5)),
        (4.4, lambda: window.set_form("open")),
        (5.6, lambda: pointer.glide(volume_at(0.7), 0.6)),
        (6.5, lambda: setattr(window, "_press_target", "volume")),
        (6.5, lambda: pointer.glide(volume_at(0.3), 0.7)),
        (7.5, lambda: setattr(window, "_press_target", None)),
        (7.8, lambda: pointer.glide(on_body(opened().title), 0.6)),
        (8.6, lambda: window.set_form("pill")),
        (9.0, lambda: pointer.glide(QPointF(STAGE_W + 30, STAGE_H - 20), 0.7)),
        (10.2, lambda: show_track(0)),
    ]
    length = 11.4

    encoder = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra"]
        + ["-s", f"{STAGE_W * SCALE}x{STAGE_H * SCALE}", "-r", str(FPS), "-i", "-"]
        + ["-c:v", "libwebp_anim", "-quality", "82", "-loop", "0", sys.argv[1]],
        stdin=subprocess.PIPE,
    )
    for _ in range(FPS * 2):  # let the opening track settle before the first recorded frame
        window._tick(FakeTime.now)
        FakeTime.now += 1 / FPS
    start = FakeTime.now
    for _ in range(int(length * FPS)):
        while timeline and FakeTime.now - start >= timeline[0][0]:
            timeline.pop(0)[1]()
        pointer.step()
        if window._press_target == "volume":
            window._drag_volume(pointer.pos - OFFSET)
        window._tick(FakeTime.now)
        image = frame(window, pointer.pos)  # must outlive the buffer read on the next line
        encoder.stdin.write(image.constBits().tobytes())
        FakeTime.now += 1 / FPS
    encoder.stdin.close()
    code = encoder.wait()
    if code == 0:
        print(f"wrote {sys.argv[1]} ({Path(sys.argv[1]).stat().st_size // 1024} KB)")
    return code


def frame(window: WidgetWindow, pointer: QPointF) -> QImage:
    image = QImage(STAGE_W * SCALE, STAGE_H * SCALE, QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(SCALE)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    backdrop = QLinearGradient(0, 0, STAGE_W, STAGE_H)
    backdrop.setColorAt(0.0, QColor("#2b3140"))
    backdrop.setColorAt(1.0, QColor("#1a1d27"))
    p.fillRect(QRectF(0, 0, STAGE_W, STAGE_H), backdrop)
    p.drawPixmap(OFFSET, window.grab())
    p.translate(pointer)
    p.setPen(QColor(0, 0, 0, 150))
    p.setBrush(QColor("white"))
    arrow = ((0, 0), (0, 15.5), (3.7, 12.2), (6.2, 17.8), (8.5, 16.8), (6.1, 11.3), (11, 11))
    p.drawPolygon([QPointF(x, y) for x, y in arrow])
    p.end()
    return image


if __name__ == "__main__":
    sys.exit(main())
