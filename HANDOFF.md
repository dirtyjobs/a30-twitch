# HANDOFF — Twitch on the A30

## Device test (2026-12-26)

Installed `device/TwitchA30/` to `/mnt/SDCARD/App/TwitchA30/` on the A30
(192.168.0.180) over the dropbear SSH helper (tar+base64 pipe; the device has
no `base64`, decode done with device python3.10). Copied `yt-dlp`,
`bin/ytcedar` and `lib/*` from `/mnt/SDCARD/App/YouTubeA30/`.

Resolve command (run on device, `unset LD_LIBRARY_PATH` first):

    /mnt/SDCARD/spruce/bin/python/bin/python3.10 /mnt/SDCARD/App/TwitchA30/yt-dlp \
      --no-warnings --print is_live --print urls \
      -f "best[height<=480][vcodec^=avc1]/best[height<=480]/best" \
      https://www.twitch.tv/lofigirl

Live test (channel lofigirl): resolve printed `True` + m3u8 URL
(`https://use23.playlist.ttvnw.net/v1/playlist/CpwFZyd3qu...`, url_len=985);
helper printed `mode=live url_len=985`; `/tmp/tw_play.txt` written with mode
`live`. After `sh play.sh` (started with `(sh play.sh </dev/null >/dev/null
2>&1 &)` — `setsid` does not exist on the device), twitch.log showed:

    === play Sat Dec 26 22:51:20 UTC 2026 ===
    22:51:21 play from 0s (ytcedar 2594, ffmpeg 2593)
    22:51:29 audio /dev/snd/controlC0, /dev/snd/pcmC0D0p, /dev/snd/timer

ytcedar.log:

    minifin-player    0.001 ytcedar: video 852x480 sar 1.000 codec 28
    minifin-player    0.001 display: video 852x480 sar 1.000 -> 640x360 at 0,60
    minifin-player    0.020 cedar: VE decoder open 852x480
    minifin-player    0.188 audio: SDL alsa, 48000 Hz, 1024-frame buffer
    minifin-player    0.188 ytcedar: audio 48000 Hz 2 ch fmt 8 -> 48000 Hz s16
    ALSA lib pcm.c:8545:(snd_pcm_recover) underrun occurred

Audio result: OPEN — `/dev/snd/controlC0, /dev/snd/pcmC0D0p, /dev/snd/timer`,
SDL/alsa 48 kHz. One transient ALSA underrun during startup; no `died` line.
Stopped with SIGKILL (player 2581, ffmpeg 2593, ytcedar 2594); /proc rescan
clean.

VOD test: id `314678923` from `--flat-playlist --print url
https://www.twitch.tv/twitch/videos` (note: `--print id` returns `v`-prefixed
ids that 404; use `--print url`). Resolve printed `False` + cloudfront URL
(url_len=111); helper printed `mode=vod url_len=111`; `twitch.log`:

    === play Sat Dec 26 22:54:30 UTC 2026 ===
    22:54:31 play from 0s (ytcedar 3219, ffmpeg 3218)
    22:54:39 audio /dev/snd/controlC0, /dev/snd/pcmC0D0p, /dev/snd/timer

VE decoder opened (`cedar: VE decoder open 852x480`), no `died`. Killed
(3206, 3219), rescan clean.

Gotchas found: no `timeout`/`setsid`/`base64`/`od` on the device (busybox
subset); launch background jobs with `(cmd </dev/null >/dev/null 2>&1 &)`.
`yt-dlp` on Python 3.10 prints a deprecation warning (harmless, `--no-warnings`
does not suppress it).

## Resolution / fps (2026-12-26)

Twitch's ladder follows the channel's source: 16:9 channels get 852x480 at the
"480p" tier (30 fps even when the source is 60); 720p is 1280x720@60 for 60 fps
sources, 1280x720@30 otherwise; the top entry is the source rendition
(1920x1080@60, 5-9 Mbps). 4:3 channels (saltybet) have 640x480@60 as source.

