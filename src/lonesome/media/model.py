"""Plain data types and pure helpers for the media layer.

No Qt and no WinRT in here, so everything is unit-testable and safe to import from any thread.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime

# A timeline that was last updated further back than this while "playing" is not trustworthy as an
# extrapolation base (Windows reports 1601-01-01 or similar when the app never filled the field).
MAX_PLAUSIBLE_AGE_S = 6 * 3600.0

# Spotify only refreshes its position about every 4.5 s, so two readings of the same playback differ by
# rounding and by the app's own lag. Anything below this is not worth re-notifying the UI about.
POSITION_TOLERANCE_S = 1.0


@dataclass(frozen=True)
class Track:
    title: str
    artist: str
    album: str
    duration: float  # seconds; 0.0 when unknown

    @property
    def key(self) -> tuple[str, str, str]:
        """Identity used to decide when the cover has to be re-read. Duration is deliberately excluded."""
        return (self.title, self.artist, self.album)


@dataclass(frozen=True)
class PlaybackSnapshot:
    track: Track | None  # None: no media session
    is_playing: bool
    position: float  # seconds, the value at `position_at`
    position_at: float  # time.monotonic() value
    can_seek: bool
    can_next: bool
    can_previous: bool

    def position_now(self, now: float | None = None) -> float:
        """Position extrapolated to `now`, so a 60 Hz painter can read it without asking the source."""
        if not self.is_playing:
            return self.position
        if now is None:
            now = time.monotonic()
        value = self.position + max(0.0, now - self.position_at)
        duration = self.track.duration if self.track is not None else 0.0
        if duration > 0.0:
            value = min(value, duration)
        return max(0.0, value)


EMPTY = PlaybackSnapshot(
    track=None,
    is_playing=False,
    position=0.0,
    position_at=0.0,
    can_seek=False,
    can_next=False,
    can_previous=False,
)


def timeline_age(last_updated: datetime | None, now_utc: datetime | None = None) -> float:
    """Seconds since the timeline was stamped, or 0.0 when the stamp cannot be trusted.

    Guards against a missing stamp, a naive datetime, a stamp in the future (clock skew between the app
    and us) and an absurdly old one. Returning 0.0 means "treat the reported position as fresh".
    """
    if last_updated is None:
        return 0.0
    if now_utc is None:
        now_utc = datetime.now(UTC)
    try:
        if last_updated.tzinfo is None:
            last_updated = last_updated.replace(tzinfo=UTC)
        if last_updated.year < 2000:
            return 0.0
        age = (now_utc - last_updated).total_seconds()
    except (OverflowError, ValueError, TypeError):
        return 0.0
    if age < 0.0 or age > MAX_PLAUSIBLE_AGE_S:
        return 0.0
    return age


def anchored_position(
    position: float,
    age: float,
    is_playing: bool,
    rate: float,
    duration: float,
) -> float:
    """Position as of "now" given a reading that is `age` seconds old.

    The snapshot is anchored at the moment of the read, so the stale part of the reading is folded in
    here once instead of being left for `position_now` (which only knows the snapshot's own anchor).
    """
    if is_playing and age > 0.0:
        position += age * (rate if rate > 0.0 else 1.0)
    if duration > 0.0:
        position = min(position, duration)
    return max(0.0, position)


def duration_seconds(start: float, end: float) -> float:
    """Track length from the timeline's start/end, 0.0 when the source did not fill them in."""
    span = end - start
    return span if span > 0.0 else 0.0


def snapshots_equivalent(
    old: PlaybackSnapshot,
    new: PlaybackSnapshot,
    tolerance: float = POSITION_TOLERANCE_S,
) -> bool:
    """True when `new` tells the UI nothing that `old`, extrapolated, would not already show.

    A re-anchor with a few hundred ms of drift is not news; a seek, a pause or a track change is.
    """
    if (
        old.track != new.track
        or old.is_playing != new.is_playing
        or old.can_seek != new.can_seek
        or old.can_next != new.can_next
        or old.can_previous != new.can_previous
    ):
        return False
    return abs(old.position_now(new.position_at) - new.position) <= tolerance
