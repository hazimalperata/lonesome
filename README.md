<p align="center">
  <img src="docs/images/banner.webp" alt="Lonesome. For the music you play alone." width="100%">
</p>

<p align="center">
  <a href="https://github.com/hazimalperata/lonesome/actions/workflows/ci.yml"><img src="https://github.com/hazimalperata/lonesome/actions/workflows/ci.yml/badge.svg" alt="CI status"></a>
  <a href="https://github.com/hazimalperata/lonesome/releases/latest"><img src="https://img.shields.io/github/v/release/hazimalperata/lonesome?color=d8406f&label=release" alt="Latest release"></a>
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011-6a4fe0" alt="Windows 10 and 11">
  <img src="https://img.shields.io/badge/Python-3.11%2B-6a4fe0" alt="Python 3.11 or newer">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-d8406f" alt="MIT license"></a>
</p>

<p align="center">
  A small now-playing widget for Windows.<br>
  It floats above your other windows, shows what Spotify is playing, and never takes focus from what you are doing.
</p>

<p align="center">
  <a href="https://github.com/hazimalperata/lonesome/releases/latest"><b>Download</b></a> ·
  <a href="#use-it">Use it</a> ·
  <a href="#questions">Questions</a> ·
  <a href="CONTRIBUTING.md">Contribute</a>
</p>

<p align="center">
  <img src="docs/images/demo.webp" alt="Skipping a track on the pill, opening the large form and turning the volume down" width="640">
</p>

## Small until you need it

<img src="docs/images/forms.png" alt="The resting pill, the pill with its buttons showing, and the open form" width="100%">

At rest it is a 232×40 pill, small enough to leave on screen while you work or play. Point at it and the buttons appear. Click it and it opens into a larger form with the cover, a seek bar and volume. Click again and it folds back.

## It takes on the colour of the record

<img src="docs/images/colors.png" alt="The open form with four different covers, each with matching colours" width="100%">

The glow, the progress bar and the shadow all come from the cover of the current track.

## Why another one

- **Your focus stays put.** Skip a song in the middle of a sentence and the next letter still lands in your document.
- **No login and no API key.** It reads the media controls Windows already provides. It makes no network requests and collects nothing.
- **Easy on the CPU.** It stops drawing while the music is paused.
- **Respects your settings.** If you turned off animation effects in Windows, it does not animate.

## Install

Download `Lonesome.exe` from the [latest release](https://github.com/hazimalperata/lonesome/releases/latest) and run it. There is nothing to install: keep the file wherever you like.

The file is not code-signed yet, so Windows may show "Windows protected your PC" the first time. Choose **More info**, then **Run anyway**. If you would rather not, run it from source.

<details>
<summary><b>Run it from source</b></summary>

You need [Python 3.11 or newer](https://www.python.org/downloads/).

```powershell
git clone https://github.com/hazimalperata/lonesome
cd lonesome
py -m venv .venv
.venv\Scripts\pip install .
.venv\Scripts\lonesome
```

</details>

## Use it

| To do this | Do this |
| --- | --- |
| Show the buttons on the pill | Point at it |
| Open or close the large form | Click anywhere that is not a button |
| Change the volume | Scroll over the widget, or drag the slider in the large form |
| Mute and unmute | Click the speaker in the large form |
| Jump within a song | Click or drag the progress bar in the large form |
| Read a title that does not fit | Point at it and it slides |
| Move it | Drag it. It snaps to the screen edges and to the centre |
| Open the menu | Right-click the widget or its tray icon |
| Hide it or bring it back | Click the tray icon. Starting the app again also brings it back |
| Close it | Menu → **Quit** |

The menu also has **Start with Windows**, **Always on top**, **Reset position**, **Reduce motion** and **Follow**, which switches between Spotify and whatever media player is active.

## Questions

**Does it work with players other than Spotify?**
Yes. Choose **Follow → Any media player** in the menu. Anything that shows up in the Windows media controls works, including most browsers. The volume control still changes Spotify only.

**Does the volume slider change my system volume?**
No. It moves Spotify's own level in the Windows volume mixer.

**I cannot see it over my game.**
Games in exclusive fullscreen draw over every other window. Switch the game to borderless or windowed mode.

**Clicks right next to the widget do not reach the window behind it.**
The soft shadow around the widget takes clicks. That is a few pixels, and a limit of how Windows handles transparent windows.

**Where are my settings?**
In `%APPDATA%\lonesome\config.json`. Quit the app before editing it. One option has no menu entry: `hover_delay_ms`, how long the pointer rests on the pill before it widens.

**How do I remove it?**
Turn off **Start with Windows** in the menu, quit, then delete the exe and the `%APPDATA%\lonesome` folder.

## Contribute

Bug reports, ideas and pull requests are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) has the setup, [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) explains how the code fits together, and [docs/adr](docs/adr) records why it is built this way. Working with an AI coding agent? Point it at [AGENTS.md](AGENTS.md).

## Credits

[n0thingistrue/Spotify-Widget](https://github.com/n0thingistrue/Spotify-Widget) gave me the idea. Lonesome is written from scratch and shares no code with it.

Built with [PySide6](https://doc.qt.io/qtforpython-6/), [PyWinRT](https://github.com/pywinrt/pywinrt) and [pycaw](https://github.com/AndreMiras/pycaw). The typeface is [Space Grotesk](https://github.com/floriankarsten/space-grotesk). Licenses are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

The tracks, artists and covers in the pictures are made up. Lonesome is not affiliated with or endorsed by Spotify.

## License

[MIT](LICENSE)
