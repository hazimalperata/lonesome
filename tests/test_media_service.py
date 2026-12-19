"""Service tests that never touch the real media session (no start())."""

import pytest

from lonesome.media.model import EMPTY, PlaybackSnapshot, Track
from lonesome.media.service import MediaService, _Worker

TRACK = Track("Song", "Artist", "Album", 200.0)


def snapshot(position=10.0, at=100.0, playing=True) -> PlaybackSnapshot:
    return PlaybackSnapshot(TRACK, playing, position, at, True, True, True)


def test_invalid_source_is_rejected():
    with pytest.raises(ValueError):
        MediaService("radio")
    service = MediaService("any")
    with pytest.raises(ValueError):
        service.set_source("radio")


def test_stop_is_safe_without_start_and_twice():
    service = MediaService()
    service.stop()
    service.stop()


def test_controls_before_start_are_ignored():
    service = MediaService()
    service.play_pause()
    service.next()
    service.previous()
    service.seek(30.0)


class TestWorkerPublishing:
    def make(self):
        snaps, covers = [], []
        return _Worker("spotify", snaps.append, covers.append), snaps, covers

    def test_first_snapshot_is_emitted_then_deduplicated(self):
        worker, snaps, _ = self.make()
        worker._publish(snapshot(10.0, 100.0))
        worker._publish(snapshot(13.2, 103.0))  # extrapolation said 13.0
        assert len(snaps) == 1

    def test_seek_is_emitted(self):
        worker, snaps, _ = self.make()
        worker._publish(snapshot(10.0, 100.0))
        worker._publish(snapshot(90.0, 103.0))
        assert len(snaps) == 2

    def test_no_session_emits_empty_and_cover_none_once(self):
        worker, snaps, covers = self.make()
        worker._publish_none()
        worker._publish_none()
        assert snaps == [EMPTY]
        assert covers == [None]

    def test_cover_only_emitted_when_it_changes(self):
        worker, _, covers = self.make()
        worker._send_cover(b"a")
        worker._send_cover(b"a")
        worker._send_cover(b"b")
        worker._send_cover(None)
        worker._send_cover(None)
        assert covers == [b"a", b"b", None]

    def test_losing_the_session_clears_the_cover(self):
        worker, _, covers = self.make()
        worker._publish(snapshot())
        worker._send_cover(b"a")
        worker._publish_none()
        assert covers == [b"a", None]
