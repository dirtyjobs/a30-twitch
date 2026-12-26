# Twitch for the Miyoo A30 (Spruce 4.7.0)

Native Spruce Twitch app: a PyUI front end (channel list, or OSK entry of a
channel name / VOD URL) that resolves the stream with `yt-dlp` on the device,
rewraps Twitch's HLS to MPEG-TS on a pipe with Spruce's static `ffmpeg`, and
decodes on **Cedar VE hardware H.264** (`ytcedar`, from
[a30-youtube](https://github.com/dirtyjobs/a30-youtube)), with SDL2/ALSA
audio and direct `/dev/fb0` rotation. No server, no transcoding — Twitch
serves H.264/AAC and the device plays it as-is.

**Status: working (live + VOD verified on an A30, 2026-12-26).** Live:
channel `lofigirl` resolved and played (m3u8, 852x480). VOD:
`https://www.twitch.tv/videos/314678923` opened and played. Full log in
`HANDOFF.md`.

## Controls

| Context | Key | Action |
|---|---|---|
| Home list | d-pad up/down | select a row |
| Home list | A | play the selected recent/channel |
| Home list | A on `Search channels...` | open the keyboard; results grid: d-pad up/down, A play, B back |
| Home list | A on `Enter channel or VOD URL...` | open the keyboard for a channel name or full VOD URL |
| Home list | B | exit (from the results grid, back to the home list) |
| Playback | A or START | pause/resume |
| Playback | B or SELECT | quit |
| Playback | d-pad left/right | seek ±10 s — VODs only (ignored on live) |
| Playback | volume rockers | Spruce Soft Volume Master |

## Install

Not packaged as a release zip yet. Copy `device/TwitchA30/` to
`/mnt/SDCARD/App/TwitchA30/` on the A30, and for now copy `yt-dlp`,
`bin/ytcedar` and `lib/` from the a30-youtube app directory
(`/mnt/SDCARD/App/YouTubeA30/`). The `ytcedar` binary must be the build with
the 32-byte stage alignment fix (sha256 `4211eff7…`; see `HANDOFF.md`) or
640x480 streams crash on the first frame. Launch the app from the Spruce Apps menu.

## channels.txt

One channel per line (a bare name is fine) or a full `twitch.tv` URL.
Recently played channels are remembered in `recent.txt` (created at runtime).

## How it works

- Home list: A on the first row opens the OSK; A on a channel row plays it.
- `Search channels...` queries Twitch's public GQL `searchFor` via Spruce's
  curl (live channels only); preview thumbs come from `static-cdn.jtvnw.net`
  and are cached in `thumbs/`.
- Input is normalised to `https://www.twitch.tv/<name>` (full URLs used as-is).
- `yt-dlp --print is_live --print urls` runs on the device, format
  `best[height<=720][vcodec^=avc1]` — Twitch's 720p tier, which is 60 fps on
  channels whose source is 60 fps (measured on the A30: ytcedar ~64% of one
  core at 720p60 vs ~48% at 480p30).
- The result is written to `/tmp/tw_play.txt` (stream URL, title, live/vod,
  source URL), which `play.sh` uses to start the player.
- Live: no seek (d-pad L/R ignored). VOD: `-ss` restart at the requested
  position.
- Public streams only — no login/cookies.

## Repo layout

- `device/TwitchA30/` — the app (copy to `/mnt/SDCARD/App/TwitchA30/`)
- `scripts/make_icon.py` — generates `device/TwitchA30/icon.png`
- `PLAN.md` — build plan and phase checklist
- `HANDOFF.md` — device test results, app layout, gotchas

Related: https://github.com/dirtyjobs/a30-youtube (player, PyUI app and
`ytcedar` this reuses) and https://github.com/dirtyjobs/moonlight-a30 (armhf
build toolchain and device packaging).

Credits: the player/UI are adapted from
https://github.com/dirtyjobs/a30-youtube; Cedar decode from Zandengoff's
MiniFin-a30 (GPL-2.0-or-later).

Mirrored on the home forge: `http://192.168.0.69:3000/dirtyjobs/a30-twitch`.