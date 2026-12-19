from datetime import UTC, datetime, timedelta

import pytest

from lonesome.media.model import (
    EMPTY,
    MAX_PLAUSIBLE_AGE_S,
    PlaybackSnapshot,
    Track,
    anchored_position,
    duration_seconds,
    snapshots_equivalent,
    timeline_age,
)

TRACK = Track(title="Song", artist="Artist", album="Album", duration=200.0)


def snap(position=50.0, at=1000.0, playing=True, track=TRACK, **flags) -> PlaybackSnapshot:
    return PlaybackSnapshot(
        track=track,
        is_playing=playing,
        position=position,
        position_at=at,
        can_seek=flags.get("can_seek", True),
        can_next=flags.get("can_next", True),
        can_previous=flags.get("can_previous", True),
    )


class TestPositionNow:
    def test_advances_while_playing(self):
        assert snap().position_now(1003.5) == pytest.approx(53.5)

    def test_frozen_while_paused(self):
        assert snap(playing=False).position_now(1500.0) == 50.0

    def test_clamped_to_duration(self):
        assert snap(position=199.0).position_now(1100.0) == 200.0

    def test_unknown_duration_is_not_capped(self):
        unknown = Track("t", "a", "b", duration=0.0)
        assert snap(track=unknown).position_now(1100.0) == pytest.approx(150.0)

    def test_clock_going_backwards_never_rewinds_below_anchor(self):
        assert snap().position_now(990.0) == 50.0

    def test_empty_snapshot(self):
        assert EMPTY.position_now(123.0) == 0.0

    def test_default_now_uses_monotonic_clock(self):
        assert 0.0 <= snap(position=0.0, at=0.0).position_now() <= 200.0


class TestTimelineAge:
    NOW = datetime(2026, 12, 19, 12, 0, 0, tzinfo=UTC)

    def test_normal_age(self):
        assert timeline_age(self.NOW - timedelta(seconds=3.5), self.NOW) == pytest.approx(3.5)

    def test_missing_stamp(self):
        assert timeline_age(None, self.NOW) == 0.0

    def test_future_stamp_is_clock_skew(self):
        assert timeline_age(self.NOW + timedelta(seconds=30), self.NOW) == 0.0

    def test_unset_windows_stamp(self):
        assert timeline_age(datetime(1601, 1, 1, tzinfo=UTC), self.NOW) == 0.0

    def test_absurdly_old(self):
        assert timeline_age(self.NOW - timedelta(seconds=MAX_PLAUSIBLE_AGE_S + 1), self.NOW) == 0.0

    def test_naive_datetime_is_treated_as_utc(self):
        naive = datetime(2026, 12, 19, 11, 59, 58)
        assert timeline_age(naive, self.NOW) == pytest.approx(2.0)

    def test_default_now(self):
        assert timeline_age(datetime.now(UTC) - timedelta(seconds=2)) == pytest.approx(2.0, abs=0.5)


class TestAnchoredPosition:
    def test_playing_folds_in_age(self):
        assert anchored_position(80.0, 4.0, True, 1.0, 230.0) == pytest.approx(84.0)

    def test_paused_ignores_age(self):
        assert anchored_position(80.0, 4.0, False, 1.0, 230.0) == 80.0

    def test_rate_scales_age(self):
        assert anchored_position(10.0, 4.0, True, 1.5, 0.0) == pytest.approx(16.0)

    def test_zero_rate_falls_back_to_realtime(self):
        assert anchored_position(10.0, 4.0, True, 0.0, 0.0) == pytest.approx(14.0)

    def test_clamped_to_duration_and_zero(self):
        assert anchored_position(229.0, 10.0, True, 1.0, 230.0) == 230.0
        assert anchored_position(-3.0, 0.0, True, 1.0, 230.0) == 0.0


def test_duration_seconds():
    assert duration_seconds(0.0, 229.276) == pytest.approx(229.276)
    assert duration_seconds(10.0, 70.0) == 60.0
    assert duration_seconds(0.0, 0.0) == 0.0
    assert duration_seconds(5.0, 1.0) == 0.0


def test_track_key_ignores_duration():
    assert TRACK.key == Track("Song", "Artist", "Album", 999.0).key
    assert TRACK.key != Track("Song", "Artist", "Other", 200.0).key


class TestSnapshotsEquivalent:
    def test_small_reanchor_drift_is_not_news(self):
        old = snap(position=50.0, at=1000.0)
        new = snap(position=54.3, at=1004.0)  # extrapolation said 54.0
        assert snapshots_equivalent(old, new)

    def test_seek_is_news(self):
        assert not snapshots_equivalent(snap(), snap(position=120.0, at=1004.0))

    def test_pause_is_news(self):
        assert not snapshots_equivalent(snap(), snap(position=54.0, at=1004.0, playing=False))

    def test_track_change_is_news(self):
        other = Track("Other", "Artist", "Album", 200.0)
        assert not snapshots_equivalent(snap(), snap(track=other))

    def test_capability_change_is_news(self):
        assert not snapshots_equivalent(snap(), snap(can_next=False))

    def test_paused_position_change_is_news(self):
        assert not snapshots_equivalent(snap(playing=False), snap(playing=False, position=70.0, at=1010.0))

    def test_empty_is_equivalent_to_empty(self):
        assert snapshots_equivalent(EMPTY, EMPTY)
