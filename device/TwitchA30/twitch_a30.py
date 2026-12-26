"""Twitch for the Miyoo A30 (Spruce 4.7.0) - runs inside PyUI via pyuiEntry.

Home list = "Enter channel or VOD URL..." + saved channels (channels.txt) +
recent entries. A on the first row opens PyUI's on-screen keyboard for a
channel name or full URL; A on a channel/recent row plays it directly. The
term is normalized to a twitch.tv URL and resolved with yt-dlp
("--print is_live --print urls -f best[height<=480][vcodec^=avc1]/..."),
which yields the HLS .m3u8 plus whether the stream is live. The result is
written to /tmp/tw_play.txt (url, title, "live"/"vod", source URL) and
play.sh is launched through /tmp/cmd_to_run.sh, then PyUI exits so the
player gets the screen and the sound device.

No thumbnails, no search; public streams only (login-required channels do
not resolve).
"""

import os
import subprocess
import threading
import time

from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from devices.device import Device
from display.display import Display
from display.font_purpose import FontPurpose
from display.on_screen_keyboard import OnScreenKeyboard
from display.render_mode import RenderMode
from themes.theme import Theme

PY = "/mnt/SDCARD/spruce/bin/python/bin/python3.10"
APP_DIR = "/mnt/SDCARD/App/TwitchA30"
YTDLP = APP_DIR + "/yt-dlp"
CHANNELS_FILE = APP_DIR + "/channels.txt"
RECENT_FILE = APP_DIR + "/recent.txt"
LOG_FILE = APP_DIR + "/twitch-ui.log"
PLAY_FILE = "/tmp/tw_play.txt"
CMD_FILE = "/tmp/cmd_to_run.sh"
PLAY_SCRIPT = APP_DIR + "/play.sh"
MARKER = "/tmp/tw_opened"
FORMAT = "best[height<=480][vcodec^=avc1]/best[height<=480]/best"
MAX_RECENT = 5
RESOLVE_TIMEOUT = 120


def _clean(text):
    """Drop glyphs the theme font draws as boxes (emoji, CJK markers)."""
    out = []
    for ch in (text or ""):
        o = ord(ch)
        if o < 128 or 0x00A0 <= o <= 0x024F or 0x2010 <= o <= 0x2027:
            out.append(ch)
        else:
            out.append(" ")
    return " ".join("".join(out).split())


def _log(msg):
    try:
        with open(LOG_FILE, "a") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


def _env():
    """Minimal environment for yt-dlp: no PyUI LD_LIBRARY_PATH / LD_PRELOAD."""
    env = {
        "PATH": os.environ.get("PATH", "/mnt/SDCARD/spruce/bin:/usr/bin:/bin"),
        "HOME": "/tmp",
        "TZ": os.environ.get("TZ", "UTC"),
    }
    cert = os.environ.get("SSL_CERT_FILE")
    if cert:
        env["SSL_CERT_FILE"] = cert
    return env


def _ytdlp(args, timeout):
    return subprocess.run([PY, YTDLP, "--no-warnings"] + args,
                          capture_output=True, text=True, timeout=timeout,
                          env=_env(), cwd=APP_DIR)


def _load_recent():
    try:
        with open(RECENT_FILE) as f:
            return [l.strip() for l in f if l.strip()][:MAX_RECENT]
    except OSError:
        return []


def _save_recent(term):
    terms = [term] + [t for t in _load_recent() if t != term]
    try:
        with open(RECENT_FILE, "w") as f:
            f.write("\n".join(terms[:MAX_RECENT]) + "\n")
    except OSError:
        pass


def _load_channels():
    try:
        with open(CHANNELS_FILE) as f:
            return [l.strip() for l in f if l.strip() and not l.strip().startswith("#")]
    except OSError:
        return []


def _normalize(text):
    """Turn a channel name / @handle / VOD path into a twitch.tv URL."""
    s = (text or "").strip()
    if not s:
        return ""
    if s.startswith("http://") or s.startswith("https://"):
        return s
    if s.startswith("videos/"):
        return "https://www.twitch.tv/" + s
    return "https://www.twitch.tv/" + s.lstrip("@").replace(" ", "").lower()