`yt-dlp`'s `best` sorts resolution before fps, so a 480p cap meant 30 fps on
every 60 fps channel (saltybet only escaped because its 60 fps layer is
640x480). The home `Quality:` row now picks the height — 160p / 360p / 480p,
saved in `quality.txt`, default 360p — and the format is
`best[height<=N][vcodec^=avc1]/best[height<=N]/best`. 720p60 was tried and
dropped (no 60 fps transcode below 720p on Twitch: 160p/360p/480p are 30 fps;
only 720p60 and the source carry 60).

Measured on the A30 (xqc live, per 10 s window, one core = 100%):

| rendition | ytcedar | ffmpeg |
|---|---|---|
| 480p30 852x480 | 48% | 10% |
| 720p60 1280x720 | 64% | 16% |
| 1080p60 1920x1080 | opens and plays; sample interrupted | |

## Release

Latest: `TwitchA30-Spruce470-v1.16.zip` on GitHub Releases (v1.16 ships the
new `bin/ytcedar` — mid-stream SPS reopen for Twitch's 256x144 ad slate and a
time-based silent-stall watchdog, sha256 `bde7acc1…`; v1.15 was a docs
refresh; v1.0 first
release, v1.1 quality picker, v1.2 config wording, v1.3 the 2026-12-27
ytcedar draw path + VOD stall restart; v1.4–v1.5 direct resolve + readable
resolve errors; v1.6–v1.7 game search and paging; v1.8 clearer home labels;
v1.9 SELECT delete; v1.10 grid row layout; v1.11 `Saved:`/`Recent:` headers;
v1.12 `Recent games:`; v1.13 `Recent channels:` heading; v1.14 new
`bin/ytcedar` with the valid picture rectangle; v1.15 docs refresh; v1.16 new
`bin/ytcedar` (SPS reopen for the ad slate, time-based watchdog) — full list
on the Releases page). Self-contained (App/TwitchA30 with `yt-dlp`,
`bin/ytcedar` sha `bde7acc1…`, `lib/`), built from the YouTube zip (same
binaries) with this
repo's `device/TwitchA30/` files and README at the root. Extract to SD root,
reboot, launch Twitch from Apps.

## App layout & contract

Files in `device/TwitchA30/`:

- `twitch_a30.py` — PyUI app (home list, resolve, launch)
- `player.py` — playback (ffmpeg HLS → MPEG-TS pipe → ytcedar)
- `resume_ui.py` — back-to-app helper (presses A on PyUI's Apps menu)
- `play.sh` — starts the player from `/tmp/tw_play.txt`
- `config.json`, `channels.txt`, `icon.png`, `buffering.raw`
- `recent.txt` — created at runtime (recent channels, 5)
- `recent_games.txt` — created at runtime (recent game search terms, 5)
- `thumbs/` — created at runtime (cached channel previews)
- `quality.txt` — created at runtime (chosen stream height: 160, 360 or 480;
  default 360; read by `twitch_a30.py` on resolve and `player.py` on re-resolve)
- Search: GQL endpoint `https://gql.twitch.tv/gql`, Client-ID
  `ue6666qo983tsx6so1t0vnawi233wa`; query `searchFor(userQuery,
  platform:"web")` -> `channels.items` (`login`, `displayName`,
  `broadcastSettings.title`, `stream.game.name`; live channels only); thumb
  `https://static-cdn.jtvnw.net/previews-ttv/live_user_<login>-320x180.jpg`
  (200 on device, ~15 KB)
- `yt-dlp`, `bin/ytcedar` (sha `bde7acc1…`), `lib/` — shipped in the release
  zip; same binaries as the YouTube app's

`/tmp/tw_play.txt` — written by the app, read by `player.py`, 4 lines:

1. stream URL
2. title
3. `live` or `vod`
4. source Twitch URL (for re-resolve)

Logs: `twitch.log` (player), `twitch-ui.log` (UI), `ytcedar.log`, `ytmux.log`.

## ytcedar fix — 640x480 streams crashed (2026-12-26)

saltybet resolved and started, then ytcedar died instantly (`ytcedar_rc=-7`,
SIGBUS) on every retry. Root cause: FFmpeg 3.2's NEON NV21->BGRA converter
(`ff_nv21_to_bgra_neon`) stores rows with `vst4.8 ... [r2:0x80]` (16-byte
alignment hint) into the `stage` buffer, which was `calloc`'d — 8-byte
aligned on armhf. saltybet's 640x480 rendition landed at `...008`; lofigirl's
852x480 happened to be 16-aligned, which is why the first tests passed.
Fix: `posix_memalign(..., 32, ...)` for `stage` in
`a30-youtube/ytcedar/display_a30.c` (commit 3343e1a there); rebuilt ytcedar
sha256 `4211eff7…` (later rebuilt for the stall detectors — `96bca74d…` — and
again 2026-12-27; `8f0e09e2…` until 2026-12-31, now `bde7acc1…`, see the
"Ad-slate resolution change" section above), installed into both
`/mnt/SDCARD/App/TwitchA30/bin/ytcedar` and
`/mnt/SDCARD/App/YouTubeA30/bin/ytcedar`. Re-tested: saltybet TS and a
lofigirl TS both played clean (rc=0) and saltybet played through `play.sh`
with audio open.

## Ad-break video stall → auto-restart (2026-12-26)

During a Twitch ad break the stream's H.264 parameters change (the ad slate has
a different resolution) inside one continuous TS; the Cedar decoder can then
stop producing video — the picture freezes on the last channel frame while the
audio thread keeps playing (the ad jingle, then the channel). Two flavours
were seen: the VE's input buffer filling (`cedar_send` fails forever) and a
silent stall (packets accepted, no frames — up to ~43 s before the buffer
filled). Both are detected in ~1-2 s now and the app restarts the stream.

