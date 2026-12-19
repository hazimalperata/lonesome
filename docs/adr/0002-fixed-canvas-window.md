# 2. One fixed canvas, painted by hand

Status: accepted, 2026-12-19

## Context

The widget morphs between a pill and a larger form, with a glow, a cover that fades to black, and text that slides. It stays on screen all day, so idle cost matters as much as smoothness.

## Decision

The native window is a transparent canvas with the size of the largest form plus a margin, and it never resizes. One `paintEvent` draws everything with `QPainter`. There are no child widgets and no graphics effects. Hit testing uses the same layout functions as drawing.

## Alternatives

| Option | Why not |
| --- | --- |
| Animate the window's real size | Used about 1.8 times the CPU in our test. |
| Child widgets with stylesheets | Cross-fading and morphing between two layouts needs opacity effects, which redraw through offscreen buffers. |
| QML / Qt Quick | Good at animation, but it adds a GPU scene graph and a second language for one small window. |
| Windows acrylic or mica blur | Windows turns it into a solid colour when a window is not active, and this window never is. |

## Consequences

- Moving between forms costs a repaint, never a window operation.
- New controls need geometry, drawing and a hit area written by hand.
- The canvas must have room for overshoot. `tests/test_scene.py` checks that.
- Screen readers cannot see the controls. Windows media keys and Spotify itself remain the accessible route. This is a known gap.
