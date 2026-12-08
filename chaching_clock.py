#!/usr/bin/env python3
"""
ChaChing Clock
A Windows 98 style time tracker with a pomodoro timer and a live money counter.

Run it:    python chaching_clock.py
Needs:     Python 3.8 or newer. Nothing to install (Tkinter ships with Python on Windows).
Data:      chaching_clock.json is created next to this script. It holds your
           settings, projects and every time entry. Back it up to back up everything.
Font:      drop your MS Serif .otf (or .ttf) file next to this script. It is loaded
           automatically, no installing needed. See Help > About for what was found.

Quick tour
  * Pick a project, type what you are working on, press Start.
  * The calendar cell of today fills up like an aquarium, one colour per project.
  * The time box shows this run, this day, this week or this month (your choice).
  * Money earned shows Today, This Week, This Month or This Project (your choice).
  * Hover a day and press the faint "+" to add time by hand. Double-click a day to
    see, edit or delete its entries.
  * Next to the month and year boxes: < and > move one week, << and >> move one
    month. Holding a button repeats. The mouse wheel also scrolls by week.
  * Every week row has a Summary button, and the month has one too. Summaries can
    be saved as PDF or Markdown.
  * Ctrl+Enter starts and stops the timer.
  * Pomodoro breaks can count as work time: File > Settings > Pomodoro.
  * Safety: copies of your data are kept in a ChaChing Clock Backups folder inside Documents. See
    File > Back Up Now and File > Restore from Backup. A damaged or missing data file offers the newest backup.
  * Sounds: low-high on Start, high-low on Stop, a victory fanfare when a pomodoro is done.
"""

import base64
import calendar
import contextlib
import datetime as dt
import json
import math
import os
import queue
import random
import re
import struct
import subprocess
import sys
import threading
import time
import tkinter as tk
import zlib
from collections import defaultdict
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk
from tkinter import font as tkfont

APP_NAME = "ChaChing Clock"
APP_VERSION = "1.0"

# ---------------------------------------------------------------------------
# Windows 98 look
# ---------------------------------------------------------------------------
FACE, HILITE, SHADOW, DARK, WHITE = "#C0C0C0", "#FFFFFF", "#808080", "#000000", "#FFFFFF"
LIGHT, TITLE_END = "#DFDFDF", "#1084D0"
NAVY, TIP_BG, GREEN = "#000080", "#FFFFE1", "#006400"

# Fallbacks, used only when no .otf/.ttf file sits next to the script.
UI_FONTS = ["MS Sans Serif", "Microsoft Sans Serif", "Tahoma", "Arial", "DejaVu Sans", "Helvetica"]
MONO_FONTS = ["Lucida Console", "Courier New", "DejaVu Sans Mono", "Courier"]
FONT_NAMES = ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont",
              "TkCaptionFont", "TkSmallCaptionFont", "TkIconFont", "TkTooltipFont")

JOB_TYPES = ["Design", "Editing", "Research", "Revision"]
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
PALETTE = ["#E74C3C", "#E67E22", "#F1C40F", "#A3CB38", "#2ECC71", "#1ABC9C", "#00CEC9", "#3498DB",
           "#4B59C8", "#9B59B6", "#E84393", "#FD79A8", "#A0522D", "#7F8C8D", "#34495E", "#FF7675"]

GAP_LIMIT = 90  # seconds without a clock tick before we assume the PC was asleep

# Sounds as (frequency in Hz, milliseconds). A frequency of 0 is a short rest.
SOUNDS = {
    "start": [(659, 100), (1319, 200)],                                   # low note, high note
    "stop": [(1319, 100), (659, 240)],                                    # high note, low note
    "victory": [(523, 140), (0, 45), (659, 70), (784, 70), (1047, 70), (0, 45),
                (784, 140), (0, 45), (1047, 520)],                        # ta dadada ta ta!
    "done": [(880, 120), (1175, 120), (1568, 120)],                       # break is over
}
SOUND_QUEUE = queue.Queue()    # sounds wait in line instead of overlapping
_sound_thread = None


def _sound_worker():
    while True:
        notes = SOUND_QUEUE.get()
        try:
            import winsound
            for freq, ms in notes:
                if freq:
                    winsound.Beep(freq, ms)
                else:
                    time.sleep(ms / 1000.0)
        except Exception:
            pass


def play_notes(notes):
    """Queue a sound for the background player (Windows). They play one after the other."""
    global _sound_thread
    if _sound_thread is None:
        _sound_thread = threading.Thread(target=_sound_worker, daemon=True)
        _sound_thread.start()
    SOUND_QUEUE.put(notes)

KEEP_RATE = object()  # "leave the entry's rate as it is" when editing an entry

REPORT_DEFAULTS = {"totals": True, "facts": True, "projects": True, "clients": True, "months": True,
                   "days": True, "entries": True, "money": True, "comments": True, "extras": True,
                   "extras_in_total": True, "payments": True}
REPORT_SECTIONS = {
    "period": [("totals", "Totals (total time and total earned)"), ("projects", "Project breakdown"),
               ("clients", "Totals per client"), ("extras", "Extra items (the ones you add below)"),
               ("days", "Daily totals"), ("entries", "Every time entry")],
    "project": [("totals", "Totals (total time and total earned)"),
                ("facts", "Project facts (first and last day, days worked, average)"), ("months", "Time per month"),
                ("extras", "Extra items (the ones you add below)"),
                ("payments", "Payments received and hours paid for"), ("days", "Daily totals"),
                ("entries", "Every time entry")]}
REPORT_DETAILS = [("money", "Show rates and money amounts"), ("comments", "Show the comment of each time entry"),
                  ("extras_in_total", "Add the extra items to the grand total")]


def parse_number(text, kind="amount"):
    """A number the way a person types it: 12, 12.5, 12,5, 1,250.75, 1.250,75, 2,400,000, -3 and, for a quantity,
    2.4M or 850k. Raises ValueError for anything else (also for nan, inf and a negative quantity)."""
    s = re.sub(r"[\s_$\u20ac\u00a3]", "", str(text))
    mult = 1.0
    if kind == "qty" and s[-1:].lower() in ("k", "m", "b"):
        mult, s = {"k": 1e3, "m": 1e6, "b": 1e9}[s[-1].lower()], s[:-1]
    if not re.fullmatch(r"[+-]?[\d.,]*\d[\d.,]*", s):
        raise ValueError(text)
    if "," in s and "." in s:  # the last separator is the decimal one
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", "") if re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+", s) else s.replace(",", ".")
    elif s.count(".") > 1:
        if not re.fullmatch(r"[+-]?\d{1,3}(\.\d{3})+", s):
            raise ValueError(text)
        s = s.replace(".", "")
    value = float(s) * mult
    if not math.isfinite(value) or (kind == "qty" and value < 0):
        raise ValueError(text)
    return value


def plain_number(v):
    """A number for a text box: 2400000 (not 2.4e+06), 18.4 (not 18.400000), empty for None."""
    if v is None:
        return ""
    return str(int(round(v))) if abs(v - round(v)) < 1e-9 else f"{v:.6f}".rstrip("0").rstrip(".")


def fmt_qty(q):
    return f"{q:,.0f}" if abs(q - round(q)) < 1e-9 else f"{q:,.3f}".rstrip("0").rstrip(".")


def money_signed(a, cur):
    """Like fmt_money, but a negative amount (a discount) reads -$5.00."""
    return ("-" if a < 0 else "") + fmt_money(abs(a), cur)


def clean_extras(items):
    """Extra items for a report, made safe: [{"text", "qty" (or None), "unit", "amount" (or None)}], at most 50."""
    out = []
    for x in items if isinstance(items, list) else []:
        if not isinstance(x, dict):
            continue
        text = str(x.get("text", "")).strip()[:120]
        if not text:
            continue
        ok_num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
        qty = float(x["qty"]) if ok_num(x.get("qty")) and x["qty"] >= 0 else None
        amount = float(x["amount"]) if ok_num(x.get("amount")) else None
        out.append({"text": text, "qty": qty, "unit": str(x.get("unit", "")).strip()[:24], "amount": amount})
        if len(out) >= 50:
            break
    return out


def client_key(name):
    """Clients are matched by name, ignoring capitals and extra spaces."""
    return " ".join(str(name or "").split()).casefold()


def clean_payments(items, project_ids, used_ids, next_free):
    """Payments received in advance, made safe: [{"id", "project_id", "client", "date", "amount", "note"}].
    A payment is for one project (project_id) or for every project of a client (project_id None, client = name).
    Returns (payments, problems, next_free). A payment of a project that no longer exists is dropped."""
    out, problems = [], []
    ok_num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    for x in items if isinstance(items, list) else []:
        pid, client = None, ""
        try:
            good = (isinstance(x, dict) and isinstance(x["id"], int) and ok_num(x["amount"]) and x["amount"] != 0
                    and bool(dt.date.fromisoformat(x["date"])))
            if good:
                pid, client = x.get("project_id"), " ".join(str(x.get("client") or "").split())[:80]
                good = (isinstance(pid, int) and not isinstance(pid, bool)) or (pid is None and bool(client))
        except Exception:
            good = False
        if not good:
            problems.append(f"payment skipped: {str(x)[:70]}")
            continue
        if pid is not None and pid not in project_ids:
            problems.append(f"payment skipped (its project is gone): {str(x)[:70]}")
            continue
        xid = x["id"]
        if xid in used_ids:  # numbers are shared with projects and time entries, so they must stay unique
            xid, next_free = next_free, next_free + 1
            problems.append("a payment number was used twice and was renumbered")
        used_ids.add(xid)
        out.append({"id": xid, "project_id": pid, "client": client if pid is None else "", "date": x["date"],
                    "amount": round(float(x["amount"]), 2), "note": str(x.get("note") or "")[:120]})
    return out, problems, next_free


PAY_EPS = 0.005  # half a cent: money differences smaller than this do not count


def position_of(entries, rate_of, earmarked, pool, pid=None, rate=None, lo="", hi="9999-12-31"):
    """How far the money received reaches through the time worked. `entries` is all the time of one client (or of
    one project) in date order. Money for one project (earmarked: {project id: amount}) pays that project's time
    first; the money for all projects of the client (pool) then pays whatever is still open, oldest day first,
    whichever project it was on. Each entry is paid at its own rate. Time that is not billable (rate 0) neither
    needs payment nor counts as paid. The result is about project `pid` (None = all the entries); lo..hi
    (ISO dates) is a period to report on separately."""
    left = {k: max(0.0, v) for k, v in earmarked.items()}
    pool_left = max(0.0, pool)
    items = []
    for e in entries:
        r, secs = rate_of(e), e["seconds"]
        if r > 0 and secs > 0:
            items.append((e, secs, secs / 3600.0 * r))
    cov, shared = [0.0] * len(items), [0.0] * len(items)
    for i, (e, secs, cost) in enumerate(items):  # step 1: money meant for the entry's own project
        have = left.get(e["project_id"], 0.0)
        if have > 0:
            cov[i] = cost if have + PAY_EPS >= cost else have
            left[e["project_id"]] = max(0.0, have - cost)
    for i, (e, secs, cost) in enumerate(items):  # step 2: the client's shared money for what is still open
        rest = cost - cov[i]
        if rest > PAY_EPS and pool_left > 0:
            shared[i] = rest if pool_left + PAY_EPS >= rest else pool_left
            cov[i] += shared[i]
            pool_left = max(0.0, pool_left - rest)
    out = {"billable": 0, "paid_s": 0.0, "earned": 0.0, "covered": 0.0, "pool_used": 0.0, "period_bill": 0, "period_paid": 0.0}
    for i, (e, secs, cost) in enumerate(items):
        if pid is not None and e["project_id"] != pid:
            continue
        part = secs * min(1.0, cov[i] / cost)
        out["earned"] += cost
        out["covered"] += cov[i]
        out["pool_used"] += shared[i]
        out["billable"] += secs
        out["paid_s"] += part
        if lo <= e["date"] <= hi:
            out["period_bill"] += secs
            out["period_paid"] += part
    balance = round(out["earned"] - out["covered"], 2)
    out["owed"] = balance if balance >= PAY_EPS else 0.0
    if out["owed"] == 0.0:  # settled: no rounding crumbs of unpaid time
        out["paid_s"], out["period_paid"] = float(out["billable"]), float(out["period_bill"])
    out["unpaid_s"] = max(0.0, out["billable"] - out["paid_s"])
    spare = round((sum(left.values()) if pid is None else left.get(pid, 0.0)) + pool_left, 2)
    out["credit"] = spare if spare >= PAY_EPS else 0.0
    out["pool_left"] = round(pool_left, 2) if pool_left >= PAY_EPS else 0.0
    out["paid"] = out["covered"] + out["credit"]
    out["rate"] = rate or 0
    out["credit_s"] = out["credit"] / rate * 3600.0 if rate and rate > 0 and out["credit"] else None
    return out


def project_position(entries, rate_of, paid, rate, lo="", hi="9999-12-31"):
    """One pot of money against the time of one project (see position_of)."""
    out = position_of(entries, rate_of, {}, paid, None, rate, lo, hi)
    out["paid"] = paid
    return out


def report_options(opts=None):
    """All report choices: the defaults, changed by opts (a dict; or True/False from older callers = 'every entry')."""
    out = dict(REPORT_DEFAULTS)
    if isinstance(opts, dict):
        out.update({k: bool(v) for k, v in opts.items() if k in REPORT_DEFAULTS})
    elif isinstance(opts, bool):
        out["entries"] = opts
    return out


DEFAULT_SETTINGS = {
    "currency": "$",
    "daily_goal_hours": 8,          # a day cell is "full" at this many hours
    "week_starts_monday": True,
    "time_mode": "run",             # run | day | week | month
    "money_mode": "today",          # today | week | month | project
    "money_minus_prepaid": False,   # take the prepaid money off the Money earned counter
    "pomodoro_enabled": False,
    "work_min": 25,
    "short_break_min": 5,
    "long_break_min": 15,
    "long_every": 4,                # long break after this many pomodoros
    "auto_start_next": False,       # start the next pomodoro right after a break
    "break_counts": False,          # keep the timer running during pomodoro breaks
    "sound": True,
    "font_size": 8,
    "ui_scale": 60,                 # interface size in percent
    "window_shadow": True,          # dark band along the right and bottom edge of the window
    "backup_enabled": True,         # keep safety copies in the Documents folder
    "backup_dir": "",               # empty = Documents\ChaChing Clock Backups
    "report": dict(REPORT_DEFAULTS),  # what goes into PDF and Markdown reports
    "layout_version": 0,
    "last_project": None,
    "geometry": "",
    "pomo_day": {"date": "", "count": 0},
}

SCALE = 1.0  # screen scaling (DPI), set at start-up
UI = 1.0     # "Interface size" from Settings. 0.6 means 60 percent.


def S(n):
    """Spacing and layout sizes. They follow the screen scaling and the interface size."""
    v = int(round(n * SCALE * UI))
    return max(1, v) if n > 0 else v


def D(n):
    """Sizes tied to the text (check boxes, arrows, columns). They follow only the screen scaling."""
    return int(round(n * SCALE))


def enable_dpi_awareness():
    if sys.platform != "win32":
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def data_file():
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    if not os.access(base, os.W_OK):
        base = Path.home() / "ChaChingClock"
        base.mkdir(parents=True, exist_ok=True)
    return base / "chaching_clock.json"


def open_path(p):
    try:
        if sys.platform == "win32":
            os.startfile(str(p))  # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])
    except Exception:
        pass


def log_note(path, text):
    """Append a plain message to the log file next to the data."""
    try:
        if path.exists() and path.stat().st_size > 200000:
            return
        with open(path, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n" + text + "\n\n")
    except Exception:
        pass


NOTE_LOG = None  # set at start-up: the same log file as the errors


def log_note(text):
    """One line in the error log (a menu that closed by itself, for instance). Never raises."""
    try:
        if NOTE_LOG is None or (NOTE_LOG.exists() and NOTE_LOG.stat().st_size > 200000):
            return
        with open(NOTE_LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "  " + text + "\n")
    except Exception:
        pass


def log_error(path):
    """Append the current exception to a log file. A windowed exe has no console to print to."""
    import traceback
    try:
        if path.exists() and path.stat().st_size > 200000:
            return
        with open(path, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n" + traceback.format_exc() + "\n")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Fonts that live next to the script (no installing needed)
# ---------------------------------------------------------------------------
def _font_names(path):
    """Read the family names stored inside an .otf/.ttf file. Returns [] if unreadable."""
    try:
        data = Path(path).read_bytes()
        u16 = lambda o: int.from_bytes(data[o:o + 2], "big")
        u32 = lambda o: int.from_bytes(data[o:o + 4], "big")
        off = u32(12) if data[:4] == b"ttcf" else 0  # first font of a collection
        found = {}
        for i in range(u16(off + 4)):
            rec = off + 12 + 16 * i
            if data[rec:rec + 4] != b"name":
                continue
            base = u32(rec + 8)
            count, str_off = u16(base + 2), base + u16(base + 4)
            for j in range(count):
                r = base + 6 + 12 * j
                plat, lang, nid, ln, so = u16(r), u16(r + 4), u16(r + 6), u16(r + 8), u16(r + 10)
                if nid not in (1, 16):
                    continue
                raw = data[str_off + so:str_off + so + ln]
                if plat in (0, 3):
                    text, prio = raw.decode("utf-16-be", "ignore"), (0 if (plat == 3 and lang == 0x409) else 1)
                elif plat == 1:
                    text, prio = raw.decode("mac_roman", "ignore"), 2
                else:
                    continue
                if text and (nid not in found or prio < found[nid][0]):
                    found[nid] = (prio, text)
        return [found[n][1] for n in (1, 16) if n in found]
    except Exception:
        return []


def load_local_fonts():
    """Register every .otf/.ttf next to the script for this program only (Windows).
    Returns a list of {"path", "names", "rank"}; rank 0 = looks like MS Serif."""
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    folders = [base, base / "fonts"]
    if getattr(sys, "_MEIPASS", None):  # files bundled inside the exe are unpacked here
        folders.append(Path(sys._MEIPASS))
    files, seen = [], set()
    for folder in folders:
        if folder.is_dir():
            for p in sorted(folder.iterdir()):
                if p.suffix.lower() in (".otf", ".ttf") and p.name.lower() not in seen:
                    seen.add(p.name.lower())
                    files.append(p)
    out = []
    for p in files:
        if sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.gdi32.AddFontResourceExW(str(p), 0x10, 0)  # FR_PRIVATE: only this program sees it
            except Exception:
                pass
        names = _font_names(p)
        key = re.sub(r"[^a-z0-9]", "", (" ".join(names) + " " + p.stem).lower())
        rank = 0 if "msserif" in key else (1 if "serif" in key else 2)
        out.append({"path": p, "names": names, "rank": rank})
    return sorted(out, key=lambda f: f["rank"])


def style_window(win, caption=True):
    """Windows 11 only: navy title bar with square corners. Does nothing on other systems."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        attrs = ((35, 0x00800000), (36, 0x00FFFFFF), (34, 0x00C0C0C0), (33, 1)) if caption else ((33, 1),)
        for attr, value in attrs:
            v = ctypes.c_int(value)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
    except Exception:
        pass


def click_through(win):
    """Windows: mouse clicks pass through a shadow window, and it never takes the focus."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        ex = ctypes.windll.user32.GetWindowLongW(hwnd, -20)
        ctypes.windll.user32.SetWindowLongW(hwnd, -20, ex | 0x80000 | 0x20 | 0x08000000 | 0x80)
    except Exception:
        pass


def _smooth(t):
    t = 0.0 if t < 0 else (1.0 if t > 1 else t)
    return t * t * (3 - 2 * t)


def shadow_pixels(w, h, margin, blur, dx, dy, opacity):
    """A soft shadow for a w x h window as raw pixels: black, premultiplied BGRA, with the window's own area clear.
    The bitmap is the window plus `margin` pixels on every side. Returns (bytes, width, height)."""
    W, H = w + 2 * margin, h + 2 * margin

    def profile(n, lo, hi):  # how much shadow there is along one axis, 0..255
        out = bytearray(n)
        for i in range(n):
            c = i + 0.5
            out[i] = int(255 * _smooth((c - lo) / (2.0 * blur) + 0.5) * _smooth((hi - c) / (2.0 * blur) + 0.5) + 0.5)
        return bytes(out)
    fx, fy = profile(W, margin + dx, margin + dx + w), profile(H, margin + dy, margin + dy + h)
    tables, rows = {}, []
    for y in range(H):
        k = fy[y]
        if k == 0:
            row = bytes(W)
        else:
            table = tables.get(k)
            if table is None:
                table = tables[k] = bytes(int(v * k * opacity / 255.0 + 0.5) for v in range(256))
            row = fx.translate(table)
        if margin <= y < margin + h:  # under the window itself: nothing
            row = row[:margin] + bytes(w) + row[margin + w:]
        rows.append(row)
    pixels = bytearray(W * H * 4)
    pixels[3::4] = b"".join(rows)
    return bytes(pixels), W, H


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def hex_to_rgb(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def rgb_to_hex(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(v)))) for v in rgb)


def mix(a, b, t):
    """t parts of colour a, (1 - t) parts of colour b."""
    return rgb_to_hex(tuple(x * t + y * (1 - t) for x, y in zip(hex_to_rgb(a), hex_to_rgb(b))))


def text_on(bg):
    r, g, b = hex_to_rgb(bg)
    return WHITE if (0.299 * r + 0.587 * g + 0.114 * b) < 140 else DARK


# ---------------------------------------------------------------------------
# Project patterns: all made from code, there are no image files.
# A "look" is (colour, pattern, second colour). The second colour is "" for automatic.
# ---------------------------------------------------------------------------
PATTERNS = [("solid", "Solid"), ("dots", "Polka dots"), ("confetti", "Confetti"), ("hlines", "Lines, across"),
            ("vlines", "Lines, up and down"), ("diag", "Diagonal lines"), ("diag2", "Diagonal lines, other way"),
            ("hatch", "Cross-hatch"), ("grid", "Graph paper"), ("checker", "Checkerboard"),
            ("dither", "Dither (50% grey)"), ("tiles", "Tiles"), ("bricks", "Bricks"), ("zigzag", "Zigzag"),
            ("diamonds", "Diamonds"), ("triangles", "Triangles"), ("weave", "Weave"), ("waffle", "Waffle"),
            ("zebra", "Zebra"), ("noise", "Noise"), ("grad_v", "Gradient, top to bottom"),
            ("grad_h", "Gradient, left to right"), ("grad_d", "Gradient, corner to corner"), ("radial", "Spotlight")]
PATTERN_NAMES = dict(PATTERNS)
GRADIENTS = ("grad_v", "grad_h", "grad_d", "radial")


def _tri(n, p):
    """Triangle wave: 0 up to p/2 and back down to 0 over one period."""
    n %= p
    return n if n <= p // 2 else p - n


def _zebra(x, y):
    a = 2 * math.pi * (3 * x + y) / 32.0
    warp = 1.6 * math.sin(2 * math.pi * (x + 2 * y) / 32.0) + 0.9 * math.sin(2 * math.pi * 2 * y / 32.0 + 1.0)
    return 1.0 if math.sin(a + warp) > 0.15 else 0.0


def _dist(x, y):
    return abs(x - 5.5) + abs(y - 5.5)


