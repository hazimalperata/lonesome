"""Manual probe for the media layer. Read-only: it never sends a control request or changes the volume.

.venv\\Scripts\\python.exe scripts\\probe_media.py [seconds] [spotify|any]
"""

from __future__ import annotations

import sys
import threading
import time

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Slot

from lonesome.media.model import PlaybackSnapshot
from lonesome.media.service import MediaService
from lonesome.media.volume import AppVolume


class Probe(QObject):
    """A QObject receiver, so cross-thread signals are delivered queued on this (the main) thread."""

    def __init__(self) -> None:
        super().__init__()
        self.t0 = time.monotonic()

    def _stamp(self) -> str:
        on_main = threading.current_thread() is threading.main_thread()
        return f"[{time.monotonic() - self.t0:5.1f}s {'main' if on_main else 'OTHER-THREAD'}]"

    @Slot(object)
    def on_snapshot(self, snap: PlaybackSnapshot) -> None:
        if snap.track is None:
            print(self._stamp(), "snapshot: no session")
            return
        t = snap.track
        print(
            self._stamp(),
            f"snapshot: {t.artist!r} - {t.title!r} [{t.album!r}] dur={t.duration:.1f}"
            f" playing={snap.is_playing} pos_now={snap.position_now():.1f}"
            f" seek={snap.can_seek} next={snap.can_next} prev={snap.can_previous}",
        )

    @Slot(object)
    def on_cover(self, data: bytes | None) -> None:
        size = "None" if data is None else f"{len(data)} bytes, magic={data[:4]!r}"
        print(self._stamp(), "cover:", size)


def main() -> int:
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 12.0
    source = sys.argv[2] if len(sys.argv) > 2 else "spotify"

    app = QCoreApplication(sys.argv)
    probe = Probe()
    service = MediaService(source)
    service.snapshot_changed.connect(probe.on_snapshot)
    service.cover_changed.connect(probe.on_cover)
    service.start()

    volume = AppVolume()

    def read_volume() -> None:
        started = time.perf_counter()
        current = volume.get()
        level = volume.peak()
        elapsed_ms = (time.perf_counter() - started) * 1000
        print(
            probe._stamp(),
            f"volume.get()={current} volume.peak()={level:.3f} ({elapsed_ms:.1f} ms incl. lookup)",
        )
        started = time.perf_counter()
        for _ in range(100):
            volume.peak()
        print(probe._stamp(), f"cached peak(): {(time.perf_counter() - started) * 10:.3f} ms/call")

    QTimer.singleShot(1500, read_volume)
    QTimer.singleShot(int(seconds * 1000), app.quit)
    app.exec()

    started = time.perf_counter()
    service.stop()
    service.stop()  # must be safe twice
    print(
        f"stopped in {(time.perf_counter() - started) * 1000:.0f} ms; threads left:",
        [t.name for t in threading.enumerate()],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
