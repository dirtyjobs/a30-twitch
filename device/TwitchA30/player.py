#!/usr/bin/env python3
"""Playback controller for the Twitch app on the Miyoo A30.

Reads /tmp/tw_play.txt, written by the UI app:
    line 1 = stream URL (an HLS .m3u8 URL)
    line 2 = title
    line 3 = "live" or "vod" (lowercase)
    line 4 = source URL (e.g. https://www.twitch.tv/lofigirl) used for
             re-resolve if the first start fails

Runs Spruce's ffmpeg on the single HLS URL, piping MPEG-TS into
bin/ytcedar (Cedar VE hardware decode, see ytcedar/) to render it, and owns
the gamepad (/dev/input/event4):

    A / START     pause / resume  (SIGSTOP / SIGCONT of ytcedar)
    B / SELECT    end playback (the paused/ended stream counts as finished)
    D-pad L / R   seek -10 s / +10 s on VODs only (ffmpeg + ytcedar are
                  restarted at the new offset, because a pipe cannot be
                  seeked); on live streams the d-pad is ignored

Volume is left to Spruce: the volume rockers on top of the unit drive
Spruce's buttons_watchdog, which sets ALSA 'Soft Volume Master' (the softvol
control in /etc/asound.conf that every PCM plays through) and stores the level
in a30-system.json .vol.  Doing volume here too only fought that.
"""
import json
import os
import random
import re
import select
import signal
import struct
import subprocess
import sys
import threading
import time
import urllib.parse

STREAM = "/mnt/SDCARD/App/TwitchA30"
FFMPEG = "/mnt/SDCARD/spruce/bin/ffmpeg"
DECODER = STREAM + "/bin/ytcedar"  # Cedar VE decode + fb0/ALSA (lifted from MiniFin-a30, see ytcedar/)
PLAY_FILE = "/tmp/tw_play.txt"
BUFFER_RAW = STREAM + "/buffering.raw"
LONG_TASK = "/mnt/SDCARD/spruce/scripts/long_task.sh"
LOG = STREAM + "/twitch.log"
MUX_LOG = STREAM + "/ytmux.log"
DEC_LOG = STREAM + "/ytcedar.log"
PAD = "/dev/input/event4"
LIB_PATH = "/mnt/SDCARD/spruce/a30/sdl2:" + STREAM + "/lib"

EV_KEY, EV_ABS = 1, 3
SYS_JSON = "/mnt/SDCARD/Saves/a30-system.json"
GOOD_JSON = STREAM + "/a30-system.good.json"
RESUMER = STREAM + "/resume_ui.py"
PY = "/mnt/SDCARD/spruce/bin/python/bin/python3.10"
YTDLP = STREAM + "/yt-dlp"
QUALITY_FILE = STREAM + "/quality.txt"
CURL = "/mnt/SDCARD/spruce/bin/curl"
GQL_URL = "https://gql.twitch.tv/gql"
CLIENT_ID = "ue6666qo983tsx6so1t0vnawi233wa"
USHER = "https://usher.ttvnw.net"


def _quality_height():
    """Saved stream height from quality.txt (160/360/480), default 360."""
    try:
        with open(QUALITY_FILE) as f:
            n = int(f.read().strip())
        if n in (160, 240, 360, 480, 720):
            return n
    except Exception:
        pass
    return 360


def _format():
    h = _quality_height()
    return "best[height<=%d][vcodec^=avc1]/best[height<=%d]/best" % (h, h)


def yt_env():
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "TZ", "SSL_CERT_FILE")}
    env.setdefault("HOME", "/tmp")
    return env


# --- fast resolve: Twitch's own GQL token + usher request, yt-dlp fallback ---
_VOD_RE = re.compile(r"twitch\.tv/(?:[^/]+/)?videos?/(\d+)|twitch\.tv/[^/]+/v/(\d+)")
_CHAN_RE = re.compile(r"twitch\.tv/([A-Za-z0-9_]{2,25})/?(?:$|[?#])")
_NOT_CHANNELS = {"videos", "directory", "search", "settings", "downloads", "jobs",
                 "turbo", "subscriptions", "wallet", "drops", "inventory", "p"}