Two changes:

- `ytcedar` (a30-youtube 504f69c + follow-ups) has **two** stall detectors,
  both exit **4** with `ytcedar: ... requesting restart`:
  1. **input buffer full** — consecutive `cedar_send` failures (buffer full).
     Fires after 10 failures spanning 0.8 s (200 failures alone was ~7 s —
     packets arrive at frame rate, 33 ms at 30 fps).
  2. **silent stall** — the VE accepts packets but decodes no frames. The
     19:21 ad break showed this variant: picture froze at 19:21:31, CPU 6%,
     sends fine, until the 8 MB input buffer filled at 19:22:14 (~43 s later)
     and only then did detector 1 fire. Now 60 packets without a picture
     (~2 s; nothing counted while SIGSTOPped, so pause is safe) exit 4.
  The binary that added these detectors was sha256
  `96bca74d06db94d6710dd52905c95f80aaf3cd796302deddbd0cda5076824ccb` (superseded
  2026-12-27; current sha256 `8f0e09e2…`, see "160p smeared right edge fix"),
  installed in both `/mnt/SDCARD/App/TwitchA30/bin/ytcedar` and
  `/mnt/SDCARD/App/YouTubeA30/bin/ytcedar`.
- `player.py`: when ytcedar exits while `live` and the user has not quit, it
  shows the buffering frame and restarts the pipeline at the live edge
  (re-resolving the URL if the first restart fails, up to 30 times);
  log line `live: restarting playback (N)`.

Measured ad breaks (all on saltybet, 360p → 480x360, slate 256x144):

- 19:04: detector 1 at 6.9 s → restart → slate; 19:07 break end → restart (2)
  → channel back.
- 19:21: silent stall, 43 s freeze before detector 1 could fire → restart →
  slate. With the no-frames watchdog the 19:24 break end took ~2 s:
  `no video frames for 60 packets` at 61.18 s → restart (6) → channel 480x360.

_2026-12-26. Question: can Twitch play on the Miyoo A30 as-is? Answer: **yes —
verified end-to-end on the device** (HLS straight into the existing ytcedar
pipe)._

## ytcedar draw path + VOD stall restart (2026-12-27)

- New `bin/ytcedar` from a30-youtube (sha256 `9dc52364…`): the
  sws_scale → BGRA stage → compose → scalar tile-rotate chain is replaced by
  `display_present_nv21()` — NEON NV21→BGRA, nearest scale to the video rect,
  90° CCW rotation straight into the fb page. Late frames are discarded
  without conversion and the MB32→NV21 buffer is reused.
