# Twitch for the Miyoo A30 (Spruce 4.7.0)

Native Spruce Twitch app: a PyUI front end (channel list, or OSK entry of a
channel name / VOD URL) that resolves the stream with `yt-dlp` on the device,
rewraps Twitch's HLS to MPEG-TS on a pipe with Spruce's static `ffmpeg`, and
decodes on **Cedar VE hardware H.264** (`ytcedar`, from
[a30-youtube](https://github.com/dirtyjobs/a30-youtube)), with SDL2/ALSA
audio and direct `/dev/fb0` rotation. Twitch serves H.264/AAC and the device
plays it as-is, straight from the live edge.

**Status: working** (verified on an A30, 2026-12-26): live + VOD playback,
channel search with thumbnails, home-list quality picker (160p / 360p / 480p,
default 360p) and automatic recovery across Twitch live ad breaks. Full log in
`HANDOFF.md`.

## Controls

| Context | Key | Action |
|---|---|---|
| Home list | d-pad up/down | select a row |
| Home list | A | play the selected recent/channel |
| Home list | A on `Search channels...` | open the keyboard; results grid: d-pad up/down, A play, B back |
| Home list | A on `Enter channel or VOD URL...` | open the keyboard for a channel name or full VOD URL |
| Home list | A on `Quality: …` | quality picker: 160p / 360p / 480p (saved in `quality.txt`) |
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
green/smeared column on the right;
`player.py` restarts the pipeline at the current position when ytcedar exits
4 (VE stall), for VODs as well as live. See `HANDOFF.md`.

## channels.txt

One channel per line (a bare name is fine) or a full `twitch.tv` URL.
Recently played channels are remembered in `recent.txt` (created at runtime).

## How it works

- Home list rows 0-3 are `Search live channels...`, `Search games...`,
  `Play channel or VOD link...` and `Quality: ...` (then channels.txt +
  recents, under dim `Saved:` / `Recent channels:` / `Recent games:` section
  headers). A on a `Recent games:` row re-runs that game search (skips the
  keyboard). A on the first row opens the OSK for a live-channel search; the
  second row searches Twitch categories, lists the matching
  games, and A on a game shows its top live streams (viewer count + live
  preview thumbs: white title + a dimmer channel · viewers line), 30 per
  page sorted by viewers; the trailing
  `>> More results (page N)` row fetches the next 30 with the GQL cursor and
  appends them (duplicates dropped). A on a channel plays it. A on a channel
  row plays it. **SELECT on a saved channel or recent entry removes it**
  (from channels.txt and/or recent.txt, comment lines kept); the footer
  reads `A: play   SELECT: del   B: exit`.
- `Search channels...` queries Twitch's public GQL `searchFor` via Spruce's
  curl (live channels only); preview thumbs come from `static-cdn.jtvnw.net`
  and are cached in `thumbs/`.
- Input is normalised to `https://www.twitch.tv/<name>` (full URLs used as-is).
- Resolving (the "Resolving..." screen) asks Twitch directly: a GQL
  `streamPlaybackAccessToken` POST (or `videoPlaybackAccessToken` for VODs)
  via Spruce's curl, then the usher master playlist, and picks the H.264
  rendition whose height is the largest `<= N` (N = the `Quality:` row:
  160p / 360p / 480p, default 360p, saved in `quality.txt`). ~0.6 s on the
  device, vs ~18 s for the yt-dlp run it replaces; yt-dlp is kept as the
  fallback (also in `player.py`'s re-resolve) for anything that is not a
  plain channel/VOD URL or if the GQL call fails.
  360p is 640x360 on 16:9 channels — 1:1 with the on-screen picture, 30 fps.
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