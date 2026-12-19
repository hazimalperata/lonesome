"""Write the changelog section of one version to a file, for the release page.

Usage: python scripts/release_notes.py v0.1.0 notes.md

Fails when the tag, the package version and the changelog do not agree.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def section(changelog: str, version: str) -> str:
    match = re.search(
        rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|^\[Unreleased\]:|\Z)", changelog, re.M | re.S
    )
    return match[1].strip() if match else ""


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    version = sys.argv[1].removeprefix("v")
    source = (ROOT / "src" / "lonesome" / "__init__.py").read_text(encoding="utf-8")
    if f'__version__ = "{version}"' not in source:
        print(f"the tag says {version}, but src/lonesome/__init__.py does not", file=sys.stderr)
        return 1
    notes = section((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), version)
    if not notes:
        print(f"CHANGELOG.md has no section for {version}", file=sys.stderr)
        return 1
    Path(sys.argv[2]).write_text(notes + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
