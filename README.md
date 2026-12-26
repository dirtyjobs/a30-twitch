# Twitch for the Miyoo A30 (Spruce 4.7.0)

Native Spruce Twitch app: PyUI front end (favourite channel list or OSK
channel/URL entry) + `yt-dlp -g` resolve + Spruce's static `ffmpeg` rewrapping
Twitch's HLS to MPEG-TS on a pipe → **Cedar VE hardware H.264 decode**
(`ytcedar`, from [a30-youtube](https://github.com/dirtyjobs/a30-youtube)),
SDL2/ALSA audio, direct `/dev/fb0` rotation. No server, no transcoding — Twitch
serves H.264/AAC and the device plays it as-is.

**Status: scaffold.** The full chain was verified end-to-end on hardware
(2026-12-26: `ffmpeg -i <twitch m3u8> -c copy -f mpegts - | ytcedar` opened a
real Twitch rendition clean, `video 852x480 codec 28`, Cedar VE decoder open,
SDL audio 48 kHz). The app itself is not written yet — see `HANDOFF.md`.

Planned pieces:
- PyUI-native app reusing the YouTube app's layout (list/OSK, buffering frame,
  pad handling)
- yt-dlp (python zipapp) on the A30's Python 3.10 to resolve the stream m3u8
  (`best[height<=480][vcodec^=avc1]`)
- Same playback pipe as a30-youtube: Spruce `ffmpeg` → MPEG-TS → `bin/ytcedar`
- Live: no seek (L/R ignored or restart at live edge); VOD: `-ss` restart
- Public streams only (no login/cookies)

Related: https://github.com/dirtyjobs/a30-youtube (player, PyUI app and
`ytcedar` this reuses) and https://github.com/dirtyjobs/moonlight-a30 (armhf
build toolchain and device packaging).

Mirrored on the home forge: `http://192.168.0.69:3000/dirtyjobs/a30-twitch`.
