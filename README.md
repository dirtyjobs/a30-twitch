# Twitch for the Miyoo A30 (Spruce 4.7.0)

Native Spruce Twitch app: a PyUI front end (live-channel search, game search,
saved channels, or OSK entry of a channel name / VOD link) that resolves the
stream with Twitch's own GQL + usher API via Spruce's curl (~0.6 s; `yt-dlp`
is the fallback), rewraps Twitch's HLS to MPEG-TS on a pipe with Spruce's
static `ffmpeg`, and decodes on **Cedar VE hardware H.264** (`ytcedar`, from
[a30-youtube](https://github.com/dirtyjobs/a30-youtube)), with SDL2/ALSA
audio and direct `/dev/fb0` rotation. Twitch serves H.264/AAC and the device
plays it as-is, straight from the live edge.

**Status: working** (verified on an A30): live + VOD playback, live-channel
search with thumbnails, game search → top live streams (30 per page, GQL
cursor), saved channels + recent channels + recent game searches under dim
section headers (SELECT deletes an entry), home-list quality picker
(160p / 360p / 480p, default 360p), automatic recovery across Twitch live ad
breaks and the valid-rectangle display fix (no padded right edge at 160p or
480p). Full log in `HANDOFF.md`.

## Controls

| Context | Key | Action |
|---|---|---|
| Home list | d-pad up/down | select a row (section headings are skipped) |
| Home list | A | play the selected saved channel / recent channel, or re-run a `Recent games:` search |
| Home list | A on `Search live channels...` | open the keyboard; results grid: d-pad up/down, A play, B back |
| Home list | A on `Search games...` | open the keyboard → game list → that game's top live streams grid (30 per page, `>> More results (page N)`) |
| Home list | A on `Play channel or VOD link...` | open the keyboard for an exact channel name or a VOD id / link |
| Home list | A on `Quality: …` | quality picker: 160p / 360p / 480p (saved in `quality.txt`) |
| Home list | SELECT on a saved channel / recent / recent-game row | delete that entry |
| Home list | B | exit (from the results grid, back to the home list) |
| Playback | A or START | pause/resume |
| Playback | B or SELECT | quit |
| Playback | d-pad left/right | seek ±10 s — VODs only (ignored on live) |
| Playback | volume rockers | Spruce Soft Volume Master |

## Install

Requires **Spruce 4.7.0 on a Miyoo A30**. No file editing, no SSH.

1. Download the latest zip from
   [Releases](https://github.com/dirtyjobs/a30-twitch/releases/latest)
   (`TwitchA30-Spruce470-v1.14.zip`).
2. Extract it onto the root of the SD card → `/mnt/SDCARD/App/TwitchA30/…`.
3. Reboot (or leave and re-enter PyUI). **Twitch** is in the Apps menu.

The zip is self-contained (yt-dlp, `bin/ytcedar`, `lib/` included). The
current `ytcedar` (sha256 `8f0e09e2…`, from a30-youtube 2026-12-27) draws
NV21 straight to the framebuffer with the NEON kernel (`display_present_nv21`)
— 22.6 → 9.9 ms CPU per frame at 480p and 100 % of frames presented — and
presents only the valid picture rectangle (`nRightOffset`/`nBottomOffset`,
the VE pads to 16x16 macroblocks), so 160p/480p no longer show the padded
green/smeared column on the right. `player.py` restarts the pipeline at the
current position when ytcedar exits 4 (VE stall), for VODs as well as live.
See `HANDOFF.md`.

## channels.txt

One channel per line (a bare name is fine) or a full `twitch.tv` URL.
At runtime the app also keeps up to 5 recent channels (`recent.txt`), up to 5
recent game search terms (`recent_games.txt`) and the chosen
`quality.txt` — all shown on the home list under the dim `Recent channels:` /
`Recent games:` headings.

## How it works

- Home list rows 0-3 are `Search live channels...`, `Search games...`,
  `Play channel or VOD link...` and `Quality: ...`; below them channels.txt
  entries, visited channels and game search terms sit under dim `Saved:` /
  `Recent channels:` / `Recent games:` section headers (only when non-empty;
  the cursor skips the headings). A on the first row opens the OSK for a
  live-channel search; the second searches Twitch categories, lists the
  matching games, and A on a game shows its top live streams (live preview
  thumbs, one-line white title + a dimmer `channel · 14.8K watching` line),
  30 per page sorted by viewers — the trailing `>> More results (page N)`
  row fetches the next 30 with the GQL cursor and appends them (duplicates
  dropped). A on any channel/stream row plays it; A on a `Recent games:` row
  re-runs that game search (skips the keyboard). **SELECT on a saved channel,
  recent channel or recent game term removes it** (from channels.txt /
  recent.txt / recent_games.txt, comment lines kept); the footer reads
  `A: play   SELECT: del   B: exit`.
- `Search live channels...` queries Twitch's public GQL `searchFor` via
  Spruce's curl (live channels only); preview thumbs come from
  `static-cdn.jtvnw.net` and are cached in `thumbs/`.
- Input is normalised to `https://www.twitch.tv/<name>` (full URLs used as-is).
- Resolving (the "Resolving..." screen) asks Twitch directly: a GQL
  `streamPlaybackAccessToken` POST (or `videoPlaybackAccessToken` for VODs)
  via Spruce's curl, then the usher master playlist, and picks the H.264
  rendition whose height is the largest `<= N` (N = the `Quality:` row:
  160p / 360p / 480p, default 360p, saved in `quality.txt`). ~0.6 s on the
  device, vs ~18 s for the yt-dlp run it replaces; yt-dlp is kept as the
  fallback (also in `player.py`'s re-resolve) for anything that is not a
  plain channel/VOD URL or if the GQL call fails. The picture is always
  640x360 inside the 640x480 logical screen (60 px bars top and bottom); a
  360p 640x360 stream is the one rendered 1:1 (the direct draw path).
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