- Measured on the `tw_480` clip (852×480@24), frequency-normalized to
  1344 MHz: **27.1 → 11.2 ms CPU per frame**, 100/100 frames presented
  (governor is `conservative`, ~648 MHz under load, sysfs not writable).
- `device/TwitchA30/player.py`: a ytcedar exit 4 (VE stall) during a **VOD**
  now restarts at the current position using the same loop as the live
  restart (previously only `player.live` restarted; a VOD stall dropped back
  to the menu). Live still restarts at the live edge, restarts capped at 30.

## Direct Twitch resolve (2026-12-27)

- "Resolving..." on the device took ~18 s. Measured: `yt-dlp --version` alone
  is 6.1 s (Python 3.10 import at 648 MHz) and the full
  `yt-dlp --print is_live --print urls` for a live channel 17.8 s, while the
  two HTTPS calls Twitch needs take 0.59 s total via curl:
  `POST gql.twitch.tv/gql` `streamPlaybackAccessToken` 0.33 s and
  `GET usher.ttvnw.net/api/channel/hls/<login>.m3u8?...&sig&token` 0.26 s.
- `twitch_a30.py` `_resolve()` and `player.py` `resolve_urls()` now do that
  direct flow first (Client-ID `ue6666qo983tsx6so1t0vnawi233wa`, query string
  with `allow_source/allow_audio_only/allow_spectre/p/platform/player/
  supported_codecs/playlist_include_framerate/sig/token`), pick the H.264
  rendition with the tallest `RESOLUTION` height `<= quality.txt`, and fall
  back to yt-dlp when the URL is not a plain channel/VOD or the GQL answer is
  empty. VODs use `videoPlaybackAccessToken(id: "<digits>")` + `usher/vod/
  <id>.m3u8` (the old test VOD 314678923 has expired — yt-dlp also reports it
  "does not exist" — so the VOD branch is untested live, same mechanism).
- Device test: `direct_resolve("https://www.twitch.tv/lofigirl", 480)` →
  0.66 s, rung picked via ffprobe = h264 852x480 30 fps; cap 360 → 640x360
  stream, cap 160 → 284x160; nonexistent VOD → None in 0.33 s (yt-dlp
  fallback then reports "does not exist").
- UI log line: `resolve direct live` / `direct resolve returned nothing,
  yt-dlp fallback` / `direct resolve failed (...), yt-dlp fallback`.

## Readable resolve errors (2026-12-27)

- On-screen "Could not resolve" used to print the raw tail of yt-dlp stderr —
  the first line was `Deprecated Feature: Support for Python version 3.10...`
  and the real reason was cut off (happened on an offline channel, `jeepy`).
- `_direct_resolve` now treats Twitch's own answers as final:
  GQL `streamPlaybackAccessToken`/`videoPlaybackAccessToken` null → "Channel
  is not live right now." / "That VOD is not available."; usher returning
  `[{"error":"Can not find channel"}]` (404, offline channel) → same message.
  No 20 s yt-dlp fallback for a plain offline channel.
- `_ytdlp_error()` cleans the fallback text: drops the deprecation line,
  maps "is not currently live" / "does not exist" to the same short messages,
  strips `ERROR:`, caps at 90 chars.
- Device check: `jeepy` 0.56 s → "Channel is not live right now."; live
  `lofigirl` 0.58 s; expired VOD 0.35 s → "That VOD is not available.";
  unknown channel 0.33 s.

## Game search (2026-12-27)

- New home row `Search games...`: OSK → GQL
  `searchFor(userQuery:) { games { items { id name displayName } } }`
  (~0.5-1 s, deduped by name), plain list of games → A → GQL
  `game(name:) { streams(first: 12, options: {sort: VIEWER_COUNT}) { edges
  { node { title viewersCount broadcaster { login displayName } } } } }`
  (~0.3 s) → the existing channel thumbnail grid (title, channel ·
  "14.8K watching", live preview thumbs) → A resolves and plays via
  `www.twitch.tv/<login>` (verified: top Fortnite stream `lacy` resolved in
  0.68 s, live).
