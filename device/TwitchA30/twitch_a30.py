"""Twitch for the Miyoo A30 (Spruce 4.7.0) - runs inside PyUI via pyuiEntry.

Home list = "Search live channels...", "Search games...",
"Play channel or VOD link...", saved
channels (channels.txt) + recent entries. "Search channels..." opens the
on-screen keyboard for a term and queries Twitch's GQL searchFor endpoint
with Spruce curl (live channels only); results show as thumbnail rows (thumb
left, title right) built from live_user_<login>-320x180.jpg previews cached
in thumbs/. The "Quality: 360p" row opens a small picker (160p / 360p / 480p)
saved to quality.txt and read by player.py for re-resolves too. A on the URL row opens the keyboard for a channel name or full
URL; A on a channel/recent row plays it directly. The term is normalized to
a twitch.tv URL and resolved with yt-dlp ("--print is_live --print urls -f
best[height<=480][vcodec^=avc1]/..."), which yields the HLS .m3u8 plus
whether the stream is live. The result is written to /tmp/tw_play.txt (url,
title, "live"/"vod", source URL) and play.sh is launched through
/tmp/cmd_to_run.sh, then PyUI exits so the player gets the screen and the
sound device.

Public streams only (login-required channels do not resolve).
"""

import json
import os
import queue
import random
import re
import subprocess
import threading
import time
import urllib.parse

from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from devices.device import Device
from display.display import Display
from display.font_purpose import FontPurpose
from display.on_screen_keyboard import OnScreenKeyboard
from display.render_mode import RenderMode
from display.resize_type import ResizeType
from themes.theme import Theme

PY = "/mnt/SDCARD/spruce/bin/python/bin/python3.10"
APP_DIR = "/mnt/SDCARD/App/TwitchA30"
YTDLP = APP_DIR + "/yt-dlp"
CHANNELS_FILE = APP_DIR + "/channels.txt"
RECENT_FILE = APP_DIR + "/recent.txt"
GAMES_RECENT_FILE = APP_DIR + "/recent_games.txt"
LOG_FILE = APP_DIR + "/twitch-ui.log"
PLAY_FILE = "/tmp/tw_play.txt"
CMD_FILE = "/tmp/cmd_to_run.sh"
PLAY_SCRIPT = APP_DIR + "/play.sh"
MARKER = "/tmp/tw_opened"
QUALITY_FILE = APP_DIR + "/quality.txt"
QUALITIES = [(160, "160p"), (360, "360p"), (480, "480p")]
MAX_RECENT = 5
RESOLVE_TIMEOUT = 120
CURL = "/mnt/SDCARD/spruce/bin/curl"
THUMB_DIR = APP_DIR + "/thumbs"
THUMB_URL = "https://static-cdn.jtvnw.net/previews-ttv/live_user_%s-320x180.jpg"
GQL_URL = "https://gql.twitch.tv/gql"
CLIENT_ID = "ue6666qo983tsx6so1t0vnawi233wa"
USHER = "https://usher.ttvnw.net"
RESULTS = 12
ROW_H = 96
THUMB_W = 160
THUMB_H = 90
THUMB_X = 6
TEXT_X = THUMB_X + THUMB_W + 10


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
    """Minimal environment for yt-dlp/curl: no PyUI LD_LIBRARY_PATH / LD_PRELOAD."""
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


def _load_recent_games():
    try:
        with open(GAMES_RECENT_FILE) as f:
            return [l.strip() for l in f if l.strip()][:MAX_RECENT]
    except OSError:
        return []


def _save_recent_games(term):
    terms = [term] + [t for t in _load_recent_games() if t != term]
    try:
        with open(GAMES_RECENT_FILE, "w") as f:
            f.write("\n".join(terms[:MAX_RECENT]) + "\n")
    except OSError:
        pass


def _format_for(height):
    return "best[height<=%d][vcodec^=avc1]/best[height<=%d]/best" % (height, height)


