import threading

import pytest

from lonesome.media import volume as volume_module
from lonesome.media.volume import AppVolume


class FakeVolume:
    def __init__(self, level=0.5, dead=False):
        self.level = level
        self.dead = dead
        self.set_calls: list[float] = []

    def GetMasterVolume(self):  # noqa: N802 - mirrors the COM method name
        if self.dead:
            raise OSError("session gone")
        return self.level

    def SetMasterVolume(self, level, context):  # noqa: N802
        if self.dead:
            raise OSError("session gone")
        self.level = level
        self.set_calls.append(level)


class FakeMeter:
    def __init__(self, peak=0.4):
        self.peak = peak

    def GetPeakValue(self):  # noqa: N802
        return self.peak


@pytest.fixture(autouse=True)
def no_real_com(monkeypatch):
    monkeypatch.setattr(volume_module, "_ensure_com", lambda: None)


def make(found_sequence):
    """AppVolume whose lookups pop from found_sequence (None = app not running)."""
    app = AppVolume()
    calls = {"n": 0}

    def resolve():
        calls["n"] += 1
        return found_sequence.pop(0) if found_sequence else None

    app._resolve = resolve  # type: ignore[method-assign]
    return app, calls


def test_missing_session_never_raises_and_reads_as_none():
    app, _ = make([])
    assert app.get() is None
    assert app.peak() == 0.0
    app.set(0.3)  # no-op


def test_failed_lookup_is_rate_limited():
    app, calls = make([])
    for _ in range(50):
        app.get()
        app.peak()
    assert calls["n"] == 1


def test_lookup_retries_after_the_interval(monkeypatch):
    clock = {"t": 100.0}
    monkeypatch.setattr(volume_module.time, "monotonic", lambda: clock["t"])
    app, calls = make([None, (FakeVolume(0.7), FakeMeter())])
    assert app.get() is None
    clock["t"] += volume_module.LOOKUP_RETRY_S + 0.01
    assert app.get() == pytest.approx(0.7)
    assert calls["n"] == 2


def test_session_is_cached():
    app, calls = make([(FakeVolume(0.25), FakeMeter(0.9))])
    for _ in range(20):
        assert app.get() == pytest.approx(0.25)
        assert app.peak() == pytest.approx(0.9)
    assert calls["n"] == 1


def test_dead_session_is_re_resolved_once_immediately():
    dead = FakeVolume(dead=True)
    alive = FakeVolume(0.6)
    app, calls = make([(dead, FakeMeter()), (alive, FakeMeter())])
    assert app.get() == pytest.approx(0.6)
    assert calls["n"] == 2


def test_dead_session_with_no_replacement_is_none():
    app, _ = make([(FakeVolume(dead=True), FakeMeter())])
    assert app.get() is None


def test_set_clamps_and_writes():
    vol = FakeVolume(0.5)
    app, _ = make([(vol, FakeMeter())])
    app.set(1.7)
    app.set(-1.0)
    app.set(float("nan"))
    assert vol.set_calls == [1.0, 0.0, 0.0]


def test_out_of_range_readings_are_clamped():
    app, _ = make([(FakeVolume(1.4), FakeMeter(-0.2))])
    assert app.get() == 1.0
    assert app.peak() == 0.0


def test_cache_is_not_shared_across_threads():
    first, second = FakeVolume(0.1), FakeVolume(0.2)
    app, calls = make([(first, FakeMeter()), (second, FakeMeter())])
    assert app.get() == pytest.approx(0.1)
    result = []
    worker = threading.Thread(target=lambda: result.append(app.get()))
    worker.start()
    worker.join()
    assert result == [pytest.approx(0.2)]
    assert calls["n"] == 2