- `_search_flow`'s grid loop was factored into `_results_flow(ui, thumbs,
  results, title)` and is shared by channel search and game streams.
- Home row order is now: 0 Search channels…, 1 Search games…, 2 Enter
  channel or VOD URL…, 3 Quality: …, 4+ channels + recents.

## More streams: paging (2026-12-27)

- Game streams are fetched 30 at a time (`first: 30`, `sort: VIEWER_COUNT`)
  with `pageInfo { hasNextPage endCursor }`; `_game_streams(name, after)`
  returns `{"rows", "cursor"}`. The grid gets a trailing
  `>> More results (page N)` sentinel row (item without `id` — `grid_screen`
  already drew that) when a cursor exists; A on it calls the `more` callback
  in the busy screen, appends the new rows (logins already listed are
  dropped — viewer sorting shifts between pages, 11 dupes over 6 pages in the
  probe) and moves the selection to the first new row. B backs out as before.
- Probe: Fortnite pages 1-6 = 28/29/29/30/30/30 rows, 0.4-0.55 s each, 165
  unique broadcasters; Chess page 1 = 30 rows, more=True.
- Twitch's `searchFor` (channel search and game-name search) returns only
  ~10 items per query and has no cursor — those lists stay capped at what the
  endpoint gives; only the per-game stream list can page.

## Clearer home rows (2026-12-27)

- Labels made self-explanatory: `Search channels...` → `Search live
  channels...` (search only returns channels that are live), `Enter channel
  or VOD URL...` → `Play channel or VOD link...` (exact channel or VOD,
  plays straight away). OSK headers follow: "Search live channels",
  "Search games", "Channel name or VOD link". Result grid header is
  "Live channels: <term>"; an empty search says "No live channels".

## Delete entries with SELECT (2026-12-27)

- Home list: SELECT on a row below the 4 fixed rows deletes that entry —
  `_remove_entry(name)` drops the name (case-insensitive) from channels.txt
  and recent.txt, keeping `#` comment lines, rewrites via a tmp file +
  os.replace, and the list is rebuilt (`_home_rows()`) with the selection
  clamped. Log line `delete '<name>'`. Footer now says
  `A: play   SELECT: del   B: exit`.
- Checked with temp files: remove from recent only, from both when listed in
  both, case-insensitive match, missing name -> False, last entry removed
  leaves the file empty (no stray blank line), comment header preserved.

## Grid row text layout fix (2026-12-27)

- Bug: in the thumbnail grid the grey `channel · viewers` line was placed at
  `max(ty+2, y+ROW_H-4-lh_msg)` with LIST and MESSAGE the same 24px font
  (nunwen.ttf TTF_FontHeight = 33 px); a 2-line title put it at y+72 so it
  ran to y+105, past ROW_H=96 — the white selection bar (y+93) and the next
  row's text crossed it. It was also drawn in Theme MESSAGE grey (#7C6F64,
  ~4:1 on black).
- Fix: the title+sub block is now sized to fit `ROW_H - 8` (above the
  y+ROW_H-3 bar) and centred vertically: with a sub line the title gets 1
  line at 24px (lh 33) and the sub is drawn in
  `DESCRIPTIVE_LIST_DESCRIPTION` (18px, lh 25) in `_dim(LIST color, 0.72)`
  ≈ (180,173,143) — block 58 px, ty=y+19, sub ends y+78 (15 px clear of the
  bar). Placeholder thumbnails' overlaid title text uses the same readable
  colour instead of grey-on-grey (48,48,48 box).

## Home list section headers (2026-12-27)

- Home rows are now: the 4 fixed rows, then a dim `  Saved:` header +
  channels.txt entries and a dim `  Recent:` header + visited entries
  (each section only when non-empty; recents still dedupe against saved).
  Header rows carry a `\x01` prefix (HDR) — `list_screen` draws them dimmed
  with no selection styling, and `_step(rows, i, d)` is used for DPAD up/down
  so the cursor skips headers and wraps. A pins the header, SELECT ignores it.
  After a delete, if the selection would land on a header it steps to the
  next entry (or back).

## Recent game searches (2026-12-27)