def _twitch_target(src):
    """('vod', digits) or ('live', login) for a plain twitch URL, else None."""
    s = (src or "").strip()
    m = _VOD_RE.search(s)
    if m:
        return ("vod", m.group(1) or m.group(2))
    m = _CHAN_RE.search(s)
    if m and m.group(1).lower() not in _NOT_CHANNELS:
        return ("live", m.group(1).lower())
    return None


def direct_resolve(src, cap):
    """(url, live) via GQL playback token + usher master playlist, or None."""
    tgt = _twitch_target(src)
    if not tgt:
        return None
    kind, ident = tgt
    if kind == "live":
        q = ('{streamPlaybackAccessToken(channelName: %s, params: {platform: "web", '
             'playerBackend: "mediaplayer", playerType: "site"}) {value signature}}'
             % json.dumps(ident))
        method, path = "streamPlaybackAccessToken", "api/channel/hls"
    else:
        q = ('{videoPlaybackAccessToken(id: %s, params: {platform: "web", '
             'playerBackend: "mediaplayer", playerType: "site"}) {value signature}}'
             % json.dumps(ident))
        method, path = "videoPlaybackAccessToken", "vod"
    p = subprocess.run([CURL, "-s", "--max-time", "20", "-X", "POST",
                        "-H", "Client-ID: " + CLIENT_ID,
                        "-H", "Content-Type: application/json",
                        "-d", json.dumps({"query": q}), GQL_URL],
                       capture_output=True, text=True, timeout=30,
                       env=yt_env(), cwd=STREAM)
    tok = ((json.loads(p.stdout or "{}").get("data") or {}).get(method) or {})
    val, sig = tok.get("value"), tok.get("signature")
    if not val or not sig:
        return None
    qs = urllib.parse.urlencode({
        "allow_source": "true", "allow_audio_only": "true", "allow_spectre": "true",
        "p": random.randint(1000000, 10000000), "platform": "web", "player": "twitchweb",
        "supported_codecs": "av1,h265,h264", "playlist_include_framerate": "true",
        "sig": sig, "token": val})
    p = subprocess.run([CURL, "-s", "--max-time", "20",
                        "%s/%s/%s.m3u8?%s" % (USHER, path, ident, qs)],
                       capture_output=True, text=True, timeout=30,
                       env=yt_env(), cwd=STREAM)
    lines = (p.stdout or "").splitlines()
    best = None
    for i, l in enumerate(lines):
        if not l.startswith("#EXT-X-STREAM-INF"):
            continue
        m = re.search(r"RESOLUTION=(\d+)x(\d+)", l)
        url = lines[i + 1].strip() if i + 1 < len(lines) else ""
        if not m or not url.startswith("http"):
            continue
        h = int(m.group(2))
        if h > cap:
            continue
        codecs = re.search(r'CODECS="([^"]*)"', l)
        avc = 1 if (codecs and codecs.group(1).startswith("avc1")) else 0
        score = (avc, h)
        if best is None or score > best[0]:
            best = (score, url)
    if not best:
        return None
    return (best[1], kind == "live")


def resolve_urls(src):
    """Fresh stream URL + live flag for a source URL (used when the first
    start fails: the .m3u8 may have expired or the channel went live)."""
    try:
        r = direct_resolve(src, _quality_height())
        if r:
            log("re-resolve direct %s" % ("live" if r[1] else "vod"))
            return r
    except Exception as e:
        log("re-resolve direct failed: %s" % e)
    try:
        p = subprocess.run([PY, YTDLP, "--no-warnings", "--print", "is_live",
                            "--print", "urls", "-f", _format(), src],
                           capture_output=True, text=True, timeout=240,
                           env=yt_env(), cwd=STREAM)
    except Exception as e:
        log("re-resolve failed: %s" % e)
        return None, None
    lines = [l.strip() for l in (p.stdout or "").splitlines() if l.strip()]
    if len(lines) < 2:
        log("re-resolve returned no urls for %s" % src)
        return None, None
    live = lines[0].lower() == "true"
    url = None
    for l in lines[1:]:
        if l.startswith("http"):
            url = l
            break
    if not url:
        log("re-resolve returned no urls for %s" % src)
        return None, None
    return url, live
