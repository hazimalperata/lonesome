"""Write the app icon (the same drawing the tray uses) as an .ico for shortcuts and builds.

Usage: python scripts/render_icon.py [OUTPUT.ico]
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtGui import QGuiApplication  # noqa: E402

from lonesome.ui.tray import icon_pixmap  # noqa: E402


def main() -> int:
    _app = QGuiApplication([])
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "src" / "lonesome" / "assets" / "icon.ico"
    if not icon_pixmap(256).save(str(target), "ICO"):
        print(f"could not write {target}", file=sys.stderr)
        return 1
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
