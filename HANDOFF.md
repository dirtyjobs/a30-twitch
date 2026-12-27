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
640x480). The format selector is `best[height<=360][vcodec^=avc1]` (his pick:
360p; 720p60 was tried and dropped). There is no 60 fps transcode below 720p
on Twitch: 160p/360p/480p are 30 fps; only 720p60 and the source carry 60.

Measured on the A30 (xqc live, per 10 s window, one core = 100%):

| rendition | ytcedar | ffmpeg |
|---|---|---|
| 480p30 852x480 | 48% | 10% |
| 720p60 1280x720 | 64% | 16% |
| 1080p60 1920x1080 | opens and plays; sample interrupted | |

## App layout & contract

Files in `device/TwitchA30/`:

- `twitch_a30.py` — PyUI app (home list, resolve, launch)
- `player.py` — playback (ffmpeg HLS → MPEG-TS pipe → ytcedar)
- `resume_ui.py` — back-to-app helper (presses A on PyUI's Apps menu)
- `play.sh` — starts the player from `/tmp/tw_play.txt`
- `config.json`, `channels.txt`, `icon.png`, `buffering.raw`
- `recent.txt` — created at runtime (recent channels)
- `thumbs/` — created at runtime (cached channel previews)
- Search: GQL endpoint `https://gql.twitch.tv/gql`, Client-ID
  `ue6666qo983tsx6so1t0vnawi233wa`; query `searchFor(userQuery,
  platform:"web")` -> `channels.items` (`login`, `displayName`,
  `broadcastSettings.title`, `stream.game.name`; live channels only); thumb
  `https://static-cdn.jtvnw.net/previews-ttv/live_user_<login>-320x180.jpg`
  (200 on device, ~15 KB)
- `yt-dlp`, `bin/ytcedar`, `lib/` — copied from the YouTubeA30 install for now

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
sha256 `4211eff7308bea7ed961d69b2cf6653b2c82ac9540419998d3e9ff0a1525852f`,
installed into both `/mnt/SDCARD/App/TwitchA30/bin/ytcedar` and
`/mnt/SDCARD/App/YouTubeA30/bin/ytcedar`. Re-tested: saltybet TS and a
lofigirl TS both played clean (rc=0) and saltybet played through `play.sh`
with audio open.

## Ad-break video stall → auto-restart (2026-12-26)

During a Twitch ad break the stream's H.264 parameters change (the ad slate has
a different resolution); after the break Cedar stopped consuming packets —
`ytcedar.log` showed `cedar: stream buffer full` every ~5 ms forever while
audio kept playing, so the picture froze on the last frame (screen "paused"
while the ad jingle and then the channel's audio played).

Two changes:

- `ytcedar` (a30-youtube 504f69c + follow-up): consecutive `cedar_send`
  failures log `ytcedar: video stalled, requesting restart` and exit **4**
  instead of looping; the per-packet `stream buffer full` log was dropped.
  Packets arrive at stream rate (33 ms at 30 fps), so the first cut (200
  failures) took ~7 s to fire — measured in the 19:04 ad break: first failure
  474.5 s, stall exit 481.4 s. Now it also fires after 0.8 s once 10 failures
  accumulate. sha256 `41a7f7f94bee256a0128487624519465372cfd921cd49ef365a1a87760e6b86a`,
  installed in both `/mnt/SDCARD/App/TwitchA30/bin/ytcedar` and
  `/mnt/SDCARD/App/YouTubeA30/bin/ytcedar`. The 19:04/19:07 ad break proved
  the whole loop end to end: stall at break start → restart (1) → decoder
  opens on the 256x144 ad slate → stall again at break end → restart (2) →
  channel 480x360 back.
- `player.py`: when ytcedar exits while `live` and the user has not quit, it
  shows the buffering frame and restarts the pipeline at the live edge
  (re-resolving the URL if the first restart fails, up to 30 times);
  log line `live: restarting playback (N)`.

Verified on the A30 by killing ytcedar mid-playback: `ytcedar ended rc=-9` →
`live: restarting playback (1)` → new `play from 0s` and audio back. (A
synthetic resolution-change TS does not wedge Cedar by itself — the real
trigger is the live HLS discontinuity — so the stall exit-4 path itself was
not reproduced offline.)

_2026-12-26. Question: can Twitch play on the Miyoo A30 with **zero transcoding**
(anywhere)? Answer: **yes — verified end-to-end on the device.** No server, no
re-encode, no new decode path needed._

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

## Proposal: ~30-line wrapper, no new machinery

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
- **Live vs VOD URL handling** in yt-dlp: both work with `-g`; live needs
  `--live-params`-free plain resolve. Confirm on-device with a real live
  channel (test used a VOD).
- **Sub-only / auth streams**: out of scope (cookies); public streams only.
- **Twitch ToS**: personal playback of public streams — same category as
  watching in a browser; no redistribution involved.
## Provenance

Research done inside `dirtyjobs/a30-youtube` on 2026-12-26; split out into this
repo when the app got its own home. Build host Cybertron (container `mlbuild`),
device tests over SSH to the A30 (`192.168.0.180`).