- New `recent_games.txt` (5 newest-first): `_games_flow` saves the term once
  `_search_games` returns results. Home list gets a third dim section
  `Recent games:` after `Saved:` / `Recent:`; `_home_rows()` now returns
  `(rows, g_idx)` and A on a row in `g_idx` enters `_games_flow` with that
  term (no keyboard). SELECT delete covers `recent_games.txt` too (same
  case-insensitive match; a game term equal to a channel name removes the
  entry from every file that has it). Checked with temp files: sections,
  walk skipping headers, save order/limit, delete isolation, empty section
  hides its header.

## Heading rename (2026-12-27)

- `Recent:` -> `Recent channels:` (matches the YouTube app's `Recent
  channels:` section now that `Recent games:` sits under it). Same HDR
  marker, nothing else changed. Release v1.13.

## 160p smeared right edge fix (2026-12-27)

- Twitch 160p (284x160) right edge smeared, YouTube 240p (426x240) solid
  green line: shared ytcedar bug, the VE pads pictures to macroblocks (284 ->
  288x160, 426 -> 448x256) with the real size in `nRightOffset`/
  `nBottomOffset` and green padding. Fixed in a30-youtube's
  `ytcedar/video_cedar.c` (`cedar_convert` presents the valid rect only).
  New `bin/ytcedar` sha256 `8f0e09e2…` (md5 bf052c3f…) in this zip; old one
  kept on the device as `/mnt/SDCARD/.bench/ytcedar.prev`.

## What we found

**The pipeline is already source-agnostic.** ytcedar reads an MPEG-TS from stdin
and hands it to `avformat_open_input()` (libavformat 3.2, the same FFmpeg the
old ffplay build used) — the demux is FFmpeg's, not hand-rolled. Anything
libavformat can demux works: MPEG-TS *and* fMP4/CMAF. Twitch's HLS (H.264
video + AAC-LC audio, served as fMP4 or TS segments) drops straight in.

**Twitch's servers do the transcoding.** The standard HLS ladder is
`avc1` + `mp4a.40.2` at 160p–1080p60 (verified on a real VOD: 480p =
`avc1.4D401F` + AAC 207k audio, m3u8 delivery). No VP9/AV1/Opus in the
default ladder → nothing the Cedar can't hardware-decode, nothing to transcode.

**On-device proof (2026-12-26):**
- Spruce's ffmpeg (`/mnt/SDCARD/spruce/bin/ffmpeg`, johnvansickle static
  build N-71064) has the `hls` demuxer, `https`/`tls` protocols, and the
  `mpegts` muxer — it can fetch Twitch and rewrap to TS with `-c copy`.
- Full chain on the Anbernic: `ffmpeg -i <twitch m3u8> -c copy -f mpegts`
  → `ytcedar`. ytcedar opened it clean: `video 852x480 codec 28`,
  `cedar: VE decoder open`, SDL audio 48 kHz, no errors. ~1 MB of TS in
  ~2 s of wall time.
- The bundled yt-dlp (2026.10.21) extracts Twitch VOD URLs without login.

**Constraints that already apply (same as YouTube):**
- ytcedar links FFmpeg 3.2 libs with **no TLS** — Spruce's ffmpeg does all
  fetching; ytcedar only sees the pipe. (Known gotcha, already handled in
  player.py.)
- `LD_LIBRARY_PATH` discipline: never expose `/mnt/SDCARD/stream/libs` to
  yt-dlp/ffmpeg (libresolv shadowing).

## Ad-slate resolution change → decoder reopen (2026-12-31)

Symptom: Twitch "buffering like crazy" = the restart loop (`twitch.log`: 30
`ytcedar ended rc=4` in 5 min, then `player exit` at the cap). Not the
network (Wi-Fi -41 dBm, 72 Mbit/s, clean 480x360@30 capture) and not device
state (reboot 05:27 UTC did not help; VE CMA 126 MB free, 44 °C, binary sha
matched).

- The 360p30 rendition (480x360, Main@L3.0, `pic_order_cnt_type=2`, I/P only)
  is fine. Twitch now splices its ad slate **inline in the same TS**,
  mid-segment, with a new SPS/PPS: **256x144, Main@L1.2,
  `pic_order_cnt_type=0`, `max_num_ref_frames=4`, B-slices** (slice_type 6).
  The playlist has no `Amazon|` titles and no `EXT-X-DISCONTINUITY` for it
  (15-16 `live` segments) — it starts 6-8 s into a session and lasts ~10-20 s.
- `ytcedar` opened the Cedar VE at the session's first geometry and never
  re-inited: at the splice the VE stopped emitting pictures (watchdog
  `no video frames for 60 packets`, rc=4); `player.py` restarted at the live
  edge (still the slate) → loop.
- Fix in `a30-youtube/ytcedar` (binary sha256
  `bde7acc1a699dca06a25f7eeebf39c484d078fab6ec612bb66553a63849deded`,
  installed in `App/TwitchA30/bin/` and `App/YouTubeA30/bin/`; previous binary
  kept as `ytcedar.before-adreopen-20261231-055044`):
  - `ytcedar.c`: minimal H.264 SPS geometry parser (`sps_size`/`au_sps_size`);
    an AU whose SPS has a different picture size closes and reopens the cedar
    decoder at the new size and calls `display_set_video()`
    (`ytcedar: video 480x360 -> 256x144, reopening decoder`).
  - watchdog: `pkts_since_pic >= 60` now also needs 4 s of wall time with no
    picture. The packet count alone false-tripped whenever the VE lagged
    behind a burst of packets (on good content too); the stall line logs
    `cedar_state()` (`valid/empty/total/sdata/sframe/last_r`).
- Device tests (all rc=0, reopen logged where expected): `n360.ts`
  (480x360 → slate at 6 s) 3/3, `adclean.ts` (slate only, 256x144 B) 2/2,
  `cap3.ts` 2/2, 100 s live `ffmpeg | ytcedar` pipe clean.
- Build: cybertron container `mlbuild`, `/src/ytcedar`, now scripted as
  `~/build/moonlight-a30/build_ytcedar.sh` (same gcc line as the a30-youtube
  README; stock sources rebuild byte-identical `8f0e09e2…`).

## Original plan (built as described; kept for history)

Mirror the YouTube app's shape:

1. **UI entry** (`twitch_a30.py`, PyUI): channel/URL input via OSK, or a
   hardcoded list of favorite channels to start.
2. **Resolve**: `yt-dlp -g` on the channel/VOD URL → single m3u8 URL
   (Twitch is one stream, unlike YouTube's split video+audio — simpler).
   Pick `best[height<=480][vcodec^=avc1]` to match the 640×360 panel.
3. **Play**: reuse `player.py`'s pipe as-is:
   `ffmpeg -i "$M3U8" -c copy -f mpegts - | ytcedar`.
4. **Seek**: VODs — same `-ss` restart trick as YouTube. **Live — no seek**
   (a live pipe can't be offset; L/R just restart at the live edge, or be
   ignored). Buffering frame, pause (SIGSTOP), quit (SIGTERM), volume
   rockers all carry over unchanged.

Effort: the wrapper is ~30 lines over existing `player.py`; the real work is
UI polish, which is copy-paste from `youtube_a30.py`.

## Open questions / risks

- **Opus audio on some channels** (enhanced-broadcast partners): the default
  HLS ladder is AAC, but if a channel serves Opus-only, ytcedar's audio path
  (libavcodec 3.2 soft-decode) may not have the decoder. Mitigation: pick an
  AAC rendition explicitly, or verify against a known-Opus channel before
  shipping. Not seen in the test VOD.
- **Live vs VOD URL handling**: RESOLVED — confirmed on-device: both resolve
  with `--print is_live --print urls` (live True + m3u8, VOD False + url).
- **Sub-only / auth streams**: out of scope (cookies); public streams only.
- **Twitch ToS**: personal playback of public streams — same category as
  watching in a browser; no redistribution involved.
## Provenance

Research done inside `dirtyjobs/a30-youtube` on 2026-12-26; split out into this
repo when the app got its own home. Build host Cybertron (container `mlbuild`),
device tests over SSH to the A30 (`192.168.0.180`).
