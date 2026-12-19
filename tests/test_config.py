import json
import os
from dataclasses import asdict, fields

import pytest

from lonesome import config
from lonesome.config import Settings, load, save


def test_defaults_match_spec():
    s = Settings()
    assert asdict(s) == {
        "x": None,
        "y": None,
        "form": "pill",
        "always_on_top": True,
        "hover_delay_ms": 100,
        "reduce_motion": "system",
        "source": "spotify",
        "autostart": False,
    }


def test_every_field_has_a_validator():
    assert {f.name for f in fields(Settings)} == set(config._VALIDATORS)


def test_config_path_uses_appdata(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert config.config_path() == tmp_path / "lonesome" / "config.json"


def test_missing_file_gives_defaults(tmp_path):
    assert load(tmp_path / "nope.json") == Settings()


@pytest.mark.parametrize("content", ["", "{not json", "[1, 2]", "null", "42", '"text"'])
def test_corrupt_file_gives_defaults(tmp_path, content):
    path = tmp_path / "config.json"
    path.write_text(content, encoding="utf-8")
    assert load(path) == Settings()


def test_invalid_utf8_gives_defaults(tmp_path):
    path = tmp_path / "config.json"
    path.write_bytes(b"\xff\xfe\x00garbage")
    assert load(path) == Settings()


def test_round_trip(tmp_path):
    path = tmp_path / "config.json"
    original = Settings(
        x=120,
        y=-30,
        form="open",
        always_on_top=False,
        hover_delay_ms=250,
        reduce_motion="on",
        source="any",
        autostart=True,
    )
    save(original, path)
    assert load(path) == original


def test_unknown_keys_ignored(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"form": "open", "future_option": 7}), encoding="utf-8")
    loaded = load(path)
    assert loaded.form == "open"
    assert not hasattr(loaded, "future_option")


def test_wrong_types_fall_back_per_key(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "x": "left",
                "y": 40,
                "always_on_top": "yes",
                "hover_delay_ms": True,  # bool is not a delay
                "autostart": 1,
                "form": "open",
            }
        ),
        encoding="utf-8",
    )
    loaded = load(path)
    assert loaded.x is None
    assert loaded.y == 40
    assert loaded.always_on_top is True
    assert loaded.hover_delay_ms == 100
    assert loaded.autostart is False
    assert loaded.form == "open"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("form", "square"),
        ("reduce_motion", "maybe"),
        ("source", "tidal"),
        ("hover_delay_ms", -5),
        ("hover_delay_ms", 10**9),
        ("hover_delay_ms", 1.5),
    ],
)
def test_invalid_choice_falls_back_to_default(tmp_path, key, value):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({key: value}), encoding="utf-8")
    assert getattr(load(path), key) == getattr(Settings(), key)


def test_save_creates_directory(tmp_path):
    path = tmp_path / "deep" / "er" / "config.json"
    save(Settings(), path)
    assert path.is_file()


def test_save_leaves_no_temp_files_and_overwrites(tmp_path):
    path = tmp_path / "config.json"
    save(Settings(form="open"), path)
    save(Settings(form="pill"), path)
    assert load(path).form == "pill"
    assert os.listdir(tmp_path) == ["config.json"]


def test_failed_save_keeps_old_file_and_cleans_up(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    save(Settings(form="open"), path)

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(config.os, "replace", boom)
    with pytest.raises(OSError):
        save(Settings(form="pill"), path)
    monkeypatch.undo()
    assert load(path).form == "open"
    assert os.listdir(tmp_path) == ["config.json"]
