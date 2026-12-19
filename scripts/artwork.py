"""Made-up tracks with drawn covers, shared by the image scripts. Safe to publish: nothing here is real."""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QRadialGradient

SIZE = 300


def _sky(p: QPainter, *stops: tuple[float, str]) -> None:
    gradient = QLinearGradient(0, 0, 0, SIZE)
    for at, color in stops:
        gradient.setColorAt(at, QColor(color))
    p.fillRect(0, 0, SIZE, SIZE, gradient)


def _glow(p: QPainter, x: float, y: float, radius: float, color: str, core: str = "white") -> None:
    edge = QColor(color)
    edge.setAlpha(0)
    gradient = QRadialGradient(QPointF(x, y), radius)
    gradient.setColorAt(0.0, QColor(core))
    gradient.setColorAt(0.5, QColor(color))
    gradient.setColorAt(1.0, edge)
    p.setBrush(gradient)
    p.drawEllipse(QPointF(x, y), radius, radius)


def _lanterns(p: QPainter) -> None:
    _sky(p, (0.0, "#26124a"), (0.55, "#ce3a70"), (1.0, "#ff9e58"))
    _glow(p, 120, 160, 78, "#ffc27a")
    p.setBrush(QColor("#1c0c2e"))
    p.drawEllipse(QPointF(90, 350), 260, 120)
    p.drawEllipse(QPointF(260, 360), 240, 110)


def _signal(p: QPainter) -> None:
    _sky(p, (0.0, "#04162e"), (0.55, "#0c5c8c"), (1.0, "#49d6c4"))
    _glow(p, 190, 120, 78, "#b6fff0")
    p.setBrush(QColor("#031320"))
    p.drawEllipse(QPointF(90, 350), 260, 120)
    p.drawEllipse(QPointF(260, 360), 240, 110)


def _window(p: QPainter) -> None:
    """A dark apartment block with one light on."""
    _sky(p, (0.0, "#120a2e"), (0.6, "#4a2d9c"), (1.0, "#a06be0"))
    p.setBrush(QColor("#0d0820"))
    p.drawRect(QRectF(34, 46, 270, 260))
    for row in range(6):
        for column in range(6):
            lit = (row, column) == (2, 1)
            x, y = 54 + column * 42, 68 + row * 40
            if lit:
                _glow(p, x + 12, y + 13, 46, "#ffb45c", "#ffd9a0")
            p.setBrush(QColor("#ffe2ae" if lit else "#1c1340"))
            p.drawRect(QRectF(x, y, 24, 26))


def _road(p: QPainter) -> None:
    """An empty road under a street lamp, in the rain."""
    _sky(p, (0.0, "#1a0808"), (0.6, "#6e2412"), (1.0, "#c9641e"))
    _glow(p, 118, 108, 80, "#ff9a3c", "#fff0cf")
    p.setBrush(QColor("#140706"))
    p.drawRect(QRectF(0, 206, SIZE, 94))
    p.drawRect(QRectF(116, 108, 5, 100))
    p.save()  # the lamp, smeared across the wet road
    p.translate(118, 226)
    p.scale(1.0, 0.2)
    _glow(p, 0, 0, 74, "#b4551c", "#ffb868")
    p.restore()
    noise = random.Random(4)
    p.setPen(QColor(255, 220, 180, 42))
    for _ in range(110):
        x, y = noise.uniform(0, SIZE), noise.uniform(0, SIZE)
        p.drawLine(QPointF(x, y), QPointF(x - 3, y + 15))


@dataclass(frozen=True)
class FakeTrack:
    title: str
    artist: str
    duration: float
    position: float
    draw: Callable[[QPainter], None]

    def image(self) -> QImage:
        image = QImage(SIZE, SIZE, QImage.Format.Format_RGB32)
        p = QPainter(image)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        self.draw(p)
        p.end()
        return image

    def png(self) -> bytes:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        self.image().save(buffer, "PNG")
        return bytes(buffer.data())


LANTERNS = FakeTrack("Paper Lanterns", "The Night Ferry", 243.0, 94.0, _lanterns)
SIGNAL = FakeTrack("Cold Signal", "Mira Vale", 198.0, 61.0, _signal)
WINDOW = FakeTrack("One Window Lit", "Fourth Floor Quiet", 276.0, 152.0, _window)
ROAD = FakeTrack("Last Bus Home", "Amber Static", 221.0, 38.0, _road)
TRACKS = (LANTERNS, SIGNAL, WINDOW, ROAD)
