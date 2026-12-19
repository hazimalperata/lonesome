"""AppVolume: per-application volume and output peak level through the Windows audio session API.

Meant to be called from the GUI thread, so it is cheap on the hot path (cached COM pointers) and never
raises: a missing or dying session just reads as "no session".
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

log = logging.getLogger(__name__)

# Enumerating all audio sessions costs ~10 ms. When the target app is not running that lookup would
# otherwise repeat on every call (peak() is polled at frame rate), so failed lookups are rate-limited.
LOOKUP_RETRY_S = 1.0

_AUDIO_SESSION_ACTIVE = 1  # AudioSessionStateActive

_com_state = threading.local()


def _ensure_com() -> None:
    """Make sure the calling thread has COM initialised, once per thread.

    comtypes only initialises the thread that first imported it. Qt already put the GUI thread into an
    STA, and CoInitialize on a thread that is already in an STA is a harmless no-op; a thread in a
    different mode fails with RPC_E_CHANGED_MODE, which still means COM is usable there.
    """
    if getattr(_com_state, "ready", False):
        return
    import comtypes

    try:
        comtypes.CoInitialize()
    except OSError:
        log.debug("COM already initialised in another mode on this thread")
    _com_state.ready = True


class AppVolume:
    def __init__(self, process_names: tuple[str, ...] = ("Spotify.exe",)) -> None:
        self._names = frozenset(name.lower() for name in process_names)
        self._volume: Any = None
        self._meter: Any = None
        self._owner_thread: int | None = None
        self._next_lookup = 0.0

    def get(self) -> float | None:
        """Session volume 0..1, or None when the app has no audio session."""
        for _ in range(2):  # second pass: the cached session died, re-resolve once
            volume = self._acquire_volume()
            if volume is None:
                return None
            try:
                return _clamp01(float(volume.GetMasterVolume()))
            except Exception:
                self._drop(allow_immediate_retry=True)
        return None

    def set(self, value: float) -> None:
        """Set the session volume (clamped to 0..1). Silently does nothing without a session."""
        level = _clamp01(float(value))
        for _ in range(2):
            volume = self._acquire_volume()
            if volume is None:
                return
            try:
                volume.SetMasterVolume(level, None)
                return
            except Exception:
                self._drop(allow_immediate_retry=True)

    def peak(self) -> float:
        """Momentary output peak 0..1, or 0.0 when the app has no audio session."""
        for _ in range(2):
            if self._acquire_volume() is None or self._meter is None:
                return 0.0
            try:
                return _clamp01(float(self._meter.GetPeakValue()))
            except Exception:
                self._drop(allow_immediate_retry=True)
        return 0.0

    # ----- session cache ----------------------------------------------------------------------------

    def _acquire_volume(self) -> Any:
        try:
            _ensure_com()
        except Exception:
            log.debug("COM initialisation failed", exc_info=True)
            return None
        # COM pointers belong to the apartment that created them; never reuse them from another thread.
        if self._volume is not None and self._owner_thread != threading.get_ident():
            self._drop(allow_immediate_retry=True)
        if self._volume is not None:
            return self._volume
        now = time.monotonic()
        if now < self._next_lookup:
            return None
        try:
            found = self._resolve()
        except Exception:
            log.debug("audio session lookup failed", exc_info=True)
            found = None
        if found is None:
            self._next_lookup = now + LOOKUP_RETRY_S
            return None
        self._volume, self._meter = found
        self._owner_thread = threading.get_ident()
        return self._volume

    def _drop(self, allow_immediate_retry: bool) -> None:
        self._volume = None
        self._meter = None
        self._owner_thread = None
        self._next_lookup = 0.0 if allow_immediate_retry else time.monotonic() + LOOKUP_RETRY_S

    def _resolve(self) -> tuple[Any, Any] | None:
        """Find the app's audio session; return (ISimpleAudioVolume, IAudioMeterInformation) or None."""
        from pycaw.api.endpointvolume import IAudioMeterInformation
        from pycaw.utils import AudioUtilities

        best: Any = None
        best_active = False
        for session in AudioUtilities.GetAllSessions():
            try:
                process = session.Process
                if process is None or process.name().lower() not in self._names:
                    continue
                active = int(session.State) == _AUDIO_SESSION_ACTIVE
            except Exception:
                continue  # process exited while we looked, or access denied
            # An app can own several sessions (helper processes); prefer the one that is making sound.
            if best is None or (active and not best_active):
                best, best_active = session, active
        if best is None:
            return None
        volume = best.SimpleAudioVolume
        # No public accessor for the meter in pycaw; the control object is the documented QI source.
        meter = best._ctl.QueryInterface(IAudioMeterInformation)
        return volume, meter


def _clamp01(value: float) -> float:
    if value != value:  # NaN
        return 0.0
    return max(0.0, min(1.0, value))
