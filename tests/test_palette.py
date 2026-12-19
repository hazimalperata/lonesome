import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtGui import QColor, QImage

from lonesome.ui.palette import FALLBACK, Palette, contrast_on_black, extract_palette

SRC = Path(__file__).resolve().parents[1] / "src"


def solid(color: QColor, size: int = 64) -> QImage:
    image = QImage(size, size, QImage.Format.Format_RGB32)
    image.fill(color)
    return image


def split(left: QColor, right: QColor, left_share: float = 0.5, size: int = 64) -> QImage:
    image = QImage(size, size, QImage.Format.Format_RGB32)
    cut = int(size * left_share)
    for x in range(size):
        for y in range(size):
            image.setPixelColor(x, y, left if x < cut else right)
    return image


def hue(color: QColor) -> float:
    return color.hsvHueF() * 360.0


def hue_distance(a: float, b: float) -> float:
    d = abs(a - b) % 360.0
    return min(d, 360.0 - d)


def assert_visible(palette: Palette) -> None:
    assert contrast_on_black(palette.primary) >= 4.5
    assert contrast_on_black(palette.secondary) >= 4.5


def test_no_application_needed():
    # QGuiApplication must not exist in this process for the check to mean anything, so run it fresh.
    code = (
        "from PySide6.QtGui import QGuiApplication, QImage, QColor\n"
        "assert QGuiApplication.instance() is None\n"
        "from lonesome.ui.palette import extract_palette, FALLBACK\n"
        "img = QImage(8, 8, QImage.Format.Format_RGB32); img.fill(QColor(200, 30, 30))\n"
        "p = extract_palette(img)\n"
        "assert p != FALLBACK\n"
        "assert QGuiApplication.instance() is None\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, "PYTHONPATH": str(SRC)},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_solid_red_keeps_red_hue():
    p = extract_palette(solid(QColor(200, 30, 30)))
    assert hue_distance(hue(p.primary), 0) < 12
    assert_visible(p)


def test_solid_green_keeps_green_hue():
    p = extract_palette(solid(QColor(30, 180, 60)))
    assert hue_distance(hue(p.primary), 133) < 12
    assert_visible(p)


def test_secondary_differs_from_primary_on_single_hue_cover():
    p = extract_palette(solid(QColor(30, 180, 60)))
    assert hue_distance(hue(p.primary), hue(p.secondary)) >= 40
    assert_visible(p)


def test_two_colour_cover_uses_both_hues():
    p = extract_palette(split(QColor(220, 30, 30), QColor(30, 60, 220)))
    hues = sorted([hue(p.primary), hue(p.secondary)])
    families = [min(hue_distance(h, 0), 99) < 20 or hue_distance(h, 230) < 20 for h in hues]
    assert all(families)
    assert hue_distance(hue(p.primary), hue(p.secondary)) > 100
    assert_visible(p)


def test_vivid_minority_beats_dull_majority():
    dull = QColor(120, 105, 95)  # low saturation brown-grey, 80 percent of the cover
    vivid = QColor(240, 20, 130)  # magenta, 20 percent
    p = extract_palette(split(dull, vivid, left_share=0.8))
    assert hue_distance(hue(p.primary), hue(vivid)) < 15


def test_dark_saturated_cover_is_lifted_and_keeps_hue():
    p = extract_palette(solid(QColor(10, 10, 60)))
    assert p != FALLBACK
    assert hue_distance(hue(p.primary), 240) < 12
    assert_visible(p)
    assert p.primary.valueF() > 0.7


def test_deep_pure_blue_reaches_contrast():
    p = extract_palette(solid(QColor(0, 0, 255)))
    assert hue_distance(hue(p.primary), 240) < 12
    assert_visible(p)


def test_base_is_very_dark_with_primary_hue():
    p = extract_palette(solid(QColor(200, 30, 30)))
    assert p.base.valueF() < 0.2
    assert hue_distance(hue(p.base), hue(p.primary)) < 12


def test_greyscale_returns_fallback():
    image = QImage(32, 32, QImage.Format.Format_RGB32)
    for x in range(32):
        for y in range(32):
            v = (x * 8) % 256
            image.setPixelColor(x, y, QColor(v, v, v))
    assert extract_palette(image) == FALLBACK


def test_black_and_white_return_fallback():
    assert extract_palette(solid(QColor(0, 0, 0))) == FALLBACK
    assert extract_palette(solid(QColor(255, 255, 255))) == FALLBACK


def test_null_image_returns_fallback():
    assert extract_palette(QImage()) == FALLBACK


def test_deterministic():
    image = split(QColor(220, 90, 30), QColor(30, 200, 180), 0.5)
    assert extract_palette(image) == extract_palette(image)


def test_fallback_is_visible_and_distinct():
    assert_visible(FALLBACK)
    assert hue_distance(hue(FALLBACK.primary), hue(FALLBACK.secondary)) >= 40