def _title_for(text_or_url):
    """Short display title from whatever the user typed or picked."""
    s = (text_or_url or "").strip()
    if s.startswith("http://") or s.startswith("https://"):
        tail = s.rsplit("/", 1)[-1]
        tail = tail.split("?", 1)[0].split("#", 1)[0]
        if tail:
            s = tail
    return _clean(s)[:40]


def _resolve(src):
    """(stream_url, live) for a source URL via yt-dlp --print is_live/urls."""
    p = _ytdlp(["--print", "is_live", "--print", "urls", "-f", FORMAT, src],
               RESOLVE_TIMEOUT)
    lines = [l.strip() for l in (p.stdout or "").splitlines() if l.strip()]
    live = lines[0].lower() == "true" if lines else False
    url = None
    for l in lines[1:]:
        if l.startswith("http"):
            url = l
            break
    if not url:
        raise RuntimeError("yt-dlp rc=%s %s" % (p.returncode, (p.stderr or "").strip()[-200:]))
    return url, live


def _hand_off(title, stream_url, live, src):
    with open(PLAY_FILE, "w") as f:
        f.write(stream_url + "\n" + title + "\n"
                + ("live" if live else "vod") + "\n" + src + "\n")
    with open(CMD_FILE, "w") as f:
        f.write("sh %s" % PLAY_SCRIPT)
    _log("handoff %s (%s)" % (title, "live" if live else "vod"))


def _exit_pyui():
    try:
        Display.deinit_display()
    except Exception:
        pass
    try:
        os.sync()
    except Exception:
        pass
    os._exit(0)


def _busy(ui, title, line, sub, fn):
    """Run fn() in a worker thread while the screen shows a live timer."""
    box = {}

    def work():
        try:
            box["r"] = fn()
        except Exception as e:
            box["e"] = e

    t = threading.Thread(target=work)
    t.daemon = True
    t.start()
    t0 = time.time()
    while t.is_alive():
        s = int(time.time() - t0)
        ui.message(title, "%s%s  %ds" % (line, "." * (1 + s % 3), s), sub)
        t.join(0.6)
    if "e" in box:
        raise box["e"]
    return box.get("r")


