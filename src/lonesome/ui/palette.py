"""Cover-art colour extraction.

Pure QtGui value types only (``QImage``, ``QColor``): no ``QApplication`` is needed at import or call time,
so this stays unit-testable and cheap to call from any thread.
"""

from __future__ import annotations

import colorsys
import math
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage


@dataclass(frozen=True)
class Palette:
    primary: QColor  # most dominant vivid colour
    secondary: QColor  # a second colour, clearly apart in hue
    base: QColor  # very dark tone of the primary hue


# Used for greyscale, empty and unreadable covers.
FALLBACK = Palette(
    primary=QColor(74, 222, 128),
    secondary=QColor(96, 165, 250),
    base=QColor(10, 36, 22),
)

_SIZE = 32
_HUE_BINS = 12  # 30 degrees each
_MIN_VALUE = 0.10  # below this a pixel is near-black and carries no colour information
_MIN_SATURATION = 0.18  # below this it is grey or white
_MIN_COVERAGE = 0.02  # fewer usable pixels than this share of the image means "effectively greyscale"
_MIN_SECONDARY_WEIGHT = 0.15  # a second hue must hold at least this share of the primary's weight
_MIN_HUE_GAP = 40.0  # degrees
_DERIVED_HUE_SHIFT = 45.0  # degrees; a little over the gap so rounding never closes it
_MIN_CONTRAST = 4.5  # against the pure black widget body (WCAG AA for normal text)


def extract_palette(image: QImage) -> Palette:
    """Derive a three-colour palette from a cover image. Deterministic; never raises."""
    try:
        return _extract(image)
    except Exception:  # a broken cover must never take the widget down
        return FALLBACK


def _extract(image: QImage) -> Palette:
    if image.isNull() or image.width() == 0 or image.height() == 0:
        return FALLBACK

    small = image.scaled(
        _SIZE, _SIZE, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
    ).convertToFormat(QImage.Format.Format_ARGB32)

    # Per hue bin: total weight, weighted hue vector (circular mean), weighted saturation and value.
    weight = [0.0] * _HUE_BINS
    hue_x = [0.0] * _HUE_BINS
    hue_y = [0.0] * _HUE_BINS
    sat_sum = [0.0] * _HUE_BINS
    val_sum = [0.0] * _HUE_BINS
    usable = 0

    for y in range(small.height()):
        for x in range(small.width()):
            argb = small.pixel(x, y)
            if (argb >> 24) & 0xFF < 128:
                continue
            h, s, v = colorsys.rgb_to_hsv(
                ((argb >> 16) & 0xFF) / 255.0, ((argb >> 8) & 0xFF) / 255.0, (argb & 0xFF) / 255.0
            )
            if v < _MIN_VALUE or s < _MIN_SATURATION:
                continue
            usable += 1
            # Squared saturation lets a vivid minority beat a dull majority.
            w = s * s * (0.3 + v)
            b = int(h * _HUE_BINS) % _HUE_BINS
            angle = h * 2.0 * math.pi
            weight[b] += w
            hue_x[b] += w * math.cos(angle)
            hue_y[b] += w * math.sin(angle)
            sat_sum[b] += w * s
            val_sum[b] += w * v

    if usable < _MIN_COVERAGE * _SIZE * _SIZE:
        return FALLBACK

    def bin_hsv(b: int) -> tuple[float, float, float]:
        hue = (math.atan2(hue_y[b], hue_x[b]) / (2.0 * math.pi)) % 1.0
        return hue * 360.0, sat_sum[b] / weight[b], val_sum[b] / weight[b]

    # Ties resolve to the lowest bin index, which keeps the result deterministic.
    best = max(range(_HUE_BINS), key=lambda b: (weight[b], -b))
    p_hue, p_sat, p_val = bin_hsv(best)

    second: tuple[float, float, float] | None = None
    second_weight = 0.0
    for b in range(_HUE_BINS):
        if weight[b] <= 0.0 or weight[b] < _MIN_SECONDARY_WEIGHT * weight[best]:
            continue
        hsv = bin_hsv(b)
        if _hue_distance(hsv[0], p_hue) >= _MIN_HUE_GAP and weight[b] > second_weight:
            second, second_weight = hsv, weight[b]

    if second is None:
        # The cover has one hue only: derive a companion instead of repeating the primary.
        s_hue, s_sat, s_val = (p_hue + _DERIVED_HUE_SHIFT) % 360.0, p_sat, p_val
    else:
        s_hue, s_sat, s_val = second

    primary = _visible_on_black(p_hue, p_sat, p_val)
    secondary = _visible_on_black(s_hue, s_sat, s_val)
    base = _from_hsv(p_hue, 0.65, 0.14)
    return Palette(primary=primary, secondary=secondary, base=base)


def _hue_distance(a: float, b: float) -> float:
    d = abs(a - b) % 360.0
    return min(d, 360.0 - d)


def _from_hsv(hue: float, sat: float, val: float) -> QColor:
    r, g, b = colorsys.hsv_to_rgb((hue % 360.0) / 360.0, min(max(sat, 0.0), 1.0), min(max(val, 0.0), 1.0))
    return QColor(round(r * 255), round(g * 255), round(b * 255))


def contrast_on_black(color: QColor) -> float:
    """WCAG 2.x contrast ratio of ``color`` against pure black."""

    def lin(c: int) -> float:
        c01 = c / 255.0
        return c01 / 12.92 if c01 <= 0.04045 else ((c01 + 0.055) / 1.055) ** 2.4

    lum = 0.2126 * lin(color.red()) + 0.7152 * lin(color.green()) + 0.0722 * lin(color.blue())
    return (lum + 0.05) / 0.05


def _visible_on_black(hue: float, sat: float, val: float) -> QColor:
    """Lift a colour until it reads clearly on the black widget body, keeping its hue.

    Dark colours are brightened first; saturated deep blues and reds cannot reach the contrast target by
    brightness alone, so saturation is then eased off (towards white) in small steps.
    """
    sat = max(sat, 0.5)
    val = max(val, 0.80)
    color = _from_hsv(hue, sat, val)
    while contrast_on_black(color) < _MIN_CONTRAST and sat > 0.2:
        sat -= 0.02
        color = _from_hsv(hue, sat, val)
    return color