# pattern -> (tile width, tile height, f(x, y)). f gives 0 = main colour, 1 = second colour,
# below 0 = towards white (a highlight), in between = a mix.
_TILE_DEFS = {
    "dots": (12, 12, lambda x, y: 1.0 if min((x - 3) ** 2 + (y - 3) ** 2, (x - 9) ** 2 + (y - 9) ** 2) <= 4.6 else 0.0),
    "hlines": (6, 6, lambda x, y: 1.0 if y % 6 < 2 else 0.0),
    "vlines": (6, 6, lambda x, y: 1.0 if x % 6 < 2 else 0.0),
    "diag": (6, 6, lambda x, y: 1.0 if (x + y) % 6 < 2 else 0.0),
    "diag2": (6, 6, lambda x, y: 1.0 if (x - y) % 6 < 2 else 0.0),
    "hatch": (8, 8, lambda x, y: 1.0 if (x + y) % 8 == 0 or (x - y) % 8 == 0 else 0.0),
    "grid": (8, 8, lambda x, y: 0.8 if x % 8 == 0 or y % 8 == 0 else 0.0),
    "checker": (8, 8, lambda x, y: 1.0 if (x // 4 + y // 4) % 2 else 0.0),
    "dither": (2, 2, lambda x, y: 1.0 if (x + y) % 2 else 0.0),
    "tiles": (12, 12, lambda x, y: -0.65 if (x == 0 or y == 0) else (0.7 if (x == 11 or y == 11) else 0.0)),
    "bricks": (16, 16, lambda x, y: 1.0 if (y % 8 == 0 or x == (0 if (y // 8) % 2 == 0 else 8))
               else (-0.3 if y % 8 == 1 else 0.0)),
    "zigzag": (8, 8, lambda x, y: 1.0 if (y - _tri(x, 8)) % 8 in (0, 1) else 0.0),
    "diamonds": (12, 12, lambda x, y: 1.0 if _dist(x, y) == 5.0 else (0.55 if _dist(x, y) <= 1.0 else 0.0)),
    "triangles": (12, 12, lambda x, y: 0.9 if (y % 12) >= 11 - 2 * _tri(x, 12) else 0.0),
    "weave": (12, 12, lambda x, y: (1.0 if y % 3 == 0 else 0.0) if (x // 6 + y // 6) % 2 == 0
              else (1.0 if x % 3 == 0 else 0.0)),
    "waffle": (8, 8, lambda x, y: -0.6 if (x % 8 in (4, 5) and y % 8 in (4, 5))
               else (0.9 if (x % 8 < 2 or y % 8 < 2) else 0.0)),
    "zebra": (32, 32, _zebra),
}
TILE_KEYS = list(_TILE_DEFS) + ["confetti", "noise"]
_TILES = {}


def pattern_tile(key):
    """(width, height, rows of numbers) for a repeating pattern. Random ones use a fixed seed: same every time."""
    if key not in _TILES:
        if key == "confetti":
            rnd = random.Random(11)
            grid = [[(1.0 if r < 0.05 else (-0.7 if r < 0.08 else 0.0)) for r in (rnd.random() for _ in range(32))]
                    for _ in range(32)]
            _TILES[key] = (32, 32, grid)
        elif key == "noise":
            rnd = random.Random(5)
            _TILES[key] = (32, 32, [[rnd.uniform(-0.45, 0.95) for _ in range(32)] for _ in range(32)])
        else:
            w, h, fn = _TILE_DEFS[key]
            _TILES[key] = (w, h, [[fn(x, y) for x in range(w)] for y in range(h)])
    return _TILES[key]


def auto_accent(c):
    """A second colour that goes with c: darker for light colours, lighter for dark ones."""
    r, g, b = hex_to_rgb(c)
    return mix("#000000", c, 0.30) if 0.299 * r + 0.587 * g + 0.114 * b > 130 else mix(WHITE, c, 0.45)


def look_of(p):
    """(colour, pattern, second colour or '') of a project."""
    pat = p.get("pattern") or "solid"
    return (p.get("color") or SHADOW, pat if pat in PATTERN_NAMES else "solid", p.get("color2") or "")


def as_look(v):
    """A look from a look or from a plain colour."""
    if v is None or isinstance(v, str):
        return (v or SHADOW, "solid", "")
    return (v[0] or SHADOW, v[1] if v[1] in PATTERN_NAMES else "solid", v[2] or "")


def look_colors(look):
    """(colour, pattern, second colour) with the automatic second colour filled in."""
    c1, pat, c2 = as_look(look)
    return c1, pat, c2 or auto_accent(c1)


def fade_look(look, bg, t):
    """The look mixed towards bg (t = how much of the look is kept)."""
    c1, pat, c2 = look_colors(look)
    return (mix(c1, bg, t), pat, mix(c2, bg, t))


def look_average(look):
    """One colour that stands for the whole look (for choosing readable text on top of it)."""
    c1, pat, c2 = look_colors(look)
    return c1 if pat == "solid" else mix(c1, c2, 0.5)


def pattern_pixels(pattern, w, h, c1, c2=None, px=1):
    """Rows of '#rrggbb' strings (h rows of w) for a w x h picture of the pattern. px = size of one pattern pixel."""
    c2 = c2 or auto_accent(c1)
    px = max(1, int(px))
    gw, gh = -(-w // px), -(-h // px)  # size counted in pattern pixels
    if pattern in GRADIENTS:
        steps = 128
        lut = [mix(c2, c1, i / steps) for i in range(steps + 1)]
        if pattern == "grad_v":
            rows = [[lut[int(y / max(1, gh - 1) * steps + 0.5)]] * gw for y in range(gh)]
        elif pattern == "grad_h":
            rows = [[lut[int(x / max(1, gw - 1) * steps + 0.5)] for x in range(gw)]] * gh
        elif pattern == "grad_d":
            rows = [[lut[int((x / max(1, gw - 1) + y / max(1, gh - 1)) / 2 * steps + 0.5)] for x in range(gw)]
                    for y in range(gh)]
        else:
            cx, cy, rx, ry = (gw - 1) / 2.0, (gh - 1) / 2.0, max(1.0, gw / 2.0), max(1.0, gh / 2.0)
            rows = [[lut[int(min(1.0, math.hypot((x - cx) / rx, (y - cy) / ry)) * steps + 0.5)] for x in range(gw)]
                    for y in range(gh)]
    elif pattern in TILE_KEYS:
        tw, th, grid = pattern_tile(pattern)
        pal = {}

        def colour(v):
            if v not in pal:
                pal[v] = mix(c2, c1, v) if v >= 0 else mix(WHITE, c1, -v)
            return pal[v]

        tile_rows = [[colour(v) for v in row] for row in grid]
        reps = gw // tw + 1
        rows = [(tile_rows[y % th] * reps)[:gw] for y in range(gh)]
    else:
        rows = [[c1] * gw] * gh
    if px == 1:
        return rows
    return [[rows[y // px][x // px] for x in range(w)] for y in range(h)]


def fmt_hms(sec):
    sec = max(0, int(sec))
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def fmt_ms(sec):
    s = max(0, math.ceil(sec))
    return f"{s // 60:02d}:{s % 60:02d}"


def fmt_hm(sec):
    m = int(round(max(0, sec) / 60))
    h, m = divmod(m, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m"


def fmt_money(amount, cur):
    return f"{cur}{' ' if len(cur) > 1 else ''}{amount:,.2f}"


def split_by_day(t0, t1):
    """Split the span t0..t1 (unix times) at local midnights -> [(start datetime, seconds)]."""
    a, b = dt.datetime.fromtimestamp(t0), dt.datetime.fromtimestamp(t1)
    out = []
    while a.date() < b.date():
        nxt = dt.datetime.combine(a.date() + dt.timedelta(days=1), dt.time.min)
        out.append((a, (nxt - a).total_seconds()))
        a = nxt
    out.append((a, (b - a).total_seconds()))
    return [(s, sec) for s, sec in out if sec > 0]


def place_window(win, parent, w, h):
    win.update_idletasks()
    sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
    w, h = min(w, sw - D(8)), min(h, sh - D(76))  # never bigger than the screen (a 7 inch display, a small laptop)
    x = parent.winfo_rootx() + max(0, (parent.winfo_width() - w) // 2)
    y = parent.winfo_rooty() + max(0, (parent.winfo_height() - h) // 2)
    x, y = max(0, min(x, sw - w - D(4))), max(0, min(y, sh - h - D(40)))  # and wholly on it
    win.geometry(f"{w}x{h}+{x}+{y}")


# ---------------------------------------------------------------------------
# The coin icon, drawn by the app itself (no image files needed)
# ---------------------------------------------------------------------------
def coin_rgba(size, ss=3):
    """The ChaChing coin as raw RGBA bytes, smoothed by sampling ss x ss points per pixel."""
    out, k, n = bytearray(), 32.0 / (size * ss), ss * ss
    for y in range(size):
        for x in range(size):
            r = g = b = hit = 0
            for sy in range(ss):
                v = (y * ss + sy + 0.5) * k - 0.5
                for sx in range(ss):
                    u = (x * ss + sx + 0.5) * k - 0.5
                    d = math.hypot(u - 15.5, v - 15.5)
                    if d > 15.5:
                        continue
                    col = (0x7A, 0x5C, 0x00) if d > 13.5 else ((0xFF, 0xE0, 0x66) if d > 11.5 else (0xF2, 0xB7, 0x05))
                    if 6 <= d <= 9.5 and not (u > 17.5 and abs(v - 15.5) < 5):
                        col = (0x7A, 0x5C, 0x00)                       # the letter C
                    elif d < 11.5 and u + v < 24:
                        col = (0xF7, 0xCE, 0x3B)                       # a little shine
                    r, g, b, hit = r + col[0], g + col[1], b + col[2], hit + 1
            out += bytes((r // hit, g // hit, b // hit, 255 * hit // n)) if hit else b"\0\0\0\0"
    return bytes(out)


def png_bytes(size, rgba):
    raw = b"".join(b"\0" + rgba[y * size * 4:(y + 1) * size * 4] for y in range(size))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def ico_bytes(sizes=(16, 24, 32, 48, 64, 128, 256)):
    """A Windows .ico file: small sizes as plain bitmaps, large ones as PNG (like Microsoft's own icons)."""
    images = []
    for n in sizes:
        rgba = coin_rgba(n, 3 if n >= 128 else 4)
        if n >= 128:
            images.append((n, png_bytes(n, rgba)))
            continue
        head = struct.pack("<IiiHHIIiiII", 40, n, n * 2, 1, 32, 0, 0, 0, 0, 0, 0)
        rows = []
        for y in range(n - 1, -1, -1):                                  # bitmaps are stored bottom-up, as BGRA
            row = bytearray(rgba[y * n * 4:(y + 1) * n * 4])
            row[0::4], row[2::4] = row[2::4], row[0::4]
            rows.append(bytes(row))
        images.append((n, head + b"".join(rows) + b"\0" * (((n + 31) // 32) * 4 * n)))
    out, offset = struct.pack("<HHH", 0, 1, len(images)), 6 + 16 * len(images)
    body = b""
    for n, data in images:
        out += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(data), offset + len(body))
        body += data
    return out + body


def coin_photo(root, size):
    return tk.PhotoImage(master=root, data=base64.b64encode(png_bytes(size, coin_rgba(size))).decode("ascii"))


# ---------------------------------------------------------------------------
# Data storage (one JSON file)
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Keeping your data safe
# ---------------------------------------------------------------------------
BACKUP_FOLDER_NAME = "ChaChing Clock Backups"
BACKUP_ROOT = None  # a different backup folder (the tests use this)
RECOVERY_PROMPT = os.environ.get("CHACHING_NO_PROMPT") != "1"
SETTING_LIMITS = {"daily_goal_hours": (0.5, 24), "work_min": (1, 180), "short_break_min": (1, 60),
                  "long_break_min": (1, 120), "long_every": (1, 12), "font_size": (7, 14), "ui_scale": (40, 150)}
_INSTANCE_LOCKS = []


def documents_folder():
    """The user's real Documents folder (it may live inside OneDrive), or ~/Documents on other systems."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes as wt

            class GUID(ctypes.Structure):
                _fields_ = [("a", wt.DWORD), ("b", wt.WORD), ("c", wt.WORD), ("d", ctypes.c_ubyte * 8)]
            folder_id = GUID(0xFDD39AD0, 0x238F, 0x46AF, (ctypes.c_ubyte * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7))
            shell, ole = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")
            shell.SHGetKnownFolderPath.restype = ctypes.c_long
            shell.SHGetKnownFolderPath.argtypes = [ctypes.POINTER(GUID), wt.DWORD, wt.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
            ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
            out = ctypes.c_void_p()
            if shell.SHGetKnownFolderPath(ctypes.byref(folder_id), 0, None, ctypes.byref(out)) == 0 and out.value:
                try:
                    return Path(ctypes.wstring_at(out.value))
                finally:
                    ole.CoTaskMemFree(out.value)
        except Exception:
            pass
    return Path.home() / "Documents"


def default_backup_folder():
    return Path(os.environ.get("CHACHING_BACKUP_DIR") or BACKUP_ROOT or (documents_folder() / BACKUP_FOLDER_NAME))


def acquire_instance_lock(data_path):
    """Only one copy of the program may use a data file at a time, or they would overwrite each other.
    Returns the lock (keep it alive), True when no lock file can be made, or None when another copy holds it."""
    lock_path = data_path.with_name(data_path.stem + ".lock")
    try:
        f = open(lock_path, "a+")
    except OSError:
        return True
    try:
        if sys.platform == "win32":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    _INSTANCE_LOCKS.append(f)
    return f


def sanitize_settings(s):
    """Repair settings that are missing, of the wrong type or out of range (a damaged or hand-edited file)."""
    fixed = []
    for key, default in DEFAULT_SETTINGS.items():
        if key not in s:
            s[key] = json.loads(json.dumps(default))
            continue
        v = s[key]
        if default is None:
            good = v is None or isinstance(v, int)
        elif isinstance(default, bool):
            good = isinstance(v, bool)
        elif isinstance(default, (int, float)):
            good = isinstance(v, (int, float)) and not isinstance(v, bool)
        elif isinstance(default, str):
            good = isinstance(v, str)
        elif isinstance(default, dict):
            good = isinstance(v, dict) and isinstance(v.get("count", 0), int)
        else:
            good = True
        if good and key in SETTING_LIMITS:
            lo, hi = SETTING_LIMITS[key]
            if not lo <= v <= hi:
                s[key] = min(hi, max(lo, v))
                fixed.append(key)
        if not good:
            s[key] = json.loads(json.dumps(default))
            fixed.append(key)
    if s["money_mode"] not in ("today", "week", "month", "project"):
        s["money_mode"] = "today"
    for k, default in REPORT_DEFAULTS.items():
        if k not in s["report"]:
            s["report"][k] = default  # a choice added by a newer version: just the default
        elif not isinstance(s["report"][k], bool):
            s["report"][k] = default
            if "report" not in fixed:
                fixed.append("report")
    return fixed


def check_data(raw):
    """Check what was read from a data file. Returns (clean data, problems). Clean data is None when the
    file is not usable at all. Single damaged items are dropped and listed in the problems instead."""
    problems = []
    if not isinstance(raw, dict) or not isinstance(raw.get("projects"), list) or not isinstance(raw.get("entries"), list):
        return None, ["this is not a ChaChing Clock data file"]
    settings = raw.get("settings")
    settings = dict(settings) if isinstance(settings, dict) else {}
    fixed = sanitize_settings(settings)
    if fixed:
        problems.append("settings repaired: " + ", ".join(fixed))
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    projects, ids = [], set()
    for p in raw["projects"]:
        if not (isinstance(p, dict) and isinstance(p.get("id"), int) and isinstance(p.get("name"), str) and p["id"] not in ids):
            problems.append(f"project skipped: {str(p)[:70]}")
            continue
        p.setdefault("client", "")
        p.setdefault("type", "")
        p["client"], p["type"] = str(p["client"] or ""), str(p["type"] or "")
        if not num(p.get("rate")):
            p["rate"] = 0
        if not (isinstance(p.get("color"), str) and re.fullmatch(r"#[0-9a-fA-F]{6}", p["color"])):
            p["color"] = SHADOW
        if p.get("pattern") not in PATTERN_NAMES:
            p["pattern"] = "solid"
        if not (isinstance(p.get("color2"), str) and re.fullmatch(r"#[0-9a-fA-F]{6}", p["color2"])):
            p["color2"] = ""  # empty = the second colour is chosen automatically
        p["archived"] = bool(p.get("archived", False))
        ids.add(p["id"])
        projects.append(p)
    entries, seen = [], set()
    legacy_rates = raw.get("rate_model") != 2
    proj_rate = {p["id"]: p["rate"] for p in projects}
    for e in raw["entries"]:
        try:
            good = (isinstance(e, dict) and isinstance(e["id"], int) and isinstance(e["project_id"], int)
                    and num(e["seconds"]) and e["seconds"] >= 0 and bool(dt.date.fromisoformat(e["date"])))
        except Exception:
            good = False
        if not good:
            problems.append(f"time entry skipped: {str(e)[:70]}")
            continue
        r = e.get("rate")
        if not num(r) or r < 0:
            e["rate"] = None
        elif legacy_rates and (r == 0 or r == proj_rate.get(e["project_id"])):
            e["rate"] = None  # files from before: the project's rate was copied into every entry; now they follow it
        e["comment"] = e["comment"] if isinstance(e.get("comment"), str) else ""
        e["start"] = e["start"] if isinstance(e.get("start"), str) else None
        e["manual"] = bool(e.get("manual", False))
        if e["id"] in seen:  # two entries with the same number would confuse editing and deleting
            e["id"] = max([x["id"] for x in entries] + [p["id"] for p in projects] + [raw.get("next_id", 0), 0]) + 1
            problems.append("an entry number was used twice and was renumbered")
        seen.add(e["id"])
        entries.append(e)
    active = raw.get("active")
    if not (isinstance(active, dict) and num(active.get("start")) and num(active.get("alive"))):
        active = None
    top = max([p["id"] for p in projects] + [e["id"] for e in entries] + [0])
    next_id = raw.get("next_id") if isinstance(raw.get("next_id"), int) else 1
    payments, pay_problems, _ = clean_payments(raw.get("payments"), {p["id"] for p in projects},
                                               {p["id"] for p in projects} | {e["id"] for e in entries},
                                               max(top, next_id, 0) + 1)
    problems += pay_problems
    top = max([top] + [x["id"] for x in payments])
    extras = {}
    if isinstance(raw.get("extras"), dict):  # extra items of reports, remembered per report
        for k, v in raw["extras"].items():
            items = clean_extras(v)
            if isinstance(k, str) and len(k) <= 200 and items:
                extras[k] = items
        extras = dict(list(extras.items())[-200:])
    return {"version": 1, "rate_model": 2, "settings": settings, "projects": projects, "entries": entries,
            "payments": payments, "next_id": max(next_id, top + 1), "active": active, "extras": extras}, problems


class Backups:
    """Safety copies of the data file in the Documents folder: a latest copy (kept up to date as you work), one
    copy per day (as it was when the day began), and copies taken right before risky actions."""

    PREFIX = "chaching_clock_"
    KINDS = {"latest": "Latest copy", "daily": "Start of day", "manual": "Manual backup",
             "before-delete": "Before a delete", "before-restore": "Before a restore",
             "before-rate-change": "Before a rate change"}
    KEEP_DAILY, KEEP_MONTHS, KEEP_OTHER, MIRROR_EVERY = 30, 12, 20, 20

    def __init__(self, store):
        self.store, self.lock = store, threading.RLock()
        self.error = self.last_ok = None
        self.reported = False
        self.prev_text = self.latest_text = None
        self.daily_done, self.last_mirror, self.timer, self.used = None, 0.0, None, None

    # ---- where ---------------------------------------------------------------
    def enabled(self):
        return bool(self.store.data["settings"].get("backup_enabled", True))

    def preferred(self):
        custom = str(self.store.data["settings"].get("backup_dir") or "").strip()
        return Path(custom).expanduser() if custom else default_backup_folder()

    def candidates(self):
        pref, home = self.preferred(), Path.home() / BACKUP_FOLDER_NAME
        return [pref] if pref == home else [pref, home]

    def folder(self):
        """A folder we can write to: the chosen one, or else one in the user's home folder."""
        with self.lock:
            if self.used is not None and self.used.is_dir():
                return self.used
            for cand in self.candidates():
                try:
                    cand.mkdir(parents=True, exist_ok=True)
                    probe = cand / ".write_test"
                    probe.write_text("ok")
                    probe.unlink()
                    self.used = cand
                    return cand
                except OSError:
                    continue
            self.error = "No folder for backups could be created or written to."
            return None

    def reset(self):
        """The folder or the switch changed: the new place gets its first copies right away."""
        with self.lock:
            self.used, self.daily_done, self.last_mirror = None, None, 0.0

    @staticmethod
    def today():
        return dt.date.today()

    # ---- writing -------------------------------------------------------------
    def _write(self, name, text):
        folder = self.folder()
        if folder is None:
            return None
        err = None
        for attempt in range(6):  # OneDrive or antivirus may hold a file for a moment
            try:
                tmp = folder / (name + ".tmp")
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(text)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, folder / name)
                self.last_ok, self.error = time.time(), None
                return folder / name
            except OSError as e:
                err = e
                time.sleep(0.2)
        self.error = f"Could not write a backup to {folder}: {err}"
        self.used = None
        return None

    @staticmethod
    def has_content(text):
        try:
            d = json.loads(text)
            return bool(d.get("projects") or d.get("entries"))
        except Exception:
            return False

    def start(self, text):
        """Called once with the data as it was when the program started."""
        self.prev_text = self.latest_text = text
        if self.enabled() and self.has_content(text):
            self.ensure_daily(text)
            self.daily_done = self.today()
            self._mirror(text)

    def ensure_daily(self, text):
        with self.lock:
            folder = self.folder()
            name = f"{self.PREFIX}daily_{self.today().isoformat()}.json"
            if folder is not None and not (folder / name).exists() and self._write(name, text):
                self.prune()

    def _mirror(self, text):
        with self.lock:
            if self._write(self.PREFIX + "latest.json", text):
                self.last_mirror = time.time()

    def after_save(self, text):
        """Called on the saving thread after every successful save of the data file."""
        if not self.enabled() or not self.has_content(text):
            self.prev_text = text
            return
        with self.lock:
            self.latest_text = text
            if self.daily_done != self.today():  # the first save after midnight: keep the state from before it
                self.ensure_daily(self.prev_text or text)
                self.daily_done = self.today()
            self.prev_text = text
            wait = self.MIRROR_EVERY - (time.time() - self.last_mirror)
            if wait <= 0:
                self._mirror(text)
            elif self.timer is None:  # not more often than every 20 seconds, but never forgotten
                self.timer = threading.Timer(wait + 0.1, self._late_mirror)
                self.timer.daemon = True
                self.timer.start()

    def _late_mirror(self):
        with self.lock:
            self.timer = None
            if self.enabled() and self.latest_text:
                self._mirror(self.latest_text)

    def snapshot(self, kind, text, force=False, min_gap=0):
        """A copy taken right now (manual backup, before a delete, before a restore)."""
        if not force and not self.enabled():
            return None
        with self.lock:
            if min_gap:
                newest = [f.stat().st_mtime for f in self.files() if f.name.startswith(f"{self.PREFIX}{kind}_")]
                if newest and time.time() - max(newest) < min_gap:
                    return None
            path = self._write(f"{self.PREFIX}{kind}_{time.strftime('%Y%m%d-%H%M%S')}.json", text)
            if path:
                self.prune()
            return path

    def on_exit(self, text):
        with self.lock:
            if self.timer is not None:
                self.timer.cancel()
                self.timer = None
            if self.enabled() and self.has_content(text):
                self._mirror(text)

    # ---- tidying and reading ---------------------------------------------------
    def files(self):
        out = []
        for folder in self.candidates():
            if folder.is_dir():
                out += [f for f in folder.glob(self.PREFIX + "*.json") if f.is_file()]
        return out

    def prune(self):
        """Keep the last 30 daily copies plus the first one of each of the last 12 months, and the last 20 others."""
        files = self.files()
        daily = sorted((f for f in files if f.name.startswith(self.PREFIX + "daily_")), key=lambda f: f.name)
        keep = set(daily[-self.KEEP_DAILY:])
        months = {}
        for f in daily:
            months.setdefault(f.name[len(self.PREFIX + "daily_"):][:7], f)
        keep.update(months[m] for m in sorted(months)[-self.KEEP_MONTHS:])
        others = sorted((f for f in files if f.name.startswith((self.PREFIX + "manual_", self.PREFIX + "before-"))),
                        key=lambda f: f.stat().st_mtime)
        doomed = [f for f in daily if f not in keep] + others[:-self.KEEP_OTHER]
        for f in doomed:
            try:
                f.unlink()
            except OSError:
                pass

    def listing(self):
        """Every backup, newest first, with what is inside (damaged ones are marked, not hidden)."""
        out = []
        for f in self.files():
            kind = "latest" if f.name == self.PREFIX + "latest.json" else next(
                (k for k in ("daily", "manual", "before-delete", "before-restore") if f.name.startswith(f"{self.PREFIX}{k}_")), None)
            if kind is None:
                continue
            st = f.stat()
            info = {"path": f, "name": f.name, "kind": kind, "when": dt.datetime.fromtimestamp(st.st_mtime),
                    "size": st.st_size, "ok": False, "projects": 0, "entries": 0, "seconds": 0, "data": None}
            try:
                data, _ = check_data(json.loads(f.read_text(encoding="utf-8-sig")))
                if data is not None:
                    info.update(ok=True, projects=len(data["projects"]), entries=len(data["entries"]),
                                seconds=sum(e["seconds"] for e in data["entries"]), data=data)
            except Exception:
                pass
            out.append(info)
        out.sort(key=lambda i: i["when"], reverse=True)
        return out

    def newest_valid(self):
        return next((i for i in self.listing() if i["ok"] and (i["projects"] or i["entries"])), None)


class AsyncWriter:
    """Writes the data file on a background thread. A slow or busy disk then never freezes the clock."""

    def __init__(self, path, after=None):
        self.path, self.after = path, after
        self.lock = threading.Lock()
        self.pending = None
        self.wake = threading.Event()
        self.idle = threading.Event()
        self.idle.set()
        self.thread = None

    def submit(self, text):
        with self.lock:
            self.pending = text  # only the newest version matters
            self.idle.clear()
        if self.thread is None:
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()
        self.wake.set()

    def _run(self):
        while True:
            self.wake.wait()
            self.wake.clear()
            with self.lock:
                text, self.pending = self.pending, None
            if text is not None and self._write(text) and self.after:
                try:
                    self.after(text)  # the backups follow every successful save
                except Exception:
                    log_error(self.path.with_name("chaching_clock_error.log"))
            with self.lock:
                if self.pending is None:
                    self.idle.set()

    def _write(self, text):
        """Write the file safely: to a temporary file first, flushed to the disk, read back and checked, and only
        then swapped in. OneDrive or an antivirus scanner may hold a file for a moment, so retry a few times."""
        tmp = self.path.with_name(self.path.name + ".tmp")
        for attempt in range(12):
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(text)
                    f.flush()
                    os.fsync(f.fileno())
                json.loads(tmp.read_text(encoding="utf-8"))  # a half-written file must never replace the good one
                os.replace(tmp, self.path)
                return True
            except ValueError:
                log_note(self.path.with_name("chaching_clock_error.log"), "A save did not read back correctly and was not used.")
                try:
                    tmp.unlink()
                except OSError:
                    pass
                return False
            except OSError:
                if attempt == 11:
                    log_error(self.path.with_name("chaching_clock_error.log"))  # the next save tries again
                else:
                    time.sleep(0.25)
        return False

    def flush(self, timeout=10.0):
        self.idle.wait(timeout)


class Store:
    def __init__(self, path):
        self.path = path
        self.data = {"version": 1, "rate_model": 2, "settings": dict(DEFAULT_SETTINGS), "projects": [],
                     "entries": [], "payments": [], "next_id": 1, "active": None, "extras": {}}
        self.recovery = None  # set when the data file was damaged or missing: the app then offers a backup
        self.backups = Backups(self)
        self.writer = AsyncWriter(path, after=self.backups.after_save)
        self.load()

    def load(self):
        existed, problem = self.path.exists(), None
        if existed:
            try:
                text = self.path.read_text(encoding="utf-8-sig")
                if not text.strip():
                    raise ValueError("the file is empty")
                data, issues = check_data(json.loads(text))
                if data is None:
                    raise ValueError(issues[0])
                if issues:
                    log_note(self.path.with_name("chaching_clock_error.log"),
                             "Problems found in the data file and repaired:\n  " + "\n  ".join(issues[:30]))
                self.adopt(data)
            except Exception as err:  # damaged: keep the file as it is, aside, and offer a backup
                problem = str(err) or type(err).__name__
            if not problem:
                try:
                    self.backups.start(text)
                except Exception:  # a backup problem must never make a good data file look damaged
                    log_error(self.path.with_name("chaching_clock_error.log"))
        if problem:
            stamp, n = time.strftime("%Y%m%d-%H%M%S"), 1
            broken = self.path.with_name(f"{self.path.stem}.broken-{stamp}.json")
            while broken.exists():  # never overwrite an earlier damaged copy
                n += 1
                broken = self.path.with_name(f"{self.path.stem}.broken-{stamp}-{n}.json")
            try:
                self.path.replace(broken)
            except OSError:
                broken = None
            self.recovery = {"kind": "corrupt", "reason": problem, "broken": broken}
        elif not existed and self.backups.newest_valid():
            self.recovery = {"kind": "missing", "reason": "", "broken": None}
        sanitize_settings(self.data["settings"])
        self.data["next_id"] = max(self.data["next_id"], self.top_id() + 1)
        self.reindex()

    def adopt(self, data):
        """Use data that has been checked. The settings dictionary stays the same object, because the app holds it."""
        s = self.data["settings"]
        s.clear()
        s.update(data["settings"])
        self.data["projects"] = data["projects"]
        self.data["entries"] = data["entries"]
        self.data["next_id"] = data["next_id"]
        self.data["active"] = data["active"]
        self.data["extras"] = data.get("extras", {})
        self.data["payments"] = data.get("payments", [])

    def top_id(self):
        d = self.data
        return max([p["id"] for p in d["projects"]] + [e["id"] for e in d["entries"]]
                   + [x["id"] for x in d.get("payments", [])] + [0])

    def replace_data(self, data, keep_settings=True):
        """Swap in the projects and time of a backup (and, if asked, its settings too)."""
        mine = dict(self.data["settings"])
        self.adopt(data)
        if keep_settings:
            self.data["settings"].clear()
            self.data["settings"].update(mine)
        self.data["active"] = None
        sanitize_settings(self.data["settings"])
        self.data["next_id"] = max(self.data["next_id"], self.top_id() + 1)
        self.touch()

    def dump(self):
        """The data as JSON text, one entry per line. (Much faster than indent=2, still easy to read.)"""
        dumps = json.JSONEncoder(ensure_ascii=False).encode  # one encoder for everything: much faster
        parts = []
        for key, value in self.data.items():
            if key in ("projects", "entries", "payments") and value:
                parts.append(f'  "{key}": [\n    ' + ",\n    ".join(dumps(v) for v in value) + "\n  ]")
            else:
                parts.append(f'  "{key}": {dumps(value)}')
        return "{\n" + ",\n".join(parts) + "\n}\n"

    rev = 0  # counts the saves, so a calculation can tell that the data changed

    def save(self):
        self.rev += 1
        self.writer.submit(self.dump())

    def flush(self, timeout=10.0):
        """Wait until everything has really been written to disk."""
        self.writer.flush(timeout)

    def close(self):
        """Last save when the program ends, with a final backup copy."""
        self.flush()
        self.backups.on_exit(self.dump())

    def rate_of(self, e):
        """The rate that counts for an entry: its own rate if it has one, otherwise the rate of its project."""
        r = e.get("rate")
        if isinstance(r, (int, float)) and not isinstance(r, bool):
            return r
        return self.project(e["project_id"]).get("rate") or 0

    def reindex(self):
        self.pmap = {p["id"]: p for p in self.data["projects"]}
        self.by_date = defaultdict(list)
        self.proj_totals = {}
        for e in sorted(self.data["entries"], key=lambda e: e["id"]):
            self.by_date[e["date"]].append(e)
            t = self.proj_totals.setdefault(e["project_id"], [0, 0.0])
            t[0] += e["seconds"]
            t[1] += e["seconds"] / 3600.0 * self.rate_of(e)

    def touch(self):
        self.reindex()
        self.save()

    def new_id(self):
        i = self.data["next_id"]
        self.data["next_id"] += 1
        return i

    # projects
    def project(self, pid):
        return self.pmap.get(pid) or {"id": pid, "name": "(removed project)", "client": "", "type": "",
                                      "rate": 0, "color": SHADOW, "pattern": "solid", "color2": "", "archived": True}

    def active_projects(self):
        return [p for p in self.data["projects"] if not p.get("archived")]

    def add_project(self, name, client, jtype, rate, color, pattern="solid", color2=""):
        p = {"id": self.new_id(), "name": name, "client": client, "type": jtype,
             "rate": rate, "color": color, "pattern": pattern if pattern in PATTERN_NAMES else "solid",
             "color2": color2 or "", "archived": False}
        self.data["projects"].append(p)
        self.touch()
        return p

    def get_extras(self, key):
        return [dict(x) for x in self.data.get("extras", {}).get(key, [])]

    def set_extras(self, key, items):
        """Remember the extra items of one report (empty list = forget them)."""
        if not key:
            return
        ex = self.data.setdefault("extras", {})
        ex.pop(key, None)
        items = clean_extras(items)
        if items:
            ex[key] = items  # newest last
            while len(ex) > 200:
                ex.pop(next(iter(ex)))
        self.save()

    # payments received in advance: for one project, or for all the projects of a client
    def group_of(self, pid):
        """The projects that share the client of project pid (just that project when it has no client)."""
        p = self.pmap.get(pid)
        key = client_key(p["client"]) if p else ""
        if not key:
            return [self.project(pid)]
        return [q for q in self.data["projects"] if client_key(q["client"]) == key]

    def payments_of(self, pid):
        """Payments meant for this one project only."""
        return sorted((x for x in self.data["payments"] if x["project_id"] == pid), key=lambda x: (x["date"], x["id"]))

    def payments_in_scope(self, pid):
        """Every payment that can pay for the time of this project: its own, those of the client's other projects
        (they matter when you look at the client as a whole) and the money for all projects of the client."""
        ids = {q["id"] for q in self.group_of(pid)}
        p = self.pmap.get(pid)
        key = client_key(p["client"]) if p else ""
        return sorted((x for x in self.data["payments"] if x["project_id"] in ids or
                       (x["project_id"] is None and key and client_key(x["client"]) == key)),
                      key=lambda x: (x["date"], x["id"]))

    def payments_lost_on_delete(self, pid):
        """What deleting project pid takes with it: its own payments, and the client's shared money when this is the
        last project of that client."""
        p = self.pmap.get(pid)
        lost, key = list(self.payments_of(pid)), client_key(p["client"]) if p else ""
        if key and not any(q["id"] != pid and client_key(q["client"]) == key for q in self.data["projects"]):
            lost += [x for x in self.data["payments"] if x["project_id"] is None and client_key(x["client"]) == key]
        return lost

    def add_payment(self, project_id, date, amount, note="", client=""):
        """project_id None + a client name = money for all the projects of that client."""
        x = {"id": self.new_id(), "project_id": project_id, "client": "" if project_id is not None else str(client).strip(),
             "date": date.isoformat(), "amount": round(float(amount), 2), "note": str(note or "").strip()[:120]}
        self.data["payments"].append(x)
        self.save()
        return x

    def update_payment(self, xid, date, amount, note="", project_id=None, client=""):
        """Change a payment. Who it is for changes only when project_id or a client name is given."""
        for x in self.data["payments"]:
            if x["id"] == xid:
                x.update(date=date.isoformat(), amount=round(float(amount), 2), note=str(note or "").strip()[:120])
                if project_id is not None or str(client).strip():
                    x.update(project_id=project_id, client="" if project_id is not None else str(client).strip())
        self.save()

    def delete_payment(self, xid):
        self.data["payments"] = [x for x in self.data["payments"] if x["id"] != xid]
        self.save()

    def delete_project(self, pid, delete_entries):
        for k in [k for k in self.data.get("extras", {}) if k.startswith(f"project:{pid}:")]:
            del self.data["extras"][k]
        gone = {x["id"] for x in self.payments_lost_on_delete(pid)}
        self.data["payments"] = [x for x in self.data["payments"] if x["id"] not in gone]
        self.data["projects"] = [p for p in self.data["projects"] if p["id"] != pid]
        if delete_entries:
            self.data["entries"] = [e for e in self.data["entries"] if e["project_id"] != pid]
        self.touch()

    def entry_count(self, pid):
        return sum(1 for e in self.data["entries"] if e["project_id"] == pid)

    # entries
    def add_entry(self, project_id, date, seconds, comment="", start=None, manual=False, rate=None):
        """rate=None: the entry follows the project's rate (also when that is set or changed later)."""
        e = {"id": self.new_id(), "project_id": project_id, "date": date.isoformat(), "start": start,
             "seconds": int(seconds), "rate": rate, "comment": comment, "manual": manual}
        self.data["entries"].append(e)
        return e

    def update_entry(self, eid, date, project_id, seconds, comment, rate=KEEP_RATE):
        for e in self.data["entries"]:
            if e["id"] == eid:
                e.update(date=date.isoformat(), project_id=project_id, seconds=int(seconds), comment=comment)
                if rate is not KEEP_RATE:
                    e["rate"] = rate
        self.touch()

    def delete_entry(self, eid):
        self.data["entries"] = [e for e in self.data["entries"] if e["id"] != eid]
        self.touch()


# ---------------------------------------------------------------------------
# Tiny PDF writer (no extra packages needed). Uses the built-in Helvetica fonts.
# ---------------------------------------------------------------------------
_HELV = ([278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278]
         + [556] * 10
         + [278, 278, 584, 584, 584, 556, 1015]
         + [667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611,
            722, 667, 944, 667, 667, 611]
         + [278, 278, 278, 469, 556, 333]
         + [556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278,
            556, 500, 722, 500, 500, 500]
         + [334, 260, 334, 584])


def text_width(s, size, bold=False):
    w = sum(_HELV[ord(ch) - 32] if 32 <= ord(ch) < 127 else 556 for ch in s)
    return w * size / 1000.0 * (1.06 if bold else 1.0)


def pdf_escape(s):
    b = s.encode("cp1252", "replace")  # the built-in fonts only cover Western characters
    return b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def wrap(s, width, size, bold=False):
    lines = []
    for para in (str(s).splitlines() or [""]):
        cur = ""
        for word in para.split():
            while text_width(word, size, bold) > width and len(word) > 1:
                k = len(word)
                while k > 1 and text_width(word[:k], size, bold) > width:
                    k -= 1
                if cur:
                    lines.append(cur)
                    cur = ""
                lines.append(word[:k])
                word = word[k:]
            trial = (cur + " " + word).strip()
            if cur and text_width(trial, size, bold) > width:
                lines.append(cur)
                cur = word
            else:
                cur = trial
        lines.append(cur)
    return lines or [""]


class Pdf:
    W, H, M = 595.28, 841.89, 46.0  # A4

    def __init__(self):
        self.pages = []
        self.new_page()

    def new_page(self):
        self.ops = []
        self.pages.append(self.ops)
        self.y = self.H - self.M

    def need(self, h):
        """Start a new page if h points do not fit. Returns True when it did."""
        if self.y - h < self.M + 16:
            self.new_page()
            return True
        return False

    @staticmethod
    def _rgb(c):
        r, g, b = hex_to_rgb(c)
        return f"{r / 255:.3f} {g / 255:.3f} {b / 255:.3f}"

    def rect(self, x, y, w, h, fill):
        self.ops.append(f"{self._rgb(fill)} rg {x:.2f} {y:.2f} {w:.2f} {h:.2f} re f".encode())

    def line(self, x1, y1, x2, y2, color=SHADOW, width=0.5):
        self.ops.append(f"{self._rgb(color)} RG {width} w {x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S".encode())

    def text(self, x, y, s, size=10, bold=False, color=DARK, align="l"):
        if align == "r":
            x -= text_width(s, size, bold)
        elif align == "c":
            x -= text_width(s, size, bold) / 2
        font = "F2" if bold else "F1"
        self.ops.append(f"{self._rgb(color)} rg BT /{font} {size} Tf {x:.2f} {y:.2f} Td (".encode()
                        + pdf_escape(s) + b") Tj ET")

    def save(self, path, footer):
        n = len(self.pages)
        for i, ops in enumerate(self.pages, 1):
            self.ops = ops
            self.line(self.M, self.M, self.W - self.M, self.M, SHADOW)
            self.text(self.M, self.M - 12, footer, 8, False, SHADOW)
            self.text(self.W - self.M, self.M - 12, f"Page {i} of {n}", 8, False, SHADOW, "r")
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []

        def add(body):
            offsets.append(len(out))
            out.extend(f"{len(offsets)} 0 obj\n".encode())
            out.extend(body)
            out.extend(b"\nendobj\n")

        kids = " ".join(f"{5 + 2 * i} 0 R" for i in range(n))
        add(b"<< /Type /Catalog /Pages 2 0 R >>")
        add(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
        add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        for i, ops in enumerate(self.pages):
            content = b"\n".join(ops)
            add(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {self.W} {self.H}] "
                f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {6 + 2 * i} 0 R >>".encode())
            add(f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream")
        xref = len(out)
        out.extend(f"xref\n0 {len(offsets) + 1}\n0000000000 65535 f \n".encode())
        for off in offsets:
            out.extend(f"{off:010d} 00000 n \n".encode())
        out.extend(f"trailer\n<< /Size {len(offsets) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
        Path(path).write_bytes(bytes(out))


def pdf_chip(pdf, x, y, size, look):
    """A small square in a project's look (y is its bottom edge)."""
    c1, pat, c2 = look_colors(look)
    pdf.rect(x, y, size, size, c1)
    if pat == "solid":
        return
    n = 14
    rows, cell = pattern_pixels(pat, n, n, c1, c2), size / float(n)
    for r, row in enumerate(rows):
        start = 0
        for i in range(1, n + 1):
            if i == n or row[i] != row[start]:
                if row[start] != c1:
                    pdf.rect(x + start * cell, y + size - (r + 1) * cell, (i - start) * cell, cell, row[start])
                start = i


def pdf_table(pdf, cols, rows, total=None, size=9):
    """cols: [(title, width, 'l'|'r')]. rows: [(cells, colour or None)]."""
    lh = size + 3.5
    width = sum(c[1] for c in cols)

    def header():
        pdf.rect(pdf.M, pdf.y - 16, width, 16, FACE)
        x = pdf.M
        for title, w, al in cols:
            pdf.text(x + (w - 5 if al == "r" else 5), pdf.y - 11.5, title, size, True, align=al)
            x += w
        pdf.y -= 16

    pdf.need(16 + lh * 2)
    header()
    items = [(cells, color, False) for cells, color in rows]
    if total:
        items.append((total, None, True))
    for n, (cells, color, is_total) in enumerate(items):
        wrapped = []
        for i, ((_, w, _al), cell) in enumerate(zip(cols, cells)):
            avail = w - 10 - (13 if (i == 0 and color) else 0)
            wrapped.append(wrap(cell, avail, size, is_total))
        h = max(len(lines) for lines in wrapped) * lh + 3
        if pdf.need(h):
            header()
        top = pdf.y
        if is_total:
            pdf.line(pdf.M, top, pdf.M + width, top, DARK, 1)
        elif n % 2 == 1:
            pdf.rect(pdf.M, top - h, width, h, "#F4F4F4")
        x = pdf.M
        for i, ((_, w, al), lines) in enumerate(zip(cols, wrapped)):
            indent = 13 if (i == 0 and color) else 0
            if i == 0 and color:
                pdf_chip(pdf, x + 5, top - 10, 7, color)
            for k, ln in enumerate(lines):
                tx = x + (w - 5 if al == "r" else 5 + indent)
                pdf.text(tx, top - size - 0.5 - k * lh, ln, size, is_total, align=al)
            x += w
        pdf.y -= h
    pdf.y -= 10


# ---------------------------------------------------------------------------
# Summaries and exports
# ---------------------------------------------------------------------------
def build_summary(app, d1, d2, title, period, slug):
    cur, rate_of = app.s["currency"], app.store.rate_of
    ents = app.entries_between(d1, d2)
    per = {}
    for e in ents:
        p = per.setdefault(e["project_id"], {"seconds": 0, "amount": 0.0, "rates": set()})
        p["seconds"] += e["seconds"]
        p["amount"] += e["seconds"] / 3600.0 * rate_of(e)
        p["rates"].add(rate_of(e))
    rows = []
    for pid, v in per.items():
        info = app.store.project(pid)
        rates = v["rates"]
        if rates == {0}:
            rate_txt = "n/a"
        elif len(rates) == 1:
            rate_txt = f"{fmt_money(list(rates)[0], cur)}/h"
        else:
            rate_txt = "varies"
        rows.append({"name": info["name"], "client": info["client"] or "-", "type": info["type"] or "-",
                     "color": info["color"], "look": look_of(info), "seconds": v["seconds"], "amount": v["amount"], "rate": rate_txt})
    rows.sort(key=lambda r: -r["seconds"])
    clients = defaultdict(lambda: [0, 0.0])
    for r in rows:
        clients[r["client"]][0] += r["seconds"]
        clients[r["client"]][1] += r["amount"]
    days = []
    d = d1
    while d <= d2:
        es = app.day_entries(d.isoformat())
        if es:
            days.append((d, sum(e["seconds"] for e in es), sum(e["seconds"] / 3600.0 * rate_of(e) for e in es)))
        d += dt.timedelta(days=1)
    detail = []
    for e in ents:
        info = app.store.project(e["project_id"])
        detail.append({"date": e["date"], "start": e.get("start") or "", "project": info["name"],
                       "seconds": e["seconds"], "amount": e["seconds"] / 3600.0 * rate_of(e),
                       "comment": e.get("comment", "")})
    return {"kind": "period", "title": title, "head_label": "Period", "heading": period, "color": None, "look": None, "info": [],
            "months": [], "facts": [], "empty_text": "No time was tracked in this period.",
            "period": period, "slug": slug, "cur": cur, "rows": rows, "extras_key": f"period:{slug}", "extras": [],
            "clients": sorted(([k, v[0], v[1]] for k, v in clients.items()), key=lambda c: -c[1]),
            "days": days, "entries": detail,
            "total_seconds": sum(r["seconds"] for r in rows), "total_amount": sum(r["amount"] for r in rows)}


def _rate_text(rates, cur):
    if rates <= {0}:
        return "n/a"
    return f"{fmt_money(next(iter(rates)), cur)}/h" if len(rates) == 1 else "varies"


def project_entries(app, pid):
    """All time of one project in date order, including a timer that is running right now."""
    every = [e for e in app.store.data["entries"] if e["project_id"] == pid]
    for iso in list(app.live):
        every += [e for e in app.live_entries(iso) if e["project_id"] == pid]
    every.sort(key=lambda e: (e["date"], e["id"]))
    return every


def build_pay(app, pid, d1=None, d2=None, every=None, whole=False):
    """The payments of a project and how many hours they pay for. The client's other projects share the client's
    money, so they are counted too. whole=True gives the figures of the whole client instead of this project.
    With an end date, everything is counted as it stood on that day (later time and payments are left out);
    d1..d2 is reported on separately."""
    st = app.store
    group = st.group_of(pid)
    hi = d2.isoformat() if d2 else "9999-12-31"
    lo = d1.isoformat() if d1 else ""
    ents = []
    for q in group:
        ents += every if (q["id"] == pid and every is not None) else project_entries(app, q["id"])
    ents = sorted((e for e in ents if e["date"] <= hi), key=lambda e: (e["date"], e["id"]))
    pays = [x for x in st.payments_in_scope(pid) if x["date"] <= hi]
    earmarked, pool = defaultdict(float), 0.0
    for x in pays:
        if x["project_id"] is None:
            pool += x["amount"]
        else:
            earmarked[x["project_id"]] += x["amount"]
    pool = round(pool, 2)
    rates = {q.get("rate") or 0 for q in group if (q.get("rate") or 0) > 0}
    rate = (next(iter(rates)) if len(rates) == 1 else None) if whole else (st.project(pid).get("rate") or 0)
    pos = position_of(ents, st.rate_of, earmarked, pool, None if whole else pid, rate, lo, hi)
    mine = pays if whole else [x for x in pays if x["project_id"] in (None, pid)]
    pos.update(payments=mine, received=round(sum(x["amount"] for x in mine), 2), ranged=bool(d1 or d2), upto=d2,
               count=len(mine), group=group, shared=bool(len(group) > 1 and pos["pool_left"] > 0))
    if whole:
        pos["rows"] = []
        for q in group:
            pp = position_of(ents, st.rate_of, earmarked, pool, q["id"], q.get("rate") or 0, lo, hi)
            pos["rows"].append({"pid": q["id"], "name": q["name"], "look": look_of(q), "billable": pp["billable"],
                                "paid_s": pp["paid_s"], "unpaid_s": pp["unpaid_s"], "earned": pp["earned"],
                                "owed": pp["owed"], "covered": pp["covered"]})
    return pos


def pay_status(pos, money):
    """One sentence on where the payments stand: still unpaid time, prepaid credit, or all settled."""
    if pos["owed"] >= PAY_EPS:
        return f"Not paid for yet: {fmt_hm(pos['unpaid_s'])} = {money(pos['owed'])}"
    if pos["credit"] >= PAY_EPS:
        tail = " (shared with the client's other projects)" if pos.get("shared") else ""
        if pos["credit_s"] is not None:
            return f"Prepaid credit left: {money(pos['credit'])} = about {fmt_hm(pos['credit_s'])} of work{tail}"
        return f"Prepaid credit left: {money(pos['credit'])}" + (tail or " (set an hourly rate to see it in hours)")
    return "Everything worked is paid for." if pos["billable"] else "No billable time yet."


def build_project_summary(app, pid, d1=None, d2=None):
    """Everything about one project, optionally between two dates (None = no limit)."""
    cur, p, rate_of = app.s["currency"], app.store.project(pid), app.store.rate_of
    every = project_entries(app, pid)
    lo, hi = (d1.isoformat() if d1 else ""), (d2.isoformat() if d2 else "9999-12-31")
    ents = [e for e in every if lo <= e["date"] <= hi]
    months, days, rates = {}, {}, set()
    for e in ents:
        amount = e["seconds"] / 3600.0 * rate_of(e)
        m = months.setdefault(e["date"][:7], {"days": set(), "seconds": 0, "amount": 0.0})
        m["days"].add(e["date"])
        m["seconds"] += e["seconds"]
        m["amount"] += amount
        d = days.setdefault(e["date"], [0, 0.0])
        d[0], d[1] = d[0] + e["seconds"], d[1] + amount
        rates.add(rate_of(e))
    total_s, total_a = sum(e["seconds"] for e in ents), sum(e["seconds"] / 3600.0 * rate_of(e) for e in ents)
    month_rows = [{"label": dt.date.fromisoformat(k + "-01").strftime("%B %Y"), "days": len(v["days"]),
                   "seconds": v["seconds"], "amount": v["amount"]} for k, v in sorted(months.items())]
    day_rows = [(dt.date.fromisoformat(k), v[0], v[1]) for k, v in sorted(days.items())]
    facts = []
    if ents:
        best = max(day_rows, key=lambda r: r[1])
        facts = [("First entry", f"{day_rows[0][0]:%d %b %Y}", False), ("Last entry", f"{day_rows[-1][0]:%d %b %Y}", False),
                 ("Days worked", str(len(day_rows)), False), ("Time entries", str(len(ents)), False),
                 ("Average per worked day", fmt_hm(total_s / len(day_rows)), False),
                 ("Longest day", f"{fmt_hm(best[1])} ({best[0]:%d %b %Y})", False),
                 ("Hourly rate", _rate_text(rates, cur), True)]
    first = dt.date.fromisoformat(every[0]["date"]) if every else None
    last = dt.date.fromisoformat(every[-1]["date"]) if every else None
    if d1 is None and d2 is None:
        span = "All time" + (f" ({first:%d %b %Y} to {last:%d %b %Y})" if first else "")
    else:
        span = f"{(d1 or first or dt.date.today()):%d %b %Y} to {(d2 or last or dt.date.today()):%d %b %Y}"
    detail = [{"date": e["date"], "start": e.get("start") or "", "project": p["name"], "seconds": e["seconds"],
               "amount": e["seconds"] / 3600.0 * rate_of(e), "comment": e.get("comment", "")} for e in ents]
    slug = re.sub(r"[^A-Za-z0-9]+", "-", p["name"]).strip("-") or "Project"
    return {"kind": "project", "title": "Project Summary", "head_label": "Project", "heading": p["name"],
            "color": p["color"], "look": look_of(p), "period": span, "slug": f"Project-{slug}", "cur": cur, "rows": [], "clients": [],
            "extras_key": f"project:{pid}:{d1.isoformat() if d1 else ''}:{d2.isoformat() if d2 else ''}", "extras": [],
            "info": [(f"Client: {p['client'] or '-'}     Type: {p['type'] or '-'}", False),
                     (f"Hourly rate: {_rate_text(rates, cur)}", True), (f"Period: {span}", False)],
            "months": month_rows, "days": day_rows, "facts": facts, "entries": detail, "first": first, "last": last,
            "pay": build_pay(app, pid, d1, d2, every),
            "total_seconds": total_s, "total_amount": total_a,
            "empty_text": "No time was tracked on this project in this period."}


def layout_cols(spec, width=503.0):
    """spec: [(title, weight, align)] -> [(title, width, align)] with the widths adding up to `width`."""
    total = float(sum(w for _, w, _ in spec))
    return [(t, w * width / total, a) for t, w, a in spec]


def payment_blocks(pay, o, cur, extra_total=0.0):
    """Blocks for payments received and the hours they pay for. extra_total: extra items that are part of
    the total to pay (they are settled last, after all the time, from what is left of the money)."""
    m, ms = (lambda a: fmt_money(a, cur)), (lambda a: money_signed(a, cur))
    money_on, blocks = o["money"], []
    pays = pay["payments"]
    if money_on:
        scoped = any(x["project_id"] is None for x in pays)  # money for all projects of the client is in the list
        spec = [("Date", 95, "l"), ("Note", 230 if scoped else 310, "l")] + ([("Applies to", 90, "l")] if scoped else []) \
            + [("Amount", 88 if scoped else 98, "r")]
        rows = []
        for x in pays:
            cells = [dt.date.fromisoformat(x["date"]).strftime("%d %b %Y"), x["note"]]
            if scoped:
                cells.append("All projects" if x["project_id"] is None else "This project")
            rows.append((cells + [ms(x["amount"])], None))
        total = ["Total received"] + [""] * (len(spec) - 2) + [ms(pay["received"])] if len(rows) > 1 else None
        blocks.append(("table", spec, rows, total))
    rows = []
    if pay["billable"] > 0:
        rows += [("Billable time worked", fmt_hm(pay["billable"])), ("Hours paid for", fmt_hm(pay["paid_s"]))]
        if pay["owed"] >= PAY_EPS:
            rows.append(("Hours not paid for yet", fmt_hm(pay["unpaid_s"])))
        if pay["ranged"]:
            rows.append(("Of this period, paid for", f"{fmt_hm(pay['period_paid'])} of {fmt_hm(pay['period_bill'])}"))
    spare = pay["credit"]
    due = pay["owed"] + extra_total - spare  # what is still to pay (negative: money left over)
    if due <= -PAY_EPS and pay["rate"] > 0:
        rows.append(("Prepaid hours left", f"about {fmt_hm(-due / pay['rate'] * 3600.0)}"
                     + (", shared with the client's other projects" if pay.get("shared") else "")))
    if money_on:
        rows.append(("Earned for the time worked", m(pay["earned"])))
        if extra_total:
            rows.append(("Extra items", ms(extra_total)))
        rows.append(("Paid from the money received", m(pay["covered"] + (min(extra_total, spare) if extra_total > 0 else 0.0))))
        rows.append(("Still to pay", m(due)) if due >= PAY_EPS else
                    ("Prepaid credit left", m(-due)) if due <= -PAY_EPS else ("Balance", "Settled"))
    if rows:
        blocks.append(("table", [("Summary", 200, "l"), ("Value", 303, "l")], [([a, b], None) for a, b in rows], None))
    if not blocks:
        return []
    note = [("text", f"Counted from the start of the project up to {pay['upto']:%d %b %Y}.")] if pay.get("upto") else []
    return [("heading", "Payments received and hours paid for")] + note + blocks


def report_blocks(sm, opts=None):
    """The report as blocks that the PDF and the Markdown writer both draw: ("kpis", [(label, value, colour)]),
    ("heading", text), ("table", [(title, weight, align)], [(cells, colour)], total cells or None), ("text", text)."""
    o = report_options(opts)
    money_on, cur = o["money"], sm["cur"]
    m = lambda a: fmt_money(a, cur)
    amt = lambda a: m(a) if a else "-"
    ms = lambda a: money_signed(a, cur)
    extras = [x for x in (sm.get("extras") or []) if x.get("text")]
    show_extras = bool(extras) and o["extras"]
    has_amounts = any(x.get("amount") is not None for x in extras)
    ex_total = sum(x.get("amount") or 0 for x in extras)
    blocks = []
    if o["totals"]:
        kp = [("TOTAL TIME", fmt_hm(sm["total_seconds"]), DARK)]
        if money_on and show_extras and has_amounts:
            kp += [("TIME EARNED", m(sm["total_amount"]), GREEN), ("EXTRAS", ms(ex_total), DARK)]
            if o["extras_in_total"]:
                kp.append(("GRAND TOTAL", ms(sm["total_amount"] + ex_total), GREEN))
        elif money_on:
            kp.append(("TOTAL EARNED", m(sm["total_amount"]), GREEN))
        blocks.append(("kpis", kp))
    if not sm["entries"]:
        return blocks + [("text", sm["empty_text"])]
    project = sm["kind"] == "project"
    if not project and o["projects"]:
        spec = [("Project", 170, "l"), ("Client", 110, "l"), ("Type", 55, "l"), ("Time", 55, "r")]
        spec += [("Rate", 50, "r"), ("Amount", 63, "r")] if money_on else []
        rows = [([r["name"], r["client"], r["type"], fmt_hm(r["seconds"])] + ([r["rate"], amt(r["amount"])] if money_on else []),
                 r.get("look") or r["color"]) for r in sm["rows"]]
        total = ["Total", "", "", fmt_hm(sm["total_seconds"])] + (["", m(sm["total_amount"])] if money_on else [])
        blocks += [("heading", "Project breakdown"), ("table", spec, rows, total)]
    if not project and o["clients"]:
        spec = [("Client", 253, "l"), ("Time", 125, "r")] + ([("Amount", 125, "r")] if money_on else [])
        rows = [([c, fmt_hm(s)] + ([amt(a)] if money_on else []), None) for c, s, a in sm["clients"]]
        blocks += [("heading", "Totals per client"), ("table", spec, rows, None)]
    if project and o["facts"]:
        rows = [([k, v], None) for k, v, is_money in sm["facts"] if money_on or not is_money]
        blocks += [("heading", "Project facts"), ("table", [("Fact", 200, "l"), ("Value", 303, "l")], rows, None)]
    if project and o["months"]:
        spec = [("Month", 170, "l"), ("Days worked", 90, "r"), ("Time", 90, "r")] + ([("Amount", 100, "r")] if money_on else [])
        rows = [([r["label"], str(r["days"]), fmt_hm(r["seconds"])] + ([amt(r["amount"])] if money_on else []), None)
                for r in sm["months"]]
        total = ["Total", str(sum(r["days"] for r in sm["months"])), fmt_hm(sm["total_seconds"])] + ([m(sm["total_amount"])] if money_on else [])
        blocks += [("heading", "Time per month"), ("table", spec, rows, total)]
    if show_extras:
        has_qty = any(x.get("qty") is not None for x in extras)
        spec = [("Description", 250, "l")] + ([("Quantity", 130, "r")] if has_qty else []) \
            + ([("Amount", 123, "r")] if money_on and has_amounts else [])
        rows = []
        for x in extras:
            qty = "" if x.get("qty") is None else fmt_qty(x["qty"]) + (" " + x["unit"] if x.get("unit") else "")
            cells = [x["text"]] + ([qty] if has_qty else [])
            if money_on and has_amounts:
                cells.append("-" if x.get("amount") is None else ms(x["amount"]))
            rows.append((cells, None))
        total = None
        if money_on and has_amounts:
            total = ["Extras total"] + [""] * (len(spec) - 2) + [ms(ex_total)]
        blocks += [("heading", "Extra items"), ("table", spec, rows, total)]
    pay = sm.get("pay")
    if project and o["payments"] and pay and pay["payments"]:
        blocks += payment_blocks(pay, o, cur, ex_total if money_on and show_extras and has_amounts and o["extras_in_total"] else 0.0)
    if o["days"]:
        spec = [("Date", 253, "l"), ("Time", 125, "r")] + ([("Amount", 125, "r")] if money_on else [])
        rows = [([d.strftime("%a %d %b %Y"), fmt_hm(s)] + ([amt(a)] if money_on else []), None) for d, s, a in sm["days"]]
        blocks += [("heading", "Daily totals"), ("table", spec, rows, None)]
    if o["entries"]:
        spec = [("Date", 100 if project else 76, "l")] + ([] if project else [("Project", 110, "l")]) + [("Time", 52, "r")]
        spec += [("Amount", 58, "r")] if money_on else []
        spec += [("Comment", 207, "l")] if o["comments"] else []
        rows = []
        for e in sm["entries"]:
            day = dt.date.fromisoformat(e["date"]).strftime("%d %b %Y" if project else "%d %b")
            rows.append(([f"{day} {e['start']}".strip()] + ([] if project else [e["project"]]) + [fmt_hm(e["seconds"])]
                         + ([amt(e["amount"])] if money_on else []) + ([e["comment"] or ""] if o["comments"] else []), None))
        blocks += [("heading", "Every time entry"), ("table", spec, rows, None)]
    return blocks


def write_pdf(path, sm, opts=None):
    o = report_options(opts)
    pdf = Pdf()
    W, H, M = pdf.W, pdf.H, pdf.M
    pdf.rect(0, H - 56, W, 56, NAVY)
    pdf.text(M, H - 36, APP_NAME, 20, True, WHITE)
    pdf.text(W - M, H - 35, sm["title"], 14, True, WHITE, "r")
    pdf.y = H - 56 - 28
    x, name = M, sm["heading"]
    if sm.get("look") or sm.get("color"):
        pdf_chip(pdf, M, pdf.y - 1, 11, sm.get("look") or sm["color"])
        x = M + 17
    room = W - M - x
    if text_width(name, 13, True) > room:  # too long for the page: cut it and end with "..."
        while name and text_width(name + "...", 13, True) > room:
            name = name[:-1]
        name = name.rstrip() + "..."
    pdf.text(x, pdf.y, name, 13, True)
    pdf.y -= 15
    for text, is_money in sm["info"]:
        if o["money"] or not is_money:
            pdf.text(M, pdf.y, text, 9.5, False, "#404040")
            pdf.y -= 13
    pdf.text(M, pdf.y, "Generated " + dt.datetime.now().strftime("%d %b %Y, %H:%M"), 9, False, SHADOW)
    pdf.y -= 22

    def heading(txt):
        pdf.need(80)
        pdf.y -= 8
        pdf.text(M, pdf.y, txt, 12, True, NAVY)
        pdf.line(M, pdf.y - 4, W - M, pdf.y - 4, NAVY, 0.8)
        pdf.y -= 18

    for block in report_blocks(sm, o):
        kind = block[0]
        if kind == "kpis":
            n = len(block[1])
            bw = (W - 2 * M - 12 * (n - 1)) / n
            for i, (label, value, color) in enumerate(block[1]):
                bx = M + i * (bw + 12)
                pdf.rect(bx, pdf.y - 40, bw, 40, "#EFEFEF")
                pdf.text(bx + 8, pdf.y - 13, label, 8, True, SHADOW)
                pdf.text(bx + 8, pdf.y - 33, value, 17, True, color)
            pdf.y -= 40 + 22
        elif kind == "heading":
            heading(block[1])
        elif kind == "text":
            pdf.text(M, pdf.y, block[1], 11)
            pdf.y -= 18
        else:
            _, spec, rows, total = block
            pdf_table(pdf, layout_cols(spec), rows, total)
    pdf.save(path, f"{APP_NAME} - {sm['title']} - {sm['heading'] if sm['kind'] == 'project' else sm['period']}")


def write_markdown(path, sm, opts=None):
    o = report_options(opts)
    esc = lambda s: str(s).replace("|", "\\|").replace("\n", " ")
    L = [f"# {sm['title']}", "", f"**{sm['head_label']}:** {sm['heading']}  "]
    L += [f"{text}  " for text, is_money in sm["info"] if o["money"] or not is_money]
    L += [f"**Generated:** {dt.datetime.now():%d %b %Y, %H:%M}", ""]
    for block in report_blocks(sm, o):
        kind = block[0]
        if kind == "kpis":
            L += [f"**{label.capitalize()}:** {value}  " for label, value, _ in block[1]] + [""]
        elif kind == "heading":
            L += [f"## {block[1]}", ""]
        elif kind == "text":
            L += [block[1], ""]
        else:
            _, spec, rows, total = block
            L.append("| " + " | ".join(t for t, _, _ in spec) + " |")
            L.append("|" + "|".join("---:" if a == "r" else "---" for _, _, a in spec) + "|")
            for cells, _color in rows:
                L.append("| " + " | ".join(esc(c) for c in cells) + " |")
            if total:
                L.append("| " + " | ".join(f"**{esc(c)}**" if c else "" for c in total) + " |")
            L.append("")
    Path(path).write_text("\n".join(L).rstrip("\n") + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Windows 98 toolkit. Every edge is drawn by hand so it looks the same everywhere.
# ---------------------------------------------------------------------------
FNT = {}      # shared fonts, filled in by App.setup_style

# Each ring is (top-left colour, bottom-right colour, optional thickness). Stacked from the outside in.
RINGS = {
    "raised": [(HILITE, DARK), (LIGHT, SHADOW)],
    "deep": [(HILITE, DARK), (LIGHT, SHADOW, 2)],                       # chunky button bevel
    "huge": [(HILITE, DARK), (LIGHT, SHADOW, 2), ("#D8D8D8", "#A0A0A0", 1)],
    "sunken": [(SHADOW, HILITE), (DARK, LIGHT)],
    "pressed": [(DARK, DARK), (SHADOW, FACE)],
    "thin_sunken": [(SHADOW, HILITE)],
    "thin_raised": [(HILITE, SHADOW)],
    "etched": [(SHADOW, HILITE), (HILITE, SHADOW)],
}


def apply_bevels():
    """Thinner bevels when the interface is shrunk, so small buttons do not turn into a pile of frame."""
    inner = 2 if UI >= 0.85 else 1
    RINGS["deep"] = [(HILITE, DARK), (LIGHT, SHADOW, inner)]
    RINGS["huge"] = [(HILITE, DARK), (LIGHT, SHADOW, inner), ("#D8D8D8", "#A0A0A0", 1)]


def add_bevel(win):
    """A raised 3D frame along the inside edge of a window, like the edge of a Win98 window. It is drawn as thin
    strips laid over the edge, so the contents of dialogs and tool windows do not have to be moved."""
    for old in getattr(win, "bevel_strips", []):
        old.destroy()
    strips, off = [], 0
    for ring in RINGS["deep"]:
        tl, br = ring[0], ring[1]
        t = (ring[2] if len(ring) > 2 else 1) * thick()
        for color, where in ((tl, dict(x=off, y=off, relwidth=1.0, width=-2 * off, height=t)),             # top
                             (tl, dict(x=off, y=off, width=t, relheight=1.0, height=-2 * off)),             # left
                             (br, dict(x=off, rely=1.0, y=-(off + t), relwidth=1.0, width=-2 * off, height=t)),   # bottom
                             (br, dict(relx=1.0, x=-(off + t), y=off, width=t, relheight=1.0, height=-2 * off))):  # right
            strip = tk.Frame(win, bg=color, bd=0, highlightthickness=0)
            strip.place(**where)
            strips.append(strip)
        off += t
    win.bevel_strips = strips
    return strips


def thick():
    return max(1, int(round(SCALE)))


def pat_px():
    """Size of one pattern pixel on screen: 1 normally, bigger on large or scaled screens."""
    return max(1, int(round(SCALE * UI * 1.25)))


def week_start(d, monday=True):
    return d - dt.timedelta(days=d.weekday() if monday else (d.weekday() + 1) % 7)


def ring_width(rings):
    return sum((r[2] if len(r) > 2 else 1) for r in rings) * thick()


def draw_rings(cv, x1, y1, x2, y2, rings, tags=""):
    """Draw 3D edges on a canvas. Returns the total thickness in pixels."""
    a = 0
    for ring in rings:
        tl, br = ring[0], ring[1]
        t = (ring[2] if len(ring) > 2 else 1) * thick()
        l, tp, r, b = x1 + a, y1 + a, x2 - a, y2 - a
        cv.create_rectangle(l, tp, r, tp + t, fill=tl, outline="", tags=tags)
        cv.create_rectangle(l, tp, l + t, b, fill=tl, outline="", tags=tags)
        cv.create_rectangle(l, b - t, r, b, fill=br, outline="", tags=tags)
        cv.create_rectangle(r - t, tp, r, b, fill=br, outline="", tags=tags)
        a += t
    return a


class RingFrame(tk.Frame):
    """A frame with a 3D edge made of nested frames. Put your widgets in .inner"""

    def __init__(self, master, rings="sunken", bg=FACE):
        rings = RINGS[rings] if isinstance(rings, str) else rings
        wd = lambda ring: (ring[2] if len(ring) > 2 else 1) * thick()
        super().__init__(master, bg=rings[0][1])
        box = self
        for i, ring in enumerate(rings):
            t = wd(ring)
            a = tk.Frame(box, bg=ring[0])
            a.pack(fill="both", expand=True, padx=(0, t), pady=(0, t))
            if i + 1 < len(rings):
                nxt = rings[i + 1]
                box = tk.Frame(a, bg=nxt[1])
                box.pack(fill="both", expand=True, padx=(t, 0), pady=(t, 0))
            else:
                self.inner = tk.Frame(a, bg=bg)
                self.inner.pack(fill="both", expand=True, padx=(t, 0), pady=(t, 0))


def separator(parent):
    f = tk.Frame(parent, bg=FACE)
    tk.Frame(f, bg=SHADOW, height=thick()).pack(fill="x")
    tk.Frame(f, bg=HILITE, height=thick()).pack(fill="x")
    return f


class DottedLine(tk.Canvas):
    """A dotted gray line with a white dotted line under it, like the old toolbars."""

    def __init__(self, master):
        super().__init__(master, height=2 * thick(), bg=FACE, highlightthickness=0, bd=0)
        self.bind("<Configure>", self.redraw)

    def redraw(self, _e=None):
        self.delete("all")
        w, t = self.winfo_width(), thick()
        self.create_line(0, t / 2.0, w, t / 2.0, fill=SHADOW, dash=(t, t), width=t)
        self.create_line(t, t * 1.5, w, t * 1.5, fill=HILITE, dash=(t, t), width=t)


class Btn(tk.Canvas):
    """Win98 push button: double bevel, dotted focus rectangle, pressed state."""

    def __init__(self, master, text="", command=None, chars=0, default=False, bevel="deep", fg=DARK,
                 icon=None, padx=12, pady=4, font=None, state="normal", repeat=False):
        f = font or FNT["ui"]
        lines = text.split("\n")
        tw = max([f.measure(s) for s in lines] + [f.measure("0") * chars])
        edge = ring_width(RINGS[bevel]) + (thick() if default else 0)
        w = tw + (D(16) if icon else 0) + 2 * S(padx) + 2 * edge
        h = f.metrics("linespace") * len(lines) + 2 * S(pady) + 2 * edge
        super().__init__(master, width=w, height=h, bg=FACE, highlightthickness=0, bd=0, takefocus=1)
        self.fnt, self.label, self.cmd, self.fg_color, self.icon_kind = f, text, command, fg, icon
        self.is_default, self.bevel, self.mode = default, bevel, state
        self.down = self.pressed = self.latched = self.focused = False
        self.repeat, self.rjob = repeat, None
        self.bind("<Configure>", self.redraw)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<B1-Motion>", self._motion)
        self.bind("<FocusIn>", lambda e: self._set_focus(True))
        self.bind("<FocusOut>", lambda e: self._set_focus(False))
        self.bind("<KeyPress-space>", lambda e: self._key(True))
        self.bind("<KeyRelease-space>", lambda e: self._key(False))
        self.bind("<Return>", lambda e: (self.invoke(), "break")[1])

    def set(self, text=None, fg=None, latched=None, state=None, icon=None):
        if text is not None:
            self.label = text
        if fg is not None:
            self.fg_color = fg
        if latched is not None:
            self.latched = latched
        if state is not None:
            self.mode = state
        if icon is not None:
            self.icon_kind = icon or None
        self.redraw()

    def invoke(self):
        if self.mode == "normal" and self.cmd:
            self.cmd()

    def _set_focus(self, on):
        self.focused = on
        self.redraw()

    def _press(self, e):
        if self.mode != "normal":
            return
        self.focus_set()
        self.down = self.pressed = True
        self.redraw()
        if self.repeat:  # like a scroll bar: acts at once, then keeps going while held
            self.invoke()
            self.rjob = self.after(380, self._again)

    def _again(self):
        self.rjob = None
        if self.down and self.pressed:
            self.invoke()
            self.rjob = self.after(80, self._again)

    def _motion(self, e):
        if self.down:
            inside = 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height()
            if inside != self.pressed:
                self.pressed = inside
                self.redraw()

    def _release(self, e):
        if not self.down:
            return
        if self.rjob:
            self.after_cancel(self.rjob)
            self.rjob = None
        inside = 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height()
        self.down, was = False, self.pressed and inside
        self.pressed = False
        self.redraw()
        if was and not self.repeat:
            self.invoke()

    def _key(self, press):
        if self.mode != "normal":
            return
        if press:
            self.pressed = True
            self.redraw()
        elif self.pressed:
            self.pressed = False
            self.redraw()
            self.invoke()

    def redraw(self, _e=None):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 6 or h < 6:
            return
        t = thick()
        pressed = self.pressed or self.latched
        rings = list(RINGS["pressed"] if pressed else RINGS[self.bevel])
        if self.is_default and not pressed:
            rings.insert(0, (DARK, DARK))
        self.create_rectangle(0, 0, w, h, fill=FACE, outline="")
        nt = draw_rings(self, 0, 0, w, h, rings)
        if self.latched:  # toggled-on buttons get the classic dithered face
            self.create_rectangle(nt, nt, w - nt, h - nt, fill=HILITE, stipple="gray50", outline="")
        off = t if pressed else 0
        lines = self.label.split("\n")
        iw = D(16) if self.icon_kind else 0
        tw = max((self.fnt.measure(s) for s in lines), default=0)
        x0, cy = (w - iw - tw) / 2.0 + off, h / 2.0 + off
        if self.icon_kind:
            sz = D(9)
            if self.icon_kind == "play":
                self.create_polygon(x0 + D(2), cy - sz / 2, x0 + D(2), cy + sz / 2, x0 + D(2) + sz * 0.9, cy,
                                    fill="#008000", outline=DARK)
            else:
                self.create_rectangle(x0 + D(2), cy - sz / 2, x0 + D(2) + sz, cy + sz / 2, fill="#C00000", outline=DARK)
        tx = x0 + iw + tw / 2.0
        if self.mode != "normal":  # engraved look for disabled text
            self.create_text(tx + t, cy + t, text=self.label, fill=HILITE, font=self.fnt, justify="center")
            self.create_text(tx, cy, text=self.label, fill=SHADOW, font=self.fnt, justify="center")
        else:
            self.create_text(tx, cy, text=self.label, fill=self.fg_color, font=self.fnt, justify="center")
        if self.focused:
            m = nt + 2 * t
            self.create_rectangle(m, m, w - m - 1, h - m - 1, outline=DARK, dash=(1, 1))


class ArrowBtn(tk.Canvas):
    """A small bevelled button with a triangle. Holding it down repeats."""

    def __init__(self, master, direction, command, w=17, h=17, arrow=4, repeat=False, bevel="raised"):
        super().__init__(master, width=D(w), height=D(h), bg=FACE, highlightthickness=0, bd=0)
        self.direction, self.cmd, self.asz, self.repeat, self.bevel = direction, command, D(arrow), repeat, bevel
        self.pressed, self.job = False, None
        self.bind("<Configure>", self.redraw)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)

    def _press(self, e):
        self.pressed = True
        self.redraw()
        self.cmd()
        if self.repeat:
            self.job = self.after(380, self._again)

    def _again(self):
        if self.pressed:
            self.cmd()
            self.job = self.after(70, self._again)

    def _release(self, e):
        self.pressed = False
        if self.job:
            self.after_cancel(self.job)
            self.job = None
        self.redraw()

    def redraw(self, _e=None):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 6 or h < 6:
            return
        self.create_rectangle(0, 0, w, h, fill=FACE, outline="")
        draw_rings(self, 0, 0, w, h, RINGS["pressed" if self.pressed else self.bevel])
        off = thick() if self.pressed else 0
        cx, cy, a = w / 2.0 + off, h / 2.0 + off, self.asz
        pts = {"down": [cx - a, cy - a / 2, cx + a, cy - a / 2, cx, cy + a / 2 + 1],
               "up": [cx - a, cy + a / 2, cx + a, cy + a / 2, cx, cy - a / 2 - 1],
               "left": [cx + a / 2, cy - a, cx + a / 2, cy + a, cx - a / 2 - 1, cy],
               "right": [cx - a / 2, cy - a, cx - a / 2, cy + a, cx + a / 2 + 1, cy]}[self.direction]
        self.create_polygon(pts, fill=DARK, outline=DARK)


class Toggle(tk.Canvas):
    """Check box or radio button with the sunken Win98 box."""

    def __init__(self, master, text, variable, kind="check", value=None, command=None):
        f = FNT["ui"]
        self.box = D(13)
        super().__init__(master, width=self.box + S(10) + f.measure(text),
                         height=max(self.box, f.metrics("linespace")) + S(6), bg=FACE, highlightthickness=0, takefocus=1)
        self.text, self.var, self.kind, self.value, self.cmd, self.focused = text, variable, kind, value, command, False
        variable.trace_add("write", self._changed)
        self.bind("<Configure>", self.redraw)
        self.bind("<Button-1>", lambda e: (self.focus_set(), self.flip()))
        self.bind("<KeyPress-space>", lambda e: self.flip())
        self.bind("<FocusIn>", lambda e: self._focus(True))
        self.bind("<FocusOut>", lambda e: self._focus(False))

    def _changed(self, *a):
        try:
            self.redraw()
        except tk.TclError:
            pass

    def _focus(self, on):
        self.focused = on
        self.redraw()

    def flip(self):
        if self.kind == "check":
            self.var.set(not self.var.get())
        else:
            self.var.set(self.value)
        if self.cmd:
            self.cmd()

    def redraw(self, _e=None):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 6:
            return
        b, y0, f = self.box, (h - self.box) // 2, FNT["ui"]
        on = bool(self.var.get()) if self.kind == "check" else self.var.get() == self.value
        if self.kind == "check":
            self.create_rectangle(0, y0, b, y0 + b, fill=WHITE, outline="")
            draw_rings(self, 0, y0, b, y0 + b, RINGS["sunken"])
            if on:
                k = b / 13.0
                pts = [(3, 7), (4, 6), (6, 8), (9, 4), (10, 5), (6, 10)]
                self.create_polygon([c for x, y in pts for c in (x * k, y0 + y * k)], fill=DARK, outline=DARK)
        else:
            self.create_oval(0, y0, b, y0 + b, fill=WHITE, outline="")
            for inset, c1, c2 in ((0, SHADOW, HILITE), (1, DARK, LIGHT)):
                box = (inset, y0 + inset, b - inset, y0 + b - inset)
                self.create_arc(*box, start=45, extent=180, style="arc", outline=c1)
                self.create_arc(*box, start=225, extent=180, style="arc", outline=c2)
            if on:
                m = b * 0.32
                self.create_oval(m, y0 + m, b - m, y0 + b - m, fill=DARK, outline=DARK)
        tx = b + S(6)
        self.create_text(tx, h / 2.0, text=self.text, anchor="w", font=f, fill=DARK)
        if self.focused:
            self.create_rectangle(tx - 2, 1, w - 1, h - 2, outline=DARK, dash=(1, 1))


class Field(RingFrame):
    """A sunken white text box."""

    def __init__(self, master, var, width=30, justify="left"):
        super().__init__(master, "sunken", bg=WHITE)
        self.entry = tk.Entry(self.inner, textvariable=var, width=width, relief="flat", bd=0, bg=WHITE, fg=DARK,
                              insertbackground=DARK, highlightthickness=0, justify=justify,
                              selectbackground=NAVY, selectforeground=WHITE)
        self.entry.pack(fill="x", expand=True, padx=S(3), pady=S(3))

    def focus_set(self):
        self.entry.focus_set()


def entry_widget(parent, var, width=30):
    return Field(parent, var, width)


class Spin(RingFrame):
    """Number box with two small arrow buttons (the Win98 up-down control)."""

    def __init__(self, master, var, lo, hi, width=5, command=None):
        super().__init__(master, "sunken", bg=WHITE)
        self.var, self.lo, self.hi, self.command = var, lo, hi, command
        col = tk.Frame(self.inner, bg=FACE)
        col.pack(side="right", fill="y")
        col.rowconfigure((0, 1), weight=1, uniform="s")
        ArrowBtn(col, "up", lambda: self.step(1), w=14, h=8, arrow=3, repeat=True).grid(row=0, column=0, sticky="nsew")
        ArrowBtn(col, "down", lambda: self.step(-1), w=14, h=8, arrow=3, repeat=True).grid(row=1, column=0, sticky="nsew")
        self.entry = tk.Entry(self.inner, textvariable=var, width=width, relief="flat", bd=0, bg=WHITE, fg=DARK,
                              insertbackground=DARK, highlightthickness=0, justify="right",
                              selectbackground=NAVY, selectforeground=WHITE)
        self.entry.pack(side="left", fill="both", expand=True, padx=(S(4), S(3)), pady=S(3))
        self.entry.bind("<Up>", lambda e: self.step(1))
        self.entry.bind("<Down>", lambda e: self.step(-1))
        self.entry.bind("<Return>", lambda e: self.commit())
        self.entry.bind("<FocusOut>", lambda e: self.commit())

    def value(self):
        try:
            return max(self.lo, min(self.hi, int(self.var.get())))
        except ValueError:
            return self.lo

    def step(self, delta):
        self.var.set(str(max(self.lo, min(self.hi, self.value() + delta))))
        if self.command:
            self.command()

    def commit(self):
        v = self.value()
        if str(v) != self.var.get():
            self.var.set(str(v))
        if self.command:
            self.command()

    def focus_set(self):
        self.entry.focus_set()


class BigDisplay(tk.Canvas):
    """Big readout. Every digit sits in a fixed-width cell, so the numbers never jiggle as they change."""

    def __init__(self, master, color):
        f = FNT["big"]
        super().__init__(master, bg=WHITE, highlightthickness=0, bd=0, width=S(120),
                         height=f.metrics("linespace") + S(14))
        self.value, self.color = "", color
        self.bind("<Configure>", lambda e: self.draw())

    def cget(self, key):  # behaves like a Label for the bits the app uses
        if key == "text":
            return self.value
        if key in ("fg", "foreground"):
            return self.color
        return super().cget(key)

    def config(self, cnf=None, **kw):
        changed = False
        if "text" in kw:
            changed = kw["text"] != self.value
            self.value = kw.pop("text")
        for key in ("fg", "foreground"):
            if key in kw:
                changed = changed or kw[key] != self.color
                self.color = kw.pop(key)
        if cnf or kw:
            super().config(cnf, **kw)
        if changed:
            self.draw()

    configure = config

    def draw(self):
        self.delete("all")
        f, w, h = FNT["big"], self.winfo_width(), self.winfo_height()
        digit = max(f.measure(c) for c in "0123456789")
        cells = [(c, digit if c.isdigit() else f.measure(c) + S(2)) for c in self.value]
        x = (w - sum(cw for _, cw in cells)) / 2.0
        for c, cw in cells:
            self.create_text(x + cw / 2.0, h / 2.0, text=c, font=f, fill=self.color)
            x += cw


class MenuModel:
    """The entries of a drop-down menu: just the few parts of tk.Menu that the app uses."""

    def __init__(self, postcommand=None):
        self.items, self.postcommand = [], postcommand

    def add_command(self, label="", command=None, state="normal", image=None, **_ignored):
        self.items.append({"label": label, "command": command, "state": state, "image": image})

    def add_separator(self):
        self.items.append(None)

    def delete(self, first=0, last=None):
        self.items.clear()


def make_menu(parent=None, **kw):
    return MenuModel(kw.get("postcommand"))


def _inside(path, base):
    base = str(base)
    return path == base or path.startswith(base + ".")


class PopupMenu:
    """A drop-down menu drawn by the app in Win98 style, with a hard drop shadow.
    Pressing the button that opened it closes it again. So does a click anywhere else, Esc,
    or moving the window. Up, Down and Enter work from the keyboard."""

    current = None

    @classmethod
    def close_current(cls):
        if cls.current is not None:
            cls.current.close()

    def __init__(self, owner, model, min_width=0, on_close=None):
        PopupMenu.close_current()
        if model.postcommand:
            model.postcommand()
        self.owner, self.on_close = owner, on_close
        self.top = owner.winfo_toplevel()
        self.t0 = time.time()  # touch screens press and "hover" in the same instant: a fresh menu must survive that
        self.items, self.sel, self.alive, self.job = list(model.items), None, True, None
        self._build(min_width)
        PopupMenu.current = self
        self._hook()

    # ---- looks -------------------------------------------------------------
    def _build(self, min_width):
        f, top = FNT["ui"], self.top
        has_img = any(i and i["image"] for i in self.items)
        self.pad_l, self.pad_r = S(10), S(14)
        self.img_w = D(12) + S(6) if has_img else 0
        label_w = accel_w = 0
        for i in self.items:
            if i:
                text, _, acc = i["label"].partition("\t")
                label_w, accel_w = max(label_w, f.measure(text.strip())), max(accel_w, f.measure(acc))
        self.row_h = max(f.metrics("linespace"), D(12) if has_img else 0) + S(6)
        sep_h = S(7)
        frame_extra = 2 * ring_width(RINGS["raised"]) + 2 * S(2)
        self.cw = max(min_width - frame_extra,
                      self.pad_l + self.img_w + label_w + (S(26) + accel_w if accel_w else 0) + self.pad_r)
        self.rows, y = [], 0
        for i in self.items:
            h = sep_h if i is None else self.row_h
            self.rows.append((y, y + h, i))
            y += h
        self.total = y
        height = min(y, top.winfo_screenheight() - D(160))

        self.sh = tk.Toplevel(top)  # the shadow is a second, dark window a few pixels down and to the right
        self.sh.withdraw()
        self.sh.overrideredirect(True)
        self.mw = tk.Toplevel(top)
        self.mw.withdraw()
        self.mw.overrideredirect(True)
        ring = RingFrame(self.mw, "raised", bg=FACE)
        ring.pack()
        self.cv = tk.Canvas(ring.inner, width=self.cw, height=height, bg=FACE, highlightthickness=0, bd=0,
                            yscrollincrement=self.row_h)
        self.cv.pack(padx=S(2), pady=S(2))
        self._draw()
        if y > height:
            self.cv.config(scrollregion=(0, 0, self.cw, y))
        self.mw.update_idletasks()
        W, H, off = self.mw.winfo_reqwidth(), self.mw.winfo_reqheight(), D(6)
        x, y0 = self.owner.winfo_rootx(), self.owner.winfo_rooty() + self.owner.winfo_height()
        sw, sh = self.mw.winfo_screenwidth(), self.mw.winfo_screenheight()
        if x + W + off > sw:
            x = max(0, sw - W - off)
        if y0 + H + off > sh:  # no room below: open upwards
            y0 = max(0, self.owner.winfo_rooty() - H)
        self.mw.geometry(f"+{x}+{y0}")
        self.sh.geometry(f"{W}x{H}+{x + off}+{y0 + off}")
        if sys.platform == "win32":
            self.sh.configure(bg=DARK)
            try:
                self.sh.attributes("-alpha", 0.5)
            except tk.TclError:
                pass
            click_through(self.sh)
        else:
            self.sh.configure(bg="#6E6E6E")
        for w in (self.sh, self.mw):
            style_window(w, caption=False)
            w.attributes("-topmost", True)
            w.deiconify()
            w.lift()

    def _draw(self):
        cv, f, W = self.cv, FNT["ui"], self.cw
        for k, (y0, y1, it) in enumerate(self.rows):
            mid = (y0 + y1) / 2.0
            if it is None:
                cv.create_line(S(2), mid - 1, W - S(2), mid - 1, fill=SHADOW)
                cv.create_line(S(2), mid, W - S(2), mid, fill=HILITE)
                continue
            cv.create_rectangle(0, y0, W, y1, fill=FACE, outline="", tags=f"b{k}")
            text, _, acc = it["label"].partition("\t")
            text, x = text.strip(), self.pad_l
            if it["image"]:
                cv.create_image(x, mid, image=it["image"], anchor="w")
            x += self.img_w
            if it["state"] != "normal":  # engraved, like disabled Win98 menu items
                cv.create_text(x + 1, mid + 1, text=text, anchor="w", font=f, fill=HILITE)
                cv.create_text(x, mid, text=text, anchor="w", font=f, fill=SHADOW)
            else:
                cv.create_text(x, mid, text=text, anchor="w", font=f, fill=DARK, tags=f"t{k}")
                if acc:
                    cv.create_text(W - self.pad_r, mid, text=acc, anchor="e", font=f, fill=DARK, tags=f"t{k}")
        cv.bind("<Motion>", lambda e: self.select(self._index_at(e.y)))
        cv.bind("<Leave>", lambda e: self.select(None))
        cv.bind("<ButtonPress-1>", self._click)
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            cv.bind(seq, self._wheel)

    def select(self, k):
        if k == self.sel or not self.alive:
            return
        if self.sel is not None:
            self.cv.itemconfig(f"b{self.sel}", fill=FACE)
            self.cv.itemconfig(f"t{self.sel}", fill=DARK)
        self.sel = k
        if k is not None:
            self.cv.itemconfig(f"b{k}", fill=NAVY)
            self.cv.itemconfig(f"t{k}", fill=WHITE)

    # ---- behaviour ---------------------------------------------------------
    def _hook(self):
        top = self.top
        self.old_keys = {}
        for seq, fn in (("<Up>", lambda e: self._move(-1)), ("<Down>", lambda e: self._move(1)),
                        ("<Return>", lambda e: self._enter()), ("<Escape>", lambda e: self._escape())):
            self.old_keys[seq] = top.bind(seq)  # dialogs use Return and Escape themselves: borrow, then give back
            top.bind(seq, fn)
        top.bind_all("<ButtonPress>", self._outside, add="+")
        self.prev_focus = top.focus_get()
        top.focus_set()
        self.geo, self.moved = self._geo(), 0
        # Remember whether the app had the keyboard focus when the menu opened. Some desktops (Raspberry Pi OS with a
        # touch screen) do not hand it over on a tap, and "the app lost focus" must not then close every menu.
        self.had_focus = self._focused()
        self.job = top.after(150, self._poll)

    def fresh(self, seconds=0.4):
        return time.time() - self.t0 < seconds

    def _focused(self):
        try:
            return self.top.focus_displayof() is not None
        except tk.TclError:
            return False

    def _geo(self):
        t = self.top
        return t.winfo_rootx(), t.winfo_rooty(), t.winfo_width(), t.winfo_height()

    def _poll(self):
        self.job = None
        if not self.alive:
            return
        try:
            moved = any(abs(a - b) > 3 for a, b in zip(self._geo(), self.geo))
            self.moved = self.moved + 1 if moved else 0  # a window manager may settle a moment after it opens
            if self.moved >= 2:
                self.close("the window moved")
                return
            if (sys.platform == "win32" or self.had_focus) and not self._focused():  # you left the app
                self.close("the app lost the focus")
                return
            self.job = self.top.after(150, self._poll)
        except tk.TclError:
            self.close("tk error")

    def _outside(self, e):
        if PopupMenu.current is not self or not self.alive:
            return
        path = str(e.widget)
        if _inside(path, self.mw) or _inside(path, self.owner):  # the owner button toggles by itself
            return
        if self.fresh(0.25):  # a stray press right after opening (touch screens) is not a click elsewhere
            return
        self.close("a click outside")

    def _index_at(self, y):
        cy = self.cv.canvasy(y)
        for k, (y0, y1, it) in enumerate(self.rows):
            if y0 <= cy < y1:
                return k if it and it["state"] == "normal" else None
        return None

    def _click(self, e):
        k = self._index_at(e.y)
        if k is not None:
            self.choose(k)

    def _wheel(self, e):
        if self.total > int(self.cv.cget("height")):
            self.cv.yview_scroll(-1 if (getattr(e, "delta", 0) > 0 or e.num == 4) else 1, "units")
            self.select(self._index_at(e.y))

    def _move(self, step):
        usable = [k for k, (_, _, it) in enumerate(self.rows) if it and it["state"] == "normal"]
        if usable:
            pos = usable.index(self.sel) if self.sel in usable else (-1 if step > 0 else 0)
            k = usable[(pos + step) % len(usable)]
            self.select(k)
            y0, y1, _ = self.rows[k]  # keep it on screen in long lists
            top, height = self.cv.canvasy(0), int(self.cv.cget("height"))
            if y0 < top:
                self.cv.yview_moveto(y0 / float(self.total))
            elif y1 > top + height:
                self.cv.yview_moveto((y1 - height) / float(self.total))
        return "break"

    def _enter(self):
        if self.sel is not None:
            self.choose(self.sel)
        return "break"

    def _escape(self):
        self.close("Esc")
        return "break"

    def choose(self, k):
        cmd = self.rows[k][2]["command"]
        top = self.top
        self.close("chosen")
        if cmd:
            top.after(10, cmd)  # let the menu disappear first, so a dialog does not open on top of it

    def close(self, why="closed"):
        if not self.alive:
            return
        self.alive = False
        if why not in ("chosen", "Esc", "closed", "pressed again") and self.fresh(0.5 if why == "a click outside" else 1.0):
            log_note(f"A menu closed {time.time() - self.t0:.2f} s after it opened: {why}.")
        if PopupMenu.current is self:
            PopupMenu.current = None
        top = self.top
        try:
            if self.job:
                top.after_cancel(self.job)
            for seq, old in self.old_keys.items():
                top.bind(seq, old) if old else top.unbind(seq)
            top.unbind_all("<ButtonPress>")
        except tk.TclError:
            pass
        for w in (self.mw, self.sh):
            try:
                w.destroy()
            except tk.TclError:
                pass
        try:
            if self.prev_focus is not None and self.prev_focus.winfo_exists():
                self.prev_focus.focus_set()
        except (tk.TclError, KeyError):
            pass
        if self.on_close:
            self.on_close()


class NativeShadow:
    """The Windows part of WindowShadow: one layered window with per-pixel transparency holding a soft shadow
    bitmap. A Windows event hook moves it while you drag the window.

    Screens with different scaling (say a 4K and a 2K monitor) are the tricky part. Windows measures the frame
    of our window in real screen pixels, but a normal window is positioned in scaled coordinates, so the two
    disagree and the shadow lands in the wrong place. So the shadow window is created and moved under
    "per-monitor aware" rules, where everything is real screen pixels, and its blur is sized for the screen
    the window is currently on."""

    BLUR, DX, DY, OPACITY = 12, 3, 7, 0.55

    def __init__(self, root):
        import ctypes
        from ctypes import wintypes as wt
        self.ct = ctypes
        u, g, d, k = (ctypes.WinDLL(name) for name in ("user32", "gdi32", "dwmapi", "kernel32"))  # private copies
        self.u, self.g, self.d = u, g, d
        try:
            self.sh = ctypes.WinDLL("shcore")
        except OSError:
            self.sh = None

        class Blend(ctypes.Structure):
            _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                        ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]

        class BitmapHeader(ctypes.Structure):
            _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                        ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                        ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                        ("biClrImportant", wt.DWORD)]
        self.Blend, self.BitmapHeader, self.wt = Blend, BitmapHeader, wt
        P = ctypes.POINTER

        def proto(fn, res, *args):  # exact types, so 64-bit window handles are never cut to 32 bits
            fn.restype, fn.argtypes = res, list(args)
        proto(u.GetParent, wt.HWND, wt.HWND)
        proto(u.CreateWindowExW, wt.HWND, wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
              ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID)
        proto(u.DestroyWindow, wt.BOOL, wt.HWND)
        proto(u.ShowWindow, wt.BOOL, wt.HWND, ctypes.c_int)
        proto(u.SetWindowPos, wt.BOOL, wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT)
        proto(u.UpdateLayeredWindow, wt.BOOL, wt.HWND, wt.HDC, P(wt.POINT), P(wt.SIZE), wt.HDC, P(wt.POINT),
              wt.COLORREF, P(Blend), wt.DWORD)
        proto(u.IsIconic, wt.BOOL, wt.HWND)
        proto(u.IsZoomed, wt.BOOL, wt.HWND)
        proto(u.IsWindowVisible, wt.BOOL, wt.HWND)
        proto(u.GetWindowRect, wt.BOOL, wt.HWND, P(wt.RECT))
        proto(u.GetWindow, wt.HWND, wt.HWND, wt.UINT)
        proto(u.MonitorFromWindow, wt.HANDLE, wt.HWND, wt.DWORD)
        self.EventProc = ctypes.WINFUNCTYPE(None, wt.HANDLE, wt.DWORD, wt.HWND, wt.LONG, wt.LONG, wt.DWORD, wt.DWORD)
        proto(u.SetWinEventHook, wt.HANDLE, wt.DWORD, wt.DWORD, wt.HMODULE, self.EventProc, wt.DWORD, wt.DWORD, wt.DWORD)
        proto(u.UnhookWinEvent, wt.BOOL, wt.HANDLE)
        proto(g.CreateCompatibleDC, wt.HDC, wt.HDC)
        proto(g.CreateDIBSection, wt.HBITMAP, wt.HDC, ctypes.c_void_p, wt.UINT, P(ctypes.c_void_p), wt.HANDLE, wt.DWORD)
        proto(g.SelectObject, wt.HGDIOBJ, wt.HDC, wt.HGDIOBJ)
        proto(g.DeleteObject, wt.BOOL, wt.HGDIOBJ)
        proto(g.DeleteDC, wt.BOOL, wt.HDC)
        proto(d.DwmGetWindowAttribute, ctypes.c_long, wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD)
        proto(k.GetCurrentProcessId, wt.DWORD)

        self.can_dpi = False  # the DPI of the screen the window is on
        try:
            proto(self.sh.GetDpiForMonitor, ctypes.c_long, wt.HANDLE, wt.UINT, P(wt.UINT), P(wt.UINT))
            self.can_dpi = True
        except (AttributeError, OSError):
            pass
        self.pm_ctx, self.pm = ctypes.c_void_p(-4), False  # -4 = "per-monitor aware v2" (Windows 10 1703 and newer)
        try:
            proto(u.SetThreadDpiAwarenessContext, wt.HANDLE, wt.HANDLE)
            old = u.SetThreadDpiAwarenessContext(self.pm_ctx)
            if old:
                u.SetThreadDpiAwarenessContext(old)
                self.pm = True
        except AttributeError:
            pass
        self.owned = not self.pm  # windows of different DPI awareness cannot be owned, so we stack it by hand then

        self.main = u.GetParent(root.winfo_id())  # the real top-level window behind Tk's inner one
        if not self.main:
            raise OSError("no window handle for the main window")
        # layered, click-through, never active, no taskbar button
        ex_style = 0x80000 | 0x20 | 0x08000000 | 0x80
        with self.per_monitor():
            self.hwnd = u.CreateWindowExW(ex_style, "Static", None, 0x80000000, 0, 0, 1, 1,
                                          self.main if self.owned else None, None, None, None)
        if not self.hwnd:
            raise OSError("could not create the shadow window")
        self.memdc = g.CreateCompatibleDC(None)
        self.hbmp, self.rect, self.shown, self.last_paint = None, None, False, 0.0
        self.margin, self.paint_dpi, self.blocked, self.strikes, self.problem = 0, None, None, 0, None
        self.hook_proc = self.EventProc(self._on_event)  # keep a reference, or Windows would call freed memory
        self.hook = u.SetWinEventHook(0x800B, 0x800B, None, self.hook_proc, k.GetCurrentProcessId(), 0, 0)  # location changes

    @contextlib.contextmanager
    def per_monitor(self):
        """Run Windows calls about the shadow window in real screen pixels."""
        old = self.u.SetThreadDpiAwarenessContext(self.pm_ctx) if self.pm else None
        try:
            yield
        finally:
            if old:
                self.u.SetThreadDpiAwarenessContext(old)

    # ---- measuring ------------------------------------------------------------
    def dpi(self):
        """Scaling of the screen the window is on (96 = 100%)."""
        if self.can_dpi:
            try:
                hmon = self.u.MonitorFromWindow(self.main, 2)
                dx, dy = self.wt.UINT(), self.wt.UINT()
                if hmon and self.sh.GetDpiForMonitor(hmon, 0, self.ct.byref(dx), self.ct.byref(dy)) == 0 and dx.value:
                    return int(dx.value)
            except Exception:
                pass
        return int(round(96 * SCALE))

    def frame(self, hwnd):
        """Left, top, right, bottom of a window as you see it, in real screen pixels."""
        r = self.wt.RECT()
        if self.d.DwmGetWindowAttribute(hwnd, 9, self.ct.byref(r), self.ct.sizeof(r)) != 0:
            if hwnd == self.main:
                raise OSError("cannot read the window position")
            with self.per_monitor():
                if not self.u.GetWindowRect(hwnd, self.ct.byref(r)):
                    raise OSError("cannot read the shadow position")
        return r.left, r.top, r.right, r.bottom

    def sizes(self, dpi):
        scale = dpi / 96.0 if self.pm else SCALE
        blur, dx, dy = (max(1, int(round(scale * v))) for v in (self.BLUR, self.DX, self.DY))
        return blur, dx, dy, blur + max(dx, dy)

    # ---- drawing and placing -----------------------------------------------------
    def paint(self, rect, dpi):
        ct, wt, u, g = self.ct, self.wt, self.u, self.g
        x1, y1, x2, y2 = rect
        blur, dx, dy, m = self.sizes(dpi)
        pixels, W, H = shadow_pixels(x2 - x1, y2 - y1, m, blur, dx, dy, self.OPACITY)
        header = self.BitmapHeader(40, W, -H, 1, 32, 0, len(pixels), 0, 0, 0, 0)  # negative height = top-down rows
        bits = ct.c_void_p()
        bitmap = g.CreateDIBSection(self.memdc, ct.byref(header), 0, ct.byref(bits), None, 0)
        if not bitmap or not bits.value:
            raise OSError("could not create the shadow bitmap")
        ct.memmove(bits.value, pixels, len(pixels))
        g.SelectObject(self.memdc, bitmap)
        if self.hbmp:
            g.DeleteObject(self.hbmp)
        self.hbmp = bitmap
        with self.per_monitor():
            ok = u.UpdateLayeredWindow(self.hwnd, None, ct.byref(wt.POINT(x1 - m, y1 - m)), ct.byref(wt.SIZE(W, H)),
                                       self.memdc, ct.byref(wt.POINT(0, 0)), 0, ct.byref(self.Blend(0, 0, 255, 1)), 2)
        if not ok:
            raise OSError("could not draw the shadow window")
        u.ShowWindow(self.hwnd, 4)  # show without taking the focus
        self.margin, self.rect, self.shown, self.last_paint, self.paint_dpi = m, rect, True, time.time(), dpi
        self.restack()
        self.check((x1 - m, y1 - m, W, H), dpi)

    def restack(self):
        """Put the shadow directly below the main window, so other programs' windows stay above both."""
        if not self.owned:
            self.u.SetWindowPos(self.hwnd, self.main, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)

    def move(self, rect):
        x, y = rect[0] - self.margin, rect[1] - self.margin
        with self.per_monitor():
            if self.owned:
                self.u.SetWindowPos(self.hwnd, None, x, y, 0, 0, 0x1 | 0x4 | 0x10)
            else:
                self.u.SetWindowPos(self.hwnd, self.main, x, y, 0, 0, 0x1 | 0x10)  # also keeps it just below
        self.rect = rect

    def check(self, want, dpi):
        """Make sure Windows really put the shadow where we asked. If it keeps getting it wrong on this
        screen, hide it there (and say so in the log) rather than show it in the wrong place."""
        x, y, W, H = want
        tol = max(3, int(round(2 * dpi / 96.0)))
        got = None
        for attempt in range(2):  # the compositor can be a frame behind: look twice
            try:
                got = self.frame(self.hwnd)
            except OSError:
                return
            if max(abs(got[0] - x), abs(got[1] - y), abs(got[2] - got[0] - W), abs(got[3] - got[1] - H)) <= tol:
                self.strikes = 0
                return
            if attempt == 0:
                time.sleep(0.015)
        self.strikes += 1
        self.rect = None  # place it again next time
        self.hide()
        if self.strikes >= 3:
            self.blocked = dpi
            self.problem = (f"The shadow window was placed at {got[0]},{got[1]} (size {got[2] - got[0]}x{got[3] - got[1]}) "
                            f"instead of {x},{y} ({W}x{H}) on a screen with {dpi} dpi. The shadow stays off on screens "
                            "with this scaling.")

    def hide(self):
        if self.shown:
            self.u.ShowWindow(self.hwnd, 0)
            self.shown = False

    def follow(self, live=False):
        """Bring the shadow to where the window is now. live=True means we are called while the window is dragged."""
        u = self.u
        if not u.IsWindowVisible(self.main) or u.IsIconic(self.main) or u.IsZoomed(self.main):
            self.hide()
            return
        dpi = self.dpi()
        if self.blocked == dpi or (not self.pm and dpi != int(round(96 * SCALE))):
            self.hide()  # it cannot be placed reliably on this screen
            return
        rect = self.frame(self.main)
        if rect == self.rect and self.shown and dpi == self.paint_dpi:
            if not self.owned and u.GetWindow(self.main, 2) != self.hwnd:
                self.restack()  # the main window came to the front: bring the shadow with it
            return
        old = self.rect
        same_size = (self.shown and old is not None and dpi == self.paint_dpi
                     and (rect[2] - rect[0], rect[3] - rect[1]) == (old[2] - old[0], old[3] - old[1]))
        if same_size:  # just moved: no need to draw again
            self.move(rect)
        elif live and time.time() - self.last_paint < 0.05:
            pass  # being resized: redraw a little later instead of on every pixel
        else:
            self.paint(rect, dpi)

    def _on_event(self, hook, event, hwnd, id_object, id_child, thread, when):
        if hwnd == self.main and id_object == 0:  # a location change of the window itself
            try:
                self.follow(live=True)
            except Exception:
                pass  # the regular check (WindowShadow.sync) reports real problems

    def close(self):
        u, g = self.u, self.g
        for step in (lambda: self.hook and u.UnhookWinEvent(self.hook), lambda: u.DestroyWindow(self.hwnd),
                     lambda: self.hbmp and g.DeleteObject(self.hbmp), lambda: g.DeleteDC(self.memdc)):
            try:
                step()
            except Exception:
                pass
        self.hook = self.hbmp = None
        self.shown = False


class WindowShadow:
    """A soft drop shadow around the main window (Windows). Other systems draw their own."""

    def __init__(self, root, enabled=True, log_path=None, platform=None):
        self.root, self.enabled, self.log_path, self.native, self.job = root, enabled, log_path, None, None
        self.available = (platform or sys.platform) == "win32"
        root.bind("<Destroy>", self._destroyed, add="+")
        if self.available:
            self._poll()

    def _poll(self):
        try:
            self.job = self.root.after(80, self._poll)  # a safety net next to the live hook
        except tk.TclError:
            return
        self.sync()

    def sync(self):
        if not self.available:
            return
        try:
            if self.enabled:
                if self.native is None:
                    if not self.root.winfo_viewable():
                        return
                    self.native = NativeShadow(self.root)
                self.native.follow()
                if self.native.problem:  # the shadow gave up on some screen: say why, once
                    if self.log_path:
                        log_note(self.log_path, self.native.problem)
                    self.native.problem = None
            elif self.native is not None:
                self.native.hide()
        except Exception:  # never let the shadow take the app down: log it and stop trying
            if self.log_path:
                log_error(self.log_path)
            self.available = False
            self._close()

    def set_enabled(self, on):
        self.enabled = on
        self.sync()

    def _close(self):
        if self.native is not None:
            self.native.close()
            self.native = None

    def _destroyed(self, e):
        if e.widget is self.root:
            self.available = False
            self._close()


class Combo(RingFrame):
    """Win98 drop-down: sunken field, optional colour chip, raised arrow button."""

    def __init__(self, master, app, choices, command=None, width=32, chips=True):
        super().__init__(master, "sunken", bg=WHITE)
        self.app, self.choices, self.command, self.key, self.chips = app, choices, command, None, chips
        inner = self.inner
        ArrowBtn(inner, "down", self.open, w=16, h=16, arrow=4).pack(side="right", fill="y")
        self.chip = None
        if chips:
            self.chip = tk.Label(inner, bd=0, bg=WHITE, image=app.swatch(WHITE))
            self.chip.pack(side="left", padx=(S(4), S(3)), pady=S(3))
        self.text = tk.Label(inner, anchor="w", width=width, bg=WHITE, fg=DARK)
        self.text.pack(side="left", fill="x", expand=True, padx=(0 if chips else S(4), 0))
        for w in (self.chip, self.text, inner):
            if w is not None:
                w.bind("<Button-1>", lambda e: self.open())

    def set(self, key):
        self.key = key
        for k, label, color in self.choices():
            if k == key:
                self.text.config(text=label.split("  [", 1)[0] if self.chips else label)  # the menu shows the full text
                if self.chip:
                    self.chip.config(image=self.app.swatch(color or WHITE))
                return
        self.text.config(text="(no project yet, press Add...)" if self.chips else "")
        if self.chip:
            self.chip.config(image=self.app.swatch(WHITE))

    def open(self):
        cur = PopupMenu.current
        if cur is not None and cur.owner is self:  # pressing the box again closes it
            if not cur.fresh():  # ...but not a second press that belongs to the same tap
                cur.close("pressed again")
            return
        model = MenuModel()
        for k, label, color in self.choices():
            model.add_command(label=label, command=lambda k=k: self.pick(k),
                              image=self.app.swatch(color) if self.chips else None)
        if not model.items:
            model.add_command(label="(no projects yet)", state="disabled")
        PopupMenu(self, model, min_width=self.winfo_width())

    def pick(self, key):
        self.set(key)
        if self.command:
            self.command(key)


class GroupBox(tk.Frame):
    """Etched group box with its title sitting on the line."""

    def __init__(self, master, text=""):
        super().__init__(master, bg=FACE)
        lab = tk.Label(self, text=text, bg=FACE, fg=DARK)
        lh = lab.winfo_reqheight()
        ring = RingFrame(self, "etched", bg=FACE)
        ring.pack(fill="both", expand=True, pady=(lh // 2, 0))
        lab.place(x=S(10), y=0)
        lab.lift()
        self.body = tk.Frame(ring.inner, bg=FACE)
        self.body.pack(fill="both", expand=True, padx=S(10), pady=(lh // 2 + S(6), S(8)))


class SizeGrip(tk.Canvas):
    def __init__(self, master, win):
        n = D(14)
        super().__init__(master, width=n, height=n, bg=FACE, highlightthickness=0)
        for name in ("size_nw_se" if sys.platform == "win32" else "bottom_right_corner", "sizing"):
            try:
                self.config(cursor=name)
                break
            except tk.TclError:
                pass
        self.win, self.start = win, None
        for k in (4, 8, 12):
            k = D(k)
            self.create_line(n - k, n - 1, n - 1, n - k, fill=SHADOW)
            self.create_line(n - k + 1, n - 1, n - 1, n - k + 1, fill=HILITE)
        self.bind("<ButtonPress-1>", lambda e: setattr(self, "start", (e.x_root, e.y_root, win.winfo_width(), win.winfo_height())))
        self.bind("<B1-Motion>", self._drag)

    def _drag(self, e):
        if self.start:
            x, y, w, h = self.start
            self.win.geometry(f"{max(100, w + e.x_root - x)}x{max(100, h + e.y_root - y)}")


class MenuBar(tk.Frame):
    """Menu bar with the little 3D gripper on the left. items: [(label, MenuModel)]."""

    def __init__(self, master, items):
        super().__init__(master, bg=FACE)
        grip = tk.Frame(self, bg=FACE)
        grip.pack(side="left", fill="y", padx=(S(3), S(5)), pady=S(3))
        for _ in range(2):
            bar = RingFrame(grip, "thin_raised")
            bar.inner.config(width=1, height=D(14))
            bar.pack(side="left", padx=(0, 1))
        self.labels = []
        for text, model in items:
            lb = tk.Label(self, text=text, padx=S(9), pady=S(3), bd=1, relief="flat", bg=FACE)
            lb.pack(side="left")
            lb.hot = False
            self.labels.append(lb)
            lb.bind("<Enter>", lambda e, lb=lb, m=model: self._enter(lb, m))
            lb.bind("<Leave>", lambda e, lb=lb: self._leave(lb))
            lb.bind("<Button-1>", lambda e, lb=lb, m=model: self.post(lb, m))

    def _enter(self, lb, model):
        lb.hot = True
        cur = PopupMenu.current
        if cur is not None and cur.owner in self.labels and cur.owner is not lb:
            self.post(lb, model)  # with a menu open, moving to the next title opens that one
        elif cur is None or cur.owner is not lb:
            lb.config(relief="raised")

    def _leave(self, lb):
        lb.hot = False
        cur = PopupMenu.current
        if cur is None or cur.owner is not lb:
            lb.config(relief="flat")

    def post(self, lb, model):
        cur = PopupMenu.current
        if cur is not None and cur.owner is lb:  # a second press on the same title closes its menu
            if not cur.fresh():  # ...but not the press of the tap that has just opened it by "hovering"
                cur.close("pressed again")
            return
        lb.config(relief="sunken")
        PopupMenu(lb, model, on_close=lambda lb=lb: lb.config(relief="raised" if lb.hot else "flat"))


class ColorChip(tk.Canvas):
    def __init__(self, master, color, command):
        n = D(18)
        super().__init__(master, width=n, height=n, bg=FACE, highlightthickness=0)
        self.color, self.cmd, self.selected = color, command, False
        self.bind("<Configure>", self.redraw)
        self.bind("<Button-1>", lambda e: command(color))

    def set_selected(self, on):
        self.selected = on
        self.redraw()

    def redraw(self, _e=None):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        self.create_rectangle(0, 0, w, h, fill=self.color, outline="")
        draw_rings(self, 0, 0, w, h, RINGS["sunken" if self.selected else "raised"])


def make_tree(parent, cols, height=10):
    """cols: [(id, title, width, anchor)]. The first column is the tree column so it can show a colour chip."""
    ring = RingFrame(parent, "sunken", bg=WHITE)
    tree = ttk.Treeview(ring.inner, columns=[c[0] for c in cols[1:]], height=height, selectmode="browse")
    tree.heading("#0", text=cols[0][1], anchor="w")
    tree.column("#0", width=D(cols[0][2]), anchor="w")
    for cid, title, w, anchor in cols[1:]:
        tree.heading(cid, text=title, anchor=anchor)
        tree.column(cid, width=D(w), anchor=anchor)
    sb = ttk.Scrollbar(ring.inner, orient="vertical", command=tree.yview)
    tree.config(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    tree.pack(side="left", fill="both", expand=True)
    return ring, tree


# ---------------------------------------------------------------------------
# Dialogs
# ---------------------------------------------------------------------------
class BaseDialog(simpledialog.Dialog):
    def buttonbox(self):
        DottedLine(self).pack(fill="x", padx=S(8), pady=(S(6), 0))
        box = tk.Frame(self)
        Btn(box, "OK", self.ok, chars=8, default=True, padx=10, pady=4).pack(side="left", padx=S(6), pady=S(10))
        Btn(box, "Cancel", self.cancel, chars=8, padx=10, pady=4).pack(side="left", padx=S(6), pady=S(10))
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)
        box.pack()
        style_window(self)
        add_bevel(self)


class ProjectDialog(BaseDialog):
    def __init__(self, parent, app, project=None):
        self.app, self.project = app, project
        super().__init__(parent, "Edit Project" if project else "Add Project")

    def body(self, m):
        p = self.project or {}
        self.v_name = tk.StringVar(value=p.get("name", ""))
        self.v_client = tk.StringVar(value=p.get("client", ""))
        self.v_type = tk.StringVar(value=p.get("type") or JOB_TYPES[0])
        rate = p.get("rate") or ""
        self.v_rate = tk.StringVar(value=f"{rate:g}" if rate else "")
        self.color = p.get("color") or self.app.next_color()
        self.pattern = p.get("pattern") if p.get("pattern") in PATTERN_NAMES else "solid"
        self.color2 = p.get("color2") or ""  # empty = automatic
        self.icons = {}
        pad = {"padx": S(4), "pady": S(3)}

        g = GroupBox(m, "Project")
        g.pack(fill="x")
        b = g.body
        tk.Label(b, text="Project name:").grid(row=0, column=0, sticky="e", **pad)
        first = entry_widget(b, self.v_name, 34)
        first.grid(row=0, column=1, sticky="w", **pad)
        tk.Label(b, text="Client:").grid(row=1, column=0, sticky="e", **pad)
        entry_widget(b, self.v_client, 34).grid(row=1, column=1, sticky="w", **pad)
        tk.Label(b, text="Type of job:").grid(row=2, column=0, sticky="e", **pad)
        types = tk.Frame(b)
        types.grid(row=2, column=1, sticky="w", **pad)
        for t in JOB_TYPES:
            Toggle(types, t, self.v_type, kind="radio", value=t).pack(side="left", padx=(0, S(4)))
        tk.Label(b, text="Hourly rate:").grid(row=3, column=0, sticky="e", **pad)
        rr = tk.Frame(b)
        rr.grid(row=3, column=1, sticky="w", **pad)
        entry_widget(rr, self.v_rate, 9).pack(side="left")
        tk.Label(rr, text=f"  {self.app.s['currency']} per hour (empty = not billable)").pack(side="left")
        tk.Label(b, text="Time without a rate of its own follows this rate, also time tracked earlier.", fg=SHADOW,
                 justify="left", wraplength=D(330)).grid(row=4, column=1, sticky="w", padx=S(4))

        g2 = GroupBox(m, "Colour")
        g2.pack(fill="x", pady=(S(8), 0))
        pal = tk.Frame(g2.body)
        pal.pack(side="left")
        self.chips = {}
        for i, c in enumerate(PALETTE):
            chip = ColorChip(pal, c, self.set_color)
            chip.grid(row=i // 8, column=i % 8, padx=1, pady=1)
            self.chips[c.lower()] = chip
        side = tk.Frame(g2.body)
        side.pack(side="left", padx=(S(14), 0))
        pv = RingFrame(side, "sunken", bg=WHITE)
        pv.pack()
        self.preview = tk.Label(pv.inner, width=12)
        self.preview.pack(padx=S(2), pady=S(2))
        Btn(side, "More...", self.more, chars=9).pack(pady=(S(6), 0))

        g3 = GroupBox(m, "Pattern")
        g3.pack(fill="x", pady=(S(8), 0))
        left = tk.Frame(g3.body)
        left.pack(side="left", fill="both", expand=True)
        ring, self.ptree = make_tree(left, [("pattern", "Pattern", 200, "w")], height=6)
        ring.pack(fill="both", expand=True)
        for key, label in PATTERNS:
            self.ptree.insert("", "end", iid=key, text=" " + label)
        self.ptree.bind("<<TreeviewSelect>>", self.on_pattern)
        right = tk.Frame(g3.body)
        right.pack(side="left", padx=(S(14), 0), anchor="n")
        pv2 = RingFrame(right, "sunken", bg=WHITE)
        pv2.pack()
        self.pat_preview = tk.Label(pv2.inner, bd=0, bg=WHITE)
        self.pat_preview.pack(padx=S(2), pady=S(2))
        tk.Label(right, text="Second colour:").pack(anchor="w", pady=(S(8), 0))
        row = tk.Frame(right)
        row.pack(anchor="w", pady=(S(2), 0))
        self.c2_chip = tk.Label(row, width=3, bd=1, relief="solid")
        self.c2_chip.pack(side="left", padx=(0, S(4)))
        Btn(row, "Pick...", self.pick2, chars=6).pack(side="left")
        Btn(row, "Auto", self.auto2, chars=5).pack(side="left", padx=(S(4), 0))
        self.c2_text = tk.Label(right, anchor="w", fg=SHADOW)
        self.c2_text.pack(anchor="w")
        self.set_color(self.color)
        return first

    def set_color(self, c):
        self.color = c
        for k, chip in self.chips.items():
            chip.set_selected(k == c.lower())
        self.preview.config(bg=c, text=c.upper(), fg=text_on(c))
        self.refresh_patterns()

    def set_color2(self, c):
        """c = a colour, or '' for automatic."""
        self.color2 = c or ""
        self.refresh_patterns()

    def set_pattern(self, key):
        self.pattern = key if key in PATTERN_NAMES else "solid"
        self.refresh_patterns()

    def on_pattern(self, _e=None):
        sel = self.ptree.selection()
        if sel and sel[0] != self.pattern:
            self.set_pattern(sel[0])

    def pick2(self):
        rgb, hexcol = colorchooser.askcolor(color=self.color2 or auto_accent(self.color), parent=self,
                                            title="Second colour of the pattern")
        if hexcol:
            self.set_color2(hexcol)

    def auto2(self):
        self.set_color2("")

    def refresh_patterns(self):
        """The list icons and the preview always show the pattern in the colours chosen right now."""
        if not hasattr(self, "ptree"):
            return
        for key, _label in PATTERNS:
            self.icons[key] = self.app.pattern((self.color, key, self.color2), D(40), D(12))
            self.ptree.item(key, image=self.icons[key])
        self.pv_img = self.app.pattern((self.color, self.pattern, self.color2), D(120), D(60), pat_px())
        self.pat_preview.config(image=self.pv_img)
        self.c2_chip.config(bg=self.color2 or auto_accent(self.color))
        self.c2_text.config(text="automatic" if not self.color2 else self.color2.upper())
        if self.ptree.selection() != (self.pattern,):
            self.ptree.selection_set(self.pattern)
            self.ptree.see(self.pattern)

    def more(self):
        rgb, hexcol = colorchooser.askcolor(color=self.color, parent=self, title="Project colour")
        if hexcol:
            self.set_color(hexcol)

    def validate(self):
        if not self.v_name.get().strip():
            messagebox.showwarning(APP_NAME, "Please type a project name.", parent=self)
            return False
        raw = self.v_rate.get().strip().replace(",", ".")
        if raw:
            try:
                if float(raw) < 0:
                    raise ValueError
            except ValueError:
                messagebox.showwarning(APP_NAME, "The hourly rate must be a number, for example 25 or 37.5.", parent=self)
                return False
        return True

    def apply(self):
        raw = self.v_rate.get().strip().replace(",", ".")
        self.result = {"name": self.v_name.get().strip(), "client": self.v_client.get().strip(),
                       "type": self.v_type.get(), "rate": float(raw) if raw else 0, "color": self.color,
                       "pattern": self.pattern, "color2": self.color2}


class ManualDialog(BaseDialog):
    def __init__(self, parent, app, date, entry=None):
        self.app, self.date, self.entry = app, date, entry
        super().__init__(parent, "Edit Time Entry" if entry else "Add Manual Time")

    def body(self, m):
        e = self.entry or {}
        pad = {"padx": S(4), "pady": S(3)}
        self.pid = e.get("project_id") or self.app.current_project
        self.orig = e.get("seconds", 3600)
        self.v_date = tk.StringVar(value=e.get("date") or self.date.isoformat())
        self.v_h = tk.StringVar(value=str(self.orig // 3600))
        self.v_m = tk.StringVar(value=str(self.orig % 3600 // 60))
        self.v_comment = tk.StringVar(value=e.get("comment", ""))
        self.v_rate = tk.StringVar(value="" if e.get("rate") is None else f"{e['rate']:g}")  # empty = the project's rate
        self.orig_hm = (self.v_h.get(), self.v_m.get())
        g = GroupBox(m, "Time entry")
        g.pack(fill="x")
        b = g.body
        tk.Label(b, text="Date:").grid(row=0, column=0, sticky="e", **pad)
        first = entry_widget(b, self.v_date, 13)
        first.grid(row=0, column=1, sticky="w", **pad)
        tk.Label(b, text="(YYYY-MM-DD)").grid(row=0, column=2, sticky="w")
        tk.Label(b, text="Project:").grid(row=1, column=0, sticky="e", **pad)
        self.combo = Combo(b, self.app, lambda: self.app.project_choices(include=self.pid),
                           command=self.on_project, width=30)
        self.combo.grid(row=1, column=1, columnspan=2, sticky="w", **pad)
        self.combo.set(self.pid)
        tk.Label(b, text="Time spent:").grid(row=2, column=0, sticky="e", **pad)
        t = tk.Frame(b)
        t.grid(row=2, column=1, columnspan=2, sticky="w", **pad)
        Spin(t, self.v_h, 0, 24, width=3).pack(side="left")
        tk.Label(t, text=" hours   ").pack(side="left")
        Spin(t, self.v_m, 0, 59, width=3).pack(side="left")
        tk.Label(t, text=" minutes").pack(side="left")
        tk.Label(b, text="Hourly rate:").grid(row=3, column=0, sticky="e", **pad)
        rr = tk.Frame(b)
        rr.grid(row=3, column=1, columnspan=2, sticky="w", **pad)
        entry_widget(rr, self.v_rate, 9).pack(side="left")
        self.rate_hint = tk.Label(rr, fg=SHADOW, anchor="w")
        self.rate_hint.pack(side="left", padx=(S(6), 0))
        self.update_rate_hint()
        tk.Label(b, text="Comment:").grid(row=4, column=0, sticky="e", **pad)
        entry_widget(b, self.v_comment, 36).grid(row=4, column=1, columnspan=2, sticky="w", **pad)
        return first

    def on_project(self, key):
        self.pid = key
        self.update_rate_hint()

    def update_rate_hint(self):
        rate = self.app.store.project(self.pid).get("rate") or 0
        self.rate_hint.config(text=f"empty = project rate ({self.app.money(rate)}/h)" if rate
                              else "empty = project rate (none set yet)")

    def validate(self):
        try:
            self.d = dt.date.fromisoformat(self.v_date.get().strip())
        except ValueError:
            messagebox.showwarning(APP_NAME, "Please type the date like 2026-10-30.", parent=self)
            return False
        try:
            h, mi = int(self.v_h.get() or 0), int(self.v_m.get() or 0)
            if h < 0 or mi < 0 or mi > 59 or h > 24:
                raise ValueError
        except ValueError:
            messagebox.showwarning(APP_NAME, "Hours and minutes must be whole numbers (minutes 0 to 59).", parent=self)
            return False
        self.secs = h * 3600 + mi * 60
        if (self.v_h.get(), self.v_m.get()) == self.orig_hm and self.entry:
            self.secs = self.orig  # untouched time keeps its exact seconds
        if self.secs <= 0:
            messagebox.showwarning(APP_NAME, "Please enter some time.", parent=self)
            return False
        if not self.pid:
            messagebox.showwarning(APP_NAME, "Please choose a project.", parent=self)
            return False
        raw = self.v_rate.get().strip().replace(",", ".")
        self.rate = None
        if raw:
            try:
                self.rate = float(raw)
                if self.rate < 0 or not math.isfinite(self.rate):
                    raise ValueError
            except ValueError:
                messagebox.showwarning(APP_NAME, "The hourly rate must be a number, for example 25 or 37.5.\n"
                                       "Leave it empty to use the rate of the project.", parent=self)
                return False
        return True

    def apply(self):
        self.result = {"date": self.d, "project_id": self.pid, "seconds": self.secs,
                       "comment": self.v_comment.get().strip(), "rate": self.rate}


class SettingsDialog(BaseDialog):
    GROUPS = [("General", [("Currency symbol", "currency", "str", 6),
                           ("Text size (restart to apply)", "font_size", "int", 6),
                           ("Interface size in percent (restart to apply)", "ui_scale", "int", 6)]),
              ("Calendar", [("Daily goal in hours (a full day cell)", "daily_goal_hours", "float", 6)]),
              ("Pomodoro", [("Focus time (minutes)", "work_min", "int", 6),
                            ("Short break (minutes)", "short_break_min", "int", 6),
                            ("Long break (minutes)", "long_break_min", "int", 6),
                            ("Long break after how many pomodoros", "long_every", "int", 6)]),
              ("Backup", [("Backup folder (empty = in Documents)", "backup_dir", "str", 30)])]
    LIMITS = SETTING_LIMITS

    def __init__(self, parent, app):
        self.app = app
        super().__init__(parent, "Settings")

    def body(self, m):
        s = self.app.s
        pad = {"padx": S(4), "pady": S(2)}
        self.vars = {}
        first = None
        extras = {"General": [("Play sounds", "v_sound", "sound"),
                              ("Show a shadow around the window (Windows)", "v_shadow", "window_shadow")],
                  "Calendar": [("Weeks start on Monday (untick for Sunday)", "v_mon", "week_starts_monday")],
                  "Pomodoro": [("Keep the timer running during breaks (they count as work time)", "v_break", "break_counts"),
                               ("Start the next pomodoro automatically after a break", "v_auto", "auto_start_next")],
                  "Backup": [("Keep safety copies of my data automatically", "v_backup", "backup_enabled")]}
        for gi, (title, fields) in enumerate(self.GROUPS):
            g = GroupBox(m, title)
            g.pack(fill="x", pady=(0 if gi == 0 else S(8), 0))
            for i, (label, key, kind, w) in enumerate(fields):
                tk.Label(g.body, text=label + ":").grid(row=i, column=0, sticky="e", **pad)
                v = tk.StringVar(value=f"{s[key]:g}" if kind == "float" else str(s[key]))
                self.vars[key] = (v, kind, label)
                e = entry_widget(g.body, v, w)
                e.grid(row=i, column=1, sticky="w", **pad)
                if key == "backup_dir":
                    Btn(g.body, "Browse...", self.browse, chars=8).grid(row=i, column=2, sticky="w", padx=S(4))
                first = first or e
            for j, (text, attr, key) in enumerate(extras[title]):
                setattr(self, attr, tk.BooleanVar(value=s[key]))
                Toggle(g.body, text, getattr(self, attr)).grid(row=len(fields) + j, column=0, columnspan=2, sticky="w")
        return first

    def validate(self):
        out = {}
        for key, (v, kind, label) in self.vars.items():
            raw = v.get().strip()
            try:
                val = raw if kind == "str" else (int(raw) if kind == "int" else float(raw.replace(",", ".")))
            except ValueError:
                messagebox.showwarning(APP_NAME, f'"{label}" needs a number.', parent=self)
                return False
            if key in self.LIMITS:
                lo, hi = self.LIMITS[key]
                if not lo <= val <= hi:
                    messagebox.showwarning(APP_NAME, f'"{label}" must be between {lo:g} and {hi:g}.', parent=self)
                    return False
            if key == "backup_dir" and val:  # a folder we cannot write to would make every backup fail
                try:
                    folder = Path(val).expanduser()
                    folder.mkdir(parents=True, exist_ok=True)
                    probe = folder / ".write_test"
                    probe.write_text("ok")
                    probe.unlink()
                except OSError as err:
                    messagebox.showwarning(APP_NAME, f"That backup folder cannot be used:\n{err}", parent=self)
                    return False
            out[key] = val
        self.parsed = out
        return True

    def browse(self):
        v = self.vars["backup_dir"][0]
        path = filedialog.askdirectory(parent=self, initialdir=v.get() or str(documents_folder()),
                                       title="Choose the backup folder")
        if path:
            v.set(path)

    def apply(self):
        self.result = dict(self.parsed, week_starts_monday=self.v_mon.get(), auto_start_next=self.v_auto.get(),
                           break_counts=self.v_break.get(), sound=self.v_sound.get(), window_shadow=self.v_shadow.get(),
                           backup_enabled=self.v_backup.get())


class ToolWindow(tk.Toplevel):
    """Base for the non-modal windows (day log, summaries, project list)."""

    def __init__(self, app, title, w, h):
        super().__init__(app.root)
        self.app = app
        self.title(title)
        self.transient(app.root)
        self.minsize(D(400), D(240))
        self.dims = (D(w), D(h))

    def finish(self):
        place_window(self, self.app.root, *self.dims)
        style_window(self)
        add_bevel(self)

    def buttons(self, items, left=None):
        bar = tk.Frame(self)
        bar.pack(side="bottom", fill="x", padx=S(10), pady=(0, S(10)))
        DottedLine(self).pack(side="bottom", fill="x", padx=S(10), pady=(S(4), S(8)))
        if left is not None:
            left.pack(in_=bar, side="left")
            tk.Misc.tkraise(left)  # it was created before the bar, so it would be hidden behind it
        self.btns = {}
        for text, cmd, *opt in reversed(items):
            self.btns[text] = Btn(bar, text, cmd, chars=11, state=opt[0] if opt else "normal")
            self.btns[text].pack(side="right", padx=(S(5), 0))
        return bar


class DayLog(ToolWindow):
    """All entries of one day. Add, edit and delete from here."""

    def __init__(self, app, date):
        super().__init__(app, date.strftime("%A, %d %B %Y"), 820, 360)
        self.date = date
        self.total = tk.Label(self, anchor="w")
        self.buttons([("Add...", self.add), ("Edit...", self.edit), ("Delete", self.delete), ("Close", self.destroy)],
                     left=self.total)
        ring, self.tree = make_tree(self, [("project", "Project", 190, "w"), ("time", "Started", 62, "center"),
                                           ("dur", "Time", 70, "e"), ("rate", "Rate", 120, "e"),
                                           ("amount", "Amount", 80, "e"), ("comment", "Comment", 200, "w")], height=9)
        ring.pack(fill="both", expand=True, padx=S(10), pady=(S(10), S(4)))
        self.tree.bind("<Double-1>", lambda e: self.edit())
        self.reload()
        self.finish()

    def reload(self):
        self.tree.delete(*self.tree.get_children())
        secs = amt = 0
        for e in self.app.store.by_date.get(self.date.isoformat(), []):
            p = self.app.store.project(e["project_id"])
            rate = self.app.store.rate_of(e)
            own = isinstance(e.get("rate"), (int, float))  # an entry can have a rate of its own
            money = e["seconds"] / 3600.0 * rate
            secs, amt = secs + e["seconds"], amt + money
            self.tree.insert("", "end", iid=str(e["id"]), text=" " + p["name"], image=self.app.swatch(look_of(p)),
                             values=(e.get("start") or "manual",
                                     fmt_hm(e["seconds"]) if e["seconds"] >= 60 else f"{e['seconds']}s",
                                     (f"{self.app.money(rate)}/h" if rate else "-") + (" (own)" if own else ""),
                                     self.app.money(money) if money else "-", e.get("comment", "")))
        self.total.config(text=f"Total: {fmt_hm(secs)}" + (f"   {self.app.money(amt)}" if amt else ""))

    def selected(self):
        sel = self.tree.selection()
        if not sel:
            return None
        return next((e for e in self.app.store.data["entries"] if e["id"] == int(sel[0])), None)

    def add(self):
        self.app.manual_add(self.date, parent=self)
        self.reload()

    def edit(self):
        e = self.selected()
        if not e:
            return
        res = ManualDialog(self, self.app, self.date, e).result
        if res:
            self.app.store.update_entry(e["id"], **res)
            self.app.data_changed()
            self.reload()

    def delete(self):
        e = self.selected()
        if e and messagebox.askyesno(APP_NAME, "Delete the selected entry?", parent=self):
            self.app.store.backups.snapshot("before-delete", self.app.store.dump(), min_gap=600)
            self.app.store.delete_entry(e["id"])
            self.app.data_changed()
            self.reload()


class ProjectsWindow(ToolWindow):
    """Every project in one list: add, edit, archive or restore, delete."""

    def __init__(self, app):
        super().__init__(app, "Manage Projects", 860, 380)
        self.buttons([("Add...", self.add), ("Edit...", self.edit), ("Summary...", self.summary),
                      ("Payments...", self.payments), ("Archive / Restore", self.archive),
                      ("Delete", self.delete), ("Close", self.destroy)])
        ring, self.tree = make_tree(self, [("project", "Project", 200, "w"), ("client", "Client", 130, "w"),
                                           ("type", "Type", 70, "w"), ("rate", "Rate", 70, "e"),
                                           ("tracked", "Tracked", 80, "e"), ("status", "Status", 70, "w")], height=10)
        ring.pack(fill="both", expand=True, padx=S(10), pady=(S(10), S(4)))
        self.tree.bind("<Double-1>", lambda e: self.edit())
        self.reload()
        self.finish()

    def reload(self, keep=None):
        self.tree.delete(*self.tree.get_children())
        for p in self.app.store.data["projects"]:
            secs = self.app.store.proj_totals.get(p["id"], (0, 0.0))[0]
            rate = f"{self.app.money(p['rate'])}/h" if p.get("rate") else "n/a"
            self.tree.insert("", "end", iid=str(p["id"]), text=" " + p["name"], image=self.app.swatch(look_of(p)),
                             values=(p.get("client") or "-", p.get("type") or "-", rate, fmt_hm(secs),
                                     "archived" if p.get("archived") else "active"))
        if keep and self.tree.exists(str(keep)):
            self.tree.selection_set(str(keep))

    def selected(self):
        sel = self.tree.selection()
        return self.app.store.pmap.get(int(sel[0])) if sel else None

    def add(self):
        self.app.add_project()
        self.reload()

    def edit(self):
        p = self.selected()
        if p:
            self.app.edit_project(p)
            self.reload(p["id"])

    def summary(self):
        p = self.selected()
        if p:
            self.app.project_summary(p["id"])

    def payments(self):
        p = self.selected()
        if p:
            self.app.open_payments(p["id"])

    def archive(self):
        p = self.selected()
        if not p:
            return
        if p.get("archived"):
            self.app.restore_project(p)
        else:
            self.app.archive_project(p, ask=False)
        self.reload(p["id"])

    def delete(self):
        p = self.selected()
        if p:
            self.app.delete_project(p["id"], parent=self)
            self.reload()


class ExtraItemDialog(BaseDialog):
    """One extra line for a report: a description, maybe a quantity with its unit, maybe an amount."""

    def __init__(self, parent, app, item=None, first=False):
        self.app, self.item, self.first = app, item, first
        super().__init__(parent, "Edit extra item" if item else "Extra item")

    def body(self, m):
        x = self.item or ({"text": "AI tokens used", "unit": "tokens"} if self.first else {})
        self.v_text = tk.StringVar(value=x.get("text", ""))
        self.v_qty = tk.StringVar(value=plain_number(x.get("qty")))
        self.v_unit = tk.StringVar(value=x.get("unit", ""))
        self.v_amount = tk.StringVar(value=plain_number(x.get("amount")))
        pad = {"padx": S(4), "pady": S(3)}
        tk.Label(m, text="Description:").grid(row=0, column=0, sticky="e", **pad)
        first = entry_widget(m, self.v_text, 38)
        first.grid(row=0, column=1, columnspan=3, sticky="w", **pad)
        tk.Label(m, text="Quantity:").grid(row=1, column=0, sticky="e", **pad)
        entry_widget(m, self.v_qty, 14).grid(row=1, column=1, sticky="w", **pad)
        tk.Label(m, text="Unit:").grid(row=1, column=2, sticky="e", **pad)
        entry_widget(m, self.v_unit, 10).grid(row=1, column=3, sticky="w", **pad)
        tk.Label(m, text="Amount:").grid(row=2, column=0, sticky="e", **pad)
        entry_widget(m, self.v_amount, 14).grid(row=2, column=1, sticky="w", **pad)
        tk.Label(m, text=f"{self.app.s['currency']} (negative = discount)", fg=SHADOW).grid(
            row=2, column=2, columnspan=2, sticky="w", **pad)
        tk.Label(m, text="Quantity can be typed as 2400000, 2,400,000 or 2.4M. Quantity and amount are both optional.",
                 fg=SHADOW, justify="left", wraplength=D(380)).grid(row=3, column=0, columnspan=4, sticky="w", **pad)
        return first

    def validate(self):
        text = self.v_text.get().strip()
        if not text:
            messagebox.showwarning(APP_NAME, "Please type a description.", parent=self)
            return False
        qty = amount = None
        try:
            if self.v_qty.get().strip():
                qty = parse_number(self.v_qty.get(), "qty")
        except ValueError:
            messagebox.showwarning(APP_NAME, "The quantity must be a positive number, for example 2400000, "
                                   "2,400,000 or 2.4M.", parent=self)
            return False
        try:
            if self.v_amount.get().strip():
                amount = parse_number(self.v_amount.get(), "amount")
        except ValueError:
            messagebox.showwarning(APP_NAME, "The amount must be a number, for example 18.40 (or -5 for a discount).\n"
                                   "Leave it empty if there is no price.", parent=self)
            return False
        self.picked = {"text": text[:120], "qty": qty, "unit": self.v_unit.get().strip()[:24], "amount": amount}
        return True

    def apply(self):
        self.result = self.picked


class PaymentDialog(BaseDialog):
    """One payment received in advance: the date, the amount, who it is for and a note if you like."""

    def __init__(self, parent, app, pid, payment=None):
        self.app, self.pid, self.payment = app, pid, payment
        self.group = app.store.group_of(pid)
        self.client = (app.store.project(pid).get("client") or "").strip()
        super().__init__(parent, "Edit payment" if payment else "Add payment")

    def scope_choices(self):
        out = [("all", f"All projects of {self.client}", SHADOW)] if self.client else []
        return out + [(q["id"], q["name"], look_of(q)) for q in self.group]

    def body(self, m):
        x = self.payment or {}
        pad = {"padx": S(4), "pady": S(3)}
        self.v_date = tk.StringVar(value=x.get("date") or dt.date.today().isoformat())
        self.v_amount = tk.StringVar(value=plain_number(x.get("amount")))
        self.v_note = tk.StringVar(value=x.get("note", ""))
        tk.Label(m, text="Date:").grid(row=0, column=0, sticky="e", **pad)
        entry_widget(m, self.v_date, 13).grid(row=0, column=1, sticky="w", **pad)
        tk.Label(m, text="(YYYY-MM-DD)", fg=SHADOW).grid(row=0, column=2, sticky="w", **pad)
        tk.Label(m, text="Amount:").grid(row=1, column=0, sticky="e", **pad)
        first = entry_widget(m, self.v_amount, 13)
        first.grid(row=1, column=1, sticky="w", **pad)
        tk.Label(m, text=f"{self.app.s['currency']}  (negative = money paid back)", fg=SHADOW).grid(
            row=1, column=2, sticky="w", **pad)
        tk.Label(m, text="Paid for:").grid(row=2, column=0, sticky="e", **pad)
        if x:  # editing: keep what it was for (the client when it was for all projects)
            self.scope = "all" if x.get("project_id") is None else x["project_id"]
        else:
            self.scope = "all" if self.client else self.pid
        if self.scope == "all" and not self.client:
            self.scope = self.pid
        self.combo = Combo(m, self.app, self.scope_choices, command=self.on_scope, width=30)
        self.combo.grid(row=2, column=1, columnspan=3, sticky="w", **pad)
        self.combo.set(self.scope)
        self.hint = tk.Label(m, fg=SHADOW, anchor="w", justify="left")
        self.hint.grid(row=3, column=1, columnspan=3, sticky="w", **pad)
        tk.Label(m, text="Note:").grid(row=4, column=0, sticky="e", **pad)
        entry_widget(m, self.v_note, 36).grid(row=4, column=1, columnspan=3, sticky="w", **pad)
        self.v_amount.trace_add("write", lambda *_: self.update_hint())
        self.update_hint()
        return first

    def on_scope(self, key):
        self.scope = key
        self.update_hint()

    def rate_info(self):
        """(rate, which project it belongs to) used for the hours hint."""
        pid = self.pid if self.scope == "all" else self.scope
        return self.app.store.project(pid).get("rate") or 0, self.app.store.project(pid)["name"]

    def update_hint(self):
        text = ""
        rate, name = self.rate_info()
        try:
            a = parse_number(self.v_amount.get())
            if rate > 0 and a > 0:
                text = f"At the rate of {name} ({self.app.money(rate)}/h) that is about {fmt_hm(a / rate * 3600)} of work."
        except ValueError:
            pass
        if not text and not rate:
            text = f"{name} has no hourly rate yet, so hours cannot be counted."
        self.hint.config(text=text)

    def validate(self):
        try:
            self.d = dt.date.fromisoformat(self.v_date.get().strip())
        except ValueError:
            messagebox.showwarning(APP_NAME, "Please type the date like 2026-10-30.", parent=self)
            return False
        try:
            self.amount = round(parse_number(self.v_amount.get()), 2)
            if self.amount == 0:
                raise ValueError
        except ValueError:
            messagebox.showwarning(APP_NAME, "The amount must be a number other than zero, for example 500 or 1,250.50.",
                                   parent=self)
            return False
        return True

    def apply(self):
        for_all = self.scope == "all"
        self.result = {"date": self.d, "amount": self.amount, "note": self.v_note.get().strip()[:120],
                       "project_id": None if for_all else self.scope, "client": self.client if for_all else ""}


class PaymentsWindow(ToolWindow):
    """Money received in advance, and how many hours of work it pays for. For a project that has a client this is
    the whole client (money can be for one project or for all of them); without a client it is just the project."""

    def __init__(self, app, pid):
        super().__init__(app, "Payments", 720, 640)
        self.pid, self.pos = pid, None
        self.buttons([("Add...", self.add), ("Edit...", self.edit), ("Delete", self.delete), ("Close", self.destroy)])
        self.status = tk.Label(self, anchor="w", justify="left")
        self.status.pack(side="bottom", fill="x", padx=S(10), pady=(0, S(6)))
        barring = RingFrame(self, "sunken", bg=WHITE)
        barring.pack(side="bottom", fill="x", padx=S(10), pady=(0, S(6)))
        self.bar = tk.Canvas(barring.inner, width=10, height=D(18), highlightthickness=0, bg=WHITE)
        self.bar.pack(fill="x")
        self.bar.bind("<Configure>", lambda e: self.draw_bar())
        self.by_project = None
        if self.is_client():
            pring, self.ptree = make_tree(self, [("project", "Project", 230, "w"), ("worked", "Worked", 90, "e"),
                                                 ("paid", "Paid for", 90, "e"), ("open", "Not paid yet", 100, "e"),
                                                 ("owed", "Still to pay", 110, "e")], height=4)
            pring.pack(side="bottom", fill="x", padx=S(10), pady=(0, S(6)))
            tk.Label(self, text="Hours paid for, project by project", anchor="w", font=FNT["bold"]).pack(
                side="bottom", fill="x", padx=S(10), pady=(S(2), S(2)))
        head = tk.Frame(self)
        head.pack(side="top", fill="x", padx=S(10), pady=(S(10), 0))
        self.chip = tk.Label(head)
        self.chip.pack(side="left", padx=(0, S(6)))
        self.heading = tk.Label(head, font=FNT["btn"], anchor="w")
        self.heading.pack(side="left")
        self.info = tk.Label(self, anchor="w", justify="left")
        self.info.pack(side="top", fill="x", padx=S(10))
        ring, self.tree = make_tree(self, [("date", "Date", 110, "w"), ("applies", "Paid for", 170, "w"),
                                           ("note", "Note", 250, "w"), ("amount", "Amount", 110, "e")], height=7)
        ring.pack(fill="both", expand=True, padx=S(10), pady=S(8))
        self.tree.bind("<Double-1>", lambda e: self.edit())
        self.refresh()
        self.finish()

    def is_client(self):
        p = self.app.store.pmap.get(self.pid)
        return bool(p and client_key(p["client"]))

    def scope_key(self):
        p = self.app.store.pmap.get(self.pid)
        return ("client", client_key(p["client"])) if self.is_client() else ("project", self.pid)

    def refresh(self, keep=None):
        app = self.app
        p = app.store.project(self.pid)
        client = self.is_client()
        self.pos = pos = build_pay(app, self.pid, whole=True)
        names = {q["id"]: q["name"] for q in pos["group"]}
        self.tree.delete(*self.tree.get_children())
        for x in pos["payments"]:
            applies = ("All projects" if x["project_id"] is None else names.get(x["project_id"], "(removed project)"))
            self.tree.insert("", "end", iid=str(x["id"]), text=" " + dt.date.fromisoformat(x["date"]).strftime("%d %b %Y"),
                             values=(applies, x["note"], money_signed(x["amount"], app.s["currency"])))
        if keep and self.tree.exists(str(keep)):
            self.tree.selection_set(str(keep))
        if client:
            self.title(f"Payments - {p['client']}")
            self.chip.config(image="")
            self.heading.config(text=p["client"])
            listed = ", ".join(q["name"] for q in pos["group"])
            self.info.config(text=f"{len(pos['group'])} project{'s' if len(pos['group']) != 1 else ''}: {listed}", wraplength=D(660), justify="left")
            self.ptree.delete(*self.ptree.get_children())
            for r in pos["rows"]:
                self.ptree.insert("", "end", text=" " + r["name"], image=app.swatch(r["look"]),
                                  values=(fmt_hm(r["billable"]) if r["billable"] else "-",
                                          fmt_hm(r["paid_s"]) if r["billable"] else "-",
                                          fmt_hm(r["unpaid_s"]) if r["unpaid_s"] >= 30 else "-",
                                          app.money(r["owed"]) if r["owed"] >= PAY_EPS else "-"))
        else:
            self.title(f"Payments - {p['name']}")
            self.chip.config(image=app.swatch(look_of(p)))
            self.heading.config(text=p["name"])
            rate = app.money(p["rate"]) + "/h" if p.get("rate") else "none set"
            self.info.config(text=f"This project has no client, so these payments are for this project only.     "
                                  f"Hourly rate: {rate}")
        n = len(pos["payments"])
        if n:
            lines = [f"Paid so far: {app.money(pos['received'])}  ({n} payment{'s' if n != 1 else ''})"]
        else:
            lines = ["No payments yet. Press Add... when a client pays you in advance."]
        if pos["billable"]:
            lines.append(f"Hours paid for: {fmt_hm(pos['paid_s'])} of {fmt_hm(pos['billable'])} worked"
                         + (" (all projects of this client)" if client and len(pos["group"]) > 1 else ""))
        if n or pos["billable"]:
            lines.append(pay_status(pos, app.money))
        self.status.config(text="\n".join(lines), font=FNT["bold"] if n else FNT["ui"])
        self.draw_bar()
        for name in ("Edit...", "Delete"):
            self.btns[name].set(state="normal" if n else "disabled")

    def draw_bar(self):
        """A Windows 98 progress bar: how much of the worked time is paid for."""
        c, pos = self.bar, self.pos
        c.delete("all")
        if not pos:
            return
        w, h = c.winfo_width(), c.winfo_height()
        if pos["billable"]:
            frac = 1.0 if pos["unpaid_s"] <= 0 else pos["paid_s"] / pos["billable"]
        else:
            frac = 1.0 if pos["credit"] > 0 else 0.0
        c.create_text(w - D(6), h / 2, text=f"{frac * 100:.0f}% paid for", anchor="e", fill=SHADOW)
        step = D(10)
        blocks = int((w - D(12) - D(80)) // step)  # the percentage text sits at the right
        for i in range(max(0, min(blocks, int(round(blocks * frac))))):
            x = D(3) + i * step
            c.create_rectangle(x, D(3), x + step - D(2), h - D(3), fill=NAVY, outline=NAVY)

    def selected(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def changed(self, keep=None):
        self.refresh(keep)
        self.app.payments_changed(skip=self)

    def add(self):
        res = PaymentDialog(self, self.app, self.pid).result
        if res:
            x = self.app.store.add_payment(res["project_id"], res["date"], res["amount"], res["note"], res["client"])
            self.changed(x["id"])

    def edit(self):
        xid = self.selected()
        x = next((x for x in self.app.store.data["payments"] if x["id"] == xid), None)
        if not x:
            return
        res = PaymentDialog(self, self.app, self.pid, x).result
        if res:
            self.app.store.update_payment(xid, res["date"], res["amount"], res["note"], res["project_id"], res["client"])
            self.changed(xid)

    def delete(self):
        xid = self.selected()
        x = next((x for x in self.app.store.data["payments"] if x["id"] == xid), None)
        if not x:
            return
        what = f"{money_signed(x['amount'], self.app.s['currency'])} from {dt.date.fromisoformat(x['date']):%d %b %Y}"
        if messagebox.askyesno(APP_NAME, f"Delete the payment of {what}?", parent=self):
            self.app.store.backups.snapshot("before-delete", self.app.store.dump(), min_gap=600)
            self.app.store.delete_payment(xid)
            self.changed()


class ReportOptionsDialog(BaseDialog):
    """Asked before a PDF or Markdown report is made: which parts go in, and any extra items to add."""

    def __init__(self, parent, app, sm):
        self.app, self.sm = app, sm
        super().__init__(parent, "What to include in the report")

    def body(self, m):
        saved = report_options(self.app.s.get("report"))
        self.vars = {}
        g = GroupBox(m, "Parts of the report")
        g.pack(fill="x")
        self.section_keys = [k for k, _ in REPORT_SECTIONS[self.sm["kind"]]]
        for key, label in REPORT_SECTIONS[self.sm["kind"]]:
            self.vars[key] = tk.BooleanVar(value=saved[key])
            Toggle(g.body, label, self.vars[key]).pack(anchor="w", pady=S(1))
        row = tk.Frame(g.body)
        row.pack(anchor="w", pady=(S(6), 0))
        Btn(row, "Select all", lambda: self.set_all(True), chars=9).pack(side="left")
        Btn(row, "Clear all", lambda: self.set_all(False), chars=9).pack(side="left", padx=S(6))
        d = GroupBox(m, "Details")
        d.pack(fill="x", pady=(S(8), 0))
        for key, label in REPORT_DETAILS:
            self.vars[key] = tk.BooleanVar(value=saved[key])
            Toggle(d.body, label, self.vars[key]).pack(anchor="w", pady=S(1))
        e = GroupBox(m, "Extra items (for example AI tokens used and what they cost)")
        e.pack(fill="x", pady=(S(8), 0))
        self.extras = self.app.store.get_extras(self.sm.get("extras_key", ""))
        ring, self.etree = make_tree(e.body, [("text", "Description", 290, "w"), ("qty", "Quantity", 120, "e"),
                                              ("amount", "Amount", 90, "e")], height=4)
        ring.pack(fill="x")
        self.etree.bind("<Double-1>", lambda ev: self.edit_extra())
        row = tk.Frame(e.body)
        row.pack(anchor="w", pady=(S(6), 0))
        Btn(row, "Add...", self.add_extra, chars=8).pack(side="left")
        Btn(row, "Edit...", self.edit_extra, chars=8).pack(side="left", padx=S(6))
        Btn(row, "Delete", self.delete_extra, chars=8).pack(side="left")
        self.fill_extras()
        tk.Label(m, text="Your choices and extra items are remembered for this report.", fg=SHADOW).pack(
            anchor="w", pady=(S(8), 0))
        return None

    def extra_cells(self, x):
        qty = "" if x["qty"] is None else fmt_qty(x["qty"]) + (" " + x["unit"] if x["unit"] else "")
        amount = "-" if x["amount"] is None else money_signed(x["amount"], self.app.s["currency"])
        return qty, amount

    def fill_extras(self, select=None):
        self.etree.delete(*self.etree.get_children())
        for i, x in enumerate(self.extras):
            self.etree.insert("", "end", iid=str(i), text=" " + x["text"], values=self.extra_cells(x))
        if select is not None and 0 <= select < len(self.extras):
            self.etree.selection_set(str(select))

    def selected_extra(self):
        sel = self.etree.selection()
        return int(sel[0]) if sel else None

    def add_extra(self):
        if len(self.extras) >= 50:
            messagebox.showwarning(APP_NAME, "A report can have up to 50 extra items.", parent=self)
            return
        res = ExtraItemDialog(self, self.app, None, first=not self.extras).result
        if res:
            self.extras.append(res)
            self.fill_extras(len(self.extras) - 1)

    def edit_extra(self):
        i = self.selected_extra()
        if i is None:
            return
        res = ExtraItemDialog(self, self.app, self.extras[i]).result
        if res:
            self.extras[i] = res
            self.fill_extras(i)

    def delete_extra(self):
        i = self.selected_extra()
        if i is None:
            return
        del self.extras[i]
        self.fill_extras(min(i, len(self.extras) - 1) if self.extras else None)

    def set_all(self, value):
        for k in self.section_keys:
            self.vars[k].set(value)

    def validate(self):
        if not any(self.vars[k].get() for k in self.section_keys):
            messagebox.showwarning(APP_NAME, "Tick at least one part of the report.", parent=self)
            return False
        return True

    def apply(self):
        self.result = {k: v.get() for k, v in self.vars.items()}


class ReportWindow(ToolWindow):
    """A summary window that can write its report as PDF or Markdown, with the parts you choose."""

    def _save(self, ext, label, writer):
        dlg = ReportOptionsDialog(self, self.app, self.sm)
        opts = dlg.result
        if opts is None:
            return
        self.app.s["report"].update(opts)  # remembered for next time
        self.app.store.set_extras(self.sm.get("extras_key"), dlg.extras)  # (this also saves)
        report = dict(self.sm, extras=dlg.extras)
        path = filedialog.asksaveasfilename(parent=self, defaultextension=ext, filetypes=[(label, "*" + ext)],
                                            initialfile=f"ChaChing_{self.sm['slug']}{ext}")
        if not path:
            return
        try:
            writer(path, report, report_options(self.app.s["report"]))
        except OSError as err:
            messagebox.showerror(APP_NAME, f"Could not save the file:\n{err}", parent=self)
            return
        if messagebox.askyesno(APP_NAME, f"Saved:\n{path}\n\nOpen it now?", parent=self):
            open_path(path)

    def save_pdf(self):
        self._save(".pdf", "PDF document", write_pdf)

    def save_md(self):
        self._save(".md", "Markdown document", write_markdown)


class SummaryWindow(ReportWindow):
    def __init__(self, app, d1, d2, title, period, slug):
        super().__init__(app, f"{title} - {APP_NAME}", 720, 480)
        self.sm = sm = build_summary(app, d1, d2, title, period, slug)
        money = app.money
        state = "normal" if sm["rows"] else "disabled"
        self.buttons([("Save as PDF...", self.save_pdf, state), ("Save as Markdown...", self.save_md, state),
                      ("Close", self.destroy)])
        tot = tk.Frame(self)
        tot.pack(side="bottom", fill="x", padx=S(10), pady=(0, S(4)))
        tk.Label(tot, anchor="w", font=FNT["bold"],
                 text=f"Total: {fmt_hm(sm['total_seconds'])}     Earned: {money(sm['total_amount'])}").pack(fill="x")
        barring = RingFrame(self, "sunken", bg=WHITE)
        barring.pack(side="bottom", fill="x", padx=S(10), pady=(0, S(6)))
        self.bar = tk.Canvas(barring.inner, width=10, height=D(16), highlightthickness=0, bg=WHITE)
        self.bar.pack(fill="x")
        self.bar.bind("<Configure>", self.draw_bar)
        head = tk.Frame(self)
        head.pack(side="top", fill="x", padx=S(10), pady=(S(10), 0))
        tk.Label(head, text=title, font=FNT["btn"], anchor="w").pack(fill="x")
        tk.Label(head, text=period, anchor="w").pack(fill="x")
        ring, tree = make_tree(self, [("project", "Project", 200, "w"), ("client", "Client", 120, "w"),
                                      ("type", "Type", 70, "w"), ("time", "Time", 80, "e"),
                                      ("rate", "Rate", 80, "e"), ("amount", "Amount", 90, "e")], height=9)
        ring.pack(fill="both", expand=True, padx=S(10), pady=S(8))
        for r in sm["rows"]:
            tree.insert("", "end", text=" " + r["name"], image=app.swatch(r["look"]),
                        values=(r["client"], r["type"], fmt_hm(r["seconds"]), r["rate"],
                                money(r["amount"]) if r["amount"] else "-"))
        self.finish()

    def draw_bar(self, _e=None):
        c, total = self.bar, self.sm["total_seconds"]
        c.delete("all")
        if not total:
            return
        w, h, x = c.winfo_width(), c.winfo_height(), 0.0
        self.bar_imgs = []  # pictures must stay referenced while they are shown
        for r in self.sm["rows"]:
            wd = w * r["seconds"] / total
            c.create_rectangle(x, 0, x + wd, h, fill=r["color"], outline=DARK)
            x0, x1 = int(round(x)), int(round(x + wd))
            if r["look"][1] != "solid" and x1 - x0 > 2 and h > 2:
                img = self.app.pattern(r["look"], x1 - x0 - 1, h - 2, pat_px())
                self.bar_imgs.append(img)
                c.create_image(x0 + 1, 1, image=img, anchor="nw")
                c.create_rectangle(x, 0, x + wd, h, outline=DARK)
            if wd > D(34):
                c.create_text(x + wd / 2, h / 2, text=f"{r['seconds'] * 100 / total:.0f}%", fill=text_on(look_average(r["look"])))
            x += wd


class ProjectSummaryWindow(ReportWindow):
    """Everything about one project: totals, time per month and some facts. Dates can narrow it down."""

    def __init__(self, app, pid):
        p = app.store.project(pid)
        super().__init__(app, f"Project Summary - {p['name']}", 720, 600)
        self.pid, self.sm = pid, None
        self.buttons([("Payments...", self.payments), ("Save as PDF...", self.save_pdf),
                      ("Save as Markdown...", self.save_md), ("Close", self.destroy)])
        self.pay_label = tk.Label(self, anchor="w", justify="left")
        self.pay_label.pack(side="bottom", fill="x", padx=S(10), pady=(0, S(4)))
        self.total_label = tk.Label(self, anchor="w", font=FNT["bold"])
        self.total_label.pack(side="bottom", fill="x", padx=S(10), pady=(0, S(4)))
        self.facts_label = tk.Label(self, anchor="w", justify="left")
        self.facts_label.pack(side="bottom", fill="x", padx=S(10), pady=(0, S(4)))
        head = tk.Frame(self)
        head.pack(side="top", fill="x", padx=S(10), pady=(S(10), 0))
        tk.Label(head, image=app.swatch(look_of(p))).pack(side="left", padx=(0, S(6)))
        tk.Label(head, text=p["name"], font=FNT["btn"], anchor="w").pack(side="left")
        self.info_label = tk.Label(self, anchor="w", justify="left")
        self.info_label.pack(side="top", fill="x", padx=S(10))
        rng = tk.Frame(self)
        rng.pack(side="top", fill="x", padx=S(10), pady=(S(8), 0))
        self.v_from, self.v_to = tk.StringVar(), tk.StringVar()
        tk.Label(rng, text="From:").pack(side="left")
        entry_widget(rng, self.v_from, 11).pack(side="left", padx=(S(4), S(8)))
        tk.Label(rng, text="to:").pack(side="left")
        entry_widget(rng, self.v_to, 11).pack(side="left", padx=(S(4), S(8)))
        Btn(rng, "Show", self.apply_range, chars=6).pack(side="left")
        Btn(rng, "All time", self.all_time, chars=8).pack(side="left", padx=S(6))
        tk.Label(rng, text="YYYY-MM-DD, empty = no limit", fg=SHADOW).pack(side="left", padx=S(6))
        ring, self.tree = make_tree(self, [("month", "Month", 190, "w"), ("days", "Days worked", 90, "e"),
                                           ("time", "Time", 90, "e"), ("amount", "Amount", 110, "e")], height=9)
        ring.pack(fill="both", expand=True, padx=S(10), pady=S(8))
        self.refresh()
        self.finish()

    def read_range(self):
        out = []
        for var in (self.v_from, self.v_to):
            raw = var.get().strip()
            out.append(dt.date.fromisoformat(raw) if raw else None)
        if out[0] and out[1] and out[0] > out[1]:
            raise ValueError("the first date is after the second")
        return out

    def apply_range(self):
        try:
            self.read_range()
        except ValueError as err:
            messagebox.showwarning(APP_NAME, f"Please type dates like 2026-10-30 ({err}).", parent=self)
            return
        self.refresh()

    def payments(self):
        self.app.open_payments(self.pid)

    def all_time(self):
        self.v_from.set("")
        self.v_to.set("")
        self.refresh()

    def refresh(self):
        d1, d2 = self.read_range()
        app, sm = self.app, build_project_summary(self.app, self.pid, d1, d2)
        self.sm = sm
        color = look_of(app.store.project(self.pid))
        self.tree.delete(*self.tree.get_children())
        for r in sm["months"]:
            self.tree.insert("", "end", text=" " + r["label"], image=app.swatch(color),
                             values=(r["days"], fmt_hm(r["seconds"]), app.money(r["amount"]) if r["amount"] else "-"))
        self.info_label.config(text=sm["info"][0][0] + "     " + sm["info"][1][0].replace("Hourly rate", "Rate")
                               + "\n" + sm["info"][2][0])
        shown = [f"{k}: {v}" for k, v, _ in sm["facts"] if k != "Hourly rate"]
        self.facts_label.config(text=("   ".join(shown[:4]) + "\n" + "   ".join(shown[4:])) if shown
                                else "No time was tracked on this project in this period.")
        self.total_label.config(text=f"Total: {fmt_hm(sm['total_seconds'])}     Earned: {app.money(sm['total_amount'])}")
        pos = sm["pay"]
        if pos["payments"]:
            head = f"Up to {pos['upto']:%d %b %Y}:  " if pos["upto"] else ""
            hours = f"Hours paid for: {fmt_hm(pos['paid_s'])} of {fmt_hm(pos['billable'])}   " if pos["billable"] else ""
            self.pay_label.config(text=f"{head}{hours}Paid towards this project: {app.money(pos['covered'])}"
                                       f"\n{pay_status(pos, app.money)}")
        else:
            self.pay_label.config(text="Payments: none up to this date." if app.store.payments_in_scope(self.pid)
                                  else "Payments: none yet. Press Payments... when a client pays in advance.")
        for name in ("Save as PDF...", "Save as Markdown..."):
            self.btns[name].set(state="normal" if sm["entries"] else "disabled")


class BackupsWindow(ToolWindow):
    """Every safety copy. Pick one to put its projects and time back."""

    def __init__(self, app):
        super().__init__(app, "Backups", 780, 400)
        b = app.store.backups
        self.info_label = tk.Label(self, anchor="w", justify="left",
                                   text=f"Folder: {b.used or b.preferred()}   Automatic backups: {'on' if b.enabled() else 'off'}")
        self.buttons([("Restore...", self.restore), ("Back Up Now", self.backup),
                      ("Open Folder", app.open_backup_folder), ("Close", self.destroy)], left=self.info_label)
        ring, self.tree = make_tree(self, [("when", "When", 190, "w"), ("kind", "Kind", 130, "w"),
                                           ("projects", "Projects", 70, "e"), ("entries", "Entries", 70, "e"),
                                           ("tracked", "Tracked", 90, "e"), ("size", "Size", 70, "e")], height=10)
        ring.pack(fill="both", expand=True, padx=S(10), pady=(S(10), S(4)))
        self.tree.bind("<Double-1>", lambda e: self.restore())
        self.items = {}
        self.reload()
        self.finish()

    def reload(self):
        self.tree.delete(*self.tree.get_children())
        self.items = {}
        for k, i in enumerate(self.app.store.backups.listing()):
            kind = Backups.KINDS.get(i["kind"], i["kind"]) + ("" if i["ok"] else " (damaged)")
            self.items[str(k)] = i
            self.tree.insert("", "end", iid=str(k), text=" " + i["when"].strftime("%a %d %b %Y, %H:%M"),
                             values=(kind, i["projects"], i["entries"], fmt_hm(i["seconds"]), f"{max(1, i['size'] // 1024)} KB"))

    def restore(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo(APP_NAME, "Pick a backup in the list first.", parent=self)
            return
        info = self.items[sel[0]]
        if not info["ok"]:
            messagebox.showwarning(APP_NAME, "That backup file is damaged and cannot be used.", parent=self)
            return
        if self.app.restore_backup(info, parent=self):
            self.reload()

    def backup(self):
        self.app.back_up_now()
        self.reload()


class AboutWindow(ToolWindow):
    def __init__(self, app, details):
        super().__init__(app, f"About {APP_NAME}", 560, 330)
        self.buttons([("OK", self.destroy)])
        row = tk.Frame(self)
        row.pack(fill="both", expand=True, padx=S(16), pady=S(14))
        self.coin = coin_photo(app.root, 64)
        tk.Label(row, image=self.coin).pack(side="left", anchor="n", padx=(0, S(16)))
        col = tk.Frame(row)
        col.pack(side="left", fill="both", expand=True)
        tk.Label(col, text=f"{APP_NAME} {APP_VERSION}", font=FNT["btn"], anchor="w").pack(fill="x")
        tk.Label(col, text="A small time tracker that counts your money while you work.",
                 anchor="w", justify="left", wraplength=D(400)).pack(fill="x", pady=(S(2), S(10)))
        tk.Label(col, text=details, anchor="nw", justify="left", wraplength=D(400)).pack(fill="x")
        self.finish()


# ---------------------------------------------------------------------------
# The application
# ---------------------------------------------------------------------------
TIME_MODES = [("run", "this run"), ("day", "day"), ("week", "week"), ("month", "month")]
MONEY_MODES = [("today", "Today"), ("week", "This Week"), ("month", "This Month"), ("project", "This Project")]


class App:
    def __init__(self, root, fonts=None):
        global SCALE, UI, NOTE_LOG
        self.root = root
        SCALE = max(1.0, root.winfo_fpixels("1i") / 96.0)
        self.font_files = fonts or []
        self.store = Store(data_file())
        NOTE_LOG = self.store.path.with_name("chaching_clock_error.log")
        self.s = self.store.data["settings"]
        self.fit_ui = self.fit_font = None  # a smaller interface or text, used only when the screen is too small
        self.pending_flash = None
        hidden = bool(self.store.recovery) and RECOVERY_PROMPT
        if hidden:
            root.withdraw()  # no half-built window behind the question
        self.recover_data()
        UI = max(0.4, min(1.5, self.s["ui_scale"] / 100.0))
        apply_bevels()
        self.fitted = False
        self.reset_geometry = False
        if self.s.get("layout_version", 0) < 2:  # first start of the compact layout: forget the old, big window size
            self.s["geometry"] = ""
            self.s["layout_version"] = 2
        self.today = dt.date.today()
        self.view_start = week_start(dt.date(self.today.year, self.today.month, 1), self.s["week_starts_monday"])

        # timer state: idle | work | break
        self.state = "idle"
        self.run_start = self.seg_start = self.seg_project = None
        self.phase_start = self.phase_end = None
        self.phase = "focus"  # inside a run: "focus", or "break" when breaks count as work time
        self.last_tick = time.time()
        self.in_prompt = False
        self.live = {}
        self.beat_t = self.cell_t = 0.0
        self.shown_key = None
        self.flash_msg = (self.pending_flash, time.time() + 15) if self.pending_flash else ("", 0.0)
        self.hint = None
        self._prepaid_cache = (None, 0.0)
        self._bar_key = None
        # calendar state
        self.geom = None
        self.cell_pos, self.cell_info, self.week_btns = {}, {}, []
        self.hover, self.hover_btn = None, False
        self.tip = self.tip_job = self.cfg_job = None
        self.swatches, self.pat_cache = {}, {}

        self.setup_style()
        self.make_icon()
        actives = [p["id"] for p in self.store.active_projects()]
        pid = self.s.get("last_project")
        self.current_project = pid if pid in actives else (actives[0] if actives else None)

        self.make_window()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.bind("<Control-Return>", lambda e: self.toggle())
        root.bind("<Control-Left>", lambda e: self.shift_weeks(-1))
        root.bind("<Control-Right>", lambda e: self.shift_weeks(1))
        root.bind("<Prior>", lambda e: self.step_month(-1))
        root.bind("<Next>", lambda e: self.step_month(1))
        root.title(APP_NAME)
        root.report_callback_exception = lambda *a: log_error(self.store.path.with_name("chaching_clock_error.log"))
        self.fit_to_screen()
        root.minsize(root.winfo_reqwidth(), root.winfo_reqheight())  # the compact layout's natural size
        if self.s["geometry"]:
            root.geometry(self.saved_size(self.s["geometry"]))
        style_window(root)
        self.shadow = WindowShadow(root, self.s["window_shadow"], self.store.path.with_name("chaching_clock_error.log"))
        if hidden:
            root.deiconify()
        root.after(400, self.recover_active)
        self.tick()

    # ---- safety copies ---------------------------------------------------
    def recover_data(self):
        """The data file was damaged or is missing: offer the newest backup before anything else happens."""
        rec = self.store.recovery
        if not rec:
            return
        newest = self.store.backups.newest_valid()
        what = ""
        if newest:
            what = (f"The newest backup is from {newest['when']:%d %b %Y, %H:%M}: {newest['projects']} projects and "
                    f"{newest['entries']} time entries ({fmt_hm(newest['seconds'])}).")
        if rec["kind"] == "corrupt":
            msg = f"Your data file could not be read ({rec['reason']}).\n\n"
            if rec["broken"]:
                msg += f"The damaged file was kept here, untouched:\n{rec['broken']}\n\n"
        else:
            msg = "No data file was found next to the program. Was the program moved?\n\n"
        if not RECOVERY_PROMPT:
            return
        if newest:
            if messagebox.askyesno(APP_NAME, msg + what + "\n\nRestore it?", parent=self.root):
                self.store.replace_data(newest["data"], keep_settings=False)
                self.store.backups.start(self.store.dump())
                self.pending_flash = f"Backup from {newest['when']:%d %b %Y, %H:%M} restored."
        else:
            messagebox.showwarning(APP_NAME, msg + "There is no backup to restore, so the program starts empty.", parent=self.root)

    def back_up_now(self):
        path = self.store.backups.snapshot("manual", self.store.dump(), force=True)
        if path:
            self.flash(f"Backup saved: {path.name}", 12)
        else:
            messagebox.showwarning(APP_NAME, "The backup could not be saved.\n\n" + (self.store.backups.error or ""),
                                   parent=self.root)

    def open_backup_folder(self):
        folder = self.store.backups.folder()
        if folder is None:
            messagebox.showwarning(APP_NAME, "There is no usable backup folder.\n\n" + (self.store.backups.error or ""),
                                   parent=self.root)
        else:
            open_path(folder)

    def restore_backup(self, info, parent=None):
        parent = parent or self.root
        if self.state == "work":
            messagebox.showinfo(APP_NAME, "Stop the timer before restoring a backup.", parent=parent)
            return False
        st = self.store
        msg = (f"Put back the backup from {info['when']:%d %b %Y, %H:%M}?\n\n"
               f"Backup: {info['projects']} projects, {info['entries']} time entries ({fmt_hm(info['seconds'])})\n"
               f"Now: {len(st.data['projects'])} projects, {len(st.data['entries'])} time entries\n\n"
               "Your current projects and time are saved as a backup first, so you can undo this. "
               "Your settings stay as they are.")
        if not messagebox.askyesno(APP_NAME, msg, parent=parent):
            return False
        saved = st.backups.snapshot("before-restore", st.dump(), force=True)
        st.replace_data(info["data"], keep_settings=True)
        self.fix_current_project()
        self.render_calendar()
        self.update_labels(time.time())
        self.flash("Backup restored." + (f" What you had before is saved as {saved.name}." if saved else ""), 15)
        return True

    # ---- look and feel -------------------------------------------------
    def setup_style(self):
        avail = {f.lower() for f in tkfont.families()}
        fam, self.custom_font = None, None
        for f in self.font_files:
            for name in f["names"]:
                if name.lower() in avail:
                    fam, self.custom_font = name, (name, f["path"])
                    break
            if fam:
                break
        self.fam = fam or next((c for c in UI_FONTS if c.lower() in avail), UI_FONTS[-1])
        for name in FONT_NAMES:
            tkfont.nametofont(name).configure(family=self.fam)
        FNT["ui"] = tkfont.nametofont("TkDefaultFont")
        FNT["bold"] = tkfont.Font(family=self.fam, weight="bold")
        FNT["small"] = tkfont.Font(family=self.fam)
        FNT["btn"] = tkfont.Font(family=self.fam, weight="bold")
        FNT["big"] = tkfont.Font(family=self.fam)
        r = self.root
        r.configure(bg=FACE)
        for pattern, value in (("*Background", FACE), ("*Foreground", DARK), ("*Entry.Background", WHITE),
                               ("*selectBackground", NAVY), ("*selectForeground", WHITE),
                               ("*highlightBackground", FACE), ("*activeBackground", FACE),
                               ("*Entry.insertBackground", DARK)):
            r.option_add(pattern, value)
        st = ttk.Style(r)
        st.theme_use("classic")
        st.configure("Treeview", background=WHITE, fieldbackground=WHITE, foreground=DARK, borderwidth=0)
        st.configure("Treeview.Heading", background=FACE, relief="raised", borderwidth=2, font=FNT["bold"])
        st.map("Treeview", background=[("selected", NAVY)], foreground=[("selected", WHITE)])
        st.configure("Vertical.TScrollbar", background=FACE, troughcolor="#DADADA", arrowcolor=DARK,
                     bordercolor=DARK, borderwidth=2, relief="raised", arrowsize=D(14))
        self.apply_fonts()

    def apply_fonts(self):
        n = self.fit_font or int(self.s["font_size"])
        for name in FONT_NAMES:
            tkfont.nametofont(name).configure(size=n)
        FNT["bold"].configure(size=n)
        FNT["small"].configure(size=max(6, n - 1))
        FNT["btn"].configure(size=n + (2 if UI >= 0.9 else 1))
        FNT["big"].configure(size=max(n + 4, min(40, int(round(n * 4 * UI)))))
        ttk.Style(self.root).configure("Treeview", rowheight=D(n * 2 + 4), font=FNT["ui"])

    def make_icon(self):
        self._icons = [coin_photo(self.root, n) for n in (16, 32, 48)]  # Tk picks the size it needs
        self.root.iconphoto(True, *self._icons)

    def swatch(self, look):
        """The little square next to a project name. look = a project look or just a colour."""
        key = look_colors(look)
        if key not in self.swatches:
            n = D(12)
            img = tk.PhotoImage(master=self.root, width=n, height=n)
            img.put(DARK, to=(0, 0, n, n))
            c1, pat, c2 = key
            if pat == "solid":
                img.put(c1, to=(1, 1, n - 1, n - 1))
            else:
                rows = pattern_pixels(pat, n - 2, n - 2, c1, c2)
                img.put(" ".join("{" + " ".join(r) + "}" for r in rows), to=(1, 1))
            self.swatches[key] = img
        return self.swatches[key]

    def pattern(self, look, w, h, px=1):
        """A w x h picture of a project look. Cached, but the caller must keep a reference while it is shown."""
        c1, pat, c2 = look_colors(look)
        key = (c1, pat, c2, w, h, px)
        img = self.pat_cache.pop(key, None)
        if img is None:
            img = tk.PhotoImage(master=self.root, width=w, height=h)
            rows = pattern_pixels(pat, w, h, c1, c2, px)
            img.put(" ".join("{" + " ".join(r) + "}" for r in rows))
        self.pat_cache[key] = img  # newest last; the oldest pictures are dropped first
        while len(self.pat_cache) > 400:
            self.pat_cache.pop(next(iter(self.pat_cache)))
        return img

    def money(self, amount):
        return fmt_money(amount, self.s["currency"])

    # ---- layout ----------------------------------------------------------
    def build_ui(self):
        frame = RingFrame(self.root, "deep", bg=FACE)  # the raised edge of the window
        frame.pack(fill="both", expand=True)
        r = frame.inner
        mfile = make_menu(r)
        mfile.add_command(label="Settings...", command=self.open_settings)
        mfile.add_separator()
        mfile.add_command(label="Back Up Now", command=self.back_up_now)
        mfile.add_command(label="Restore from Backup...", command=lambda: BackupsWindow(self))
        mfile.add_command(label="Open Backup Folder", command=self.open_backup_folder)
        mfile.add_separator()
        mfile.add_command(label="Open Data Folder", command=lambda: open_path(self.store.path.parent))
        mfile.add_separator()
        mfile.add_command(label="Exit", command=self.on_close)
        self.pmenu = make_menu(r, postcommand=self.fill_project_menu)
        mview = make_menu(r)
        mview.add_command(label="Previous Week\tCtrl+Left", command=lambda: self.shift_weeks(-1))
        mview.add_command(label="Next Week\tCtrl+Right", command=lambda: self.shift_weeks(1))
        mview.add_command(label="Previous Month\tPage Up", command=lambda: self.step_month(-1))
        mview.add_command(label="Next Month\tPage Down", command=lambda: self.step_month(1))
        mview.add_command(label="Go to Today", command=self.go_today)
        mhelp = make_menu(r)
        mhelp.add_command(label=f"About {APP_NAME}", command=self.show_about)
        MenuBar(r, [("File", mfile), ("Project", self.pmenu), ("View", mview), ("Help", mhelp)]).pack(side="top", fill="x")
        separator(r).pack(side="top", fill="x")

        # project row
        top = tk.Frame(r)
        top.pack(side="top", fill="x", padx=S(8), pady=(S(10), S(6)))
        top.columnconfigure(5, weight=1)
        tk.Label(top, text="Project:").grid(row=0, column=0, sticky="e", padx=(0, S(6)))
        self.combo = Combo(top, self, self.project_choices, self.on_project_change, width=20)
        self.combo.grid(row=0, column=1, sticky="w")
        Btn(top, "Add...", self.add_project, chars=5).grid(row=0, column=2, padx=(S(8), 0))
        Btn(top, "Edit...", self.edit_project, chars=5).grid(row=0, column=3, padx=(S(4), 0))
        Btn(top, "Delete", self.delete_current_project, chars=5).grid(row=0, column=4, padx=(S(4), 0))
        self.btn = Btn(top, "Start", self.toggle, bevel="huge", icon="play", font=FNT["btn"], chars=6, padx=14, pady=8)
        self.btn.grid(row=0, column=6, rowspan=2, sticky="nsew", padx=(S(12), 0))
        tk.Label(top, text="Comment:").grid(row=1, column=0, sticky="e", padx=(0, S(6)), pady=(S(8), 0))
        self.comment = tk.StringVar()
        self.e_comment = entry_widget(top, self.comment, 10)
        self.e_comment.grid(row=1, column=1, columnspan=5, sticky="ew", pady=(S(8), 0))

        # status bar (packed before the calendar so it never gets squeezed out)
        sb = tk.Frame(r)
        sb.pack(side="bottom", fill="x", padx=S(3), pady=(S(2), S(3)))
        SizeGrip(sb, self.root).pack(side="right", padx=(S(3), 0))
        labels = []
        for width, expand in ((12, True), (24, False), (15, False)):
            pane = RingFrame(sb, "thin_sunken")
            pane.pack(side="left", fill="x", expand=expand, padx=(0, S(2)))
            lab = tk.Label(pane.inner, anchor="w", padx=S(5), pady=S(1), width=width)
            lab.pack(fill="x")
            labels.append(lab)
        self.sb1, self.sb2, self.sb3 = labels

        # timer row, straight on the window
        DottedLine(r).pack(side="top", fill="x", padx=S(8), pady=(S(4), S(10)))
        body = tk.Frame(r)
        body.pack(side="top", fill="x", padx=S(8))
        body.columnconfigure((0, 1), weight=1, uniform="d")
        tr = tk.Frame(body)
        tr.grid(row=0, column=0, sticky="w", pady=(0, S(5)))
        tk.Label(tr, text="Time:").pack(side="left", padx=(0, S(6)))
        self.time_combo = Combo(tr, self, lambda: [(k, v, None) for k, v in TIME_MODES], self.on_time_mode,
                                width=8, chips=False)
        self.time_combo.pack(side="left")
        mr = tk.Frame(body)
        mr.grid(row=0, column=1, sticky="w", pady=(0, S(5)), padx=(S(10), 0))
        tk.Label(mr, text="Money earned:").pack(side="left", padx=(0, S(6)))
        self.money_combo = Combo(mr, self, lambda: [(k, v, None) for k, v in MONEY_MODES], self.on_money_mode,
                                 width=11, chips=False)
        self.money_combo.pack(side="left")
        self.disp_time, self.lbl_time = self.make_display(body, DARK)
        self.disp_time.grid(row=1, column=0, sticky="ew")
        self.disp_money, self.lbl_money = self.make_display(body, GREEN)
        self.disp_money.grid(row=1, column=1, sticky="ew", padx=(S(10), 0))
        pp = tk.Frame(body)
        pp.grid(row=2, column=1, sticky="ew", padx=(S(10), 0), pady=(S(4), 0))
        self.minus_on = tk.BooleanVar(value=self.s["money_minus_prepaid"])
        self.minus_box = Toggle(pp, "Minus prepaid", self.minus_on, command=self.on_minus_prepaid)
        self.minus_box.pack(side="left")
        self.bind_hint(self.minus_box, "Take prepaid money off the counter (it can go below zero)")
        self.lbl_prepaid = tk.Label(pp, anchor="e", fg=SHADOW)
        self.lbl_prepaid.pack(side="right", padx=(S(6), S(2)))
        prow = tk.Frame(body)
        prow.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(S(10), 0))
        self.pomo_on = tk.BooleanVar(value=self.s["pomodoro_enabled"])
        Toggle(prow, "Pomodoro mode", self.pomo_on, command=self.on_pomo_toggle).pack(side="left")
        f = FNT["ui"]  # the text box is exactly as wide as its longest text, so the bar can reach right up to it
        digit = max(f.measure(c) for c in "0123456789")
        phase_w = max(f.measure(p) for p in ("Focus ", "Break ", "Ready ")) + 5 * digit + f.measure(":") + D(4)
        pbox = tk.Frame(prow, width=phase_w, height=f.metrics("linespace") + 2)
        pbox.pack_propagate(False)
        pbox.pack(side="right")
        self.lbl_phase = tk.Label(pbox, anchor="e")
        self.lbl_phase.pack(fill="both", expand=True)
        self.pbox = pbox
        pbar = RingFrame(prow, "sunken", bg=WHITE)
        pbar.pack(side="left", fill="x", expand=True, padx=(S(8), S(6)))
        self.pbar = pbar
        self.bar = tk.Canvas(pbar.inner, width=10, height=S(18), highlightthickness=0, bg=WHITE)
        self.bar.pack(fill="x")

        # calendar, straight on the window
        DottedLine(r).pack(side="top", fill="x", padx=S(8), pady=(S(10), S(8)))
        cb = tk.Frame(r)
        cb.pack(side="top", fill="both", expand=True, padx=S(8), pady=(0, S(8)))
        nav = tk.Frame(cb)
        nav.pack(fill="x", pady=(0, S(6)))
        nav.columnconfigure((1, 3), weight=1, uniform="gap")  # equal gaps: the middle group sits in the middle
        groups = [tk.Frame(nav) for _ in range(3)]
        groups[0].grid(row=0, column=0, sticky="w")
        groups[1].grid(row=0, column=2)
        groups[2].grid(row=0, column=4, sticky="e")

        def nav_btn(group, text, cmd, hint):
            b = Btn(group, text, cmd, chars=len(text), padx=5, pady=3, repeat=True)
            b.pack(side="left", padx=(0, S(3)))
            self.bind_hint(b, hint)
        nav_btn(groups[0], "<<", lambda: self.step_month(-1), "Previous month (Page Up)")
        nav_btn(groups[0], "<", lambda: self.shift_weeks(-1), "Previous week (Ctrl+Left, mouse wheel up)")
        self.month_combo = Combo(groups[1], self, lambda: [(i, calendar.month_name[i], None) for i in range(1, 13)],
                                 self.on_month_pick, width=9, chips=False)
        self.month_combo.pack(side="left", padx=(0, S(4)))
        self.year_var = tk.StringVar()
        self.year_spin = Spin(groups[1], self.year_var, 1990, 2100, width=4, command=self.on_year_change)
        self.year_spin.pack(side="left")
        Btn(groups[1], "Today", self.go_today, chars=5, padx=8, pady=3).pack(side="left", padx=(S(8), 0))
        nav_btn(groups[2], ">", lambda: self.shift_weeks(1), "Next week (Ctrl+Right, mouse wheel down)")
        nav_btn(groups[2], ">>", lambda: self.step_month(1), "Next month (Page Down)")

        head_min, wk_min, cw_min, ch_min = self.calendar_metrics()
        ring = RingFrame(cb, "sunken", bg=FACE)
        ring.pack(fill="both", expand=True)
        self.cv = tk.Canvas(ring.inner, bg=FACE, highlightthickness=0, bd=0,
                            width=7 * cw_min + wk_min, height=head_min + 6 * ch_min)
        self.cv.pack(fill="both", expand=True)
        foot = tk.Frame(cb)
        foot.pack(fill="x", pady=(S(8), 0))
        self.lbl_month_total = tk.Label(foot, anchor="w")
        self.lbl_month_total.pack(side="left")
        Btn(foot, "Month Summary...", self.month_summary, chars=16).pack(side="right")
        Btn(foot, "Project Summary...", self.project_summary, chars=18).pack(side="right", padx=(0, S(6)))
        cv = self.cv
        cv.bind("<Configure>", lambda e: self.schedule_render())
        cv.bind("<Motion>", self.on_motion)
        cv.bind("<Leave>", self.on_leave)
        cv.bind("<Button-1>", self.on_click)
        cv.bind("<Double-Button-1>", self.on_double)
        cv.bind("<MouseWheel>", lambda e: self.shift_weeks(-1 if e.delta > 0 else 1))
        cv.bind("<Button-4>", lambda e: self.shift_weeks(-1))
        cv.bind("<Button-5>", lambda e: self.shift_weeks(1))

    def make_window(self):
        """Build everything inside the window and fill it with the current choices."""
        self.build_ui()
        self.combo.set(self.current_project)
        if self.s["time_mode"] not in dict(TIME_MODES):
            self.s["time_mode"] = "run"
        self.time_combo.set(self.s["time_mode"])
        self.money_combo.set(self.s["money_mode"])
        self.fit_square_cells()

    def screen_room(self):
        """How much of the screen a window can use: all of it, less the title bar and a taskbar or panel."""
        r = self.root
        return r.winfo_screenwidth() - D(8), r.winfo_screenheight() - D(76)

    def fit_to_screen(self):
        """On a small screen (a 7 inch Raspberry Pi display, a small laptop) the whole window must be visible.
        First the day cells of the calendar get shorter. If that is not enough, the interface and then the text
        get smaller, for this start only: the sizes chosen in Settings are not touched."""
        global UI
        root = self.root
        for _ in range(40):
            root.update_idletasks()
            room_w, room_h = self.screen_room()
            over_h, over_w = root.winfo_reqheight() - room_h, root.winfo_reqwidth() - room_w
            if over_h <= 0 and over_w <= 0:
                return
            self.fitted = True
            if over_w <= 0:
                head, _, _, _ = self.calendar_metrics()
                floor = head + 6 * (FNT["small"].metrics("linespace") + D(12))  # one line of text and a bit of water
                cur = int(self.cv.cget("height"))
                if cur > floor:
                    self.cv.config(height=max(floor, cur - over_h))
                    continue
            ui = self.fit_ui or int(self.s["ui_scale"])
            fs = self.fit_font or int(self.s["font_size"])
            if ui > 40:
                self.fit_ui = max(40, ui - 10)
            elif fs > 6:
                self.fit_font = fs - 1
            else:
                return  # nothing smaller is readable: the window keeps its size and the screen shows what it can
            UI = max(0.4, min(1.5, (self.fit_ui or ui) / 100.0))
            apply_bevels()
            self.apply_fonts()
            for w in root.winfo_children():
                w.destroy()
            self.geom, self.hover, self.cell_pos, self.cell_info, self.week_btns = None, None, {}, {}, []
            self.make_window()

    def saved_size(self, geometry):
        """The window size from the last run, cut down to what this screen can show."""
        try:
            w, h = (int(v) for v in geometry.split("x"))
        except ValueError:
            return geometry
        room_w, room_h = self.screen_room()
        return f"{min(w, room_w)}x{min(h, room_h)}"

    def fit_square_cells(self):
        """Make the calendar just tall enough that every day is a square at the window's natural width."""
        self.root.update_idletasks()
        head, wk, cw_min, ch_min = self.calendar_metrics()
        width = (self.root.winfo_reqwidth() - 2 * ring_width(RINGS["deep"]) - 2 * S(8)
                 - 2 * ring_width(RINGS["sunken"]))  # the grid at natural width
        cell = max(cw_min, (width - wk) / 7.0)
        self.cv.config(height=int(round(head + 6 * cell)))
        self.root.update_idletasks()

    def calendar_metrics(self):
        """Header height, week-column width and the smallest comfortable day cell, from the text sizes."""
        small, ui, bold = FNT["small"], FNT["ui"], FNT["bold"]
        head = bold.metrics("linespace") + D(6)
        wk = max(ui.measure("Summary"), ui.measure("Week 44")) + D(12)
        cw = small.measure("00h 00m") + small.measure("00") + D(12)
        ch = small.metrics("linespace") * 2 + D(12)
        return head, wk, cw, ch

    def make_display(self, parent, color):
        d = RingFrame(parent, "sunken", bg=WHITE)
        big = BigDisplay(d.inner, color)
        big.pack(fill="x", padx=S(4), pady=S(4))
        return d, big

    def bind_hint(self, w, text):
        w.bind("<Enter>", lambda e: self.set_hint(text), add="+")
        w.bind("<Leave>", lambda e: self.set_hint(None), add="+")

    def set_hint(self, text):
        self.hint = text
        self.update_labels(time.time())

    def fill_project_menu(self):
        m = self.pmenu
        m.delete(0, "end")
        st = "normal" if self.current_project is not None else "disabled"
        m.add_command(label="Add Project...", command=self.add_project)
        m.add_command(label="Edit Current Project...", command=self.edit_project, state=st)
        m.add_command(label="Delete Current Project...", command=self.delete_current_project, state=st)
        m.add_separator()
        m.add_command(label="Project Summary...", command=self.project_summary, state=st)
        m.add_command(label="Payments...", command=self.open_payments, state=st)
        m.add_command(label="Manage Projects...", command=lambda: ProjectsWindow(self))

    # ---- projects --------------------------------------------------------
    def project_choices(self, include=None):
        out, seen = [], False
        for p in self.store.data["projects"]:
            if p["id"] == include:
                seen = True
            if p.get("archived") and p["id"] != include:
                continue
            tail = ", ".join(x for x in (p.get("client"), p.get("type")) if x)
            out.append((p["id"], p["name"] + (f"  [{tail}]" if tail else ""), look_of(p)))
        if include is not None and not seen:
            out.append((include, "(deleted project)", SHADOW))
        return out

    def next_color(self):
        used = {p["color"].lower() for p in self.store.active_projects()}
        free = [c for c in PALETTE if c.lower() not in used]
        return free[0] if free else PALETTE[len(used) % len(PALETTE)]

    def add_project(self):
        res = ProjectDialog(self.root, self).result
        if res:
            p = self.store.add_project(res["name"], res["client"], res["type"], res["rate"], res["color"],
                                       res["pattern"], res["color2"])
            self.combo.set(p["id"])
            self.on_project_change(p["id"])

    def edit_project(self, p=None):
        p = p or (self.store.project(self.current_project) if self.current_project is not None else None)
        if p is None:
            messagebox.showinfo(APP_NAME, "There is no project to edit yet. Press Add... first.", parent=self.root)
            return
        res = ProjectDialog(self.root, self, p).result
        if res:
            if not self.confirm_rate_change(p, res["rate"]):
                return
            old_client = p.get("client", "")
            p.update(res)
            self.offer_client_payments_move(old_client, p["client"])
            self.store.touch()
            self.combo.set(self.current_project)
            self.render_calendar()
            self.update_labels(time.time())

    def offer_client_payments_move(self, old, new):
        """A client was renamed on a project. If nobody is left under the old name, its prepaid money would hang
        in the air: offer to move it to the new name."""
        ok, nk = client_key(old), client_key(new)
        if not ok or not nk or ok == nk or any(client_key(q["client"]) == ok for q in self.store.data["projects"]):
            return
        orphans = [x for x in self.store.data["payments"] if x["project_id"] is None and client_key(x["client"]) == ok]
        if orphans and messagebox.askyesno(
                APP_NAME, f'No project is left for the client "{old}", which has {len(orphans)} '
                          f'payment{"s" if len(orphans) != 1 else ""} ({self.money(sum(x["amount"] for x in orphans))}) '
                          f'for all its projects.\n\nMove them to "{new}"?\n\nNo: they stay with "{old}" '
                          "and show again if you use that client name for a project.", parent=self.root):
            for x in orphans:
                x["client"] = " ".join(str(new).split())

    def confirm_rate_change(self, p, new_rate):
        """Time without a rate of its own follows the project, so a new project rate re-prices it. If the old rate was a
        real one, the old hours may be invoiced already: ask. Returns False when the whole edit is cancelled."""
        old, new = p.get("rate") or 0, new_rate or 0
        if abs(old - new) < 1e-9 or old <= 0:  # no change, or the hours had no price yet: they just get the new rate
            return True
        follow = [e for e in self.store.data["entries"]
                  if e["project_id"] == p["id"] and not isinstance(e.get("rate"), (int, float))]
        if not follow:
            return True
        n, secs = len(follow), sum(e["seconds"] for e in follow)
        now = f"{self.money(new)}/h" if new else "not billable"
        answer = messagebox.askyesnocancel(
            APP_NAME, f"The hourly rate of \"{p['name']}\" changes from {self.money(old)}/h to {now}.\n\n"
                      f"{n} time {'entry' if n == 1 else 'entries'} ({fmt_hm(secs)}) on this project "
                      f"{'has' if n == 1 else 'have'} no rate of their own. What should happen to them?\n\n"
                      f"Yes: they use the new rate too (the old hours are priced again).\n"
                      f"No: they keep {self.money(old)}/h. Only new time uses the new rate.\n"
                      f"Cancel: do not change the project.", parent=self.root)
        if answer is None:
            return False
        self.store.backups.snapshot("before-rate-change", self.store.dump(), min_gap=600)
        if answer is False:
            for e in follow:
                e["rate"] = old
        return True

    def archive_project(self, p=None, ask=True):
        p = p or (self.store.project(self.current_project) if self.current_project is not None else None)
        if p is None:
            return
        if self.state == "work" and self.seg_project == p["id"]:
            messagebox.showinfo(APP_NAME, "Stop the timer before archiving this project.", parent=self.root)
            return
        if ask and not messagebox.askyesno(APP_NAME, f'Archive "{p["name"]}"?\n\nIt disappears from the list but its time '
                                                     "stays in the calendar. Restore it from Project > Manage Projects.",
                                           parent=self.root):
            return
        p["archived"] = True
        self.store.touch()
        self.fix_current_project()

    def restore_project(self, p):
        p["archived"] = False
        self.store.touch()
        self.fix_current_project()

    def fix_current_project(self):
        actives = [p["id"] for p in self.store.active_projects()]
        if self.current_project not in actives:
            self.current_project = actives[0] if actives else None
        self.combo.set(self.current_project)
        self.render_calendar()
        self.update_labels(time.time())

    def delete_current_project(self):
        if self.current_project is None:
            messagebox.showinfo(APP_NAME, "There is no project to delete.", parent=self.root)
            return
        self.delete_project(self.current_project, parent=self.root)

    def delete_project(self, pid, parent):
        p = self.store.project(pid)
        if self.state == "work" and self.seg_project == pid:
            messagebox.showinfo(APP_NAME, "Stop the timer before deleting this project.", parent=parent)
            return False
        n = self.store.entry_count(pid)
        pays = self.store.payments_lost_on_delete(pid)
        pay_text = (f"It also has {len(pays)} payment{'s' if len(pays) != 1 else ''} "
                    f"({self.money(sum(x['amount'] for x in pays))}) that go with it"
                    + (" (the money of this client for all projects goes too, because no other project of the "
                       "client is left)" if any(x['project_id'] is None for x in pays) else "")
                    + ".\n\n") if pays else ""
        if n == 0:
            if not messagebox.askyesno(APP_NAME, f'Delete the project "{p["name"]}"?' + (
                    "\n\n" + pay_text.rstrip() if pays else ""), parent=parent):
                return False
            drop = True
        else:
            secs = self.store.proj_totals.get(pid, (0, 0.0))[0]
            ans = messagebox.askyesnocancel(
                APP_NAME, f'"{p["name"]}" has {n} time entries ({fmt_hm(secs)}).\n\n{pay_text}'
                          "Yes: delete the project AND all its time.\n"
                          "No: delete only the project and keep its time in the calendar.\n"
                          "Cancel: do nothing.", parent=parent)
            if ans is None:
                return False
            drop = ans
        if (n and drop) or pays:
            self.store.backups.snapshot("before-delete", self.store.dump())  # an undo point
        self.store.delete_project(pid, drop)
        for w in list(self.root.winfo_children()):  # windows about a project that is gone
            if getattr(w, "pid", None) == pid and isinstance(w, (ProjectSummaryWindow, PaymentsWindow)):
                w.destroy()
        self.fix_current_project()
        return True

    def on_project_change(self, pid):
        self.current_project = pid
        self.s["last_project"] = pid
        if self.state == "work" and pid != self.seg_project:
            self.commit_segment()  # close the old colour, start a fresh one
            now = time.time()
            self.run_start = self.seg_start = now
            self.seg_project = pid
            self.comment.set("")
            self.save_active(now)
            self.e_comment.focus_set()
        self.store.save()
        self.update_live()
        self.render_calendar()
        self.update_labels(time.time())

    def on_time_mode(self, key):
        self.s["time_mode"] = key
        self.store.save()
        self.update_labels(time.time())

    def on_money_mode(self, key):
        self.s["money_mode"] = key
        self.store.save()
        self.update_labels(time.time())

    def on_minus_prepaid(self):
        self.s["money_minus_prepaid"] = bool(self.minus_on.get())
        self.store.save()
        self.update_labels(time.time())

    # ---- timer -----------------------------------------------------------
    def toggle(self):
        if self.state == "work":
            self.stop()
        else:
            self.start_work()

    def start_work(self):
        if self.current_project is None:
            messagebox.showinfo(APP_NAME, "Add a project first, then press Start.", parent=self.root)
            self.add_project()
            return
        now = time.time()
        self.state = "work"
        self.run_start = self.seg_start = self.phase_start = self.last_tick = now
        self.seg_project = self.current_project
        self.phase = "focus"
        self.phase_end = now + self.s["work_min"] * 60 if self.pomo_on.get() else None
        self.save_active(now)
        self.sync_ui()
        self.play("start")

    def stop(self, quiet=False):
        if self.state == "work":
            secs = time.time() - self.run_start
            p = self.store.project(self.seg_project)
            amount = secs / 3600.0 * (p.get("rate") or 0)
            self.commit_segment()
            self.enter_idle()
            if not quiet:
                self.play("stop")
                self.flash(f"Saved {fmt_hm(secs)} on {p['name']}" + (f" ({self.money(amount)})" if amount else ""))
        else:
            self.enter_idle()

    def enter_idle(self):
        self.state = "idle"
        self.run_start = self.seg_start = self.seg_project = self.phase_start = self.phase_end = None
        self.phase = "focus"
        self.store.data["active"] = None
        self.store.save()
        self.sync_ui()

    def commit_segment(self, end=None):
        if self.seg_start is None or self.seg_project is None:
            return
        comment = self.comment.get().strip()
        for a, secs in split_by_day(self.seg_start, end or time.time()):
            if round(secs) >= 1:
                self.store.add_entry(self.seg_project, a.date(), round(secs), comment, start=a.strftime("%H:%M"))
        self.store.touch()

    def save_active(self, now=None):
        now = now or time.time()
        self.store.data["active"] = {"project_id": self.seg_project, "start": self.seg_start,
                                     "alive": now, "comment": self.comment.get()}
        self.store.save()

    def recover_active(self):
        a = self.store.data.get("active")
        if not a or self.state != "idle":
            return
        start, alive = a.get("start"), a.get("alive")
        self.store.data["active"] = None
        if start and alive and alive - start >= 1 and a.get("project_id") in self.store.pmap:
            p = self.store.project(a["project_id"])
            when = dt.datetime.fromtimestamp(start).strftime("%d %b, %H:%M")
            if messagebox.askyesno(APP_NAME, "The timer was still running when ChaChing Clock closed.\n\n"
                                             f"Project: {p['name']}\nStarted: {when}\nTracked: {fmt_hm(alive - start)}\n\n"
                                             "Save that time as an entry?", parent=self.root):
                for d, secs in split_by_day(start, alive):
                    if round(secs) >= 1:
                        self.store.add_entry(a["project_id"], d.date(), round(secs), a.get("comment", "").strip(),
                                             start=d.strftime("%H:%M"))
        self.store.touch()
        self.render_calendar()
        self.update_labels(time.time())

    def on_pomo_toggle(self):
        self.s["pomodoro_enabled"] = self.pomo_on.get()
        now = time.time()
        if self.state == "work":
            self.phase, self.phase_start = "focus", now
            self.phase_end = now + self.s["work_min"] * 60 if self.pomo_on.get() else None
        elif self.state == "break" and not self.pomo_on.get():
            self.enter_idle()
        self.store.save()
        self.update_labels(now)

    def finish_focus(self, now):
        pd = self.s["pomo_day"]
        n = (pd["count"] if pd.get("date") == dt.date.today().isoformat() else 0) + 1
        self.s["pomo_day"] = {"date": dt.date.today().isoformat(), "count": n}
        long_break = n % max(1, self.s["long_every"]) == 0
        mins = self.s["long_break_min"] if long_break else self.s["short_break_min"]
        what = f"Pomodoro {n} done. Enjoy your {'long ' if long_break else ''}break ({mins} min)."
        if self.s["break_counts"]:
            # breaks count as work time: the timer and the entry just carry on, only the countdown changes
            self.phase, self.phase_start, self.phase_end = "break", now, now + mins * 60
            self._bar_key = None
            self.play("victory")
            self.notify()
            self.flash(what + " The timer keeps running.", 15)
            self.store.save()
            self.update_labels(now)
            return
        self.commit_segment(end=now)
        self.state = "break"
        self.seg_start = self.run_start = None
        self.phase_start, self.phase_end = now, now + mins * 60
        self.store.data["active"] = None
        self.store.save()
        self.play("victory")
        self.notify()
        self.flash(what, 15)
        self.sync_ui()

    def finish_counted_break(self, now):
        """The break is over and the timer never stopped: the next focus time starts right away."""
        self.phase, self.phase_start, self.phase_end = "focus", now, now + self.s["work_min"] * 60
        self._bar_key = None
        self.play("done")
        self.notify()
        self.flash("Break is over. The next pomodoro has started.", 15)
        self.update_labels(now)

    def finish_break(self):
        self.play("done")
        self.notify()
        if self.s["auto_start_next"] and self.current_project is not None:
            self.start_work()
        else:
            self.flash("Break is over. Press Start for the next pomodoro.", 20)
            self.enter_idle()

    def handle_gap(self, now):
        """The clock stood still (sleep?). Ask what to do with the missing time."""
        gap_start = self.last_tick
        self.in_prompt = True
        try:
            keep = messagebox.askyesno(APP_NAME, f"The timer did not tick for {fmt_hm(now - gap_start)}. "
                                                 "Was the computer asleep?\n\nKeep that time on the timer?",
                                       parent=self.root)
        finally:
            self.in_prompt = False
            self.last_tick = time.time()
        if keep:
            return False
        self.commit_segment(end=gap_start)
        self.enter_idle()
        self.flash("Timer stopped and the idle time was removed.")
        return True

    def notify(self):
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.attributes("-topmost", True)
            self.root.after(1500, lambda: self.root.attributes("-topmost", False))
        except tk.TclError:
            pass

    def play(self, kind):
        if not self.s["sound"]:
            return
        if sys.platform != "win32":
            self.root.bell()
            return
        play_notes(SOUNDS[kind])

    def flash(self, msg, secs=8):
        self.flash_msg = (msg, time.time() + secs)
        self.update_labels(time.time())

    # ---- clock tick ------------------------------------------------------
    def tick(self):
        delay = 100
        try:
            self._tick()
            delay = self.next_delay()
        except Exception as err:
            if repr(err) != getattr(self, "_last_err", None):  # log each kind of problem once
                self._last_err = repr(err)
                log_error(self.store.path.with_name("chaching_clock_error.log"))
        finally:
            self.root.after(delay, self.tick)

    def next_delay(self):
        """Milliseconds until the next tick. Usually 100, shorter when a new second is about to start,
        so the numbers change right on the second instead of up to 100 ms late."""
        now = time.time()
        waits = []
        if self.state == "work" and self.run_start:
            waits.append(1.0 - (now - self.run_start) % 1.0)
        if self.phase_end and self.state in ("work", "break"):
            frac = (self.phase_end - now) % 1.0
            waits.append(frac if frac > 0 else 1.0)
        if not waits:
            return 100
        return max(5, min(100, int(min(waits) * 1000) + 3))

    def display_key(self, now):
        """Changes exactly when something shown in whole seconds changes."""
        if self.state == "work":
            return ("w", int(now - self.run_start), math.ceil(self.phase_end - now) if self.phase_end else 0)
        if self.state == "break":
            return ("b", math.ceil(self.phase_end - now))
        return ("i", int(now))

    def _tick(self):
        if self.in_prompt:
            return
        now = time.time()
        if dt.date.today() != self.today:
            self.today = dt.date.today()
            self.render_calendar()
        if self.state == "work":
            if now - self.last_tick > GAP_LIMIT:
                if self.handle_gap(now):
                    return
                now = time.time()
            elif self.phase_end and now >= self.phase_end:
                if self.phase == "break":
                    self.finish_counted_break(now)
                else:
                    self.finish_focus(now)
        elif self.state == "break" and now >= self.phase_end:
            self.finish_break()
        self.last_tick = now
        if self.state == "work":
            self.update_live()
            if now - self.cell_t >= 0.08:  # the moving water surface does not need more than ~12 frames a second
                self.cell_t = now
                for iso in self.live:
                    self.redraw_cell(iso)
            if now - self.beat_t > 30:  # heartbeat so a crash loses at most 30 seconds
                self.beat_t = now
                self.save_active(now)
        key = self.display_key(now)
        if key != self.shown_key:  # a new second has begun: refresh every readout
            self.shown_key = key
            self.update_labels(now)

    def update_live(self):
        self.live = {}
        if self.state == "work" and self.seg_start:
            for a, secs in split_by_day(self.seg_start, time.time()):
                k = a.date().isoformat()
                self.live[k] = self.live.get(k, 0) + secs

    def set_text(self, label, text, **kw):
        if label.cget("text") != text:
            label.config(text=text, **kw)

    def scope_days(self, mode):
        """First and last day of today | week | month."""
        today = dt.date.today()
        if mode == "today":
            return today, today
        if mode == "week":
            d1 = week_start(today, self.s["week_starts_monday"])
            return d1, d1 + dt.timedelta(days=6)
        return today.replace(day=1), today.replace(day=calendar.monthrange(today.year, today.month)[1])

    def prepaid_for_scope(self, mode=None):
        """The prepaid money that 'Minus prepaid' takes off the Money earned counter.
        This Project: all the money that is there for the project (what it has used up plus what is left, the
        client's shared money counted the way the Payments window counts it).
        Today / This Week / This Month: the payments received in that period."""
        mode = mode or self.s["money_mode"]
        if mode == "project":
            pid = self.current_project
            if pid is None or pid not in self.store.pmap:
                return 0.0
            live = round(sum(self.live.values())) if self.state == "work" else 0
            key = (self.store.rev, pid, self.seg_project if live else None, live)
            if self._prepaid_cache[0] != key:  # the count is not repeated while nothing changed
                pos = build_pay(self, pid)
                self._prepaid_cache = (key, pos["covered"] + pos["credit"])
            return self._prepaid_cache[1]
        d1, d2 = (x.isoformat() for x in self.scope_days(mode))
        return round(sum(x["amount"] for x in self.store.data["payments"] if d1 <= x["date"] <= d2), 2)

    def scope_totals(self, mode=None):
        """(seconds, money) for a scope: today | week | month | project. Default: the Money earned choice."""
        mode, today = mode or self.s["money_mode"], dt.date.today()
        if mode == "project":
            pid = self.current_project
            secs, amt = self.store.proj_totals.get(pid, (0, 0.0))
            if self.state == "work" and self.seg_project == pid:
                live = sum(self.live.values())
                secs, amt = secs + live, amt + live / 3600.0 * (self.store.project(pid).get("rate") or 0)
            return secs, amt
        d1, d2 = self.scope_days(mode)
        secs, amt, d = 0, 0.0, d1
        while d <= d2:
            s_, a_ = self.day_totals(d.isoformat())
            secs, amt, d = secs + s_, amt + a_, d + dt.timedelta(days=1)
        return secs, amt

    def update_labels(self, now):
        working = self.state == "work"
        p = self.store.project(self.seg_project) if working else None
        run = now - self.run_start if working else 0
        title = f"{fmt_hms(run)}  {p['name']} - {APP_NAME}" if working else APP_NAME
        if self.root.title() != title:
            self.root.title(title)
        tm = self.s["time_mode"]
        shown = run if tm == "run" else self.scope_totals({"day": "today"}.get(tm, tm))[0]
        self.set_text(self.lbl_time, fmt_hms(shown))
        amt = self.scope_totals()[1]
        if self.s["money_minus_prepaid"]:
            prepaid = self.prepaid_for_scope()
            amt = round(amt - prepaid, 2) if abs(amt - prepaid) >= 0.005 else 0.0
            self.set_text(self.lbl_prepaid, f"prepaid {self.money(prepaid)}" if prepaid else "no prepaid")
        else:
            self.set_text(self.lbl_prepaid, "")
        self.lbl_money.config(fg=GREEN if amt > 0 else NAVY if amt < 0 else SHADOW)
        self.set_text(self.lbl_money, money_signed(amt, self.s["currency"]))
        # pomodoro
        phase, frac = "", 0.0
        if working and self.phase_end:
            left, total = self.phase_end - now, self.phase_end - self.phase_start
            phase, frac = f"{'Break' if self.phase == 'break' else 'Focus'} {fmt_ms(left)}", 1 - left / total
        elif self.state == "break":
            left, total = self.phase_end - now, self.phase_end - self.phase_start
            phase, frac = f"Break {fmt_ms(left)}", 1 - left / total
        elif self.pomo_on.get():
            phase = f"Ready {fmt_ms(self.s['work_min'] * 60)}"
        self.set_text(self.lbl_phase, phase)
        self.draw_progress(frac)
        bk = self.store.backups
        if bk.error and bk.error != bk.reported:  # tell about a failing backup once, not every second
            bk.reported = bk.error
            self.flash_msg = ("Backup problem: " + bk.error[:90], now + 12)
            log_note(self.store.path.with_name("chaching_clock_error.log"), "Backup problem: " + bk.error)
        # status bar
        msg, until = self.flash_msg
        cur = self.store.project(self.current_project) if self.current_project is not None else None
        if msg and now < until:
            left_txt = msg
        elif self.hint:
            left_txt = self.hint
        elif working:
            left_txt = f"Tracking {p['name']}" + (f" for {p['client']}" if p.get("client") else "")
            if self.phase == "break" and self.phase_end:
                left_txt += " (break counts)"
        elif self.state == "break":
            left_txt = "Break time. Press Start to skip the break."
        else:
            left_txt = "Ready" + (f": {cur['name']}" if cur else "")
        self.set_text(self.sb1, left_txt)
        ts, ta = self.day_totals(dt.date.today().isoformat())
        self.set_text(self.sb2, f"Today: {fmt_hm(ts)}" + (f"   {self.money(ta)}" if ta else ""))
        pd = self.s["pomo_day"]
        count = pd["count"] if pd.get("date") == dt.date.today().isoformat() else 0
        self.set_text(self.sb3, f"Pomodoros: {count}" if self.pomo_on.get() or count else "")
        # month total (the month shown in the pickers)
        f = self.focus
        ms = ma = 0
        for day in range(1, calendar.monthrange(f.year, f.month)[1] + 1):
            s_, a_ = self.day_totals(dt.date(f.year, f.month, day).isoformat())
            ms, ma = ms + s_, ma + a_
        self.set_text(self.lbl_month_total, f"{calendar.month_name[f.month]} total: {fmt_hm(ms)}"
                      + (f"   {self.money(ma)}" if ma else ""))

    def draw_progress(self, frac):
        c = self.bar
        w, h = c.winfo_width() - 6, c.winfo_height() - 6
        if w < 20:
            return
        bw, gap = S(9), S(2)
        n = max(1, w // (bw + gap))
        filled = int(max(0.0, min(1.0, frac)) * n)
        key = (n, filled, w, h)
        if key == self._bar_key:
            return
        self._bar_key = key
        c.delete("all")
        for i in range(filled):  # classic Win98 progress bar: little navy blocks
            x = 3 + i * (bw + gap)
            c.create_rectangle(x, 3, x + bw, 3 + h, fill=NAVY, outline=NAVY)

    def sync_ui(self):
        working = self.state == "work"
        self.btn.set(text="Stop" if working else "Start", icon="stop" if working else "play",
                     latched=working, fg="#B00000" if working else GREEN)
        self._bar_key = None
        self.update_live()
        self.update_labels(time.time())
        self.render_calendar()

    # ---- data lookups for the calendar -----------------------------------
    def live_entries(self, iso):
        secs = self.live.get(iso)
        if not secs or self.seg_project is None:
            return []
        return [{"id": 1 << 40, "project_id": self.seg_project, "date": iso, "seconds": secs, "rate": None,
                 "comment": self.comment.get().strip(), "start": None, "live": True}]

    def day_entries(self, iso):
        return list(self.store.by_date.get(iso, [])) + self.live_entries(iso)

    def entries_between(self, d1, d2):
        out, d = [], d1
        while d <= d2:
            out += self.day_entries(d.isoformat())
            d += dt.timedelta(days=1)
        return out

    def day_totals(self, iso):
        es = self.day_entries(iso)
        return sum(e["seconds"] for e in es), sum(e["seconds"] / 3600.0 * self.store.rate_of(e) for e in es)

    def day_layers(self, d):
        layers = []
        for e in self.day_entries(d.isoformat()):
            live = bool(e.get("live"))
            if layers and layers[-1]["pid"] == e["project_id"]:
                layers[-1]["seconds"] += e["seconds"]
                layers[-1]["live"] = layers[-1]["live"] or live
            else:
                proj = self.store.project(e["project_id"])
                layers.append({"pid": e["project_id"], "color": proj["color"], "look": look_of(proj),
                               "seconds": e["seconds"], "live": live})
        return layers

    @staticmethod
    def color_at(layers, goal, f):
        """Colour of the water at height f (0 = bottom, 1 = top) of a day cell."""
        acc = 0.0
        for L in layers:
            acc += L["seconds"] / goal
            if f <= acc:
                return L["color"]
        return WHITE

    # ---- calendar navigation ---------------------------------------------
    @property
    def focus(self):
        """A day from the third row: its month is the month shown in the pickers."""
        return self.view_start + dt.timedelta(days=17)

    def shift_weeks(self, n):
        self.view_start += dt.timedelta(weeks=n)
        self.hover = None
        self.render_calendar()

    def set_month(self, y, m):
        self.view_start = week_start(dt.date(y, m, 1), self.s["week_starts_monday"])
        self.hover = None
        self.render_calendar()

    def step_month(self, delta):
        f = self.focus
        m = f.month - 1 + delta
        self.set_month(f.year + m // 12, m % 12 + 1)

    def on_month_pick(self, m):
        self.set_month(self.focus.year, m)

    def on_year_change(self):
        try:
            y = int(self.year_var.get())
        except ValueError:
            return
        if y != self.focus.year:
            self.set_month(y, self.focus.month)

    def go_today(self):
        self.set_month(dt.date.today().year, dt.date.today().month)

    def schedule_render(self):
        if self.cfg_job:
            self.root.after_cancel(self.cfg_job)
        self.cfg_job = self.root.after(40, self.render_calendar)

    # ---- calendar drawing ------------------------------------------------
    def render_calendar(self):
        self.cfg_job = None
        cv = self.cv
        monday = self.s["week_starts_monday"]
        self.view_start = week_start(self.view_start + dt.timedelta(days=3), monday)  # keep rows aligned
        f = self.focus
        self.month_combo.set(f.month)
        if self.year_var.get() != str(f.year):
            self.year_var.set(str(f.year))
        cv.delete("all")
        for b in self.week_btns:
            b.destroy()
        self.week_btns, self.cell_pos, self.cell_info, self.cell_imgs = [], {}, {}, {}
        W, H = cv.winfo_width(), cv.winfo_height()
        if W < 150 or H < 80:
            return
        self.update_live()
        weeks = [[self.view_start + dt.timedelta(days=7 * r + c) for c in range(7)] for r in range(6)]
        head, wk = self.calendar_metrics()[:2]
        cw, ch = (W - wk) / 7.0, (H - head) / 6.0
        self.geom = (cw, ch, head, weeks)
        names = DAY_NAMES if monday else DAY_NAMES[-1:] + DAY_NAMES[:-1]
        for i, name in enumerate(names + ["Week"]):
            x1 = int(i * cw) if i < 7 else int(7 * cw)
            x2 = int((i + 1) * cw) if i < 7 else W
            cv.create_rectangle(x1, 0, x2, head, fill=FACE, outline="")
            draw_rings(cv, x1, 0, x2, head, RINGS["raised"])
            cv.create_text((x1 + x2) / 2, head / 2, text=name, font=FNT["bold"], fill=DARK)
        for r, week in enumerate(weeks):
            for c, d in enumerate(week):
                self.draw_cell(d, r, c)
            n = week[3].isocalendar()[1]
            y1, y2 = head + int(r * ch), head + int((r + 1) * ch)
            two_lines = ch >= 2 * FNT["ui"].metrics("linespace") + D(8)  # short rows (small screens) get just "Week 44"
            btn = Btn(cv, f"Week {n}\nSummary" if two_lines else f"Week {n}",
                      lambda w=week, n=n: self.week_summary(w, n), padx=2, pady=1)
            cv.create_window(int(7 * cw) + 2, y1 + 1, window=btn, anchor="nw", width=W - int(7 * cw) - 2, height=y2 - y1 - 2)
            self.week_btns.append(btn)
        self.draw_hover()
        self.update_labels(time.time())

    def cell_box(self, r, c):
        cw, ch, head, _ = self.geom
        return int(c * cw), head + int(r * ch), int((c + 1) * cw), head + int((r + 1) * ch)

    def draw_cell(self, d, r, c):
        """One day is a little glass tank: sunken frame, coloured water rising from the bottom."""
        cv = self.cv
        x1, y1, x2, y2 = self.cell_box(r, c)
        t = thick()
        iso = d.isoformat()
        tag = "c" + iso.replace("-", "")
        cv.delete(tag)
        self.cell_pos[iso] = (r, c)
        f = self.focus
        in_month = (d.year, d.month) == (f.year, f.month)
        is_today = d == self.today
        bg = WHITE if in_month and d.weekday() < 5 else ("#EFEFEF" if in_month else "#D4D4D4")
        gx1, gy1, gx2, gy2 = x1 + t, y1 + t, x2 - t, y2 - t            # tank including its edge
        ix1, iy1, ix2, iy2 = gx1 + 2 * t, gy1 + 2 * t, gx2 - 2 * t, gy2 - 2 * t   # inside the edge
        cv.create_rectangle(gx1, gy1, gx2, gy2, fill=bg, outline="", tags=tag)

        layers = self.day_layers(d)
        total = sum(L["seconds"] for L in layers)
        goal = max(self.s["daily_goal_hours"] * 3600.0, total, 1.0)
        self.cell_info[iso] = (layers, goal)
        cur, full, cw = iy2, iy2 - iy1, ix2 - ix1
        imgs, px = [], pat_px()  # the pictures of patterned water: kept here while the cell shows them
        for i, L in enumerate(layers):  # oldest water at the bottom
            hgt = max(2.0, full * L["seconds"] / goal)
            top = max(iy1, cur - hgt)
            patterned = L["look"][1] != "solid"
            look = fade_look(L["look"], bg, 0.5) if (patterned and not in_month) else L["look"]
            col = L["color"] if in_month else mix(L["color"], bg, 0.5)
            if i == len(layers) - 1 and L["live"] and cur - top > 3:
                pts, phase, n, wave = [ix1, cur], time.time() * 3.0, 14, []
                for k in range(n + 1):  # gently moving surface on the layer being filled right now
                    py = top + 1.7 * math.sin(phase + k * 0.9)
                    wave.append((ix1 + cw * k / n, min(cur, max(iy1, py))))
                    pts += list(wave[-1])
                pts += [ix2, cur]
                cv.create_polygon(pts, fill=col, outline=col, tags=tag)
                y0, y1b = int(max(iy1, top - 2)), int(cur)
                if patterned and y1b - y0 >= 1:
                    img = self.pattern(look, cw, y1b - y0, px)
                    imgs.append(img)
                    cv.create_image(ix1, y0, image=img, anchor="nw", tags=tag)
                    air = [ix1, y0, ix2, y0]  # paint the air above the wave back in, so the wave shows in the pattern
                    for wx, wy in reversed(wave):
                        air += [wx, wy]
                    cv.create_polygon(air, fill=bg, outline="", tags=tag)
            else:
                cv.create_rectangle(ix1, top, ix2, cur, fill=col, outline="", tags=tag)
                ty, by = int(round(top)), int(round(cur))
                if patterned and by - ty >= 1:
                    img = self.pattern(look, cw, by - ty, px)
                    imgs.append(img)
                    cv.create_image(ix1, ty, image=img, anchor="nw", tags=tag)
                cv.create_rectangle(ix1, top, ix2, top + t, fill=mix(WHITE, col, 0.4), outline="", tags=tag)
            cur = top
        self.cell_imgs[iso] = imgs
        under = text_on(self.color_at(layers, goal, 0.9))
        cv.create_text(ix1 + S(3), iy1 + S(2), text=str(d.day), anchor="nw", tags=tag,
                       font=FNT["bold"] if is_today else FNT["small"], fill=under if in_month else SHADOW)
        if total:
            cv.create_text(ix2 - S(3), iy1 + S(2), text=fmt_hm(total), anchor="ne", font=FNT["small"], fill=under, tags=tag)
        if is_today:
            cv.create_rectangle(ix1, iy1, ix2 - 1, iy2 - 1, outline=NAVY, width=2, tags=tag)
        draw_rings(cv, gx1, gy1, gx2, gy2, RINGS["sunken"], tags=tag)
        cv.tag_raise("hover")

    def redraw_cell(self, iso):
        pos = self.cell_pos.get(iso)
        if pos and self.geom:
            self.draw_cell(dt.date.fromisoformat(iso), *pos)

    def plus_rect(self, r, c):
        x1, y1, x2, y2 = self.cell_box(r, c)
        sz = max(D(14), min(D(24), (y2 - y1) - D(8), (x2 - x1) - D(8)))
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2 + S(3)
        return cx - sz / 2, cy - sz / 2, cx + sz / 2, cy + sz / 2

    def cell_at(self, x, y):
        if not self.geom:
            return None
        cw, ch, head, weeks = self.geom
        if x < 0 or y < head or x >= 7 * cw:
            return None
        r, c = int((y - head) // ch), int(x // cw)
        if r >= len(weeks):
            return None
        return r, c, weeks[r][c]

    def in_plus(self, r, c, x, y):
        bx1, by1, bx2, by2 = self.plus_rect(r, c)
        return bx1 <= x <= bx2 and by1 <= y <= by2

    def draw_hover(self):
        cv = self.cv
        cv.delete("hover")
        d = self.hover
        if d is None or d.isoformat() not in self.cell_pos:
            return
        iso = d.isoformat()
        r, c = self.cell_pos[iso]
        layers, goal = self.cell_info[iso]
        under = self.color_at(layers, goal, 0.5)
        if under == WHITE:
            under = WHITE if d.weekday() < 5 else "#EFEFEF"
        t = 1.0 if self.hover_btn else 0.25  # 25% opacity until the mouse is on the button itself
        face, hi, lo, dk = (mix(col, under, t) for col in (FACE, HILITE, SHADOW, DARK))
        # dotted focus rectangle around the day, like a selected list item
        x1, y1, x2, y2 = self.cell_box(r, c)
        m = 4 * thick()
        cv.create_rectangle(x1 + m, y1 + m, x2 - m, y2 - m, outline=WHITE, tags="hover")
        cv.create_rectangle(x1 + m, y1 + m, x2 - m, y2 - m, outline=DARK, dash=(1, 1), tags="hover")
        bx1, by1, bx2, by2 = self.plus_rect(r, c)
        cv.create_rectangle(bx1, by1, bx2, by2, fill=face, outline="", tags="hover")
        draw_rings(cv, bx1, by1, bx2, by2, [(hi, dk), (mix(LIGHT, under, t), lo)], tags="hover")
        cx, cy, arm, th = (bx1 + bx2) / 2, (by1 + by2) / 2, (bx2 - bx1) * 0.27, max(1, S(1))
        cv.create_rectangle(cx - arm, cy - th, cx + arm, cy + th + 1, fill=dk, outline="", tags="hover")
        cv.create_rectangle(cx - th, cy - arm, cx + th + 1, cy + arm, fill=dk, outline="", tags="hover")

    # ---- mouse -----------------------------------------------------------
    def on_motion(self, e):
        hit = self.cell_at(e.x, e.y)
        if not hit:
            self.set_hover(None, False)
            return
        r, c, d = hit
        self.set_hover(d, self.in_plus(r, c, e.x, e.y))

    def set_hover(self, d, on_btn):
        if d == self.hover and on_btn == self.hover_btn:
            return
        changed_cell = d != self.hover
        self.hover, self.hover_btn = d, on_btn
        self.cv.config(cursor="hand2" if on_btn else "")
        self.draw_hover()
        if changed_cell:
            self.hide_tip()
            if d:
                self.tip_job = self.root.after(600, self.show_tip)

    def on_leave(self, _e):
        self.set_hover(None, False)

    def on_click(self, e):
        hit = self.cell_at(e.x, e.y)
        if hit and self.in_plus(hit[0], hit[1], e.x, e.y):
            self.manual_add(hit[2])

    def on_double(self, e):
        hit = self.cell_at(e.x, e.y)
        if hit and not self.in_plus(hit[0], hit[1], e.x, e.y):
            DayLog(self, hit[2])

    def hide_tip(self):
        if self.tip_job:
            self.root.after_cancel(self.tip_job)
            self.tip_job = None
        if self.tip:
            self.tip.destroy()
            self.tip = None

    def show_tip(self):
        self.tip_job = None
        if not self.hover:
            return
        ents = self.day_entries(self.hover.isoformat())
        if not ents:
            return
        agg = {}
        for e in ents:
            a = agg.setdefault(e["project_id"], [0, 0.0])
            a[0] += e["seconds"]
            a[1] += e["seconds"] / 3600.0 * self.store.rate_of(e)
        lines = [self.hover.strftime("%a %d %b %Y")]
        for pid, (s_, a_) in agg.items():
            lines.append(f"{self.store.project(pid)['name']}: {fmt_hm(s_)}" + (f"  {self.money(a_)}" if a_ else ""))
        lines.append(f"Total: {fmt_hm(sum(v[0] for v in agg.values()))}")
        lines.append("Double-click for details")
        tw = tk.Toplevel(self.root)
        tw.wm_overrideredirect(True)
        edge = tk.Frame(tw, bg=DARK)
        edge.pack()
        tk.Label(edge, text="\n".join(lines), justify="left", bg=TIP_BG, fg=DARK,
                 padx=S(5), pady=S(3)).pack(padx=1, pady=1)
        tw.wm_geometry(f"+{self.root.winfo_pointerx() + S(14)}+{self.root.winfo_pointery() + S(18)}")
        self.tip = tw

    # ---- actions ---------------------------------------------------------
    def data_changed(self):
        self.store.touch()
        self.render_calendar()
        self.update_labels(time.time())

    def manual_add(self, d, parent=None):
        self.hide_tip()
        if not self.store.active_projects():
            messagebox.showinfo(APP_NAME, "Add a project first.", parent=self.root)
            return
        res = ManualDialog(parent or self.root, self, d).result
        if res:
            self.store.add_entry(res["project_id"], res["date"], res["seconds"], res["comment"], manual=True,
                                 rate=res["rate"])
            self.data_changed()

    def week_summary(self, week, n):
        d1, d2 = week[0], week[6]
        SummaryWindow(self, d1, d2, f"Week {n} Summary", f"{d1:%a %d %b %Y} to {d2:%a %d %b %Y}",
                      f"Week-{n:02d}_{d1.isoformat()}")

    def project_summary(self, pid=None):
        pid = self.current_project if pid is None else pid
        if pid is None:
            messagebox.showinfo(APP_NAME, "Pick a project first, then press Project Summary.", parent=self.root)
            return
        ProjectSummaryWindow(self, pid)

    def open_payments(self, pid=None):
        pid = self.current_project if pid is None else pid
        if pid is None:
            messagebox.showinfo(APP_NAME, "Pick a project first, then open its Payments.", parent=self.root)
            return
        p = self.store.pmap.get(pid)
        key = ("client", client_key(p["client"])) if p and client_key(p["client"]) else ("project", pid)
        for w in self.root.winfo_children():  # one window per client (or per project without a client) is enough
            if isinstance(w, PaymentsWindow) and w.scope_key() == key:
                w.deiconify()
                w.lift()
                w.focus_set()
                return
        PaymentsWindow(self, pid)

    def payments_changed(self, skip=None):
        """Money is shared between the projects of a client, so every open summary and payments window is updated."""
        for w in list(self.root.winfo_children()):
            if w is not skip and isinstance(w, (ProjectSummaryWindow, PaymentsWindow)):
                w.refresh()

    def month_summary(self):
        f = self.focus
        d1 = dt.date(f.year, f.month, 1)
        d2 = dt.date(f.year, f.month, calendar.monthrange(f.year, f.month)[1])
        SummaryWindow(self, d1, d2, "Month Summary", f"{d1:%B %Y}", f"Month_{d1:%Y-%m}")

    def open_settings(self):
        old_size, old_ui = self.s["font_size"], self.s["ui_scale"]
        res = SettingsDialog(self.root, self).result
        if not res:
            return
        self.s.update(res)
        self.store.backups.reset()  # a new folder or switch: start fresh with it
        self.shadow.set_enabled(self.s["window_shadow"])
        if res["ui_scale"] != old_ui:  # a new interface size starts from its own natural window size
            self.s["geometry"] = ""
            self.reset_geometry = True
        self.store.save()
        self.render_calendar()
        self.update_labels(time.time())
        if res["font_size"] != old_size or res["ui_scale"] != old_ui:
            if self.state == "work":
                messagebox.showinfo(APP_NAME, "The new size is used the next time ChaChing Clock starts.", parent=self.root)
            elif messagebox.askyesno(APP_NAME, "Restart now to use the new size?", parent=self.root):
                if not self.reset_geometry:
                    self.s["geometry"] = f"{self.root.winfo_width()}x{self.root.winfo_height()}"
                self.store.save()
                self.store.close()
                frozen = getattr(sys, "frozen", False)
                env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")  # new exe copy unpacks fresh
                subprocess.Popen([sys.executable] + ([] if frozen else sys.argv), env=env)
                self.root.destroy()

    def show_about(self):
        if self.custom_font:
            font = f"Font in use: {self.custom_font[0]}\n({self.custom_font[1].name})"
        elif self.font_files:
            font = ("Font files were found next to the script, but Windows would not load them.\n"
                    f"Using {self.fam} instead.")
        else:
            font = (f"Font in use: {self.fam}\nNo .otf or .ttf file found next to the script. "
                    "Put your MS Serif file there and restart.")
        b = self.store.backups
        last = dt.datetime.fromtimestamp(b.last_ok).strftime("%d %b %Y, %H:%M") if b.last_ok else "none yet in this session"
        AboutWindow(self, f"{font}\n\nData file:\n{self.store.path}\n\n"
                          f"Backups: {'on' if b.enabled() else 'off'}\nFolder: {b.used or b.preferred()}\nLast copy: {last}\n\n"
                          "Shortcuts: Ctrl+Enter start/stop, Ctrl+Left/Right weeks, Page Up/Down months.")

    def on_close(self):
        if self.state == "work":
            if not messagebox.askokcancel(APP_NAME, "The timer is still running.\n\nStop it, save the time and exit?",
                                          parent=self.root):
                return
            self.stop(quiet=True)
        if not self.reset_geometry:
            self.s["geometry"] = f"{self.root.winfo_width()}x{self.root.winfo_height()}"
        self.s["last_project"] = self.current_project
        self.store.save()
        self.store.close()  # last save, and a last backup copy
        self.root.destroy()


def main():
    if "--make-icon" in sys.argv:  # used by build_exe.bat to give the exe the same coin icon
        out = Path("chaching_clock.ico")
        out.write_bytes(ico_bytes())
        print("Wrote", out.resolve())
        return
    enable_dpi_awareness()
    if acquire_instance_lock(data_file()) is None:  # two copies would overwrite each other's data
        root = tk.Tk()
        root.withdraw()
        messagebox.showwarning(APP_NAME, "ChaChing Clock is already running with this data.\n\nTwo copies at once would "
                                         "overwrite each other's time entries, so this one closes. Look for the other "
                                         "window in the taskbar.")
        return
    fonts = load_local_fonts()  # must happen before the window is created
    root = tk.Tk()
    App(root, fonts)
    root.mainloop()


if __name__ == "__main__":
    main()