class _Ui:
    def __init__(self):
        dev = Device.get_device()
        self.w = dev.screen_width()
        self.h = dev.screen_height()
        self.top = Display.get_top_bar_height()
        self.bottom = Display.get_bottom_bar_height()
        self.row_h = Display.get_line_height(FontPurpose.LIST) + 8
        self.usable = self.h - self.top - self.bottom
        self.visible = max(1, self.usable // self.row_h)

    def text_w(self, text, purpose):
        try:
            return Display.get_text_width_from_glyphs(purpose, text)
        except Exception:
            return len(text) * 10

    def fit(self, text, width, purpose=None):
        purpose = purpose or FontPurpose.LIST
        text = _clean(text)
        try:
            if self.text_w(text, purpose) <= width:
                return text
            lo, hi = 0, len(text)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if self.text_w(text[:mid] + "…", purpose) <= width:
                    lo = mid
                else:
                    hi = mid - 1
            return (text[:lo].rstrip() + "…") if lo else "…"
        except Exception:
            return text[:38] + ("…" if len(text) > 38 else "")

    def cut(self, text, prefix=""):
        text = _clean(text)
        avail = self.w - 18
        try:
            if prefix:
                avail -= Display.get_text_width_from_glyphs(FontPurpose.LIST, prefix)
            if Display.get_text_width_from_glyphs(FontPurpose.LIST, text) <= avail:
                return text
            lo, hi = 0, len(text)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if Display.get_text_width_from_glyphs(FontPurpose.LIST, text[:mid] + "…") <= avail:
                    lo = mid
                else:
                    hi = mid - 1
            return text[:lo].rstrip() + "…"
        except Exception:
            return text[:38] + ("…" if len(text) > 38 else "")

    def message(self, title, line1, line2=""):
        Display.clear(title)
        if line1:
            Display.render_text(text=line1, x=self.w // 2, y=self.h // 2 - 10,
                                color=Theme.text_color(FontPurpose.MESSAGE),
                                purpose=FontPurpose.MESSAGE,
                                render_mode=RenderMode.MIDDLE_CENTER_ALIGNED)
        if line2:
            Display.render_text(text=line2, x=self.w // 2, y=self.h // 2 + 22,
                                color=Theme.text_color(FontPurpose.LIST),
                                purpose=FontPurpose.LIST,
                                render_mode=RenderMode.MIDDLE_CENTER_ALIGNED)
        Display.present()

    def list_screen(self, title, rows, sel, top_idx, footer=""):
        Display.clear(title)
        y = self.top + 4
        last = min(len(rows), top_idx + self.visible)
        for i in range(top_idx, last):
            selected = (i == sel)
            color = (Theme.text_color_selected(FontPurpose.LIST) if selected
                     else Theme.text_color(FontPurpose.LIST))
            prefix = "> " if selected else "  "
            Display.render_text(text=prefix + self.cut(rows[i], prefix),
                                x=6, y=y, color=color, purpose=FontPurpose.LIST,
                                render_mode=RenderMode.TOP_LEFT_ALIGNED)
            y += self.row_h
        if footer:
            Display.render_text(text=footer, x=self.w // 2, y=self.h - self.bottom - 2,
                                color=Theme.text_color(FontPurpose.MESSAGE),
                                purpose=FontPurpose.MESSAGE,
                                render_mode=RenderMode.BOTTOM_CENTER_ALIGNED)
        Display.present()

    def scroll(self, sel, top_idx, visible=None):
        visible = visible or self.visible
        if sel < top_idx:
            top_idx = sel
        elif sel >= top_idx + visible:
            top_idx = sel - visible + 1
        return max(0, top_idx)

def run(**kwargs):
    _log("open")
    try:
        with open(MARKER, "w") as f:
            f.write(str(os.getpid()))
    except OSError:
        pass
    ui = _Ui()
    while True:
        rows = ["Enter channel or VOD URL..."] + _load_channels() + _load_recent()
        seen = set()
        uniq = []
        for r in rows:
            key = r.lower()
            if key not in seen:
                seen.add(key)
                uniq.append(r)
        rows = uniq
        sel, top_idx = 0, 0
        text = None
        while True:
            ui.list_screen("Twitch", rows, sel, top_idx, footer="A: play   B: exit")
            if not Controller.get_input():
                time.sleep(0.03)
                continue
            inp = Controller.last_input()
            if inp == ControllerInput.B:
                _log("close")
                return
            if inp == ControllerInput.DPAD_UP:
                sel = len(rows) - 1 if sel <= 0 else sel - 1
            elif inp == ControllerInput.DPAD_DOWN:
                sel = 0 if sel >= len(rows) - 1 else sel + 1
            elif inp == ControllerInput.A:
                if sel == 0:
                    text = OnScreenKeyboard().get_input("Twitch channel or URL", starting_text="")
                else:
                    text = rows[sel]
                text = (text or "").strip()
                break
            top_idx = ui.scroll(sel, top_idx)
        if not text:
            continue
        url = _normalize(text)
        if not url:
            continue
        title = _title_for(text)
        if not text.lower().startswith("http"):
            _save_recent(text)
        ui.message("Twitch", "Resolving...", ui.cut(title))
        _log("resolve %s" % url)
        try:
            stream_url, live = _busy(ui, "Twitch", "Resolving", ui.cut(title),
                                     lambda: _resolve(url))
        except Exception as e:
            _log("resolve failed: %s" % e)
            ui.message("Twitch", "Could not resolve", ui.cut(str(e)))
            time.sleep(3)
            continue
        _hand_off(title, stream_url, live, url)
        ui.message("Twitch", "Opening...", ui.cut(title))
        time.sleep(0.4)
        _exit_pyui()