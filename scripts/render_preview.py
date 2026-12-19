"""Render the widget's states to one PNG without opening a window or touching any media session.

Usage: python scripts/render_preview.py OUTPUT.png [--scale 2] [--cover IMAGE]

The default cover art is generated, so the result is safe to publish.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from artwork import LANTERNS
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from lonesome.ui import scene  # noqa: E402
from lonesome.ui.painter import Renderer, RenderState  # noqa: E402
from lonesome.ui.palette import extract_palette  # noqa: E402

TRACK = {"title": "Paper Lanterns", "artist": "The Night Ferry", "duration": 243.0, "position": 96.0}
LONG = {
    "title": "A Very Long Song Title That Cannot Possibly Fit",
    "artist": "An Equally Long Artist Name With Friends",
    "duration": 611.0,
    "position": 590.0,
}


def states(palette, renderer) -> list[RenderState]:
    def make(hover: float, open_: float, **extra) -> RenderState:
        content = {**TRACK, **extra}
        return RenderState(
            body=scene.body_rect(
                hover,
                open_,
                0.5,
                0.0,
                scene.pill_hover_width(renderer.pill_text_width(content["title"], content["artist"])),
            ),
            radius=scene.body_radius(open_),
            primary=palette.primary,
            secondary=palette.secondary,
            hover=hover,
            pill=content.pop("pill", 1.0 - open_),
            open=content.pop("open", open_),
            lava=content.pop("lava", 1.0 - open_),
            stage=content.pop("stage", open_),
            controls=content.pop("controls", hover),
            flow_time=content.pop("flow_time", 5.0),
            progress=content["position"] / content["duration"],
            volume=content.pop("volume", 0.7),
            **content,
        )

    return [
        make(0, 0),
        make(1, 0, highlight={"pill_play": 1.0}),
        make(0, 1),
        make(0, 0, paused=1.0),
        make(1, 0, **LONG, slide=3.5),
        make(0, 1, **LONG, paused=1.0, seek_hot=1.0, volume=0.0, highlight={"open_next": 1.0}),
        make(0, 0, volume_hint=1.0, volume=0.3),
        make(1, 0, volume_hint=1.0, volume=1.0),
        make(0, 1, volume_hot=1.0, volume=0.35, highlight={"open_mute": 1.0}),
        # mid-transition frames
        make(0, 0.5, pill=0.0, open=0.4, lava=0.5, stage=0.6),
        make(
            0,
            0,
            previous_title="Before",
            previous_artist="Someone Else",
            title_swap=0.45,
            artist_swap=0.4,
            cover_swap=0.5,
        ),
        make(
            0,
            1,
            previous_title="Before",
            previous_artist="Someone Else",
            title_swap=0.2,
            artist_swap=0.15,
            cover_swap=0.5,
        ),
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output")
    parser.add_argument("--scale", type=float, default=2.0)
    parser.add_argument("--cover")
    args = parser.parse_args()

    _app = QGuiApplication(sys.argv[:1])
    cover = QImage(args.cover) if args.cover else LANTERNS.image()
    renderer = Renderer(args.scale)
    renderer.set_cover(cover)
    items = states(extract_palette(cover), renderer)

    columns = 3
    rows = (len(items) + columns - 1) // columns
    width, height = scene.CANVAS_W, scene.CANVAS_H
    sheet = QImage(
        int(columns * width * args.scale),
        int(rows * height * args.scale),
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    sheet.setDevicePixelRatio(args.scale)
    sheet.fill(QColor(58, 62, 70))
    painter = QPainter(sheet)
    for index, state in enumerate(items):
        painter.save()
        painter.translate((index % columns) * width, (index // columns) * height)
        renderer.paint(painter, state)
        painter.restore()
    painter.end()
    if not sheet.save(args.output):
        print(f"could not write {args.output}", file=sys.stderr)
        return 1
    print(f"wrote {args.output} ({sheet.width()}x{sheet.height()})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