# Spruce's joypad daemon (4.7.0, measured) maps the physical buttons onto
# Xbox-style codes with A and B swapped: physical B -> 304 (BTN_A) and
# physical A -> 305 (BTN_B).  So pause is 305 and quit is 304.
BTN_PHYS_A, BTN_PHYS_B, BTN_START, BTN_SELECT = 305, 304, 315, 314
ABS_HAT0X = 16
SEEK_STEP = 10.0


def log(msg):
    try:
        with open(LOG, "a") as f:
            f.write("%s %s\n" % (time.strftime("%H:%M:%S"), msg))
    except OSError:
        pass


def _auto_resume():
    """Ending playback should land back in the results list, not the Apps menu.

    PyUI has to be out of the way while ytcedar owns the screen and the sound
    card, so playback is a handoff and PyUI restarts afterwards. A detached
    helper (resume_ui.py) waits for the menu and presses A on the Apps entry
    (Twitch is the selected app after a handoff); twitch_a30.run() then finds
    /tmp/tw_resume.json and opens the saved results grid at the same row.
    """
    try:
        subprocess.Popen([PY, RESUMER], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except Exception as e:
        log("resume helper failed to start: %s" % e)


def show_buffering():
    """Paint 'Buffering...' on the panel while ffmpeg reopens the stream."""
    try:
        with open(BUFFER_RAW, "rb") as f:
            data = f.read()
        with open("/dev/fb0", "wb") as fb:
            fb.write(data)
    except Exception as e:
        log("buffer screen failed: %s" % e)


class _VolGuard(threading.Thread):
    """Keeps Spruce's a30-system.json valid.

    Spruce's volume save (`jq ".vol=N" $SYSTEM_JSON > $SYSTEM_JSON.tmp && mv`)
    uses one fixed tmp name and no lock; rapid rocker presses can overlap the
    writes, leave invalid JSON, and a jq on invalid input prints nothing but
    still exits 0 — so the mv installs a 0-byte file. Then `get_volume_level`
    returns nothing and the rockers silently do nothing. This thread keeps the
    last good content (also in a30-system.good.json) and puts it back within
    ~0.4 s whenever the file goes empty or unparseable.
    """

    def __init__(self):
        threading.Thread.__init__(self)
        self.daemon = True
        self.last_good = None
        self.repairs = 0
        self.last_repair = 0.0
        try:
            with open(GOOD_JSON) as f:
                s = f.read()
            if self._valid(s):
                self.last_good = s.strip()
        except OSError:
            pass

    @staticmethod
    def _valid(s):
        try:
            d = json.loads(s)
            return isinstance(d, dict) and "vol" in d
        except Exception:
            return False

    def run(self):
        while True:
            time.sleep(0.4)
            try:
                with open(SYS_JSON) as f:
                    cur = f.read()
            except OSError:
                cur = ""
            if self._valid(cur):
                if cur.strip() != self.last_good:
                    self.last_good = cur.strip()
                    try:
                        with open(GOOD_JSON, "w") as f:
                            f.write(self.last_good)
                    except OSError:
                        pass
                continue
            if not self.last_good:
                continue
            try:
                tmp = SYS_JSON + ".guard%d" % os.getpid()
                with open(tmp, "w") as f:
                    f.write(self.last_good)
                os.replace(tmp, SYS_JSON)
                self.repairs += 1
                now = time.monotonic()
                if now - self.last_repair > 5.0:
                    self.last_repair = now
                    log("a30-system.json empty/invalid -> restored (repairs=%d)" % self.repairs)
            except OSError as e:
                log("guard write failed: %s" % e)


class Player:
    def __init__(self, url):
        self.url = url
        self.live = False
        self.ffmpeg = None
        self.dec = None
        self.muxlog = None
        self.plog = None
        self.base = 0.0
        self.t0 = None
        self.paused = False
        self.paused_at = 0.0
        self.paused_total = 0.0
        self.audio_logged = False

    def elapsed(self):
        if self.t0 is None:
            return 0.0
        end = self.paused_at if self.paused else time.monotonic()
        return max(0.0, end - self.t0 - self.paused_total)

    def position(self):
        return self.base + self.elapsed()

    def start(self, pos):
        pos = max(0.0, pos)
        cmd = [FFMPEG, "-hide_banner", "-loglevel", "warning"]
        if pos > 0.5:
            cmd += ["-ss", "%.3f" % pos]
        cmd += ["-i", self.url, "-c", "copy", "-f", "mpegts", "-"]
        env = os.environ.copy()
        env.pop("LD_LIBRARY_PATH", None)
        env.pop("LD_PRELOAD", None)
        self.muxlog = open(MUX_LOG, "w")
        self.ffmpeg = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                       stderr=self.muxlog, env=env, cwd=STREAM)
        env2 = os.environ.copy()
        env2["LD_LIBRARY_PATH"] = LIB_PATH
        self.plog = open(DEC_LOG, "a")
        self.dec = subprocess.Popen(
            [DECODER],
            stdin=self.ffmpeg.stdout, stdout=subprocess.DEVNULL,
            stderr=self.plog, env=env2, cwd=STREAM)
        self.ffmpeg.stdout.close()       # ffmpeg sees SIGPIPE if ytcedar exits
        self.base = pos
        self.t0 = time.monotonic()
        self.paused = False
        self.paused_at = 0.0
        self.paused_total = 0.0
        self.audio_logged = False
        log("play from %.0fs (ytcedar %d, ffmpeg %d)" % (pos, self.dec.pid, self.ffmpeg.pid))

    def alive(self):
        return self.dec is not None and self.dec.poll() is None

    def returncodes(self):
        fp = self.dec.poll() if self.dec else None
        fm = self.ffmpeg.poll() if self.ffmpeg else None
        return fp, fm

    def wait_alive(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if not self.alive():
                return False
            time.sleep(0.1)
        return True

    def stop(self):
        for p in (self.dec, self.ffmpeg):
            if p and p.poll() is None:
                try:
                    p.send_signal(signal.SIGCONT)
                except OSError:
                    pass
        for p in (self.dec, self.ffmpeg):
            if p and p.poll() is None:
                try:
                    p.terminate()
                except OSError:
                    pass
        for p in (self.dec, self.ffmpeg):
            if p:
                try:
                    p.wait(timeout=3)
                except Exception:
                    try:
                        p.kill()
                    except OSError:
                        pass
        for f in (self.muxlog, self.plog):
            try:
                if f:
                    f.close()
            except OSError:
                pass
        self.dec = self.ffmpeg = None

    def toggle_pause(self):
        if not self.alive():
            return
        now = time.monotonic()
        if self.paused:
            self.paused_total += now - self.paused_at
            self.paused = False
            self.dec.send_signal(signal.SIGCONT)
            log("resume at %.0fs" % self.position())
        else:
            self.paused = True
            self.paused_at = now
            self.dec.send_signal(signal.SIGSTOP)
            log("pause at %.0fs" % self.position())

    def seek(self, delta):
        if self.live:
            log("live stream: seek ignored")
            return
        old = self.position()
        target = max(0.0, old + delta)
        log("seek %+d -> %.0fs" % (delta, target))
        if self.start_checked(target):
            return
        log("seek target failed, back to %.0fs" % old)
        if not self.start_checked(old):
            log("could not recover playback")

    def start_checked(self, pos):
        self.stop()
        show_buffering()
        self.start(pos)
        if self.wait_alive(3.5):
            return True
        fp, fm = self.returncodes()
        log("start at %.0fs died ytcedar_rc=%s ffmpeg_rc=%s, retry" % (pos, fp, fm))
        show_buffering()
        time.sleep(0.6)
        self.start(pos)
        if self.wait_alive(3.5):
            return True
        fp, fm = self.returncodes()
        log("start retry died ytcedar_rc=%s ffmpeg_rc=%s" % (fp, fm))
        return False

    def log_audio(self):
        try:
            fd_dir = "/proc/%d/fd" % self.dec.pid
            links = [os.readlink(os.path.join(fd_dir, f)) for f in os.listdir(fd_dir)]
            snd = sorted({x for x in links if "snd" in x})
            log("audio %s" % (", ".join(snd) if snd else "NOT OPEN"))
        except Exception as e:
            log("audio check failed: %s" % e)


def run():
    try:
        _VolGuard().start()
    except Exception as e:
        log("vol guard not started: %s" % e)
    lines = [l.strip() for l in open(PLAY_FILE).read().splitlines()]
    if len(lines) < 3 or not lines[0]:
        log("no urls in " + PLAY_FILE)
        time.sleep(3)
        return 1
    url = lines[0]
    title = lines[1]
    live = (lines[2].lower() == "live")
    src = lines[3] if len(lines) > 3 else ""
    try:
        subprocess.run(["sh", LONG_TASK, "start", "twitch"], timeout=10,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass

    player = Player(url)
    player.live = live
    started = player.start_checked(0.0)
    if not started and src:
        log("start failed, re-resolving %s" % src)
        show_buffering()
        u2, l2 = resolve_urls(src)
        if u2:
            player.url, player.live = u2, l2
            log("fresh url, retrying")
            started = player.start_checked(0.0)
        else:
            log("re-resolve failed")
    if not started:
        log("could not start playback")
        player.stop()
        try:
            subprocess.run(["sh", LONG_TASK, "end", "twitch"], timeout=10,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
        _auto_resume()
        return 1
    pad = open(PAD, "rb", buffering=0)
    evsize = struct.calcsize("llHHi")

    def on_term(signum, frame):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)
    signal.signal(signal.SIGHUP, on_term)

    quit_now = False
    restarts = 0
    try:
        while not quit_now:
            if not player.alive():
                fp, fm = player.returncodes()
                log("ytcedar ended rc=%s ffmpeg_rc=%s" % (fp, fm))
                # A live stream can wedge mid-playback (Twitch ad break: the
                # ad slate has a different SPS/resolution and the VE stalls;
                # ytcedar then exits 4). Restart the pipeline at the live
                # edge instead of dropping back to the menu.
                if (player.live or fp == 4) and not quit_now and restarts < 30:
                    restarts += 1
                    target = 0.0 if player.live else player.position()
                    log("live: restarting playback (%d) at %.0fs" % (restarts, target))
                    player.stop()
                    show_buffering()
                    time.sleep(0.5)
                    if player.start_checked(target):
                        continue
                    if src:
                        u2, l2 = resolve_urls(src)
                        if u2:
                            player.url, player.live = u2, l2
                            log("fresh url, retrying")
                            if player.start_checked(target):
                                continue
                    log("could not restart live playback")
                break
            if not player.audio_logged and player.t0 and time.monotonic() - player.t0 > 8.0:
                player.log_audio()
                player.audio_logged = True
            r, _, _ = select.select([pad], [], [], 0.25)
            if not r:
                continue
            raw = pad.read(evsize)
            if not raw or len(raw) < evsize:
                continue
            _, _, etype, code, value = struct.unpack("llHHi", raw)
            if etype == EV_KEY and value == 1:
                if code in (BTN_PHYS_A, BTN_START):
                    log("pad A -> %s" % ("resume" if player.paused else "pause"))
                    player.toggle_pause()
                elif code in (BTN_PHYS_B, BTN_SELECT):
                    log("quit by B")
                    quit_now = True
                else:
                    log("pad key %d (ignored)" % code)
            elif etype == EV_ABS and code == ABS_HAT0X:
                if value == 1:
                    player.seek(SEEK_STEP)
                elif value == -1:
                    player.seek(-SEEK_STEP)
    finally:
        player.stop()
        try:
            pad.close()
        except Exception:
            pass
        try:
            subprocess.run(["sh", LONG_TASK, "end", "twitch"], timeout=10,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
        _auto_resume()
        log("player exit")
    return 0


if __name__ == "__main__":
    sys.exit(run())