def _load_quality():
    """Saved stream height from quality.txt (160/360/480), default 360."""
    try:
        with open(QUALITY_FILE) as f:
            n = int(f.read().strip())
        if any(n == q for q, _ in QUALITIES):
            return n
    except Exception:
        pass
    return 360


def _save_quality(n):
    try:
        with open(QUALITY_FILE, "w") as f:
            f.write("%d\n" % n)
    except OSError:
        pass


def _quality_label(n):
    for q, label in QUALITIES:
        if q == n:
            return label
    return "%dp" % n


def _load_channels():
    try:
        with open(CHANNELS_FILE) as f:
            return [l.strip() for l in f if l.strip() and not l.strip().startswith("#")]
    except OSError:
        return []


class _Thumbs:
    """Background thumbnail downloader (static-cdn.jtvnw.net previews, cached on the card)."""

    def __init__(self):
        self.q = queue.Queue()
        self.lock = threading.Lock()
        self.queued = set()
        self.failed = set()
        try:
            os.makedirs(THUMB_DIR)
        except OSError:
            pass
        t = threading.Thread(target=self._run)
        t.daemon = True
        t.start()

    def path(self, key):
        return os.path.join(THUMB_DIR, key + ".jpg")

    def has(self, key):
        try:
            return os.path.getsize(self.path(key)) > 500
        except OSError:
            return False

    def want(self, key):
        if not key or key in self.failed:
            return
        if self.has(key):
            return
        with self.lock:
            if key in self.queued:
                return
            self.queued.add(key)
        self.q.put(key)

    def _run(self):
        while True:
            key = self.q.get()
            ok = False
            tmp = self.path(key) + ".part"
            try:
                r = subprocess.run([CURL, "-s", "--max-time", "8", "-o", tmp, THUMB_URL % key],
                                   capture_output=True, timeout=15, env=_env())
                if r.returncode == 0 and os.path.getsize(tmp) > 500:
                    os.replace(tmp, self.path(key))
                    ok = True
            except Exception:
                pass
            if not ok:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            with self.lock:
                self.queued.discard(key)
                if not ok:
                    self.failed.add(key)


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
        self.rows_visible = max(1, self.usable // ROW_H)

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

    def wrap(self, text, width, purpose=None, max_lines=2):
        purpose = purpose or FontPurpose.LIST
        text = _clean(text)
        if max_lines <= 1:
            return [self.fit(text, width, purpose)]
        words = text.split()
        lines, cur, i = [], "", 0
        while i < len(words):
            t = (cur + " " + words[i]).strip()
            if not cur or self.text_w(t, purpose) <= width:
                cur, i = t, i + 1
            else:
                lines.append(cur)
                cur = ""
                if len(lines) >= max_lines - 1:
                    break
        if len(lines) < max_lines and (cur or i < len(words)):
            rest = (cur + " " + " ".join(words[i:])).strip()
            lines.append(self.fit(rest, width, purpose))
        return lines[:max_lines] or [""]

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
            if str(rows[i]).startswith(HDR):
                Display.render_text(
                    text=self.cut("  " + str(rows[i])[1:], "  "), x=6, y=y,
                    color=_dim(Theme.text_color(FontPurpose.LIST), 0.58),
                    purpose=FontPurpose.LIST,
                    render_mode=RenderMode.TOP_LEFT_ALIGNED)
                y += self.row_h
                continue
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

    def grid_screen(self, title, rows, sel, top_idx, footer="", thumbs=None):
        """Result rows: thumbnail left, title (+channel) right."""
        Display.clear(title)
        y0 = self.top + 2
        last = min(len(rows), top_idx + self.rows_visible)
        tx = TEXT_X
        tw = self.w - tx - 8
        lh_list = Display.get_line_height(FontPurpose.LIST)
        lh_msg = Display.get_line_height(FontPurpose.MESSAGE)
        lh_sub = Display.get_line_height(FontPurpose.DESCRIPTIVE_LIST_DESCRIPTION)
        for i in range(top_idx, last):
            item = rows[i]
            y = y0 + (i - top_idx) * ROW_H
            selected = (i == sel)
            tcol = (Theme.text_color_selected(FontPurpose.LIST) if selected
                    else Theme.text_color(FontPurpose.LIST))
            subcol = _dim(Theme.text_color(FontPurpose.LIST), 0.72)
            if selected:
                try:
                    Display.render_box(tcol, 2, y, self.w - 4, 2)
                    Display.render_box(tcol, 2, y + ROW_H - 3, self.w - 4, 2)
                    Display.render_box(tcol, 2, y, 2, ROW_H - 1)
                    Display.render_box(tcol, self.w - 4, y, 2, ROW_H - 1)
                except Exception:
                    pass
            vid = item.get("id")
            if vid:
                drew = 0
                if thumbs is not None and thumbs.has(vid):
                    try:
                        drew, _ = Display.render_image(thumbs.path(vid), THUMB_X, y + 3,
                                                       target_width=THUMB_W,
                                                       target_height=THUMB_H,
                                                       resize_type=ResizeType.ZOOM)
                    except Exception:
                        drew = 0
                if not drew:
                    try:
                        Display.render_box((48, 48, 48), THUMB_X, y + 3, THUMB_W, THUMB_H)
                        Display.render_text(
                            text=self.fit(item.get("title", ""), THUMB_W - 12, FontPurpose.MESSAGE),
                            x=THUMB_X + 6, y=y + 3 + THUMB_H // 2, color=subcol,
                            purpose=FontPurpose.MESSAGE,
                            render_mode=RenderMode.MIDDLE_LEFT_ALIGNED)
                    except Exception:
                        pass
                # Title (+ grey channel/viewers line) must fit INSIDE the row:
                # the selection outline's bottom bar is at y + ROW_H - 3, so
                # the block is limited to (ROW_H - 8) px and centred vertically.
                sub = " · ".join(x for x in (item.get("channel"), item.get("duration")) if x)
                sub_h = lh_sub if sub else 0
                max_title = max(1, min(2, (ROW_H - 8 - sub_h) // lh_list))
                title_lines = self.wrap(item.get("title", ""), tw, FontPurpose.LIST, max_title)
                block_h = len(title_lines) * lh_list + sub_h
                ty = y + max(2, (ROW_H - block_h) // 2)
                for ln in title_lines:
                    try:
                        Display.render_text(text=ln, x=tx, y=ty, color=tcol,
                                            purpose=FontPurpose.LIST,
                                            render_mode=RenderMode.TOP_LEFT_ALIGNED)
                    except Exception:
                        pass
                    ty += lh_list
                if sub:
                    try:
                        Display.render_text(text=self.fit(sub, tw, FontPurpose.DESCRIPTIVE_LIST_DESCRIPTION),
                                            x=tx, y=ty + 1, color=subcol,
                                            purpose=FontPurpose.DESCRIPTIVE_LIST_DESCRIPTION,
                                            render_mode=RenderMode.TOP_LEFT_ALIGNED)
                    except Exception:
                        pass
            else:
                try:
                    Display.render_text(text=">> More results (page %d)" % item.get("page", 2),
                                        x=self.w // 2, y=y + ROW_H // 2,
                                        color=tcol, purpose=FontPurpose.LIST,
                                        render_mode=RenderMode.MIDDLE_CENTER_ALIGNED)
                except Exception:
                    pass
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


def _search(term):
    """GQL searchFor for live channels (search returns live-only)."""
    q = ('{ searchFor(userQuery: %s, platform: "web", target: null) '
         '{ channels { items { login displayName broadcastSettings { title } '
         'stream { id game { name } } } } } }' % json.dumps(term))
    payload = json.dumps({"query": q})
    p = subprocess.run([CURL, "-s", "--max-time", "20", "-X", "POST",
                        "-H", "Client-ID: " + CLIENT_ID,
                        "-H", "Content-Type: application/json",
                        "-d", payload, GQL_URL],
                       capture_output=True, text=True, timeout=30, env=_env())
    data = json.loads(p.stdout or "{}")
    items = (data.get("data", {}).get("searchFor", {}).get("channels", {})
             .get("items") or [])
    rows = []
    for it in items:
        if not it or not it.get("login") or not it.get("stream"):
            continue
        title = ((it.get("broadcastSettings") or {}).get("title")
                 or it.get("displayName") or it["login"])
        game = ((it.get("stream") or {}).get("game") or {}).get("name") or ""
        rows.append({"id": it["login"], "title": title,
                     "channel": it.get("displayName") or it["login"],
                     "duration": game or "Live"})
        if len(rows) >= RESULTS:
            break
    return rows


def _viewers_label(n):
    try:
        n = int(n)
    except (TypeError, ValueError):
        return ""
    if n >= 1000000:
        return "%.1fM watching" % (n / 1000000.0)
    if n >= 1000:
        return "%.1fK watching" % (n / 1000.0)
    return "%d watching" % n


def _search_games(term):
    """Games (categories) matching the term via GQL searchFor."""
    q = ('{ searchFor(userQuery: %s, platform: "web", target: null) '
         '{ games { items { id name displayName } } } }' % json.dumps(term))
    items = ((((_gql_curl(q).get("data") or {}).get("searchFor") or {})
              .get("games") or {}).get("items") or [])
    out = []
    seen = set()
    for g in items:
        name = g.get("name") or g.get("displayName")
        if not name or name in seen:
            continue
        seen.add(name)
        out.append({"name": name, "display": _clean(g.get("displayName") or name)})
        if len(out) >= RESULTS:
            break
    return out


STREAM_PAGE = 30


def _game_streams(name, after=None, first=STREAM_PAGE):
    """Live streams of a game, sorted by viewers: {"rows": [...], "cursor": next}
    (cursor is None on the last page; pass it back as `after` for the next)."""
    after_arg = (", after: %s" % json.dumps(after)) if after else ""
    q = ('{ game(name: %s) { streams(first: %d%s, options: {sort: VIEWER_COUNT}) '
         '{ pageInfo { hasNextPage endCursor } '
         'edges { node { title viewersCount broadcaster { login displayName } } } } } }'
         % (json.dumps(name), first, after_arg))
    game = (_gql_curl(q).get("data") or {}).get("game") or {}
    streams = game.get("streams") or {}
    out = []
    for e in (streams.get("edges") or []):
        n = (e or {}).get("node") or {}
        bc = n.get("broadcaster") or {}
        login = bc.get("login")
        if not login:
            continue
        out.append({"id": login,
                    "title": n.get("title") or login,
                    "channel": bc.get("displayName") or login,
                    "duration": _viewers_label(n.get("viewersCount"))})
    pinfo = streams.get("pageInfo") or {}
    cursor = pinfo.get("endCursor") if pinfo.get("hasNextPage") else None
    return {"rows": out, "cursor": cursor}


HOME_ROWS = 4          # Search live channels / Search games / Play link / Quality
HDR = "\x01"           # prefix of a non-selectable home-list section header
HOME_FOOTER = "A: play   SELECT: del   B: exit"


def _dim(color, k=0.72):
    """Dimmed version of a text colour: readable secondary text on black."""
    try:
        return (int(color[0] * k), int(color[1] * k), int(color[2] * k))
    except Exception:
        return (176, 170, 148)


def _home_rows():
    """Home list: 4 fixed rows, then the 'Saved:' channels.txt entries, the
    'Recent channels:' visited entries (deduped) and the 'Recent games:' game search
    terms. Returns (rows, g_idx): g_idx maps a row index to its game term.
    Section headers start with HDR and are skipped by navigation."""
    head = ["Search live channels...", "Search games...",
            "Play channel or VOD link...",
            "Quality: " + _quality_label(_load_quality())]
    seen = set(h.lower() for h in head)
    saved, recent = [], []
    for r in _load_channels():
        k = r.lower()
        if k not in seen:
            seen.add(k)
            saved.append(r)
    for r in _load_recent():
        k = r.lower()
        if k not in seen:
            seen.add(k)
            recent.append(r)
    rows = list(head)
    if saved:
        rows.append(HDR + "Saved:")
        rows.extend(saved)
    if recent:
        rows.append(HDR + "Recent channels:")
        rows.extend(recent)
    g_idx = {}
    grew = _load_recent_games()
    if grew:
        rows.append(HDR + "Recent games:")
        for t in grew:
            g_idx[len(rows)] = t
            rows.append(t)
    return rows, g_idx


def _step(rows, i, d):
    """Move selection by d, skipping section headers, wrapping around."""
    n = len(rows)
    if n <= 0:
        return 0
    for _ in range(n):
        i = (i + d) % n
        if not str(rows[i]).startswith(HDR):
            return i
    return 0


def _remove_entry(name):
    """Drop an entry (case-insensitive) from channels.txt, recent.txt and
    recent_games.txt (comment lines in channels.txt are kept). True if
    anything was removed."""
    key = (name or "").strip().lower()
    if not key:
        return False
    removed = False
    for path, keep_comments in ((CHANNELS_FILE, True), (RECENT_FILE, False),
                                (GAMES_RECENT_FILE, False)):
        try:
            with open(path) as f:
                lines = [l.rstrip("\n") for l in f]
        except OSError:
            continue
        out = []
        hit = False
        for l in lines:
            s = l.strip()
            if keep_comments and s.startswith("#"):
                out.append(l)
                continue
            if not s:
                continue
            if s.lower() == key:
                hit = True
                continue
            out.append(l)
        if hit:
            removed = True
            try:
                tmp = path + ".tmp"
                with open(tmp, "w") as f:
                    f.write("\n".join(out) + ("\n" if out else ""))
                os.replace(tmp, path)
            except OSError as e:
                _log("delete write failed: %s" % e)
    return removed


def _normalize(term):
    """Normalize a channel name/handle/VOD path to a Twitch URL."""
    s = (term or "").strip()
    if not s:
        return ""
    if s.startswith("http://") or s.startswith("https://"):
        return s
    if s.startswith("videos/"):
        return "https://www.twitch.tv/" + s
    return "https://www.twitch.tv/" + s.lstrip("@").replace(" ", "").lower()


def _title_for(term):
    """Short display title from whatever the user typed or picked."""
    s = (term or "").strip()
    if s.startswith("http://") or s.startswith("https://"):
        tail = s.rsplit("/", 1)[-1]
        tail = tail.split("?", 1)[0].split("#", 1)[0]
        if tail:
            s = tail
    return _clean(s)[:40]


# --- fast resolve: Twitch's own 2-request flow (GQL token + usher m3u8) ----
# yt-dlp costs ~18 s on the A30 (6 s Python import alone); this is ~1 s and
# falls back to yt-dlp for anything that is not a plain channel/VOD URL.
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


def _gql_curl(query, timeout=20):
    payload = json.dumps({"query": query})
    p = subprocess.run([CURL, "-s", "--max-time", str(timeout), "-X", "POST",
                        "-H", "Client-ID: " + CLIENT_ID,
                        "-H", "Content-Type: application/json",
                        "-d", payload, GQL_URL],
                       capture_output=True, text=True, timeout=timeout + 8,
                       env=_env())
    return json.loads(p.stdout or "{}")


class _Offline(Exception):
    """Channel offline / VOD gone: a definite answer, no yt-dlp needed."""


def _direct_resolve(src, cap):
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
    resp = _gql_curl(q)
    data = resp.get("data") or {}
    tok = data.get(method) or {}
    val, sig = tok.get("value"), tok.get("signature")
    if not val or not sig:
        if "data" in resp and not resp.get("errors"):
            # GQL answered cleanly with a null token: the channel is offline
            # (or the VOD is gone). No point starting yt-dlp for that.
            raise _Offline("Channel is not live right now." if kind == "live"
                           else "That VOD is not available.")
        return None
    qs = urllib.parse.urlencode({
        "allow_source": "true", "allow_audio_only": "true", "allow_spectre": "true",
        "p": random.randint(1000000, 10000000), "platform": "web", "player": "twitchweb",
        "supported_codecs": "av1,h265,h264", "playlist_include_framerate": "true",
        "sig": sig, "token": val})
    p = subprocess.run([CURL, "-s", "--max-time", "20",
                        "%s/%s/%s.m3u8?%s" % (USHER, path, ident, qs)],
                       capture_output=True, text=True, timeout=30, env=_env())
    body = p.stdout or ""
    if "#EXT-X-STREAM-INF" not in body:
        # usher answers an offline channel / missing VOD with a JSON error
        # ("Can not find channel", 404) instead of a master playlist.
        if '"error"' in body:
            raise _Offline("Channel is not live right now." if kind == "live"
                           else "That VOD is not available.")
        return None
    lines = body.splitlines()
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
        score = (avc, h)   # prefer H.264, then the tallest rendition within cap
        if best is None or score > best[0]:
            best = (score, url)
    if not best:
        return None
    return (best[1], kind == "live")


def _ytdlp_error(p):
    """Readable one-liner from a failed yt-dlp run (the deprecation warning
    and the long wiki URLs are not something to show on a handheld)."""
    err = (p.stderr or "").strip()
    lines = [l.strip() for l in err.splitlines()
             if l.strip() and "Deprecated Feature" not in l]
    if any("is not currently live" in l for l in lines):
        return "Channel is not live right now."
    if any("does not exist" in l for l in lines):
        return "That VOD is not available."
    last = lines[-1] if lines else ""
    last = re.sub(r"^ERROR:\s*", "", last)
    return last[:90] or ("yt-dlp rc=%s" % p.returncode)


def _resolve(src):
    """(stream_url, live): direct GQL+usher first, yt-dlp as the fallback."""
    try:
        r = _direct_resolve(src, _load_quality())
        if r:
            _log("resolve direct %s" % ("live" if r[1] else "vod"))
            return r
        _log("direct resolve returned nothing, yt-dlp fallback")
    except _Offline as e:
        _log("resolve: %s" % e)
        raise RuntimeError(str(e))
    except Exception as e:
        _log("direct resolve failed (%s), yt-dlp fallback" % e)
    p = _ytdlp(["--print", "is_live", "--print", "urls", "-f",
                _format_for(_load_quality()), src],
               RESOLVE_TIMEOUT)
    lines = [l.strip() for l in (p.stdout or "").splitlines() if l.strip()]
    live = lines[0].lower() == "true" if lines else False
    url = None
    for l in lines[1:]:
        if l.startswith("http"):
            url = l
            break
    if not url:
        raise RuntimeError(_ytdlp_error(p))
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


def _quality_flow(ui):
    """Pick stream quality (160p/360p/480p); saved to quality.txt."""
    heights = [q for q, _ in QUALITIES]
    rows = [label for _, label in QUALITIES]
    cur = _load_quality()
    sel = heights.index(cur) if cur in heights else 1
    top_idx = 0
    while True:
        ui.list_screen("Quality", rows, sel, top_idx, footer="A: set   B: back")
        if not Controller.get_input():
            time.sleep(0.03)
            continue
        inp = Controller.last_input()
        if inp == ControllerInput.B:
            return
        if inp == ControllerInput.DPAD_UP:
            sel = len(rows) - 1 if sel <= 0 else sel - 1
        elif inp == ControllerInput.DPAD_DOWN:
            sel = 0 if sel >= len(rows) - 1 else sel + 1
        elif inp == ControllerInput.A:
            _save_quality(heights[sel])
            _log("quality %s" % rows[sel])
            return
        top_idx = ui.scroll(sel, top_idx)


def _results_flow(ui, thumbs, results, title, more=None):
    """Channel thumbnail grid: A plays the selected channel, B returns.

    With `more` (a callback returning (rows, has_next)) a trailing
    ">> More results (page N)" row loads the next page and appends it."""
    sel, top_idx = 0, 0
    page = 2
    has_more = more is not None
    state = None
    while True:
        shown = results + ([{"page": page}] if has_more else [])
        top_idx = ui.scroll(sel, top_idx, ui.rows_visible)
        need = []
        last = min(len(results), top_idx + ui.rows_visible + 2)
        for i in range(top_idx, last):
            login = results[i].get("id")
            if login:
                need.append(login)
                thumbs.want(login)
        snapshot = (sel, top_idx, len(shown), has_more,
                    tuple(thumbs.has(v) for v in need))
        if snapshot != state:
            ui.grid_screen(title, shown, sel, top_idx,
                           footer=("A: play / more   B: back" if has_more
                                   else "A: play   B: back"),
                           thumbs=thumbs)
            state = snapshot
        if not Controller.get_input():
            time.sleep(0.04)
            continue
        inp = Controller.last_input()
        if inp == ControllerInput.B:
            try:
                Display.clear_image_cache()
            except Exception:
                pass
            return
        elif inp == ControllerInput.DPAD_UP:
            sel = len(shown) - 1 if sel <= 0 else sel - 1
        elif inp == ControllerInput.DPAD_DOWN:
            sel = 0 if sel >= len(shown) - 1 else sel + 1
        elif inp == ControllerInput.A:
            item = shown[sel]
            if not item.get("id"):
                # the ">> More results" row: fetch and append the next page
                ui.message("Twitch", "Loading more...", "")
                try:
                    res = _busy(ui, "Twitch", "Loading more", "", more)
                except Exception as e:
                    _log("more failed: %s" % e)
                    has_more = False
                    state = None
                    continue
                new_rows, has_more = res if res else ([], False)
                if new_rows:
                    have = {x.get("id") for x in results}
                    new_rows = [x for x in new_rows if x.get("id") and x.get("id") not in have]
                if new_rows:
                    sel = len(results)
                    results.extend(new_rows)
                    page += 1
                    _log("more: +%d rows (page %d)" % (len(new_rows), page - 1))
                state = None
                continue
            name = item["title"]
            url = "https://www.twitch.tv/" + item["id"]
            ui.message("Twitch", "Resolving...", ui.cut(name))
            _log("resolve %s" % url)
            try:
                stream_url, live = _busy(ui, "Twitch", "Resolving", ui.cut(name),
                                         lambda: _resolve(url))
            except Exception as e:
                _log("resolve failed: %s" % e)
                ui.message("Twitch", "Could not resolve", ui.cut(str(e)))
                time.sleep(3)
                continue
            _save_recent(item["id"])
            _hand_off(name, stream_url, live, url)
            ui.message("Twitch", "Opening...", ui.cut(name))
            time.sleep(0.4)
            _exit_pyui()


def _search_flow(ui, thumbs, term):
    """Search term -> channel thumbnail grid; returns when the user backs out."""
    ui.message("Twitch", "Searching...", ui.cut(term))
    _log("search %r" % term)
    try:
        results = _busy(ui, "Twitch", "Searching", ui.cut(term), lambda: _search(term))
    except Exception as e:
        _log("search failed: %s" % e)
        ui.message("Twitch", "Search failed", ui.cut(str(e)))
        time.sleep(2.5)
        return
    if not results:
        ui.message("Twitch", "No live channels", ui.cut(term))
        time.sleep(2.5)
        return
    _results_flow(ui, thumbs, results, ui.cut("Live channels: " + term))


def _games_flow(ui, thumbs, term):
    """Search term -> game list -> top live streams of the picked game."""
    ui.message("Twitch", "Searching games...", ui.cut(term))
    _log("games %r" % term)
    try:
        games = _busy(ui, "Twitch", "Searching games", ui.cut(term),
                      lambda: _search_games(term))
    except Exception as e:
        _log("game search failed: %s" % e)
        ui.message("Twitch", "Search failed", ui.cut(str(e)))
        time.sleep(2.5)
        return
    if not games:
        ui.message("Twitch", "No games", ui.cut(term))
        time.sleep(2.5)
        return
    _save_recent_games(term)
    names = [g["display"] for g in games]
    sel, top_idx = 0, 0
    while True:
        ui.list_screen(ui.cut("Games: " + term), names, sel, top_idx,
                       footer="A: live streams   B: back")
        if not Controller.get_input():
            time.sleep(0.04)
            continue
        inp = Controller.last_input()
        if inp == ControllerInput.B:
            return
        elif inp == ControllerInput.DPAD_UP:
            sel = len(games) - 1 if sel <= 0 else sel - 1
        elif inp == ControllerInput.DPAD_DOWN:
            sel = 0 if sel >= len(games) - 1 else sel + 1
        elif inp == ControllerInput.A:
            g = games[sel]
            ui.message("Twitch", "Loading streams...", ui.cut(g["display"]))
            _log("game streams %r" % g["name"])
            try:
                res = _busy(ui, "Twitch", "Loading streams", ui.cut(g["display"]),
                            lambda: _game_streams(g["name"]))
            except Exception as e:
                _log("game streams failed: %s" % e)
                ui.message("Twitch", "Failed", ui.cut(str(e)))
                time.sleep(2.5)
                continue
            rows = (res or {}).get("rows") or []
            if not rows:
                ui.message("Twitch", "No live streams", ui.cut(g["display"]))
                time.sleep(2.5)
                continue
            st8 = {"cursor": (res or {}).get("cursor")}

            def _more(name=g["name"], st=st8):
                nxt = _game_streams(name, st["cursor"])
                st["cursor"] = nxt["cursor"]
                return nxt["rows"], nxt["cursor"] is not None

            _results_flow(ui, thumbs, rows, ui.cut(g["display"] + ": live"),
                          more=(_more if st8["cursor"] else None))
        top_idx = ui.scroll(sel, top_idx)


def run(**kwargs):
    _log("open")
    try:
        with open(MARKER, "w") as f:
            f.write(str(os.getpid()))
    except OSError:
        pass
    ui = _Ui()
    thumbs = _Thumbs()
    while True:
        rows, g_idx = _home_rows()
        sel, top_idx = 0, 0
        mode, text = None, None
        while True:
            ui.list_screen("Twitch", rows, sel, top_idx, footer=HOME_FOOTER)
            if not Controller.get_input():
                time.sleep(0.03)
                continue
            inp = Controller.last_input()
            if inp == ControllerInput.B:
                _log("close")
                return
            if inp == ControllerInput.DPAD_UP:
                sel = _step(rows, sel, -1)
            elif inp == ControllerInput.DPAD_DOWN:
                sel = _step(rows, sel, 1)
            elif inp == ControllerInput.SELECT:
                # delete a saved channel / recent entry from the list
                if sel >= HOME_ROWS and not str(rows[sel]).startswith(HDR):
                    name = rows[sel]
                    if _remove_entry(name):
                        _log("delete %r" % name)
                        rows, g_idx = _home_rows()
                        if sel >= len(rows):
                            sel = len(rows) - 1
                        if str(rows[sel]).startswith(HDR):
                            sel = _step(rows, sel, 1) if sel + 1 < len(rows) else _step(rows, sel, -1)
                        top_idx = ui.scroll(sel, top_idx)
                        ui.list_screen("Twitch", rows, sel, top_idx,
                                       footer=HOME_FOOTER)
                        time.sleep(0.15)
            elif inp == ControllerInput.A:
                if sel == 0:
                    mode = "search"
                    text = (OnScreenKeyboard().get_input("Search live channels",
                                                         starting_text="") or "").strip()
                    if not text:
                        continue
                elif sel == 1:
                    mode = "games"
                    text = (OnScreenKeyboard().get_input("Search games",
                                                         starting_text="") or "").strip()
                    if not text:
                        continue
                elif sel == 2:
                    mode = "url"
                    text = (OnScreenKeyboard().get_input("Channel name or VOD link",
                                                         starting_text="") or "").strip()
                elif sel == 3:
                    mode = "quality"
                elif sel in g_idx:
                    mode = "games"
                    text = g_idx[sel]
                else:
                    mode = "play"
                    text = rows[sel]
                break
            top_idx = ui.scroll(sel, top_idx)
        if mode == "search":
            _search_flow(ui, thumbs, text)
            continue
        if mode == "games":
            _games_flow(ui, thumbs, text)
            continue
        if mode == "quality":
            _quality_flow(ui)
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