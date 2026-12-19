# Security

## Supported versions

Only the latest release gets fixes.

## Reporting a problem

Please report security problems privately through [GitHub's security advisories](https://github.com/hazimalperata/lonesome/security/advisories/new), not in a public issue. Include the version, what you did and what happened.

This is a spare-time project. I aim to answer within a week.

## What the app touches

- It reads the current track from the Windows media controls and can send play, pause, skip and seek to that player.
- It reads and sets Spotify's level in the Windows volume mixer.
- It writes its settings and a small log to `%APPDATA%\lonesome`.
- If you turn on **Start with Windows**, it adds one value under `HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run`.
- It opens a local pipe that a second launch uses to show the running widget. The pipe accepts only your own user account and reads no data.
- It makes no network requests.

Release files come with a SHA-256 checksum.
