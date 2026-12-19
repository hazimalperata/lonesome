"""Render the still images used in the README and on GitHub.

Usage: python scripts/render_images.py [OUTPUT_DIR]    (default: docs/images)

Everything is drawn by the app's own renderer, so the pictures cannot drift from the real thing.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from artwork import LANTERNS, SIGNAL, TRACKS, WINDOW, FakeTrack  # noqa: E402
from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QPainter,
    QPainterPath,
    QPixmap,
    QRadialGradient,
)

from lonesome import APP_NAME  # noqa: E402
from lonesome.ui import scene  # noqa: E402
from lonesome.ui.painter import Renderer, RenderState  # noqa: E402
from lonesome.ui.palette import extract_palette  # noqa: E402

SLOGAN = "For the music you play alone."
SCALE = 2.0
INK = QColor("#07070a")


def widget(track: FakeTrack, hover: float, open_: float, zoom: float = 1.0, **extra) -> QPixmap:
    """One widget state on a transparent canvas, at `zoom` times its real size."""
    cover = track.image()
    palette = extract_palette(cover)
    renderer = Renderer(SCALE * zoom)
    renderer.set_cover(cover)
    hover_w = scene.pill_hover_width(renderer.pill_text_width(track.title, track.artist))
    state = RenderState(
        body=scene.body_rect(hover, open_, 0.5, 0.0, hover_w),
        radius=scene.body_radius(open_),
        primary=palette.primary,
        secondary=palette.secondary,
        hover=hover,
        controls=hover,
        pill=1.0 - open_,
        open=open_,
        lava=1.0 - open_,
        stage=open_,
        flow_time=extra.pop("flow_time", 5.3),
        title=track.title,
        artist=track.artist,
        position=track.position,
        duration=track.duration,
        progress=track.position / track.duration,
        volume=0.7,
        **extra,
    )
    pixmap = QPixmap(int(scene.CANVAS_W * SCALE * zoom), int(scene.CANVAS_H * SCALE * zoom))
    pixmap.setDevicePixelRatio(SCALE * zoom)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    renderer.paint(p, state)
    p.end()
    pixmap.setDevicePixelRatio(SCALE)
    return pixmap


def canvas(width: int, height: int, rounded: float = 0.0) -> tuple[QImage, QPainter]:
    image = QImage(int(width * SCALE), int(height * SCALE), QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(SCALE)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    if rounded:
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, width, height), rounded, rounded)
        p.setClipPath(clip)
    p.fillRect(QRectF(0, 0, width, height), INK)
    return image, p


def glow(p: QPainter, x: float, y: float, rx: float, ry: float, color: str, alpha: int) -> None:
    """The pill's light, at poster size."""
    p.save()
    p.translate(x, y)
    p.scale(1.0, ry / rx)
    gradient = QRadialGradient(QPointF(0, 0), rx)
    for at, share in ((0.0, 1.0), (0.4, 0.55), (0.75, 0.13), (1.0, 0.0)):
        stop = QColor(color)
        stop.setAlpha(int(alpha * share))
        gradient.setColorAt(at, stop)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(gradient)
    p.drawEllipse(QPointF(0, 0), rx, rx)
    p.restore()


def grain(p: QPainter, width: int, height: int, strength: float) -> None:
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Overlay)
    p.setOpacity(strength)
    p.drawTiledPixmap(QRectF(0, 0, width, height), Renderer()._grain)
    p.setOpacity(1.0)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)


def font(size: int, weight: QFont.Weight) -> QFont:
    return Renderer()._font(size, weight)


