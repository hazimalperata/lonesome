# Architecture

One process, one window, three threads.

```
                 media worker thread                     GUI thread
 Windows  ──►  media/service.py  ── snapshot, cover ──►  ui/window.py  ──►  ui/painter.py
 media         (asyncio + WinRT) ◄── play, skip, seek ── (state, input)     (QPainter)
 session                                                     ▲
                                                             │  ui/scene.py    geometry
 Windows  ◄─►  volume worker thread  ◄── set ── app.py ──────┤  ui/motion.py   easing, clock
 mixer         (app.VolumeBridge)    ── level ─►             └  ui/palette.py  cover colours
```

`app.py` creates everything and connects the signals. The modules do not import each other across `media/` and `ui/`, except that the window reads the plain data types in `media/model.py`.

## What is playing

`MediaService` runs one worker thread with its own asyncio loop, and that thread owns every WinRT object. Windows events only wake the worker. It then reads the whole state again and emits a `PlaybackSnapshot` if something changed. A slow poll catches anything the events miss.

Spotify reports its position every few seconds. A snapshot therefore stores a position and the time it was true, and `position_now()` works out the current value. The painter calls that on every frame.

The cover is read when the track changes, with a few retries, because Spotify can publish a new title before the new image.

## The window

The window is a transparent canvas, large enough for the open form, and it never changes size. `scene.body_rect()` gives the visible body inside it from two progress values: how far the pill is widened (`hover`) and how far the form is open (`open_`). An anchor says which edge stays still while the body grows, chosen from where the widget is on the screen, so a widget in the right corner grows to the left.

There are no child widgets. `paintEvent` collects the current values in a `RenderState` and hands it to `Renderer`, which knows nothing about time or input. `_hit()` uses the same layout functions as the renderer to find what is under the pointer, so a button cannot be drawn in one place and clicked in another.

Windows sends clicks on fully transparent pixels to the window behind. The shadow is not fully transparent, so it is kept narrow.

## Motion

A `Tween` moves one number to a target. Changing the target halfway starts from the current value, so interrupted transitions do not jump. All tweens advance in `WidgetWindow._tick`, called by one `Clock`:

- about 60 fps while a transition runs,
- about 20 to 30 fps while music plays and only the glow and equalizer move, repainting the body and not the shadow,
- stopped when neither is the case.

The equalizer is decorative. It does not analyse the audio.

A line of text that does not fit slides back and forth while the pointer is over the widget (`motion.marquee_offset`). The hovered pill first widens as far as the text needs, up to the width of the open form. That width is chosen when the hover starts and kept until it ends, so the buttons stay under the pointer while someone skips through songs.

`Controller.motion_reduced()` decides whether animations run, from the menu setting or the Windows "Animation effects" setting. When they do not, `_go` sets the final value at once.

| Transition | Duration | Curve |
| --- | --- | --- |
| Pill widens on hover | 420 ms after a 100 ms delay | slight overshoot |
| Pill narrows | 450 ms | ease, no overshoot |
| Opening | 420 ms, content fades in after 160 ms | slight overshoot |
| Closing | 450 ms | ease, no overshoot |
| Track text | old line out, new line in, 530 ms in all | |
| Cover | 450 ms cross-fade | ease |
| Colours | 600 ms | ease |
| Press feedback | 120 ms | ease |

## Settings and single instance

`config.py` validates each key on its own, so one bad value does not reset the rest, and writes atomically. Position is saved as the top-left corner of the closed pill, whichever form is open.

A lock file allows one instance per user. A second launch connects to the first over a local socket and exits; the first shows its widget if it was hidden.

## Extending it

- **Another player.** SMTC already covers most Windows players (`Follow → Any media player`). Per-app volume needs the process name passed to `AppVolume`.
- **Another platform.** `media/service.py`, `media/volume.py` and `platform/win32.py` are the only modules that depend on Windows. A port needs its own version of those three, and a way to keep the window from taking focus.
- **Another form.** Add its geometry to `scene.py`, a draw method to `Renderer` and its hit areas to `_hit()`.
