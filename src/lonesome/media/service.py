"""MediaService: watches the Windows media session (SMTC) and reports it as Qt signals.

All WinRT work happens on one dedicated worker thread that owns an asyncio loop; the GUI thread never
touches WinRT. Events only *wake* the worker (they fire on WinRT thread-pool threads and cannot be
coroutines); the worker then re-reads everything in one place, so there is a single owner of state and
no locking beyond the hand-off.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any

from PySide6.QtCore import QObject, Signal

from lonesome.media.model import (
    EMPTY,
    PlaybackSnapshot,
    Track,
    anchored_position,
    duration_seconds,
    snapshots_equivalent,
    timeline_age,
)

log = logging.getLogger(__name__)

SOURCES = ("spotify", "any")

# Safety net only; the three session events plus the two manager events normally drive every update.
POLL_INTERVAL_S = 5.0
# Event bursts (a track change fires several events within a few ms) collapse into one refresh.
DEBOUNCE_S = 0.05
# Spotify can publish new metadata before the new thumbnail is readable, in which case it hands back the
# previous (unchanged) image or nothing. Retry at these offsets (seconds after the track change).
COVER_RETRY_DELAYS_S = (0.0, 0.4, 1.0, 2.0)
# A session that has no art (local file, ad) is re-checked this rarely, not on every poll.
COVER_RECHECK_S = 15.0
MAX_COVER_BYTES = 16 * 1024 * 1024
# No single WinRT call is allowed to wedge the worker (and with it stop()).
CALL_TIMEOUT_S = 5.0
STOP_JOIN_TIMEOUT_S = 2.0

_TICKS_PER_SECOND = 10_000_000  # WinRT TimeSpan unit, used by the seek request

_UNSET: Any = object()  # "nothing emitted yet", distinct from an emitted None


async def _await_winrt(operation: Awaitable[Any], timeout: float = CALL_TIMEOUT_S) -> Any:
    # WinRT async operations are awaitable but are not coroutines, so asyncio.wait_for/create_task
    # reject them directly; wrapping in a real coroutine makes the timeout and cancellation work.
    async def _run() -> Any:
        return await operation

    return await asyncio.wait_for(_run(), timeout)


class _Worker:
    """Owns the asyncio loop, the WinRT objects and all event subscriptions. Runs on its own thread."""

    def __init__(
        self,
        source: str,
        emit_snapshot: Callable[[PlaybackSnapshot], None],
        emit_cover: Callable[[bytes | None], None],
    ) -> None:
        self._source = source
        self._applied_source = source
        self._emit_snapshot = emit_snapshot
        self._emit_cover = emit_cover

        self._loop: asyncio.AbstractEventLoop | None = None
        self._main_task: asyncio.Task[None] | None = None
        self._wake: asyncio.Event | None = None
        self._stopping = threading.Event()
        self._tasks: set[asyncio.Task[Any]] = set()

        # Everything below is touched only from the worker thread.
        self._manager: Any = None
        self._manager_tokens: list[tuple[str, Any]] = []
        self._session: Any = None
        self._session_tokens: list[tuple[str, Any]] = []
        self._timeline_start = 0.0
        self._last: PlaybackSnapshot | None = None
        self._cover_key: tuple[str, str, str] | None = None
        self._cover_sent: Any = _UNSET
        self._cover_task: asyncio.Task[None] | None = None
        self._cover_last_try = 0.0

    # ----- called from any thread -------------------------------------------------------------------

    @property
    def stopping(self) -> bool:
        return self._stopping.is_set()

    def set_source(self, source: str) -> None:
        self._source = source
        self.poke()

    def poke(self) -> None:
        """Ask the worker to re-read the session. Safe from any thread, including WinRT's pool."""
        loop, wake = self._loop, self._wake
        if loop is None or wake is None:
            return
        with contextlib.suppress(RuntimeError):  # loop already closed during shutdown
            loop.call_soon_threadsafe(wake.set)

    def request_stop(self) -> None:
        self._stopping.set()
        loop, task = self._loop, self._main_task
        if loop is None or task is None:
            return  # run() checks the flag before it starts waiting
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(task.cancel)

    def submit(self, factory: Callable[[], Coroutine[Any, Any, None]]) -> None:
        """Run a control request on the worker loop without blocking the caller."""
        loop = self._loop
        if loop is None or self._stopping.is_set():
            return
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(self._spawn, factory)

    # ----- worker thread ----------------------------------------------------------------------------

    def run(self) -> None:
        try:
            asyncio.run(self._main())
        except asyncio.CancelledError:
            pass
        except Exception:
            log.exception("media worker crashed")

    async def _main(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._wake = asyncio.Event()
        self._main_task = asyncio.current_task()
        try:
            while not self._stopping.is_set():
                try:
                    await self._refresh()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception("media refresh failed")
                    self._detach_session()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._wake.wait(), POLL_INTERVAL_S)
                await asyncio.sleep(DEBOUNCE_S)
                self._wake.clear()
        finally:
            self._shutdown()

    def _shutdown(self) -> None:
        # Synchronous on purpose: this runs while the task is being cancelled, so it must not await.
        if self._cover_task is not None:
            self._cover_task.cancel()
        self._detach_session()
        manager = self._manager
        self._manager = None
        if manager is not None:
            for name, token in self._manager_tokens:
                try:
                    getattr(manager, "remove_" + name)(token)
                except Exception:
                    log.debug("could not remove manager handler %s", name, exc_info=True)
        self._manager_tokens = []

    def _spawn(self, factory: Callable[[], Coroutine[Any, Any, None]]) -> None:
        assert self._loop is not None
        task = self._loop.create_task(factory())
        self._tasks.add(task)
        task.add_done_callback(self._task_done)

    def _task_done(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.warning("media control request failed: %r", task.exception())

    # ----- manager / session wiring -----------------------------------------------------------------

    async def _ensure_manager(self) -> Any:
        if self._manager is not None:
            return self._manager
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager

        manager = await _await_winrt(GlobalSystemMediaTransportControlsSessionManager.request_async())
        tokens = []
        for name in ("current_session_changed", "sessions_changed"):
            tokens.append((name, getattr(manager, "add_" + name)(self._on_event)))
        self._manager_tokens = tokens
        self._manager = manager
        return manager

    def _on_event(self, sender: Any, args: Any) -> None:
        # Runs on a WinRT pool thread. Do nothing but hand off.
        self.poke()

    def _select(self, manager: Any) -> Any:
        if self._source == "any":
            return manager.get_current_session()
        for session in manager.get_sessions():  # plain loop: comprehensions over WinRT collections crashed
            try:
                app_id = session.source_app_user_model_id or ""
            except Exception:
                continue
            if "spotify" in app_id.lower():
                return session
        return None

    def _attach_session(self, session: Any) -> None:
        self._detach_session()
        tokens = []
        try:
            for name in ("media_properties_changed", "playback_info_changed", "timeline_properties_changed"):
                tokens.append((name, getattr(session, "add_" + name)(self._on_event)))
        except Exception:
            # Half-subscribed is worse than not at all: undo and let the next refresh retry.
            for name, token in tokens:
                with contextlib.suppress(Exception):
                    getattr(session, "remove_" + name)(token)
            raise
        self._session = session
        self._session_tokens = tokens

    def _detach_session(self) -> None:
        session, tokens = self._session, self._session_tokens
        self._session = None
        self._session_tokens = []
        if session is None:
            return
        for name, token in tokens:
            try:
                getattr(session, "remove_" + name)(token)
            except Exception:
                log.debug("could not remove session handler %s", name, exc_info=True)

    # ----- reading ----------------------------------------------------------------------------------

    async def _refresh(self) -> None:
        try:
            manager = await self._ensure_manager()
        except (asyncio.CancelledError, KeyboardInterrupt):
            raise
        except Exception:
            log.warning("media session manager unavailable", exc_info=True)
            return

        if self._source != self._applied_source:
            self._applied_source = self._source
            self._detach_session()

        candidate = self._select(manager)
        if candidate is None:
            self._detach_session()
            self._publish_none()
            return

        # Equality is COM identity. It differs for a restarted app that reuses the same app id, which is
        # exactly the case where the old subscriptions are dead and must be replaced.
        if self._session is None or not _same_session(self._session, candidate):
            self._attach_session(candidate)
        session = self._session

        try:
            props = await _await_winrt(session.try_get_media_properties_async())
            timeline = session.get_timeline_properties()
            info = session.get_playback_info()
            snapshot = self._build_snapshot(props, timeline, info)
        except (asyncio.CancelledError, KeyboardInterrupt):
            raise
        except Exception:
            # Most likely the session vanished between selection and read; reselect next time.
            log.debug("reading the media session failed", exc_info=True)
            self._detach_session()
            return

        self._publish(snapshot)
        self._maybe_fetch_cover(session, snapshot.track)

    def _build_snapshot(self, props: Any, timeline: Any, info: Any) -> PlaybackSnapshot:
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionPlaybackStatus

        start = timeline.start_time.total_seconds()
        end = timeline.end_time.total_seconds()
        self._timeline_start = start
        duration = duration_seconds(start, end)
        playing = info.playback_status == GlobalSystemMediaTransportControlsSessionPlaybackStatus.PLAYING
        rate = info.playback_rate
        position = anchored_position(
            timeline.position.total_seconds() - start,
            timeline_age(timeline.last_updated_time),
            playing,
            rate if rate is not None else 1.0,
            duration,
        )
        controls = info.controls
        track = Track(
            title=props.title or "",
            artist=props.artist or "",
            album=props.album_title or "",
            duration=duration,
        )
        return PlaybackSnapshot(
            track=track,
            is_playing=playing,
            position=position,
            position_at=time.monotonic(),
            can_seek=bool(controls.is_playback_position_enabled),
            can_next=bool(controls.is_next_enabled),
            can_previous=bool(controls.is_previous_enabled),
        )

    def _publish(self, snapshot: PlaybackSnapshot) -> None:
        # Compare with what the UI already has, not with the latest read, so slow drift still gets
        # through once it exceeds the tolerance.
        if self._last is not None and snapshots_equivalent(self._last, snapshot):
            return
        self._last = snapshot
        self._emit_snapshot(snapshot)

    def _publish_none(self) -> None:
        if self._last is None or self._last != EMPTY:
            self._last = EMPTY
            self._emit_snapshot(EMPTY)
        if self._cover_task is not None:
            self._cover_task.cancel()
            self._cover_task = None
        self._cover_key = None
        self._send_cover(None)

    # ----- cover art --------------------------------------------------------------------------------

    def _send_cover(self, data: bytes | None) -> None:
        if self._cover_sent is not _UNSET and self._cover_sent == data:
            return
        self._cover_sent = data
        self._emit_cover(data)

    def _maybe_fetch_cover(self, session: Any, track: Track | None) -> None:
        if track is None:
            return
        running = self._cover_task is not None and not self._cover_task.done()
        if track.key != self._cover_key:
            self._cover_key = track.key
        elif (
            running
            or isinstance(self._cover_sent, bytes)
            or time.monotonic() - self._cover_last_try < COVER_RECHECK_S
        ):
            return
        if running and self._cover_task is not None:
            self._cover_task.cancel()
        self._cover_last_try = time.monotonic()
        assert self._loop is not None
        self._cover_task = self._loop.create_task(self._fetch_cover(session, track.key))

    async def _fetch_cover(self, session: Any, key: tuple[str, str, str]) -> None:
        previous = self._cover_sent if isinstance(self._cover_sent, bytes) else None
        data: bytes | None = None
        for delay in COVER_RETRY_DELAYS_S:
            if delay:
                await asyncio.sleep(delay)
            if self._cover_key != key:
                return  # superseded by a newer track
            try:
                data = await self._read_thumbnail(session)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.debug("thumbnail read failed", exc_info=True)
                data = None
            if data and data != previous:
                break
        if self._cover_key == key:
            # After the retries a missing or identical image is the honest answer (same album art on
            # consecutive tracks is normal); _send_cover drops it when nothing changed.
            self._send_cover(data)

    async def _read_thumbnail(self, session: Any) -> bytes | None:
        from winrt.windows.storage.streams import Buffer, InputStreamOptions

        props = await _await_winrt(session.try_get_media_properties_async())
        reference = props.thumbnail
        if reference is None:
            return None
        stream = await _await_winrt(reference.open_read_async())
        try:
            size = int(stream.size)
            if size <= 0 or size > MAX_COVER_BYTES:
                return None
            buffer = Buffer(size)
            await _await_winrt(stream.read_async(buffer, size, InputStreamOptions.NONE))
            return bytes(buffer) or None
        finally:
            with contextlib.suppress(Exception):
                stream.close()

    # ----- control requests (run on the worker loop) ------------------------------------------------

    async def _call_session(self, method: str, *args: Any) -> None:
        session = self._session
        if session is None:
            return
        try:
            await _await_winrt(getattr(session, method)(*args))
        except asyncio.CancelledError:
            raise
        except Exception:
            log.warning("%s failed", method, exc_info=True)
        self.poke()

    async def toggle_play_pause(self) -> None:
        await self._call_session("try_toggle_play_pause_async")

    async def skip_next(self) -> None:
        await self._call_session("try_skip_next_async")

    async def skip_previous(self) -> None:
        await self._call_session("try_skip_previous_async")

    async def seek(self, seconds: float) -> None:
        ticks = round((max(0.0, seconds) + self._timeline_start) * _TICKS_PER_SECOND)
        await self._call_session("try_change_playback_position_async", ticks)


def _same_session(a: Any, b: Any) -> bool:
    try:
        return bool(a == b)
    except Exception:
        return False


class MediaService(QObject):
    """Qt face of the media worker. Every method is non-blocking and safe to call from the GUI thread."""

    snapshot_changed = Signal(object)  # PlaybackSnapshot; reaches the GUI thread as a queued call
    cover_changed = Signal(object)  # bytes | None (raw image bytes); only when the cover changes

    def __init__(self, source: str = "spotify", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._source = self._check_source(source)
        self._worker: _Worker | None = None
        self._thread: threading.Thread | None = None

    @staticmethod
    def _check_source(source: str) -> str:
        if source not in SOURCES:
            raise ValueError(f"source must be one of {SOURCES}, got {source!r}")
        return source

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        worker = _Worker(
            self._source,
            lambda snapshot: self._emit(worker, self.snapshot_changed, snapshot),
            lambda data: self._emit(worker, self.cover_changed, data),
        )
        self._worker = worker
        self._thread = threading.Thread(target=worker.run, name="media-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        worker, thread = self._worker, self._thread
        self._worker = None
        self._thread = None
        if worker is None or thread is None:
            return
        worker.request_stop()
        if thread is not threading.current_thread():
            thread.join(STOP_JOIN_TIMEOUT_S)
            if thread.is_alive():
                log.warning("media worker did not stop within %.1f s", STOP_JOIN_TIMEOUT_S)

    def set_source(self, source: str) -> None:
        self._source = self._check_source(source)
        if self._worker is not None:
            self._worker.set_source(self._source)

    def play_pause(self) -> None:
        self._control(lambda w: w.toggle_play_pause())

    def next(self) -> None:
        self._control(lambda w: w.skip_next())

    def previous(self) -> None:
        self._control(lambda w: w.skip_previous())

    def seek(self, seconds: float) -> None:
        self._control(lambda w: w.seek(seconds))

    def _control(self, make: Callable[[_Worker], Coroutine[Any, Any, None]]) -> None:
        worker = self._worker
        if worker is not None:
            worker.submit(lambda: make(worker))

    @staticmethod
    def _emit(worker: _Worker, signal: Any, payload: Any) -> None:
        if worker.stopping:
            return  # a late read must not reach a UI that already asked us to stop
        with contextlib.suppress(RuntimeError):  # the QObject was deleted underneath the worker
            signal.emit(payload)