def poster(width: int, height: int, title: int, slogan: int, zoom: float, rounded: float) -> QImage:
    """Wordmark and slogan over the glow, with the pill underneath."""
    image, p = canvas(width, height, rounded)
    glow(p, 0.26 * width, 1.06 * height, 0.42 * width, 0.62 * height, "#d8406f", 235)
    glow(p, 0.76 * width, 1.08 * height, 0.40 * width, 0.56 * height, "#6a4fe0", 235)
    glow(p, 0.52 * width, 1.12 * height, 0.30 * width, 0.40 * height, "#ff9b5e", 130)
    grain(p, width, height, 0.17)

    pill = widget(LANTERNS, 1.0, 0.0, zoom)
    pill_h = scene.PILL_H * zoom
    gap = 0.45 * title
    block = title * 1.0 + slogan * 1.9 + gap + pill_h
    top = (height - block) / 2

    p.setPen(QColor("white"))
    wordmark = font(title, QFont.Weight.Bold)
    wordmark.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 96)
    p.setFont(wordmark)
    center = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
    p.drawText(QRectF(0, top - 0.15 * title, width, title * 1.3), center, APP_NAME)
    p.setPen(QColor(255, 255, 255, 178))
    p.setFont(font(slogan, QFont.Weight.Normal))
    p.drawText(QRectF(0, top + title * 1.08, width, slogan * 1.6), center, SLOGAN)

    x = (width - scene.CANVAS_W * zoom) / 2
    y = top + title + slogan * 1.9 + gap - scene.MARGIN * zoom
    p.drawPixmap(QPointF(x, y), pill)
    p.end()
    return image


def forms() -> QImage:
    """The three states people meet: resting, pointed at, open."""
    cell_w, cell_h, label_h = 440, 172, 34
    image, p = canvas(cell_w * 3, cell_h + label_h, 22)
    glow(p, 220, 290, 420, 210, "#1a5f8f", 120)
    glow(p, 1100, 290, 480, 220, "#5a3fb8", 110)
    cells = (
        (SIGNAL, 0.0, 0.0, "Resting", {}),
        (SIGNAL, 1.0, 0.0, "Pointed at", {"highlight": {"pill_next": 1.0}}),
        (WINDOW, 0.0, 1.0, "Open", {}),
    )
    for index, (track, hover, open_, label, extra) in enumerate(cells):
        pixmap = widget(track, hover, open_, 1.0, **extra)
        x = index * cell_w + (cell_w - scene.CANVAS_W) / 2
        body_h = scene.OPEN_H if open_ else scene.PILL_H
        p.drawPixmap(QPointF(x, 12 + (cell_h - body_h) / 2 - scene.MARGIN), pixmap)
        p.setPen(QColor(255, 255, 255, 140))
        p.setFont(font(14, QFont.Weight.Medium))
        p.drawText(QRectF(index * cell_w, cell_h, cell_w, label_h - 10), Qt.AlignmentFlag.AlignHCenter, label)
    p.end()
    return image


def colors() -> QImage:
    """The same form with four covers, to show that the colours follow them."""
    gap = 34
    width, height = int(2 * scene.OPEN_W + 3 * gap), int(2 * scene.OPEN_H + 3 * gap)
    image, p = canvas(width, height, 22)
    for index, track in enumerate(TRACKS):
        x = gap + (index % 2) * (scene.OPEN_W + gap) - scene.MARGIN
        y = gap + (index // 2) * (scene.OPEN_H + gap) - scene.MARGIN
        p.drawPixmap(QPointF(x, y), widget(track, 0.0, 1.0, flow_time=5.3 + index))
    p.end()
    return image


def main() -> int:
    _app = QGuiApplication([])
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "images"
    target.mkdir(parents=True, exist_ok=True)
    pictures = {
        "banner.webp": poster(1280, 440, title=112, slogan=27, zoom=1.45, rounded=26),
        # GitHub's social preview wants 2:1 and crops nothing, so no rounded corners there.
        "social-preview.png": poster(640, 320, title=78, slogan=19, zoom=1.0, rounded=0),
        "forms.png": forms(),
        "colors.png": colors(),
    }
    for name, picture in pictures.items():
        path = target / name
        if not picture.save(str(path), None, 90 if path.suffix == ".webp" else -1):
            print(f"could not write {path}", file=sys.stderr)
            return 1
        print(f"wrote {path} ({picture.width()}x{picture.height()}, {path.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
