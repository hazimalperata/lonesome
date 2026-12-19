# Guide for coding agents

A now-playing widget for Windows: Python 3.11+, PySide6, WinRT media sessions. Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) before changing structure and [docs/adr](docs/adr) before reversing a decision.

## Commands

```powershell
py -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
.venv\Scripts\python -m pytest -q
.venv\Scripts\python -m ruff check src tests scripts
.venv\Scripts\python -m ruff format src tests scripts
.venv\Scripts\python -m lonesome                           # run it
.venv\Scripts\python scripts\render_preview.py out.png    # every visual state in one image
.venv\Scripts\python scripts\render_images.py             # README and social images
.venv\Scripts\python scripts\render_demo.py docs\images\demo.webp   # README animation, needs ffmpeg
.venv\Scripts\pip install -e ".[build]"
.venv\Scripts\pyinstaller packaging\lonesome.spec --noconfirm        # dist\Lonesome.exe
```

CI runs the tests, `ruff check` and `ruff format --check` on Windows. Pushing a `v*` tag publishes a release, so never push one unless the maintainer asked for it.

## Rules that are easy to break

1. **The widget must not take focus.** Never call `activateWindow`, `setFocus` or `raise_` on `WidgetWindow`, and never add a child widget that accepts focus. The right-click menu is the one exception: it takes focus while open and returns it.
2. **Do not call `setWindowFlags` after the window is shown.** Qt recreates the native window. Use `platform/win32.py`.
3. **Only the media worker thread touches WinRT.** The GUI thread talks to it through `MediaService`. Volume calls go through `VolumeBridge` for the same reason.
4. **Every animation goes through `WidgetWindow._go`.** That is where reduced motion is applied. Do not add timers or `QPropertyAnimation`.
5. **The frame clock must stop.** With playback paused and no transition running, `_tick` returns `False`. `test_clock_stops_when_nothing_is_playing` covers it.
6. **Closing motion does not overshoot.** Opening may, slightly. Progress and volume never do.
7. **Do not resize the window to animate.** It is a fixed canvas; change the geometry in `ui/scene.py`.

## Where things are

| To change | Look in |
| --- | --- |
| Sizes, positions, snapping | `ui/scene.py` |
| How something looks | `ui/painter.py` |
| Clicks, hover, drag, scroll, when things animate | `ui/window.py` |
| Easing and the frame clock | `ui/motion.py` |
| Colours taken from the cover | `ui/palette.py` |
| Menu entries | `ui/tray.py`, then connect them in `app.py` |
| A saved setting | `config.py`: the field and its validator |
| What is playing | `media/service.py` (reading), `media/model.py` (pure helpers) |

## Testing

- Tests use Qt's offscreen platform and fakes. They must not open a real window, read the user's media session or write to the registry key the app uses.
- `tests/test_window.py` drives the window with synthetic events. Add a test there for every new interaction.
- After a visual change, run `render_preview.py` and look at the image. Passing tests do not show that it looks right.
- **Never send play, pause, skip, seek or volume commands to the real session while testing.** Someone is probably listening. `scripts/probe_media.py` only reads.

## Conventions

- English everywhere: code, comments, UI text, commit messages.
- Comments say why, not what.
- UI text is for users: no internal names, error codes or timings.
- Covers, titles and artists in images and examples are made up (`scripts/artwork.py`). Do not commit real album art.
- Anything users will notice gets a line under **Unreleased** in `CHANGELOG.md`.
- Keep `src/lonesome/__main__.py` on absolute imports. The packaged exe runs it as a plain script.
