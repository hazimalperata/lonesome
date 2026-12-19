"""Persistent user settings stored as JSON under ``%APPDATA%\\<APP_ID>``."""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

from lonesome import APP_ID

_FORMS = ("pill", "open")
_REDUCE_MOTION = ("system", "on", "off")
_SOURCES = ("spotify", "any")


@dataclass
class Settings:
    x: int | None = None  # anchor of the body; None means top centre on first run
    y: int | None = None
    form: str = "pill"  # "pill" | "open"
    always_on_top: bool = True
    hover_delay_ms: int = 100
    reduce_motion: str = "system"  # "system" | "on" | "off"
    source: str = "spotify"  # "spotify" | "any"
    autostart: bool = False


def _is_int(value: Any) -> bool:
    # bool is a subclass of int, but `true` is not a valid coordinate or delay.
    return isinstance(value, int) and not isinstance(value, bool)


# One validator per field. A key without a validator would silently accept anything, so the test suite
# checks that every Settings field has an entry here.
_VALIDATORS = {
    "x": lambda v: v is None or _is_int(v),
    "y": lambda v: v is None or _is_int(v),
    "form": lambda v: v in _FORMS,
    "always_on_top": lambda v: isinstance(v, bool),
    "hover_delay_ms": lambda v: _is_int(v) and 0 <= v <= 5000,
    "reduce_motion": lambda v: v in _REDUCE_MOTION,
    "source": lambda v: v in _SOURCES,
    "autostart": lambda v: isinstance(v, bool),
}


def config_path() -> Path:
    appdata = os.environ.get("APPDATA")
    base = Path(appdata) if appdata else Path.home() / ".config"
    return base / APP_ID / "config.json"


def load(path: Path | None = None) -> Settings:
    """Read settings; any problem yields defaults for the affected keys. Never raises."""
    settings = Settings()
    try:
        raw = json.loads((path or config_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):  # missing, unreadable, or not valid JSON / UTF-8
        return settings
    if not isinstance(raw, dict):
        return settings
    for field in fields(Settings):
        if field.name in raw and _VALIDATORS[field.name](raw[field.name]):
            setattr(settings, field.name, raw[field.name])
    return settings


def save(settings: Settings, path: Path | None = None) -> None:
    """Write settings atomically: a crash mid-write must never leave a truncated config behind."""
    target = path or config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    # The temp file lives in the target directory so os.replace stays on one volume (and is atomic).
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=target.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(asdict(settings), handle, indent=2)
            handle.write("\n")
        os.replace(tmp_name, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise
