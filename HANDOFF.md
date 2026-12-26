# HANDOFF — Twitch on the A30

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
