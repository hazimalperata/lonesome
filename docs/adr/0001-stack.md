# 1. PySide6 and pywinrt

Status: accepted, 2026-12-19

## Context

The app needs a translucent window that never activates, smooth custom drawing, and access to the Windows media session. It is published under the MIT license, and contributors should be able to run it with nothing but Python.

## Decision

- **PySide6-Essentials 6.9.2 or newer** for the window and drawing. From 6.9.2 on, Qt turns `WindowDoesNotAcceptFocus` into the native no-activate style.
- **The `winrt-*` packages (pywinrt)** for the media session.
- **pycaw** for the volume of one app.

## Alternatives

| Option | Why not |
| --- | --- |
| PyQt6 | Nearly the same API, but GPL or a paid license. PySide6 is LGPL, which fits an MIT project. |
| winsdk | Archived, last released in 2023. With Python 3.13, a list comprehension over a WinRT collection crashed the process in our tests. |
| Spotify Web API | Needs a developer app, a login and a network connection, and works for Spotify only. |
| Tauri or Electron | A web view for one small window, and a second language for the Windows parts. |
| C# and WinUI 3 | The closest to the platform, but heavier to build and contribute to. |

## Consequences

- Windows only, for now. The Windows parts are three modules.
- The packaged exe is just under 30 MB because it includes Qt and Python.
- The volume control works per process name, so it knows Spotify but not every player.
