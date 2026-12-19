"""Draws the whole widget with QPainter. No child widgets, no graphics effects.

The renderer is stateless about animation: the window hands it a `RenderState` with every progress
value already computed. What it does own are caches for the expensive pieces (scaled and masked
cover art, text lines, the grain tile) so a frame is mostly cheap blits and a few gradients.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)

from . import scene
from .motion import EASE, EASE_IN, EASE_OUT, clamp, lerp, marquee_offset, ping_pong

FONT_FILE = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "SpaceGrotesk-Variable.ttf"
FALLBACK_FAMILIES = ["Segoe UI Variable Display", "Segoe UI"]

Parts = tuple[tuple[str, QFont, QColor], ...]

WHITE = QColor(255, 255, 255)
BLACK = QColor(0, 0, 0)

FADE_PX = 22.0  # soft edge of a line that continues
MAX_LINE_PX = 8000  # absurdly long titles are cut here instead of growing the pixmap

# Fraction of a text swap spent sliding the old line out; the rest brings the new one in.
SWAP_OUT_SHARE = 0.32
EQ_PERIODS = ((0.62, 0.0), (0.45, 0.45), (0.78, 0.9), (0.53, 0.2))


@dataclass
class RenderState:
    body: QRectF
    radius: float
    primary: QColor
    secondary: QColor
    hover: float = 0.0  # how far the pill has widened, 0..1
    controls: float = 0.0  # pill transport buttons, 0 hidden .. 1 shown
    pill: float = 1.0  # pill content visibility
    open: float = 0.0  # open content visibility
    lava: float = 1.0  # glow at the base of the pill
    stage: float = 0.0  # cover art backdrop of the open form
    paused: float = 0.0  # 0 playing .. 1 paused
    flow_time: float = 0.0  # seconds of ambient motion; stands still while paused
    title: str = ""
    artist: str = ""
    previous_title: str = ""
    previous_artist: str = ""
    slide: float = 0.0  # seconds that text too long for its place has been sliding
    previous_slide: float = 0.0
    slide_gain: float = 1.0
    title_swap: float = 1.0
    artist_swap: float = 1.0
    cover_swap: float = 1.0
    progress: float = 0.0
    position: float = 0.0
    duration: float = 0.0
    volume: float | None = None
    seek_hot: float = 0.0
    volume_hot: float = 0.0
    volume_hint: float = 0.0  # the pill briefly shows the level while it is being changed
    highlight: dict[str, float] = field(default_factory=dict)
    press: dict[str, float] = field(default_factory=dict)


@dataclass
class _Cover:
    small: QPixmap
    stage: QPixmap
    stage_dim: QPixmap


def _icon(kind: str) -> QPainterPath:
    """Transport icons on a 24 unit grid."""
    path = QPainterPath()
    if kind == "prev":
        path.addRect(6, 5, 2.4, 14)
        path.moveTo(20, 5)
        path.lineTo(20, 19)
        path.lineTo(9.5, 12)
        path.closeSubpath()
    elif kind == "next":
        path.addRect(15.6, 5, 2.4, 14)
        path.moveTo(4, 5)
        path.lineTo(4, 19)
        path.lineTo(14.5, 12)
        path.closeSubpath()
    elif kind == "play":
        path.moveTo(7.5, 4.5)
        path.lineTo(7.5, 19.5)
        path.lineTo(19.5, 12)
        path.closeSubpath()
    elif kind == "pause":
        path.addRect(6.5, 5, 3.8, 14)
        path.addRect(13.7, 5, 3.8, 14)
    return path


def _speaker_path() -> QPainterPath:
    path = QPainterPath()
    path.moveTo(4, 9.4)
    for x, y in ((7.6, 9.4), (12, 5.6), (12, 18.4), (7.6, 14.6), (4, 14.6)):
        path.lineTo(x, y)
    path.closeSubpath()
    return path


def format_time(seconds: float) -> str:
    total = max(int(seconds), 0)
    return f"{total // 60}:{total % 60:02d}"


def _with_alpha(color: QColor, alpha: float) -> QColor:
    out = QColor(color)
    out.setAlphaF(clamp(alpha))
    return out


class Renderer:
    def __init__(self, dpr: float = 1.0) -> None:
        self._dpr = max(dpr, 1.0)
        self._family = self._load_family()
        self._icons = {kind: _icon(kind) for kind in ("prev", "next", "play", "pause")}
        self._speaker_body = _speaker_path()
        self._grain = self._make_grain()
        self._text: dict[tuple, tuple[QPixmap, float]] = {}
        self._views: dict[tuple, QPixmap] = {}
        self._source: QImage | None = None
        self._cover = self._build_cover(None)
        self._previous_cover: _Cover | None = None

        self._pill_title = self._font(13, QFont.Weight.Bold)
        self._pill_artist = self._font(13, QFont.Weight.Normal)
        self._open_title = self._font(17, QFont.Weight.Bold)
        self._open_artist = self._font(12.5, QFont.Weight.Normal)
        self._time_font = self._font(10.5, QFont.Weight.Medium)
        # Tabular figures keep the clock from jittering as digits change.
        self._time_font.setFeature(QFont.Tag("tnum"), 1)

    # ------------------------------------------------------------------ setup

    @staticmethod
    def _load_family() -> str:
        font_id = QFontDatabase.addApplicationFont(str(FONT_FILE)) if FONT_FILE.exists() else -1
        families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
        return families[0] if families else FALLBACK_FAMILIES[0]

    def _font(self, pixel_size: float, weight: QFont.Weight) -> QFont:
        font = QFont(self._family)
        font.setFamilies([self._family, *FALLBACK_FAMILIES])
        font.setPixelSize(max(int(round(pixel_size)), 1))
        font.setWeight(weight)
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        # The bundled file is a variable font; pin the weight axis explicitly.
        font.setVariableAxis(QFont.Tag("wght"), float(weight.value))
        return font

    def set_dpr(self, dpr: float) -> None:
        dpr = max(dpr, 1.0)
        if abs(dpr - self._dpr) > 0.01:
            self._dpr = dpr
            self._text.clear()
            self._views.clear()
            self._cover = self._build_cover(self._source)
            self._previous_cover = None

    def _make_grain(self) -> QPixmap:
        size = 128
        noise = random.Random(7).randbytes(size * size)
        image = QImage(noise, size, size, size, QImage.Format.Format_Grayscale8).copy()
        return QPixmap.fromImage(image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied))

    # ------------------------------------------------------------------ cover art

    def set_cover(self, image: QImage | None) -> None:
        """Swap in new cover art; the previous one is kept for the cross-fade."""
        self._source = image
        self._previous_cover = self._cover
        self._cover = self._build_cover(image)

    def _build_cover(self, image: QImage | None) -> _Cover:
        if image is None or image.isNull():
            image = QImage(64, 64, QImage.Format.Format_ARGB32_Premultiplied)
            painter = QPainter(image)
            gradient = QLinearGradient(0, 0, 64, 64)
            gradient.setColorAt(0, QColor(46, 46, 52))
            gradient.setColorAt(1, QColor(18, 18, 22))
            painter.fillRect(image.rect(), gradient)
            painter.end()
        side = min(image.width(), image.height())
        square = image.copy((image.width() - side) // 2, (image.height() - side) // 2, side, side)
        smooth = Qt.TransformationMode.SmoothTransformation
        keep = Qt.AspectRatioMode.IgnoreAspectRatio

        # Rendered at twice the display size so the swap animation can scale it without blur.
        small_px = int(28 * self._dpr * 2)
        small = QPixmap.fromImage(square.scaled(small_px, small_px, keep, smooth))

        stage_w, stage_h = 196, int(scene.OPEN_H)
        scaled_px = int(stage_w * self._dpr)
        band_px = int(stage_h * self._dpr)
        scaled = square.scaled(scaled_px, scaled_px, keep, smooth)
        band = scaled.copy(0, (scaled_px - band_px) // 2, scaled_px, band_px).convertToFormat(
            QImage.Format.Format_ARGB32_Premultiplied
        )

        dim = QImage(band)
        painter = QPainter(dim)
        painter.setOpacity(0.75)
        painter.drawImage(0, 0, band.convertToFormat(QImage.Format.Format_Grayscale8))
        painter.setOpacity(1.0)
        painter.fillRect(dim.rect(), QColor(0, 0, 0, 115))
        painter.end()

        def masked(source: QImage) -> QPixmap:
            # Bake the fade-to-black into the alpha channel once instead of per frame.
            out = QImage(source)
            painter = QPainter(out)
            fade = QLinearGradient(0, 0, out.width(), 0)
            fade.setColorAt(0.0, QColor(0, 0, 0, 255))
            fade.setColorAt(0.28, QColor(0, 0, 0, 255))
            fade.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            painter.fillRect(out.rect(), fade)
            painter.end()
            pixmap = QPixmap.fromImage(out)
            pixmap.setDevicePixelRatio(self._dpr)
            return pixmap

        return _Cover(small=small, stage=masked(band), stage_dim=masked(dim))

    # ------------------------------------------------------------------ text

    @staticmethod
    def _width(parts: Parts) -> float:
        return sum(QFontMetricsF(font).horizontalAdvance(text) for text, font, _ in parts)

    def _full_line(self, parts: Parts, height: float) -> tuple[QPixmap, float]:
        """The whole line, however long, rendered once."""
        key = (tuple((text, font.key(), color.rgba()) for text, font, color in parts), height, self._dpr)
        cached = self._text.get(key)
        if cached is not None:
            return cached
        if len(self._text) > 64:
            self._text.clear()
        width = self._width(parts)
        pixmap = self._blank(width, height)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        x = 0.0
        for text, font, color in parts:
            metrics = QFontMetricsF(font)
            baseline = (height - metrics.height()) / 2 + metrics.ascent()
            painter.setFont(font)
            painter.setPen(color)
            painter.drawText(QPointF(x, baseline), text)
            x += metrics.horizontalAdvance(text)
        painter.end()
        self._text[key] = (pixmap, width)
        return pixmap, width

    def _blank(self, width: float, height: float) -> QPixmap:
        pixmap = QPixmap(
            min(max(math.ceil(width * self._dpr), 1), MAX_LINE_PX), max(math.ceil(height * self._dpr), 1)
        )
        pixmap.setDevicePixelRatio(self._dpr)
        pixmap.fill(Qt.GlobalColor.transparent)
        return pixmap

    def _line(self, parts: Parts, rect: QRectF, slide: float = 0.0, gain: float = 1.0) -> QPixmap:
        """A line as seen through `rect`.

        Text that does not fit fades out at the edge it continues past. `slide` is the time the line
        has been sliding to reveal the rest, `gain` pulls it back to the start.
        """
        full, width = self._full_line(parts, rect.height())
        overflow = width - rect.width()
        if overflow <= 0.5:
            return full
        offset = marquee_offset(slide, overflow) * gain
        step = 2 * self._dpr
        key = (full.cacheKey(), round(rect.width() * self._dpr), round(offset * step))
        cached = self._views.get(key)
        if cached is not None:
            return cached
        if len(self._views) > 32:
            self._views.clear()

        view = self._blank(rect.width(), rect.height())
        area = QRectF(0, 0, rect.width(), rect.height())
        painter = QPainter(view)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(QPointF(-round(offset * step) / step, 0), full)
        fade = QLinearGradient(0, 0, rect.width(), 0)
        solid = QColor(0, 0, 0, 255)
        edge = min(FADE_PX / rect.width(), 0.5)
        fade.setColorAt(0.0, _with_alpha(BLACK, 1.0 - clamp(offset / FADE_PX)))
        fade.setColorAt(edge, solid)
        fade.setColorAt(1.0 - edge, solid)
        fade.setColorAt(1.0, _with_alpha(BLACK, 1.0 - clamp((overflow - offset) / FADE_PX)))
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        painter.fillRect(area, fade)
        painter.end()
        self._views[key] = view
        return view

    def _pill_parts(self, title: str, artist: str) -> Parts:
        parts = [(title, self._pill_title, WHITE)] if title else []
        if artist:
            dim = QColor(255, 255, 255, 153)
            if parts:
                parts.append(("  ·  ", self._pill_artist, dim))
            parts.append((artist, self._pill_artist, dim))
        return tuple(parts)

    def _title_parts(self, title: str) -> Parts:
        return ((title, self._open_title, WHITE),)

    def _artist_parts(self, artist: str) -> Parts:
        return ((artist, self._open_artist, QColor(255, 255, 255, 166)),)

    def pill_text_width(self, title: str, artist: str) -> float:
        return self._width(self._pill_parts(title, artist))

    def open_text_widths(self, title: str, artist: str) -> tuple[float, float]:
        return self._width(self._title_parts(title)), self._width(self._artist_parts(artist))

    def _swap(
        self, p: QPainter, rect: QRectF, old: QPixmap | None, new: QPixmap | None, t: float, alpha: float
    ) -> None:
        p.save()
        p.setClipRect(rect, Qt.ClipOperation.IntersectClip)
        if old is not None and t < SWAP_OUT_SHARE:
            k = EASE_IN(t / SWAP_OUT_SHARE)
            p.setOpacity(alpha * (1 - k))
            p.drawPixmap(QPointF(rect.left(), rect.top() - 8 * k), old)
        if new is not None and (old is None or t >= SWAP_OUT_SHARE):
            k = 1.0 if old is None else EASE_OUT((t - SWAP_OUT_SHARE) / (1 - SWAP_OUT_SHARE))
            p.setOpacity(alpha * k)
            p.drawPixmap(QPointF(rect.left(), rect.top() + 10 * (1 - k)), new)
        p.restore()

    # ------------------------------------------------------------------ frame

    def paint(self, p: QPainter, s: RenderState) -> None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        radius = min(s.radius, s.body.height() / 2, s.body.width() / 2)
        outline = QPainterPath()
        outline.addRoundedRect(s.body, radius, radius)

        self._shadow(p, s, radius)
        p.save()
        p.setClipPath(outline)
        p.fillPath(outline, BLACK)
        if s.lava > 0.01:
            self._lava(p, s)
        if s.stage > 0.01:
            self._stage(p, s)
        if s.lava > 0.01 or s.stage > 0.01:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Overlay)
            # Breaks up gradient banding in the glow; over real cover art it should barely register.
            p.setOpacity(lerp(0.20, 0.08, clamp(s.stage)))
            p.drawTiledPixmap(s.body, self._grain)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            p.setOpacity(1.0)
        if s.pill > 0.01:
            self._pill(p, s)
        if s.open > 0.01:
            self._open(p, s)
        p.restore()

        p.setPen(QPen(QColor(255, 255, 255, 18), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(s.body.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

    def _shadow(self, p: QPainter, s: RenderState, radius: float) -> None:
        # Kept narrow on purpose: on a layered window every pixel with alpha above zero takes
        # mouse clicks away from whatever is underneath.
        tint = QColor(
            int(s.primary.red() * 0.58), int(s.primary.green() * 0.58), int(s.primary.blue() * 0.58)
        )
        p.setPen(Qt.PenStyle.NoPen)
        layers = 7
        for i in range(layers):
            grow = -9.0 + i * 3.0
            rect = s.body.translated(0, 10).adjusted(-grow, -grow, grow, grow)
            if rect.width() <= 0 or rect.height() <= 0:
                continue
            p.setBrush(_with_alpha(tint, 0.085 * (1 - i / layers)))
            r = max(radius + grow, 2.0)
            p.drawRoundedRect(rect, r, r)

    def _blob(
        self, p: QPainter, cx: float, cy: float, rx: float, ry: float, color: QColor, alpha: float
    ) -> None:
        p.save()
        p.translate(cx, cy)
        p.scale(1.0, ry / rx)
        glow = QRadialGradient(0, 0, rx)
        glow.setColorAt(0.0, _with_alpha(color, alpha * 0.95))
        glow.setColorAt(0.45, _with_alpha(color, alpha * 0.6))
        glow.setColorAt(1.0, _with_alpha(color, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(QPointF(0, 0), rx, rx)
        p.restore()

    def _lava(self, p: QPainter, s: RenderState) -> None:
        b = s.body
        w = b.width()
        alpha = s.lava * lerp(1.0, 0.45, s.paused)
        drift_a = ping_pong(s.flow_time, 12.0)
        drift_b = ping_pong(s.flow_time, 15.0, 0.35)
        base = b.bottom() + 9.0
        self._blob(
            p,
            b.left() + 0.18 * w + 0.42 * w * drift_a,
            base,
            0.30 * w + 13,
            38 * lerp(1.0, 1.25, drift_a),
            s.primary,
            alpha,
        )
        self._blob(
            p,
            b.left() + 0.845 * w - 0.33 * w * drift_b,
            base,
            0.275 * w + 13,
            36 * lerp(1.0, 0.85, drift_b),
            s.secondary,
            alpha,
        )

    def _stage(self, p: QPainter, s: RenderState) -> None:
        b = s.body
        a = s.stage
        rx = 0.95 * b.width()
        p.save()
        p.translate(b.left(), b.center().y())
        p.scale(1.0, (1.6 * b.height()) / rx)
        wash = QRadialGradient(0, 0, rx)
        wash.setColorAt(0.0, _with_alpha(s.primary, 0.48 * a))
        wash.setColorAt(0.72, _with_alpha(s.primary, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(wash)
        p.drawEllipse(QPointF(0, 0), rx, rx)
        p.restore()

        rect = QRectF(b.left(), b.center().y() - scene.OPEN_H / 2, 196.0, scene.OPEN_H)
        t = EASE(clamp(s.cover_swap))
        if self._previous_cover is not None and t < 1.0:
            self._stage_cover(p, rect, self._previous_cover, a * (1 - t), lerp(1.0, 1.12, t), s.paused)
        self._stage_cover(p, rect, self._cover, a * t, lerp(1.12, 1.0, t), s.paused)

    def _stage_cover(
        self, p: QPainter, rect: QRectF, cover: _Cover, alpha: float, scale: float, paused: float
    ) -> None:
        if alpha <= 0.004:
            return
        p.save()
        p.translate(rect.center())
        p.scale(scale, scale)
        origin = QPointF(-rect.width() / 2, -rect.height() / 2)
        if paused < 0.996:
            p.setOpacity(alpha * (1 - paused))
            p.drawPixmap(origin, cover.stage)
        if paused > 0.004:
            p.setOpacity(alpha * paused)
            p.drawPixmap(origin, cover.stage_dim)
        p.restore()

    def _eq(self, p: QPainter, rect: QRectF, color: QColor, alpha: float, s: RenderState) -> None:
        if alpha <= 0.01:
            return
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_with_alpha(color, alpha))
        for i, (period, phase) in enumerate(EQ_PERIODS):
            level = lerp(lerp(0.2, 1.0, ping_pong(s.flow_time, period, phase)), 0.14, s.paused)
            height = rect.height() * level
            p.drawRoundedRect(QRectF(rect.left() + i * 4.5, rect.bottom() - height, 2.5, height), 1.0, 1.0)

    def _button(
        self,
        p: QPainter,
        rect: QRectF,
        kind: str,
        key: str,
        s: RenderState,
        alpha: float,
        icon_size: float,
        solid: bool = False,
        scale: float = 1.0,
    ) -> None:
        if alpha <= 0.01:
            return
        scale *= 1.0 - 0.1 * s.press.get(key, 0.0)
        highlight = s.highlight.get(key, 0.0)
        center = rect.center()
        radius = rect.width() / 2 * scale
        p.setPen(Qt.PenStyle.NoPen)
        if solid:
            p.setBrush(_with_alpha(WHITE, alpha * lerp(1.0, 0.86, highlight)))
            p.drawEllipse(center, radius, radius)
        elif highlight > 0.01:
            p.setBrush(_with_alpha(WHITE, alpha * 0.12 * highlight))
            p.drawEllipse(center, radius, radius)
        ink = BLACK if solid else WHITE
        kinds = (
            ((kind, alpha),)
            if kind != "play"
            else (("pause", alpha * (1 - s.paused)), ("play", alpha * s.paused))
        )
        for name, ink_alpha in kinds:
            if ink_alpha <= 0.01:
                continue
            p.save()
            p.translate(center)
            factor = icon_size / 24.0 * scale
            p.scale(factor, factor)
            p.translate(-12, -12)
            p.fillPath(self._icons[name], _with_alpha(ink, ink_alpha))
            p.restore()

    def _pill(self, p: QPainter, s: RenderState) -> None:
        layout = scene.pill_layout(s.body, s.hover)
        a = s.pill

        cover_clip = QPainterPath()
        cover_clip.addRoundedRect(layout.cover, 10, 10)
        p.save()
        p.setClipPath(cover_clip, Qt.ClipOperation.IntersectClip)
        t = EASE(clamp(s.cover_swap))
        if self._previous_cover is not None and t < 1.0:
            self._small_cover(p, layout.cover, self._previous_cover, a * (1 - t), t)
        self._small_cover(p, layout.cover, self._cover, a * t, 1 - t)
        p.restore()

        old = new = None
        if s.title_swap < 1.0 and (parts := self._pill_parts(s.previous_title, s.previous_artist)):
            old = self._line(parts, layout.text, s.previous_slide, s.slide_gain)
        if parts := self._pill_parts(s.title, s.artist):
            new = self._line(parts, layout.text, s.slide, s.slide_gain)
        hint = clamp(s.volume_hint) if s.volume is not None else 0.0
        self._swap(p, layout.text, old, new, s.title_swap, a * (1 - hint))
        if hint > 0.01:
            self._pill_volume(p, layout.text, clamp(s.volume or 0.0), a * hint)

        self._eq(p, layout.eq, WHITE, a * (1 - clamp(s.hover * 3.0)), s)

        c = clamp(s.controls)
        if c > 0.01:
            scale = lerp(0.9, 1.0, c)
            self._button(p, layout.prev, "prev", "pill_prev", s, a * c, 14, scale=scale)
            self._button(p, layout.play, "play", "pill_play", s, a * c, 14, scale=scale)
            self._button(p, layout.next, "next", "pill_next", s, a * c, 14, scale=scale)

    def _pill_volume(self, p: QPainter, rect: QRectF, level: float, alpha: float) -> None:
        middle = rect.center().y()
        self._speaker(p, QPointF(rect.left() + 8.0, middle), 17.0, level, alpha)
        bar = QRectF(rect.left() + 24.0, middle - 2.0, 86.0, 4.0)
        self._bar(p, bar, level, _with_alpha(WHITE, alpha), alpha)
        p.setOpacity(1.0)
        p.setFont(self._time_font)
        p.setPen(_with_alpha(WHITE, alpha * 0.8))
        label = QRectF(bar.right() + 8.0, rect.top(), 28.0, rect.height())
        p.drawText(label, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, str(round(level * 100)))

    def _small_cover(self, p: QPainter, rect: QRectF, cover: _Cover, alpha: float, away: float) -> None:
        """`away` is 0 when the cover rests in place and 1 when it is fully tucked away."""
        if alpha <= 0.004:
            return
        p.save()
        p.setOpacity(alpha)
        p.translate(rect.center().x(), rect.center().y() + rect.height() * 0.18 * away)
        p.rotate(-6.0 * away)
        scale = lerp(1.0, 0.9, away)
        p.scale(scale, scale)
        half = rect.width() / 2
        p.drawPixmap(
            QRectF(-half, -half, rect.width(), rect.height()), cover.small, QRectF(cover.small.rect())
        )
        p.restore()

    def _open(self, p: QPainter, s: RenderState) -> None:
        a = clamp(s.open)
        p.save()
        p.translate(0, (1 - a) * 8.0)
        layout = scene.open_layout(s.body)

        lines = (
            (layout.title, self._title_parts, s.previous_title, s.title, s.title_swap),
            (layout.artist, self._artist_parts, s.previous_artist, s.artist, s.artist_swap),
        )
        for rect, parts, before, now, swap in lines:
            old = new = None
            if swap < 1.0 and before:
                old = self._line(parts(before), rect, s.previous_slide, s.slide_gain)
            if now:
                new = self._line(parts(now), rect, s.slide, s.slide_gain)
            self._swap(p, rect, old, new, swap, a)

        self._eq(p, layout.eq, s.primary, a, s)

        p.setOpacity(1.0)
        p.setFont(self._time_font)
        p.setPen(_with_alpha(WHITE, a * 0.58))
        p.drawText(
            layout.time_now,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            format_time(s.position),
        )
        p.drawText(
            layout.time_total,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            format_time(s.duration),
        )

        hot = clamp(s.seek_hot)
        bar = layout.seek.adjusted(0, -hot, 0, hot)
        self._bar(p, bar, clamp(s.progress), _with_alpha(s.primary, a), a)
        self._knob(p, bar, clamp(s.progress), a * hot)

        self._button(p, layout.prev, "prev", "open_prev", s, a, 16)
        self._button(p, layout.play, "play", "open_play", s, a, 16, solid=True)
        self._button(p, layout.next, "next", "open_next", s, a, 16)

        self._volume(p, layout, s, a)
        p.restore()

    def _volume(self, p: QPainter, layout: scene.OpenLayout, s: RenderState, a: float) -> None:
        if s.volume is None:  # the player has no audio session yet, so there is nothing to set
            a *= 0.35
        level = clamp(s.volume or 0.0)
        highlight = s.highlight.get("open_mute", 0.0)
        scale = 1.0 - 0.1 * s.press.get("open_mute", 0.0)
        if highlight > 0.01:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_with_alpha(WHITE, a * 0.12 * highlight))
            radius = layout.mute.width() / 2 * scale
            p.drawEllipse(layout.mute.center(), radius, radius)
        self._speaker(p, layout.mute.center(), 17.0 * scale, level, a * lerp(0.75, 1.0, highlight))

        hot = clamp(s.volume_hot)
        bar = layout.volume.adjusted(0, -hot, 0, hot)
        self._bar(p, bar, level, _with_alpha(WHITE, a * lerp(0.75, 1.0, hot)), a)
        self._knob(p, bar, level, a * hot)

    def _speaker(self, p: QPainter, center: QPointF, size: float, level: float, alpha: float) -> None:
        """Speaker whose waves follow the level; at zero they give way to a cross."""
        if alpha <= 0.01:
            return
        p.save()
        p.translate(center)
        p.scale(size / 24.0, size / 24.0)
        p.translate(-12, -12)
        p.fillPath(self._speaker_body, _with_alpha(WHITE, alpha))
        p.setBrush(Qt.BrushStyle.NoBrush)

        def pen(strength: float) -> QPen:
            line = QPen(_with_alpha(WHITE, alpha * strength), 1.9)
            line.setCapStyle(Qt.PenCapStyle.RoundCap)
            return line

        waves = ((3.4, clamp(level / 0.04)), (7.0, clamp((level - 0.45) / 0.12)))
        for radius, strength in waves:
            if strength > 0.01:
                p.setPen(pen(strength))
                arc = QRectF(12.6 - radius, 12 - radius, 2 * radius, 2 * radius)
                p.drawArc(arc, -48 * 16, 96 * 16)
        muted = 1.0 - clamp(level / 0.04)
        if muted > 0.01:
            p.setPen(pen(muted))
            p.drawLine(QPointF(15.6, 9.6), QPointF(20.4, 14.4))
            p.drawLine(QPointF(20.4, 9.6), QPointF(15.6, 14.4))
        p.restore()

    @staticmethod
    def _knob(p: QPainter, bar: QRectF, fraction: float, alpha: float) -> None:
        if alpha > 0.01:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_with_alpha(WHITE, alpha))
            p.drawEllipse(QPointF(bar.left() + bar.width() * fraction, bar.center().y()), 5.0, 5.0)

    @staticmethod
    def _bar(p: QPainter, rect: QRectF, fraction: float, fill: QColor, alpha: float) -> None:
        radius = rect.height() / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_with_alpha(WHITE, alpha * 0.14))
        p.drawRoundedRect(rect, radius, radius)
        if fraction > 0.0:
            p.setBrush(fill)
            p.drawRoundedRect(
                QRectF(rect.left(), rect.top(), max(rect.width() * fraction, rect.height()), rect.height()),
                radius,
                radius,
            )
