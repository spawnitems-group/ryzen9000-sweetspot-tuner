"""Ryzen 9000 Sweet-Spot Tuner – desktop UI (pure tkinter, zero external dependencies).
SpawnItems portfolio edition matching spawnitems-group.gitlab.io, RDNA 4 & 5800X3D tuners 1:1.
v1.1.6-alpha: Hardware-verified for AMD Ryzen 9 9950X (Dual-CCD 16-Core · Zen 5 AVX-512)."""
import ctypes
import json
import os
import subprocess
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
import urllib.parse
import webbrowser
from tkinter import filedialog, messagebox

import autotuner
import i18n
import preflight
import smart_engine
import stress_pack
from i18n import _

CREATE_NO_WINDOW = 0x08000000

APP_NAME = "Ryzen 9000 Sweet-Spot Tuner"
APP_VERSION = "v1.1.6-alpha"
APP_AUTHOR = "Patrik Mozejko (SpawnItems)"
APP_COPYRIGHT = "© 2026 Patrik Mozejko · MIT License"
GITLAB_REPO_URL = "https://gitlab.com/spawnitems-group/ryzen9000-sweetspot-tuner"
KOFI_URL = "https://ko-fi.com/spawnitems"

# ---------------------------------------------------------------- design tokens (matching spawnitems-group.gitlab.io)
THEMES = {
    "dark": {
        "CANVAS": "#090B0E",
        "SURFACE": "#12161D",
        "RAISED": "#171C25",
        "SUNKEN": "#1E2531",
        "LINE": "#242C39",
        "LINE_STRONG": "#344052",
        "TEXT": "#EDF1F7",
        "MUTED": "#94A0B2",
        "FAINT": "#616D7F",
        "ACCENT": "#22D3EE",
        "ACCENT_HI": "#06B6D4",
        "ACCENT_INK": "#67E8F9",
        "ACCENT_SOFT": "#0F2933",
        "ACCENT_SOFT_HI": "#153846",
        "PRIMARY_FG": "#061217",
        "LED_OK": "#34D399",
        "LED_WARN": "#FBBF24",
        "LED_BAD": "#FB7185",
        "LED_OFF": "#3E4858",
        "HALO_OK": "#103229",
        "HALO_WARN": "#342912",
        "HALO_BAD": "#361822",
        "LOG_BG": "#0D1015",
        "LOG_FG": "#BCC6D4",
        "TAG_OK": "#34D399",
        "TAG_ERR": "#FB7185",
        "TAG_WARN": "#FBBF24",
        "TAG_TELE": "#67E8F9",
        "TIP_BG": "#171C25",
        "TIP_FG": "#EDF1F7",
        "TIP_BORDER": "#344052",
        "TOGGLE_THUMB": "#061217",
        "TOGGLE_THUMB_OFF": "#94A0B2",
        "LOGO_TOP": "#22D3EE",
        "LOGO_LEFT": "#273142",
        "LOGO_RIGHT": "#0E7490",
        "LOGO_CORE_TOP": "#67E8F9",
        "LOGO_CORE_LEFT": "#FB7185",
        "TITLEBAR_BGR": 0x000E0B09,
    },
    "light": {
        "CANVAS": "#F6F7F9",
        "SURFACE": "#FFFFFF",
        "RAISED": "#F2F4F8",
        "SUNKEN": "#E7ECF3",
        "LINE": "#D8DFE8",
        "LINE_STRONG": "#B8C3D2",
        "TEXT": "#10151C",
        "MUTED": "#546072",
        "FAINT": "#798596",
        "ACCENT": "#0891B2",
        "ACCENT_HI": "#0E7490",
        "ACCENT_INK": "#0E7490",
        "ACCENT_SOFT": "#E0F4F8",
        "ACCENT_SOFT_HI": "#C9EAF1",
        "PRIMARY_FG": "#FFFFFF",
        "LED_OK": "#059669",
        "LED_WARN": "#D97706",
        "LED_BAD": "#E11D48",
        "LED_OFF": "#B5BCC5",
        "HALO_OK": "#D1FAE5",
        "HALO_WARN": "#FEF3C7",
        "HALO_BAD": "#FFE4E6",
        "LOG_BG": "#ECEFF4",
        "LOG_FG": "#333E4E",
        "TAG_OK": "#059669",
        "TAG_ERR": "#BE123C",
        "TAG_WARN": "#B45309",
        "TAG_TELE": "#0E7490",
        "TIP_BG": "#171C25",
        "TIP_FG": "#EDF1F7",
        "TIP_BORDER": "#344052",
        "TOGGLE_THUMB": "#FFFFFF",
        "TOGGLE_THUMB_OFF": "#FFFFFF",
        "LOGO_TOP": "#0891B2",
        "LOGO_LEFT": "#10151C",
        "LOGO_RIGHT": "#0E7490",
        "LOGO_CORE_TOP": "#E0F4F8",
        "LOGO_CORE_LEFT": "#E11D48",
        "TITLEBAR_BGR": 0x00F9F7F6,
    },
}

CURRENT_THEME = "dark"
CANVAS = SURFACE = RAISED = SUNKEN = LINE = LINE_STRONG = TEXT = MUTED = FAINT = ""
ACCENT = ACCENT_HI = ACCENT_INK = ACCENT_SOFT = ACCENT_SOFT_HI = PRIMARY_FG = ""
LED_OK = LED_WARN = LED_BAD = LED_OFF = HALO_OK = HALO_WARN = HALO_BAD = ""
LOG_BG = LOG_FG = TAG_OK = TAG_ERR = TAG_WARN = TAG_TELE = ""
TIP_BG = TIP_FG = TIP_BORDER = TOGGLE_THUMB = TOGGLE_THUMB_OFF = ""
LOGO_TOP = LOGO_LEFT = LOGO_RIGHT = LOGO_CORE_TOP = LOGO_CORE_LEFT = ""
TITLEBAR_BGR = 0


def apply_palette(name="dark"):
    global CURRENT_THEME
    CURRENT_THEME = name if name in THEMES else "dark"
    g = globals()
    g.update(THEMES[CURRENT_THEME])


apply_palette(os.environ.get("ZEN5_THEME") or i18n.saved_theme())

F_HEAD = ("Bahnschrift", 11, "bold")
F_BODY = ("Segoe UI", 10)
F_BODY_B = ("Segoe UI Semibold", 10)
F_SMALL = ("Segoe UI", 9)
F_VALUE = ("Bahnschrift", 16, "bold")
F_MONO = ("Cascadia Mono", 9)


def _goals():
    return [
        ("gamer", _("Max Gaming"), _("Keeps the 230 W stock ceiling (up to 260 W if set in BIOS) for maximum sustained boost.")),
        ("balanced", _("Balanced"), _("Recommended – best measured speed² per watt within 2.5 % of peak, noticeably cooler.")),
        ("eco", _("Quiet & cool"), _("Measured efficiency knee (±10 W fine sweep) – much cooler and quieter, at most 5.5 % slower.")),
    ]


def _presets():
    return [
        ("safe", _("BIOS-safe"), _("Recommended – no edge search: validates your own BIOS Curve Optimizer values core by core and only relaxes a core if it fails. Power limits stay as they are – no risk beyond your daily BIOS settings.")),
        ("rock_solid", _("Safest"), _("Edge +3 per core (+1 on top-boost cores), every core validated twice with the full sequence incl. Prime95 & y-cruncher. Ideal overnight.")),
        ("balanced", _("Standard"), _("Edge search – edge +2 per core (+1 on top-boost cores), every core validated once with the full sequence, then all-core soak.")),
        ("aggressive", _("Maximum"), _("Edge +1 per core with the same full validation – for enthusiasts & benchmarks. Standard is recommended for 24/7 use.")),
    ]


def _phases():
    return [
        ("baseline", _("Baseline")),
        ("profiling", _("Dual-CCD")),
        ("searching", _("Per-core CO")),
        ("power", _("Power")),
        ("hardening", _("Safety test")),
        ("completed", _("Done")),
    ]


def _phase_text():
    return {
        "baseline": (_("Verifying hardware, BIOS snapshot & baseline"), _("Backing up existing BIOS CO/limits, verifying Granite Ridge RSMU & measuring 32T AVX-512 baseline.")),
        "profiling": (_("Profiling CCD0 & CCD1 independently"), _("Reading AMD hardware CPPC ranks and CO 0 effective clocks separately for CCD0 (C0–C7) & CCD1 (C8–C15).")),
        "searching": (_("Finding each core's exact edge"), _("Per-core search on CCD0 and CCD1 with cross-core verified stress patterns + A-B-A Clock-Stretching Guard.")),
        "power": (_("Choosing optimal power limits"), _("2-stage PPT ±10 W knee + 8-thread CCD0 gaming EDC headroom optimization.")),
        "hardening": (_("Validating every core"), _("Each core runs the full sequence at its final value (boost, C-states, AVX-512/AI, Prime95, y-cruncher); any error backs it off by 1 and repeats.")),
        "completed": (_("Done"), ""),
    }


def _tiles():
    return [
        ("tdie_c", _("Temperature")),
        ("pkg_power_w", _("Package power")),
        ("max_mhz", _("Boost clock")),
        ("active_co", _("Avg CO (CCD0/1)")),
    ]


def _tips():
    return {
        "goal_gamer": _("Max Gaming: keeps the 230 W AMD stock ceiling (or up to 260 W if already set in BIOS) and checks EDC headroom with an 8-thread CCD0 gaming load."),
        "goal_balanced": _("Balanced (recommended): measures several PPT/TDC/EDC steps and picks the best speed² per watt within 2.5 % of peak speed."),
        "goal_eco": _("Quiet & cool: picks the measured efficiency knee – much lower power and temperature, at most 5.5 % slower."),
        "preset_safe": _("BIOS-safe (default): no edge search. Validates your own BIOS CO per core with the full sequence and only relaxes a core that fails. Power limits unchanged. About 1-1.5 hours, no extra freeze risk."),
        "preset_rock_solid": _("Safest: measured edge +3 (+1 on the 2 highest-boost cores per CCD), 2 full validation rounds per core. About 5 hours (ideal overnight)."),
        "preset_balanced": _("Standard (edge search, opt-in): measured edge +2 (+1 on top-boost cores), 1 full validation round per core + all-core soak. About 2 hours plus reboots after freezes."),
        "preset_aggressive": _("Maximum: same measurement depth as Standard but only +1 above each measured edge. About 2 hours. For enthusiasts – Standard is recommended for 24/7."),
        "start": _("Starts automatic Ryzen 9000 Dual-CCD tuning: backs up your BIOS CO, profiles CCD0 & CCD1 independently, optimizes PPT/EDC and hardens all 16 cores."),
        "undo": _("Resets all 16 cores to CO 0, restores stock 230/160/225 limits and removes the Windows startup task (or restore your BIOS snapshot in More options)."),
        "check": _("Tests Current Active, Factory (CO 0), Saved Sweet-Spot, or Custom 16-core CO with Zen 5 AVX-512/AI + Cross-CCD Core-Hopping – without changing anything."),
        "more": _("Advanced Zen 5 controls: CO floor (-50..-10), thermal limit, manual PPT/TDC/EDC, Restore BIOS Snapshot and startup task."),
        "pack": _("Stress Pack & PawnIO: built-in C++ zen5_stress (native 512-bit AVX-512F + VNNI AI-GEMM) runs out of the box. Manage PawnIO + optional Prime95 & Zen 5 y-cruncher."),
        "bios": _("Opens BIOS_Manuelle_Werte.txt with your exact CCD0/CCD1 per-core CO table and Gigabyte AORUS / ASUS / MSI / ASRock AM5 BIOS instructions."),
        "copy": _("Copies your verified Ryzen 9000 result as formatted text (ready for Reddit, Discord or forums)."),
        "share": _("Opens a pre-filled GitLab Work Item with your anonymized Ryzen 9000 Dual-CCD profile and measured gains."),
        "log": _("Opens the full technical log (tuner_debug.log)."),
        "copylog": _("Copies the end of the technical log to the clipboard."),
        "report": _("Saves one ZIP with all logs (including runs interrupted by a freeze), the result, the Crash Guard data and a consistency summary - ideal for bug reports."),
        "details": _("Shows / hides the live technical log."),
        "lang": _("Switch UI language (10 languages). The technical log always stays English."),
        "theme": _("Switch between Dark mode (default) and Light mode."),
        "updates": _("Opens the latest release page on GitLab."),
        "kofi": _("Support SpawnItems with a coffee (Ko-fi). This tool is and stays free & open source."),
        "status": _("Live PC readiness: Ryzen 9000 detection, Administrator rights, PawnIO driver, RyzenSMU module & AVX-512 status."),
        "core_matrix": _("Live 16-core matrix: CCD0 (C0–C7) and CCD1 (C8–C15) are searched independently. Every core's edge is measured – nothing is predicted from CPPC rank alone."),
    }


def apply_titlebar_theme(win, dark=None):
    if os.name != "nt":
        return
    if dark is None:
        dark = CURRENT_THEME == "dark"
    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        val = ctypes.c_int(1 if dark else 0)
        dwm = ctypes.windll.dwmapi.DwmSetWindowAttribute
        if dwm(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val)) != 0:
            dwm(hwnd, 19, ctypes.byref(val), ctypes.sizeof(val))
        cap = ctypes.c_int(TITLEBAR_BGR)
        dwm(hwnd, 35, ctypes.byref(cap), ctypes.sizeof(cap))
    except Exception:
        pass


class AppleProgressBar(tk.Canvas):
    def __init__(self, parent, height=10, bg=None, track=None, fill=None):
        bg = SURFACE if bg is None else bg
        track = SUNKEN if track is None else track
        fill = ACCENT if fill is None else fill
        super().__init__(parent, height=height, bg=bg, highlightthickness=0)
        self.bar_h, self.track_color, self.fill_color = height, track, fill
        self.current = self.target = 0.0
        self._animating = False
        self.bind("<Configure>", lambda _e: self._draw())

    def set(self, fraction):
        self.target = max(0.0, min(1.0, float(fraction)))
        if not self._animating:
            self._animating = True
            self._animate()

    def _animate(self):
        diff = self.target - self.current
        if abs(diff) < 0.003:
            self.current = self.target
            self._draw()
            self._animating = False
            return
        self.current += diff * 0.18
        self._draw()
        self.after(16, self._animate)

    def _pill(self, x1, y1, x2, y2, color):
        r = (y2 - y1) / 2
        if x2 - x1 < y2 - y1:
            x2 = x1 + (y2 - y1)
        self.create_oval(x1, y1, x1 + 2 * r, y2, fill=color, outline=color)
        self.create_oval(x2 - 2 * r, y1, x2, y2, fill=color, outline=color)
        self.create_rectangle(x1 + r, y1, x2 - r, y2, fill=color, outline=color)

    def _draw(self):
        self.delete("all")
        w, h = max(self.winfo_width(), 20), self.bar_h
        self._pill(1, 1, w - 1, h - 1, self.track_color)
        if self.current > 0.005:
            fw = max(h, int((w - 2) * self.current))
            self._pill(1, 1, fw, h - 1, self.fill_color)


class Toggle(tk.Canvas):
    def __init__(self, parent, value=False, command=None, bg=None):
        bg = SURFACE if bg is None else bg
        super().__init__(parent, width=34, height=18, bg=bg, highlightthickness=0, cursor="hand2")
        self.value, self.command, self.enabled, self._bg = bool(value), command, True, bg
        self.bind("<Button-1>", self._click)
        self._draw()

    def _draw(self):
        self.delete("all")
        track = (ACCENT if self.value else LINE_STRONG) if self.enabled else SUNKEN
        thumb = (TOGGLE_THUMB if self.value else TOGGLE_THUMB_OFF) if self.enabled else FAINT
        self.create_oval(1, 1, 17, 17, fill=track, outline=track)
        self.create_oval(16, 1, 33, 17, fill=track, outline=track)
        self.create_rectangle(9, 1, 25, 17, fill=track, outline=track)
        x = 18 if self.value else 3
        self.create_oval(x, 3, x + 12, 15, fill=thumb, outline="")

    def _click(self, _e=None):
        if not self.enabled:
            return
        self.value = not self.value
        self._draw()
        if self.command:
            self.command(self.value)

    def get(self):
        return self.value


class RoundButton(tk.Canvas):
    _OWN = ("text", "command", "state", "bg", "background", "fg", "foreground", "activebackground", "activeforeground", "font")

    def __init__(self, parent, text="", command=None, bg=None, fg=None, activebackground=None, activeforeground=None,
                 font=F_BODY, radius=10, pady=9, padx=14, border=None, state="normal", fixed_width=None, **_ignored):
        bg = SURFACE if bg is None else bg
        fg = TEXT if fg is None else fg
        try:
            pbg = parent.cget("bg")
        except Exception:
            pbg = CANVAS
        self._o = {
            "text": text, "command": command, "state": state, "bg": bg, "fg": fg,
            "activebackground": activebackground or bg, "activeforeground": activeforeground or fg, "font": font,
        }
        self._r, self._pady, self._padx, self._border, self._hover = radius, pady, padx, border, False
        self._fixed = fixed_width
        f = tkfont.Font(font=font)
        super().__init__(parent, height=f.metrics("linespace") + 2 * pady,
                         width=fixed_width or (f.measure(text) + 2 * padx),
                         bg=pbg, highlightthickness=0, bd=0, cursor="hand2")
        self.bind("<Configure>", lambda _e: self._draw(), add="+")
        self.bind("<Enter>", lambda _e: self._set_hover(True), add="+")
        self.bind("<Leave>", lambda _e: self._set_hover(False), add="+")
        self.bind("<ButtonRelease-1>", self._release, add="+")
        self._focus = False
        tk.Canvas.configure(self, takefocus=1)
        self.bind("<FocusIn>", lambda _e: self._set_focus(True), add="+")
        self.bind("<FocusOut>", lambda _e: self._set_focus(False), add="+")
        for key in ("<Return>", "<space>"):
            self.bind(key, lambda _e: self._o["command"]() if self._o["command"] and self._o["state"] != "disabled" else None, add="+")

    def _set_focus(self, on):
        self._focus = on
        self._draw()

    def _set_hover(self, on):
        self._hover = on
        self._draw()

    def _release(self, e):
        if self._o["state"] == "disabled" or not self._o["command"]:
            return
        if 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            self._o["command"]()

    def _draw(self):
        self.delete("all")
        w, h = max(self.winfo_width(), 4), max(self.winfo_height(), 4)
        off = self._o["state"] == "disabled"
        fill = self._o["activebackground"] if (self._hover and not off) else self._o["bg"]
        fg = FAINT if off else (self._o["activeforeground"] if self._hover else self._o["fg"])
        r = min(self._r, h / 2, w / 2)
        x1, y1, x2, y2 = 0, 0, w - 1, h - 1
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
               x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        self.create_polygon(pts, smooth=True, fill=fill, outline=ACCENT if self._focus else (self._border or fill),
                            width=2 if self._focus else 1)
        self.create_text(w / 2, h / 2, text=self._o["text"], fill=fg, font=self._o["font"])

    def configure(self, cnf=None, **kw):
        if cnf:
            kw.update(cnf)
        own = {}
        for k in list(kw):
            if k in self._OWN:
                v = kw.pop(k)
                own[{"background": "bg", "foreground": "fg"}.get(k, k)] = v
        if own:
            if "bg" in own and "activebackground" not in own and self._o["activebackground"] == self._o["bg"]:
                own["activebackground"] = own["bg"]
            self._o.update(own)
            if ("text" in own or "font" in own) and not self._fixed:
                f = tkfont.Font(font=self._o["font"])
                tk.Canvas.configure(self, width=f.measure(self._o["text"]) + 2 * self._padx)
            tk.Canvas.configure(self, cursor="arrow" if self._o["state"] == "disabled" else "hand2")
            self._draw()
        if kw:
            return tk.Canvas.configure(self, **kw)

    config = configure

    def cget(self, key):
        k = {"background": "bg", "foreground": "fg"}.get(key, key)
        return self._o[k] if k in self._o else tk.Canvas.cget(self, key)


class Led(tk.Canvas):
    def __init__(self, parent, color=None, bg=None, size=14):
        color = LED_OFF if color is None else color
        bg = SURFACE if bg is None else bg
        super().__init__(parent, width=size, height=size, bg=bg, highlightthickness=0)
        self.size, self._bg = size, bg
        self.set(color)

    def set(self, color):
        self.delete("all")
        s = self.size
        halo = {LED_OK: HALO_OK, LED_WARN: HALO_WARN, LED_BAD: HALO_BAD, LED_OFF: self._bg}.get(color, self._bg)
        self.create_oval(1, 1, s - 1, s - 1, fill=halo, outline="")
        self.create_oval(s * 0.22, s * 0.22, s * 0.78, s * 0.78, fill=color, outline="")


class Tooltip:
    DELAY_MS = 450

    def __init__(self, widget, text):
        self.w, self.text, self.tip, self.job = widget, text, None, None
        widget.bind("<Enter>", self._enter, add="+")
        widget.bind("<Leave>", self._leave, add="+")
        widget.bind("<ButtonPress>", self._leave, add="+")

    def _enter(self, _e=None):
        self._cancel()
        self.job = self.w.after(self.DELAY_MS, self._show)

    def _cancel(self):
        if self.job:
            try:
                self.w.after_cancel(self.job)
            except Exception:
                pass
            self.job = None

    def _show(self):
        text = self.text() if callable(self.text) else self.text
        if not text or self.tip:
            return
        x = self.w.winfo_rootx() + 12
        y = self.w.winfo_rooty() + self.w.winfo_height() + 6
        self.tip = tw = tk.Toplevel(self.w)
        tw.wm_overrideredirect(True)
        tw.attributes("-topmost", True)
        frame = tk.Frame(tw, bg=TIP_BORDER, padx=1, pady=1)
        frame.pack()
        tk.Label(frame, text=text, font=F_SMALL, fg=TIP_FG, bg=TIP_BG, justify="left", wraplength=340,
                 padx=10, pady=7).pack()
        tw.update_idletasks()
        sw, sh = tw.winfo_screenwidth(), tw.winfo_screenheight()
        w, h = tw.winfo_reqwidth(), tw.winfo_reqheight()
        if x + w > sw - 8:
            x = sw - w - 8
        if y + h > sh - 40:
            y = self.w.winfo_rooty() - h - 6
        tw.wm_geometry(f"+{max(0, x)}+{max(0, y)}")

    def _leave(self, _e=None):
        self._cancel()
        if self.tip:
            try:
                self.tip.destroy()
            except Exception:
                pass
            self.tip = None


def tip(widget, text, children=True):
    Tooltip(widget, text)
    if children:
        for c in widget.winfo_children():
            tip(c, text, children=True)
    return widget


class SpawnItemsLogo(tk.Canvas):
    def __init__(self, parent, size=26, bg=None):
        bg = SURFACE if bg is None else bg
        super().__init__(parent, width=size, height=size, bg=bg, highlightthickness=0)
        s = size
        cx, cy = s * 0.5, s * 0.5
        r = s * 0.44
        dx, dy = r * 0.866, r * 0.5
        self.create_polygon(cx, cy - r, cx + dx, cy - dy, cx, cy, cx - dx, cy - dy, fill=LOGO_TOP, outline="")
        self.create_polygon(cx - dx, cy - dy, cx, cy, cx, cy + r, cx - dx, cy + dy, fill=LOGO_LEFT, outline="")
        self.create_polygon(cx + dx, cy - dy, cx + dx, cy + dy, cx, cy + r, cx, cy, fill=LOGO_RIGHT, outline="")
        ir = r * 0.34
        idx, idy = ir * 0.866, ir * 0.5
        self.create_polygon(cx, cy - ir, cx + idx, cy - idy, cx, cy, cx - idx, cy - idy, fill=LOGO_CORE_TOP, outline="")
        self.create_polygon(cx - idx, cy - idy, cx, cy, cx, cy + ir, cx - idx, cy + idy, fill=LOGO_CORE_LEFT, outline="")


def show_startup_banner(root, on_done):
    splash = tk.Toplevel(root)
    splash.overrideredirect(True)
    splash.attributes("-topmost", True)
    splash.configure(bg=LINE_STRONG)
    w, h = 510, 218
    sw, sh = splash.winfo_screenwidth(), splash.winfo_screenheight()
    splash.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

    inner = tk.Frame(splash, bg=SURFACE)
    inner.pack(fill="both", expand=True, padx=1, pady=1)

    top = tk.Frame(inner, bg=SURFACE)
    top.pack(fill="x", padx=22, pady=(16, 10))
    SpawnItemsLogo(top, size=24, bg=SURFACE).pack(side="left")
    tk.Label(top, text="SpawnItems", font=("Bahnschrift SemiBold Condensed", 15, "bold"),
             fg=TEXT, bg=SURFACE).pack(side="left", padx=(7, 0))
    tk.Label(top, text="  " + APP_VERSION + " · " + _("free & open source") + "  ",
             font=("Segoe UI Semibold", 8), fg=ACCENT_INK, bg=ACCENT_SOFT, pady=3).pack(side="right")

    tk.Frame(inner, bg=LINE, height=1).pack(fill="x", padx=22)

    tk.Label(inner, text=APP_NAME, font=("Bahnschrift SemiBold Condensed", 23, "bold"),
             fg=TEXT, bg=SURFACE, anchor="w").pack(fill="x", padx=22, pady=(14, 0))
    tk.Label(inner, text=_("Zen 5 Granite Ridge · Hardware-Verified for AMD Ryzen 9 9950X"),
             font=("Bahnschrift SemiBold Condensed", 11), fg=ACCENT_INK, bg=SURFACE, anchor="w").pack(fill="x", padx=22, pady=(2, 0))
    tk.Label(inner, text=_("Dual-CCD Independent Profiling · Native 512-Bit AVX-512 & AI-GEMM Torture · Zero Bloatware"),
             font=("Segoe UI", 8), fg=MUTED, bg=SURFACE).pack(anchor="w", padx=22, pady=(6, 0))

    bar = AppleProgressBar(inner, height=7, bg=SURFACE)
    bar.pack(fill="x", padx=22, pady=(16, 0))
    splash.after(60, lambda: bar.set(1.0))

    foot = tk.Frame(inner, bg=SURFACE)
    foot.pack(fill="x", padx=22, pady=(12, 12))
    tk.Label(foot, text=APP_COPYRIGHT, font=("Segoe UI", 7), fg=FAINT, bg=SURFACE).pack(side="left")
    tk.Label(foot, text="spawnitems-group.gitlab.io", font=("Segoe UI", 7), fg=FAINT, bg=SURFACE).pack(side="right")

    def finish():
        try:
            splash.destroy()
        except Exception:
            pass
        on_done()

    splash.after(1500, finish)


class Ryzen9000SweetSpotApp:
    def __init__(self, root):
        self.root = root
        root.withdraw()
        root.title(f"{APP_NAME} {APP_VERSION}")
        root.geometry("1200x790")
        root.minsize(1080, 720)
        root.configure(bg=CANVAS)

        self.is_running = False
        self.tuner = None
        self.goal = "balanced"
        self.preset = "safe"            # v1.1.4: BIOS-safe is the default, the edge search is opt-in
        self._edge_optin = False
        self.power_mode = "auto"
        self.co_floor_val = "-50"
        self.thermal_cap_val = "90"
        self.man_ppt = "185"
        self.man_tdc = "140"
        self.man_edc = "200"
        self.opt_weak_first = True
        self.opt_p95 = True
        self.opt_yc = True
        self.opt_auto = True
        self.check_mode = "current"
        self.own_co_val = "-15,-12,-12,-15,-12,-12,-15,-15,-30,-28,-28,-30,-30,-28,-30,-28"
        self.own_ppt_val = "230"
        self.own_tdc_val = "160"
        self.own_edc_val = "225"
        self.check_min_val = "30"
        self.details_open = False
        self.adv_open = False
        self.chk_open = False
        self.pack_win = None
        self.pack_busy = False
        self.cpu_info = {}
        self.pack_st = {}
        self._last_result = None
        self._idle_poll_job = None
        self._idle_poll_inflight = False
        self._core_cache = [
            {"id": c, "ccd": 0 if c < 8 else 1, "tier": "–", "cppc": None, "co": 0, "mhz": 0.0, "status": "idle"}
            for c in range(16)
        ]

        self.build()
        show_startup_banner(root, self._reveal_main)

    def _reveal_main(self):
        self.root.deiconify()
        apply_titlebar_theme(self.root)
        self.refresh_status()
        self.refresh_pack_status()
        self.show_last_result()
        if "--test-resume" in sys.argv:
            self.root.after(600, self._arm_resume_test)
        else:
            self.root.after(600, self.show_interrupted_run)
        self._schedule_idle_poll()

    def _schedule_idle_poll(self):
        if self._idle_poll_job is not None:
            try:
                self.root.after_cancel(self._idle_poll_job)
            except Exception:
                pass
        self._idle_poll_job = self.root.after(2500, self._tick_idle_poll)

    def _tick_idle_poll(self):
        self._idle_poll_job = None
        if (
            not self.is_running
            and not self.pack_busy
            and not self._idle_poll_inflight
            and self.cpu_info.get("is_supported")
            and self.cpu_info.get("pawnio_ready")
            and self.cpu_info.get("admin")
        ):
            self._idle_poll_inflight = True

            def work():
                try:
                    r = autotuner.get_shared_daemon().request("status_fast")
                    if isinstance(r, dict) and r.get("ok") and r.get("pm_ok") and not self.is_running:
                        self._ui(lambda d=r: self._apply_idle_tele(d))
                finally:
                    self._idle_poll_inflight = False

            threading.Thread(target=work, daemon=True).start()
        self._schedule_idle_poll()

    def _apply_idle_tele(self, t):
        if self.is_running:
            return
        if t.get("tdie_c"):
            self.metric["tdie_c"].set(f"{t['tdie_c']:.1f} °C")
        if t.get("pkg_power_w"):
            self.metric["pkg_power_w"].set(f"{t['pkg_power_w']:.0f} W")
        if t.get("max_mhz"):
            self.metric["max_mhz"].set(f"{t['max_mhz']:.0f} MHz")
        if not self._last_result:
            cores = t.get("cores") or []
            if len(cores) >= 16:
                c0 = sum(int(x.get("co", 0)) for x in cores[:8]) / 8.0
                c1 = sum(int(x.get("co", 0)) for x in cores[8:16]) / 8.0
                self.metric["active_co"].set(f"{c0:.1f} / {c1:.1f}")

    def relaunch_as_admin(self):
        if os.name != "nt":
            return
        try:
            if getattr(sys, "frozen", False):
                exe = sys.executable
                params = " ".join(f'"{a}"' for a in sys.argv[1:])
            else:
                exe = sys.executable
                params = f'"{os.path.abspath(__file__)}"'
            rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, autotuner.WORK_DIR, 1)
            if rc > 32:
                self.root.destroy()
        except Exception as e:
            messagebox.showwarning(_("Administrator required"), str(e), parent=self.root)

    # ------------------------------------------------------------------ theme & language rebuild
    def _rebuild_ui(self, new_theme=None):
        if self.is_running or self.pack_busy:
            return
        snap_log = self.log_text.get("1.0", "end-1c") if hasattr(self, "log_text") else ""
        snap_headline = self.headline.cget("text") if hasattr(self, "headline") else ""
        snap_subline = self.subline.cget("text") if hasattr(self, "subline") else ""
        snap_details = self.details_open

        for attr in ("opt_win", "chk_win", "pack_win"):
            w = getattr(self, attr, None)
            if w is not None:
                try:
                    w.destroy()
                except Exception:
                    pass
                setattr(self, attr, None)
        for child in list(self.root.winfo_children()):
            try:
                child.destroy()
            except Exception:
                pass

        self.adv_open = self.chk_open = False
        if new_theme:
            apply_palette(new_theme)
        self.root.configure(bg=CANVAS)
        apply_titlebar_theme(self.root)
        self.build()

        if snap_log:
            self.log_text.config(state="normal")
            self.log_text.delete("1.0", "end")
            for line in snap_log.splitlines():
                self.write_log(line)
            self.log_text.config(state="disabled")
        if snap_details:
            self.toggle_details()
        for cs in self._core_cache:
            self._render_core_cell(cs)
        self.refresh_status()
        self.refresh_pack_status()
        if self._last_result:
            self.show_result(self._last_result, last=True)
            self.set_phase("completed")
        elif snap_headline:
            self.set_headline(snap_headline, snap_subline)

    def toggle_theme(self):
        new_theme = "light" if CURRENT_THEME == "dark" else "dark"
        i18n.save_theme(new_theme)
        self._rebuild_ui(new_theme=new_theme)

    def open_lang_popup(self):
        if self.is_running:
            return
        w = tk.Toplevel(self.root)
        w.title(_("Language"))
        w.configure(bg=SURFACE)
        w.transient(self.root)
        w.resizable(False, False)
        tk.Label(w, text=_("Language"), font=F_HEAD, fg=TEXT, bg=SURFACE, anchor="w").pack(fill="x", padx=18, pady=(14, 6))
        grid = tk.Frame(w, bg=SURFACE)
        grid.pack(padx=14, pady=(0, 14))
        for idx, (code, name) in enumerate(i18n.LANGS):
            on = code == i18n.LANG
            b = RoundButton(
                grid, text=name, command=lambda c=code, win=w: self.select_lang(c, win),
                font=F_BODY_B if on else F_BODY,
                fg=ACCENT_INK if on else TEXT,
                bg=ACCENT_SOFT if on else SUNKEN,
                activebackground=ACCENT_SOFT_HI if on else LINE_STRONG,
                activeforeground=ACCENT_INK if on else TEXT,
                border=ACCENT if on else LINE, radius=8, pady=6, padx=12, fixed_width=138,
            )
            b.grid(row=idx // 2, column=idx % 2, padx=4, pady=3)
        w.update_idletasks()
        x = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - w.winfo_reqwidth()) // 2)
        y = self.root.winfo_rooty() + 60
        w.geometry(f"+{x}+{y}")
        apply_titlebar_theme(w)
        w.focus_set()

    def select_lang(self, code, win=None):
        if win:
            try:
                win.destroy()
            except Exception:
                pass
        i18n.save_lang(code)
        i18n.load(code)
        self._rebuild_ui()

    # ------------------------------------------------------------------ UI primitives
    def card(self, parent, title=None, hint=None, **pack):
        outer = tk.Frame(parent, bg=SURFACE, highlightbackground=LINE, highlightthickness=1)
        outer.pack(**pack)
        if title:
            tk.Label(outer, text=title, font=F_HEAD, fg=TEXT, bg=SURFACE, anchor="w").pack(fill="x", padx=16, pady=(10, 0))
        if hint:
            tk.Label(outer, text=hint, font=F_SMALL, fg=MUTED, bg=SURFACE, anchor="w").pack(fill="x", padx=16)
        return outer

    def option(self, parent, title, hint, value, command=None, indent=0):
        row = tk.Frame(parent, bg=SURFACE)
        row.pack(fill="x", padx=(16 + indent, 16), pady=3)
        t = Toggle(row, value, command)
        t.pack(side="right", padx=(10, 0))
        tk.Label(row, text=title, font=F_BODY_B, fg=TEXT, bg=SURFACE, anchor="w").pack(fill="x")
        tk.Label(row, text=hint, font=F_SMALL, fg=MUTED, bg=SURFACE, anchor="w", justify="left",
                 wraplength=310 - indent).pack(fill="x")
        tip(row, hint)
        return t

    def button(self, parent, text, cmd, primary=False, fixed_width=None):
        try:
            on_surface = str(parent.cget("bg")).upper() == SURFACE.upper()
        except Exception:
            on_surface = False
        bg = ACCENT if primary else (SUNKEN if on_surface else SURFACE)
        return RoundButton(
            parent, text=text, command=cmd,
            font=("Bahnschrift", 13, "bold") if primary else F_BODY,
            fg=PRIMARY_FG if primary else TEXT, bg=bg,
            activebackground=ACCENT_HI if primary else (LINE_STRONG if on_surface else RAISED),
            activeforeground=PRIMARY_FG if primary else TEXT,
            border=None if primary else (LINE if on_surface else LINE_STRONG),
            radius=12 if primary else 10, pady=9, fixed_width=fixed_width,
        )

    def link(self, parent, text, cmd):
        l = tk.Label(parent, text=text, font=F_SMALL, fg=ACCENT_INK, bg=parent["bg"], cursor="hand2")
        l.bind("<Button-1>", lambda _e: cmd())
        return l

    def _group(self, parent, title):
        tk.Label(parent, text=title, font=("Segoe UI Semibold", 9), fg=ACCENT_INK, bg=SURFACE, anchor="w").pack(
            fill="x", padx=16, pady=(10, 2)
        )

    # ------------------------------------------------------------------ main layout
    def build(self):
        TIPS = _tips()

        # ---------- header
        head = tk.Frame(self.root, bg=CANVAS)
        head.pack(fill="x", padx=22, pady=(14, 10))
        SpawnItemsLogo(head, size=26, bg=CANVAS).pack(side="left", padx=(0, 8))
        tk.Label(head, text=APP_NAME, font=("Bahnschrift SemiBold Condensed", 20, "bold"),
                 fg=TEXT, bg=CANVAS).pack(side="left")
        tk.Label(head, text=f" {APP_VERSION} · 9950X ", font=("Cascadia Mono", 8, "bold"),
                 fg=ACCENT_INK, bg=ACCENT_SOFT, pady=2, padx=4).pack(side="left", padx=(8, 0), pady=(3, 0))

        sb = tk.Frame(head, bg=CANVAS)
        sb.pack(side="right")
        self.theme_btn = tip(RoundButton(
            head, text="☀" if CURRENT_THEME == "dark" else "☾", command=self.toggle_theme,
            font=("Segoe UI", 10), fg=ACCENT_INK, bg=SURFACE, activebackground=RAISED,
            activeforeground=TEXT, border=LINE_STRONG, radius=8, pady=2, padx=9,
        ), TIPS["theme"])
        self.theme_btn.pack(side="right", padx=(0, 8))
        self.lang_btn = tip(RoundButton(
            head, text="🌐  " + i18n.name_of(i18n.LANG), command=self.open_lang_popup,
            font=F_SMALL, fg=MUTED, bg=SURFACE, activebackground=RAISED,
            activeforeground=TEXT, border=LINE_STRONG, radius=8, pady=3, padx=10,
        ), TIPS["lang"])
        self.lang_btn.pack(side="right", padx=(0, 12))

        self.status_led = Led(sb, bg=CANVAS, size=14)
        self.status_led.pack(side="left")
        self.status_lbl = tk.Label(sb, text=_("Checking your PC…"), font=F_BODY, fg=MUTED, bg=CANVAS)
        self.status_lbl.pack(side="left", padx=(5, 0))
        tip(sb, TIPS["status"])

        # ---------- two-column body
        body = tk.Frame(self.root, bg=CANVAS)
        body.pack(fill="both", expand=True, padx=22, pady=(0, 8))
        left = tk.Frame(body, bg=CANVAS, width=400)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        right = tk.Frame(body, bg=CANVAS)
        right.pack(side="left", fill="both", expand=True, padx=(16, 0))

        # ---------- Left column: Step 1 + Step 2 + Stress Pack & PawnIO + Start + Actions
        self.goal_hint = self._segment_card(left, _("1   What matters most to you?"), _goals(), self.select_goal, "goal_btns", TIPS)
        self.preset_hint = self._segment_card(left, _("2   How careful should it be?"), _presets(), self.select_preset, "preset_btns", TIPS, pady=(8, 0))

        pc = self.card(left, fill="x", pady=(8, 0))
        prow = tk.Frame(pc, bg=SURFACE)
        prow.pack(fill="x", padx=16, pady=10)
        self.pack_led = Led(prow, bg=SURFACE, size=14)
        self.pack_led.pack(side="left", padx=(0, 6))
        tk.Label(prow, text=_("Stress Pack & PawnIO"), font=F_BODY_B, fg=TEXT, bg=SURFACE).pack(side="left")
        self.pack_btn = RoundButton(
            prow, text=_("Set up …"), command=self.open_pack_popup, font=F_SMALL,
            fg=ACCENT_INK, bg=ACCENT_SOFT, activebackground=ACCENT_SOFT_HI,
            activeforeground=ACCENT_INK, border=LINE_STRONG, radius=8, pady=4, padx=12,
        )
        self.pack_btn.pack(side="right")
        self.pack_text = tk.Label(prow, text="", font=F_SMALL, fg=MUTED, bg=SURFACE, anchor="w")
        self.pack_text.pack(side="left", padx=(8, 6), fill="x", expand=True)
        tip(prow, TIPS["pack"])

        self.start_btn = self.button(left, _("Start"), self.start_tuning, primary=True)
        self.start_btn.pack(fill="x", pady=(10, 4), ipady=6)
        tip(self.start_btn, TIPS["start"])
        self.start_hint = tk.Label(left, text="", font=F_SMALL, fg=MUTED, bg=CANVAS, anchor="w", justify="left", wraplength=390)
        self.start_hint.pack(fill="x", pady=(0, 8))

        arow = tk.Frame(left, bg=CANVAS)
        arow.pack(fill="x")
        for i, (txt, cmd, key) in enumerate((
            (_("Back to factory"), self.reset_to_factory, "undo"),
            (_("Stability check …"), self.toggle_check, "check"),
            (_("More options …"), self.toggle_advanced, "more"),
        )):
            tip(self.button(arow, txt, cmd, fixed_width=60), TIPS[key]).grid(
                row=0, column=i, sticky="ew", padx=(0 if i == 0 else 3, 0 if i == 2 else 3)
            )
            arow.columnconfigure(i, weight=1, uniform="actions")

        self.share_row = tk.Frame(left, bg=CANVAS)
        tip(self.button(self.share_row, _("BIOS values (.txt)"), self.open_bios_file), TIPS["bios"]).pack(side="left", fill="x", expand=True, padx=(0, 3))
        tip(self.button(self.share_row, _("Copy result"), self.copy_result), TIPS["copy"]).pack(side="left", fill="x", expand=True, padx=(3, 3))
        tip(self.button(self.share_row, _("Share (GitLab)"), self.share_gitlab), TIPS["share"]).pack(side="left", fill="x", expand=True, padx=(3, 0))

        # ---------- Right column: Status card + 4 tiles + Dual-CCD 16-Core Matrix + Info + Log
        st = tk.Frame(right, bg=SURFACE, highlightbackground=LINE, highlightthickness=1)
        st.pack(fill="x")
        self.headline = tk.Label(st, text=_("Ready"), font=("Bahnschrift", 17, "bold"), fg=TEXT, bg=SURFACE, anchor="w")
        self.headline.pack(fill="x", padx=18, pady=(12, 0))
        self.subline = tk.Label(st, text="", font=F_BODY, fg=MUTED, bg=SURFACE, anchor="w", justify="left", wraplength=720)
        self.subline.pack(fill="x", padx=18, pady=(2, 6))

        ph = tk.Frame(st, bg=SURFACE)
        ph.pack(fill="x", padx=6)
        self.phase_w = {}
        for i, (key, label) in enumerate(_phases()):
            f = tk.Frame(ph, bg=SURFACE)
            f.grid(row=0, column=i, sticky="ew", padx=2, pady=(4, 4))
            ph.columnconfigure(i, weight=1, uniform="p")
            pled = Led(f, bg=SURFACE, size=13)
            pled.pack(side="left", padx=(6, 4))
            plbl = tk.Label(f, text=label, font=F_SMALL, fg=FAINT, bg=SURFACE)
            plbl.pack(side="left")
            self.phase_w[key] = (pled, plbl, label)

        pb_row = tk.Frame(st, bg=SURFACE)
        pb_row.pack(fill="x", padx=16, pady=(2, 4))
        self.progress = AppleProgressBar(pb_row, height=10, bg=SURFACE)
        self.progress.pack(side="left", fill="x", expand=True)
        self.eta_lbl = tk.Label(pb_row, text="", font=F_SMALL, fg=FAINT, bg=SURFACE, anchor="e")
        self.eta_lbl.pack(side="right", padx=(6, 0))
        self.progress_pct = tk.Label(pb_row, text="0 %", font=("Segoe UI Semibold", 9), fg=MUTED, bg=SURFACE, width=5, anchor="e")
        self.progress_pct.pack(side="right", padx=(8, 0))

        self.lastline = tk.Label(st, text="", font=F_SMALL, fg=FAINT, bg=SURFACE, anchor="w")
        self.lastline.pack(fill="x", padx=18, pady=(0, 10))

        # 4 live telemetry tiles
        grid = tk.Frame(right, bg=CANVAS)
        grid.pack(fill="x", pady=(8, 0))
        self.metric = {}
        for i, (key, label) in enumerate(_tiles()):
            self.metric[key] = tk.StringVar(value="–")
            cell = tk.Frame(grid, bg=SURFACE, highlightbackground=LINE, highlightthickness=1)
            cell.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            grid.columnconfigure(i, weight=1, uniform="t")
            tk.Label(cell, text=label, font=F_SMALL, fg=MUTED, bg=SURFACE, anchor="w").pack(fill="x", padx=12, pady=(8, 0))
            tk.Label(cell, textvariable=self.metric[key], font=F_VALUE, fg=TEXT, bg=SURFACE, anchor="w").pack(fill="x", padx=12, pady=(0, 8))

        # Signature Dual-CCD 16-Core Silicon & Curve Optimizer Matrix (CCD0: C0..C7 + CCD1: C8..C15)
        cmat = tk.Frame(right, bg=SURFACE, highlightbackground=LINE, highlightthickness=1)
        cmat.pack(fill="x", pady=(8, 0))
        chead = tk.Frame(cmat, bg=SURFACE)
        chead.pack(fill="x", padx=14, pady=(8, 4))
        tk.Label(chead, text=_("Dual-CCD Per-Core Silicon & Curve Optimizer (CCD0: C0–C7 · CCD1: C8–C15)"),
                 font=("Segoe UI Semibold", 9), fg=TEXT, bg=SURFACE).pack(side="left")
        tk.Label(chead, text=_("Independent per-CCD CPPC grading"),
                 font=("Segoe UI", 8), fg=FAINT, bg=SURFACE).pack(side="right")

        self.core_cells = {}
        for ccd_i, (ccd_tag, core_range) in enumerate((("CCD0", range(0, 8)), ("CCD1", range(8, 16)))):
            row_wrap = tk.Frame(cmat, bg=SURFACE)
            row_wrap.pack(fill="x", padx=10, pady=(2 if ccd_i == 0 else 4, 8 if ccd_i == 1 else 2))
            tk.Label(row_wrap, text=ccd_tag, font=("Cascadia Mono", 8, "bold"), fg=ACCENT_INK,
                     bg=ACCENT_SOFT, width=5, pady=14).pack(side="left", padx=(0, 6))
            cgrid = tk.Frame(row_wrap, bg=SURFACE)
            cgrid.pack(side="left", fill="x", expand=True)
            for col_i, c in enumerate(core_range):
                box = tk.Frame(cgrid, bg=RAISED, highlightbackground=LINE, highlightthickness=1)
                box.grid(row=0, column=col_i, sticky="nsew", padx=2)
                cgrid.columnconfigure(col_i, weight=1, uniform=f"c{ccd_i}")
                top = tk.Frame(box, bg=RAISED)
                top.pack(fill="x", padx=5, pady=(4, 0))
                tk.Label(top, text=f"C{c}", font=("Cascadia Mono", 8, "bold"), fg=MUTED, bg=RAISED).pack(side="left")
                cled = Led(top, bg=RAISED, size=9)
                cled.pack(side="right")
                co_lbl = tk.Label(box, text="0", font=("Bahnschrift", 13, "bold"), fg=TEXT, bg=RAISED)
                co_lbl.pack(fill="x")
                tier_lbl = tk.Label(box, text="–", font=("Segoe UI Semibold", 7), fg=FAINT, bg=RAISED)
                tier_lbl.pack(fill="x")
                sub_lbl = tk.Label(box, text="", font=("Cascadia Mono", 7), fg=FAINT, bg=RAISED)
                sub_lbl.pack(fill="x", pady=(0, 4))
                self.core_cells[c] = {"box": box, "led": cled, "co": co_lbl, "tier": tier_lbl, "sub": sub_lbl}
        tip(cmat, TIPS["core_matrix"])

        # Result / How-it-works card
        self.info_card = tk.Frame(right, bg=SURFACE, highlightbackground=LINE, highlightthickness=1)
        self.info_card.pack(fill="x", pady=(8, 0))
        self.info_title = tk.Label(self.info_card, text=_("How it works"), font=F_HEAD, fg=TEXT, bg=SURFACE, anchor="w")
        self.info_title.pack(fill="x", padx=18, pady=(10, 2))
        self.info_text = tk.Label(
            self.info_card, font=F_BODY, fg=MUTED, bg=SURFACE, anchor="w", justify="left", wraplength=660,
            text=_(
                "On Dual-CCD Ryzen 9000 CPUs like the 9950X, every core – and each of the two CCDs – tolerates a different "
                "Curve Optimizer value.\n\nThis tuner backs up your BIOS values, measures every core's edge on CCD0 and CCD1 "
                "independently, optimizes PPT/TDC/EDC, and then validates every core at its final value with a long mixed "
                "sequence (light boost load, C-state transients, AVX-512/AI, Prime95, y-cruncher). Every stress result is "
                "checked against a reference computed on a different core."
            ),
        )
        self.info_text.pack(fill="x", padx=18, pady=(0, 10))
        self.info_bios_link = self.link(self.info_card, _("Open manual BIOS values table (BIOS_Manuelle_Werte.txt) ↗"), self.open_bios_file)

        # Collapsible technical log
        dl = tk.Frame(right, bg=CANVAS)
        dl.pack(fill="x", pady=(8, 4))
        self.details_lbl = tip(self.link(dl, _("▸  Show technical details"), self.toggle_details), TIPS["details"])
        self.details_lbl.pack(side="left")
        tip(self.link(dl, _("Copy log"), self.copy_log), TIPS["copylog"]).pack(side="right")
        tip(self.link(dl, _("Open log file"), self.open_debug_log), TIPS["log"]).pack(side="right", padx=(0, 14))
        tip(self.link(dl, _("Export report"), self.export_report), TIPS["report"]).pack(side="right", padx=(0, 14))

        self.log_frame = tk.Frame(right, bg=LOG_BG, highlightbackground=LINE, highlightthickness=1)
        lsb = tk.Scrollbar(self.log_frame, relief="flat", bd=0, troughcolor=LOG_BG, bg=RAISED, activebackground=LINE_STRONG)
        lsb.pack(side="right", fill="y")
        self.log_text = tk.Text(
            self.log_frame, bg=LOG_BG, fg=LOG_FG, font=F_MONO, relief="flat", bd=0, wrap="word",
            padx=12, pady=10, state="disabled", yscrollcommand=lsb.set, height=7,
            insertbackground=TEXT, selectbackground=ACCENT_SOFT, selectforeground=TEXT,
        )
        self.log_text.pack(fill="both", expand=True)
        lsb.config(command=self.log_text.yview)
        for tag, color in (("ok", TAG_OK), ("err", TAG_ERR), ("warn", TAG_WARN), ("tele", TAG_TELE), ("hdr", TEXT)):
            self.log_text.tag_config(tag, foreground=color)
        self.details_open = False

        # ---------- footer
        foot = tk.Frame(self.root, bg=CANVAS)
        foot.pack(fill="x", padx=22, pady=(0, 8))
        tk.Label(foot, text="SpawnItems  ·  " + _("Zen 5 Granite Ridge · v1.1 verified on 9950X") + f"  ·  {APP_COPYRIGHT}",
                 font=("Segoe UI", 8), fg=FAINT, bg=CANVAS).pack(side="left")
        rel = tip(tk.Label(foot, text=_("Check for updates ↗"), font=("Segoe UI", 8), fg=ACCENT_INK, bg=CANVAS, cursor="hand2"), TIPS["updates"])
        rel.pack(side="right", padx=(10, 0))
        rel.bind("<Button-1>", lambda _e: webbrowser.open(f"{GITLAB_REPO_URL}/-/releases"))
        kofi = tip(tk.Label(foot, text=_("☕ Buy me a coffee"), font=("Segoe UI", 8, "bold"), fg=MUTED, bg=CANVAS, cursor="hand2"), TIPS["kofi"])
        kofi.pack(side="right")
        kofi.bind("<Button-1>", lambda _e: webbrowser.open(KOFI_URL))

        self.opt_win = None
        self.chk_win = None
        self.select_goal(self.goal)
        self.select_preset(self.preset)
        self.set_phase(None)
        self.set_headline(_("Ready"), _("Choose 1 and 2 on the left (the recommended choices are already set), then press Start."))

    def _segment_card(self, parent, title, items, on_select, attr, tips_dict, pady=0):
        c = self.card(parent, title, fill="x", pady=pady)
        seg = tk.Frame(c, bg=SURFACE)
        seg.pack(fill="x", padx=16, pady=(10, 4))
        btns = {}
        for key, name, _hint in items:
            b = RoundButton(seg, text=name, font=F_BODY, fg=MUTED, bg=SUNKEN, activebackground=LINE, radius=9, pady=8, padx=6)
            b.pack(side="left", fill="x", expand=True, padx=2, pady=2)
            b.bind("<Button-1>", lambda _e, k=key: on_select(k))
            tip(b, tips_dict.get(("goal_" if attr == "goal_btns" else "preset_") + key, _hint))
            btns[key] = b
        setattr(self, attr, btns)
        hint = tk.Label(c, font=F_SMALL, fg=MUTED, bg=SURFACE, anchor="w", justify="left", wraplength=360)
        hint.pack(fill="x", padx=16, pady=(0, 12))
        return hint

    # ------------------------------------------------------------------ More Options popup
    def _build_options_popup(self):
        self.opt_win = ow = tk.Toplevel(self.root)
        ow.title(_("More options"))
        ow.configure(bg=SURFACE)
        ow.transient(self.root)
        ow.resizable(False, False)
        ow.protocol("WM_DELETE_WINDOW", self.toggle_advanced)

        tk.Label(ow, text=_("More options"), font=F_HEAD, fg=TEXT, bg=SURFACE, anchor="w").pack(fill="x", padx=18, pady=(14, 0))
        tk.Label(ow, text=_("Not needed for most people – the recommended Ryzen 9 9950X settings are already active."),
                 font=F_SMALL, fg=MUTED, bg=SURFACE, anchor="w").pack(fill="x", padx=18, pady=(0, 6))

        cols = tk.Frame(ow, bg=SURFACE)
        cols.pack(fill="both", expand=True, padx=2)
        c1 = tk.Frame(cols, bg=SURFACE, width=380)
        c1.pack(side="left", fill="y", anchor="n")
        tk.Frame(cols, bg=LINE, width=1).pack(side="left", fill="y", pady=10)
        c2 = tk.Frame(cols, bg=SURFACE, width=380)
        c2.pack(side="left", fill="y", anchor="n")

        self._group(c1, _("Curve Optimizer & Thermal"))
        r1 = tk.Frame(c1, bg=SURFACE)
        r1.pack(fill="x", padx=16, pady=4)
        tk.Label(r1, text=_("CO floor limit (-50 .. -10):"), font=F_SMALL, fg=MUTED, bg=SURFACE).pack(side="left")
        self.co_floor_var = tk.StringVar(value=self.co_floor_val)
        tk.Entry(r1, textvariable=self.co_floor_var, width=6, justify="center", relief="flat",
                 bg=SUNKEN, fg=TEXT, insertbackground=TEXT, highlightbackground=LINE_STRONG, highlightthickness=1).pack(side="right")

        r2 = tk.Frame(c1, bg=SURFACE)
        r2.pack(fill="x", padx=16, pady=4)
        tk.Label(r2, text=_("Thermal safety cap (°C):"), font=F_SMALL, fg=MUTED, bg=SURFACE).pack(side="left")
        self.thermal_var = tk.StringVar(value=self.thermal_cap_val)
        tk.Entry(r2, textvariable=self.thermal_var, width=6, justify="center", relief="flat",
                 bg=SUNKEN, fg=TEXT, insertbackground=TEXT, highlightbackground=LINE_STRONG, highlightthickness=1).pack(side="right")

        self.t_weak = self.option(c1, _("Test tight-margin cores first"), _("Profiles higher-boost cores first within each CCD to catch walls early."), self.opt_weak_first)

        self._group(c1, _("Power limits (PPT / TDC / EDC)"))
        seg = tk.Frame(c1, bg=SURFACE)
        seg.pack(fill="x", padx=16, pady=4)
        self.pl_btns = {}
        for key, name in (("auto", _("Automatic")), ("off", _("Stock (230/160/225)")), ("manual", _("Manual"))):
            b = RoundButton(seg, text=name, font=F_SMALL, fg=MUTED, bg=SUNKEN, activebackground=LINE, radius=8, pady=5, padx=6)
            b.pack(side="left", fill="x", expand=True, padx=2)
            b.bind("<Button-1>", lambda _e, k=key: self.select_power(k))
            self.pl_btns[key] = b

        self.pl_man_row = tk.Frame(c1, bg=SURFACE)
        self.ppt_var = tk.StringVar(value=self.man_ppt)
        self.tdc_var = tk.StringVar(value=self.man_tdc)
        self.edc_var = tk.StringVar(value=self.man_edc)
        for i, (lbl, var) in enumerate((("PPT (W)", self.ppt_var), ("TDC (A)", self.tdc_var), ("EDC (A)", self.edc_var))):
            tk.Label(self.pl_man_row, text=lbl, font=F_SMALL, fg=MUTED, bg=SURFACE).grid(row=0, column=i, padx=4, sticky="w")
            tk.Entry(self.pl_man_row, textvariable=var, width=7, justify="center", relief="flat",
                     bg=SUNKEN, fg=TEXT, insertbackground=TEXT, highlightbackground=LINE_STRONG, highlightthickness=1).grid(row=1, column=i, padx=4)

        self._group(c2, _("Stress engines & Windows"))
        self.t_p95 = self.option(c2, _("Include Prime95 SSE (if installed)"), _("Runs single-core 4–21K SSE small FFTs at peak single-core boost (the classic CoreCycler test)."), self.opt_p95)
        self.t_yc = self.option(c2, _("Include y-cruncher Zen 5 (if installed)"), _("Runs native Zen 5 AVX-512 BKT/BBP/SFTv4/VT3 bursts."), self.opt_yc)
        self.t_auto = self.option(c2, _("Apply on Windows start & sleep resume"), _("Silent elevated task with 15 s crash canary and automatic per-core WHEA self-healing."), self.opt_auto)

        self._group(c2, _("BIOS Snapshot"))
        self.button(c2, _("Restore starting BIOS CO & limits"), self.restore_bios_snapshot).pack(fill="x", padx=16, pady=(4, 8))

        self.button(ow, _("Done"), self.toggle_advanced, primary=True).pack(side="bottom", fill="x", padx=18, pady=(8, 14))
        self.select_power(self.power_mode)
        ow.update_idletasks()
        x = max(20, self.root.winfo_rootx() + (self.root.winfo_width() - ow.winfo_reqwidth()) // 2)
        y = max(20, self.root.winfo_rooty() + 60)
        ow.geometry(f"+{x}+{y}")
        apply_titlebar_theme(ow)
        ow.lift()
        ow.focus_set()

    def select_power(self, key):
        self.power_mode = key
        for k, b in self.pl_btns.items():
            on = k == key
            b._border = ACCENT if on else LINE
            b.config(bg=ACCENT_SOFT if on else SUNKEN, fg=ACCENT_INK if on else MUTED,
                     font=("Segoe UI Semibold", 9) if on else F_SMALL)
        if key == "manual":
            self.pl_man_row.pack(fill="x", padx=16, pady=(4, 8))
        else:
            self.pl_man_row.pack_forget()

    def toggle_advanced(self):
        if self.is_running:
            return
        if self.adv_open and self.opt_win is not None:
            try:
                self.co_floor_val = self.co_floor_var.get()
                self.thermal_cap_val = self.thermal_var.get()
                self.man_ppt, self.man_tdc, self.man_edc = self.ppt_var.get(), self.tdc_var.get(), self.edc_var.get()
                self.opt_weak_first = self.t_weak.get()
                self.opt_p95 = self.t_p95.get()
                self.opt_yc = self.t_yc.get()
                self.opt_auto = self.t_auto.get()
                self.opt_win.destroy()
            except Exception:
                pass
            self.opt_win = None
            self.adv_open = False
        else:
            self._build_options_popup()
            self.adv_open = True

    # ------------------------------------------------------------------ Stability Check popup
    def _build_check_popup(self):
        self.chk_win = cw = tk.Toplevel(self.root)
        cw.title(_("Stability check"))
        cw.configure(bg=SURFACE)
        cw.transient(self.root)
        cw.resizable(False, False)
        cw.protocol("WM_DELETE_WINDOW", self.toggle_check)

        tk.Label(cw, text=_("Stability check"), font=F_HEAD, fg=TEXT, bg=SURFACE, anchor="w").pack(fill="x", padx=18, pady=(14, 0))
        ci = tk.Frame(cw, bg=SURFACE, width=490)
        ci.pack(fill="both", expand=True, padx=2)
        tk.Label(ci, text=_("Torture-tests all 16 cores (AVX-512, AI-GEMM, 4K–64K FFT, C6 transients & Cross-CCD Core-Hopping) without tuning anything."),
                 font=F_SMALL, fg=MUTED, bg=SURFACE, anchor="w", justify="left", wraplength=455).pack(fill="x", padx=16, pady=(2, 8))

        seg = tk.Frame(ci, bg=SURFACE)
        seg.pack(fill="x", padx=16)
        self.chk_btns = {}
        for key, name in (("current", _("Current BIOS/Active")), ("stock", _("Factory CO 0")), ("tuned", _("Saved Sweet-Spot")), ("custom", _("Custom"))):
            b = RoundButton(seg, text=name, font=F_SMALL, fg=MUTED, bg=SUNKEN, activebackground=LINE, radius=8, pady=5, padx=6)
            b.pack(side="left", fill="x", expand=True, padx=2)
            b.bind("<Button-1>", lambda _e, k=key: self.select_check(k))
            self.chk_btns[key] = b

        self.own_frame = tk.Frame(ci, bg=SURFACE)
        tk.Label(self.own_frame, text=_("Curve Optimizer (1 value e.g. -20, or 16 comma-separated values for C0..C15):"),
                 font=F_SMALL, fg=MUTED, bg=SURFACE, anchor="w").pack(fill="x")
        self.own_co_var = tk.StringVar(value=self.own_co_val)
        tk.Entry(self.own_frame, textvariable=self.own_co_var, relief="flat", bg=SUNKEN, fg=TEXT, insertbackground=TEXT,
                 highlightbackground=LINE_STRONG, highlightthickness=1).pack(fill="x", pady=(2, 6))

        lrow = tk.Frame(self.own_frame, bg=SURFACE)
        lrow.pack(fill="x")
        self.own_ppt_var = tk.StringVar(value=self.own_ppt_val)
        self.own_tdc_var = tk.StringVar(value=self.own_tdc_val)
        self.own_edc_var = tk.StringVar(value=self.own_edc_val)
        for i, (lbl, var) in enumerate((("PPT (W)", self.own_ppt_var), ("TDC (A)", self.own_tdc_var), ("EDC (A)", self.own_edc_var))):
            tk.Label(lrow, text=lbl, font=F_SMALL, fg=MUTED, bg=SURFACE).grid(row=0, column=i, sticky="w", padx=(0, 8))
            tk.Entry(lrow, textvariable=var, width=8, justify="center", relief="flat", bg=SUNKEN, fg=TEXT,
                     insertbackground=TEXT, highlightbackground=LINE_STRONG, highlightthickness=1).grid(row=1, column=i, sticky="w", padx=(0, 8))

        crow = tk.Frame(ci, bg=SURFACE)
        crow.pack(fill="x", padx=16, pady=(10, 16))
        self.chk_anchor = crow
        tk.Label(crow, text=_("Duration (min):"), font=F_SMALL, fg=MUTED, bg=SURFACE).pack(side="left")
        self.check_min_var = tk.StringVar(value=self.check_min_val)
        tk.Entry(crow, textvariable=self.check_min_var, width=5, justify="center", relief="flat", bg=SUNKEN, fg=TEXT,
                 insertbackground=TEXT, highlightbackground=LINE_STRONG, highlightthickness=1).pack(side="left", padx=6)
        self.button(crow, _("Start check"), self.start_check, primary=True).pack(side="right")
        self.select_check(self.check_mode)
        cw.update_idletasks()
        x = max(20, self.root.winfo_rootx() + (self.root.winfo_width() - cw.winfo_reqwidth()) // 2)
        y = max(20, self.root.winfo_rooty() + 80)
        cw.geometry(f"+{x}+{y}")
        apply_titlebar_theme(cw)
        cw.lift()
        cw.focus_set()

    def select_check(self, key):
        self.check_mode = key
        for k, b in self.chk_btns.items():
            on = k == key
            b._border = ACCENT if on else LINE
            b.config(bg=ACCENT_SOFT if on else SUNKEN, fg=ACCENT_INK if on else MUTED,
                     font=("Segoe UI Semibold", 9) if on else F_SMALL)
        if key == "custom":
            self.own_frame.pack(fill="x", padx=16, pady=(8, 0), before=self.chk_anchor)
        else:
            self.own_frame.pack_forget()

    def toggle_check(self):
        if self.is_running:
            return
        if self.chk_open and self.chk_win is not None:
            try:
                self.own_co_val = self.own_co_var.get()
                self.own_ppt_val, self.own_tdc_val, self.own_edc_val = self.own_ppt_var.get(), self.own_tdc_var.get(), self.own_edc_var.get()
                self.check_min_val = self.check_min_var.get()
                self.chk_win.destroy()
            except Exception:
                pass
            self.chk_win = None
            self.chk_open = False
        else:
            self._build_check_popup()
            self.chk_open = True

    # ------------------------------------------------------------------ Stress Pack & PawnIO popup
    def _ui(self, fn):
        try:
            self.root.after(0, fn)
        except Exception:
            pass

    def refresh_pack_status(self):
        def work():
            st = stress_pack.status(autotuner.WORK_DIR)
            self._ui(lambda: self._apply_pack_status(st))
        threading.Thread(target=work, daemon=True).start()

    def _apply_pack_status(self, st):
        self.pack_st = st
        extras = []
        if st.get("prime95_ok"):
            extras.append("Prime95")
        if st.get("ycruncher_ok"):
            extras.append("y-cruncher")
        if st.get("pawnio_ok"):
            self.pack_led.set(LED_OK)
            txt = _("Ready") + (f" (+ {', '.join(extras)})" if extras else "")
            self.pack_text.config(text=txt, fg=TEXT)
            self.pack_btn.config(text=_("Options …"))
        else:
            self.pack_led.set(LED_WARN)
            self.pack_text.config(text=_("PawnIO setup needed"), fg=MUTED)
            self.pack_btn.config(text=_("Set up …"))
        if self.pack_win is not None:
            self._fill_pack_popup()

    def open_pack_popup(self):
        if self.is_running:
            return
        if self.pack_win is not None:
            self.pack_win.lift()
            return
        self.pack_win = w = tk.Toplevel(self.root)
        w.title(_("Stress Pack & PawnIO"))
        w.configure(bg=SURFACE)
        w.transient(self.root)
        w.resizable(False, False)
        w.protocol("WM_DELETE_WINDOW", self._close_pack_popup)
        self.pack_body = tk.Frame(w, bg=SURFACE, width=480)
        self.pack_body.pack(fill="both", expand=True, padx=20, pady=16)
        self._fill_pack_popup()
        w.update_idletasks()
        x = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - w.winfo_reqwidth()) // 2)
        y = self.root.winfo_rooty() + 60
        w.geometry(f"+{x}+{y}")
        apply_titlebar_theme(w)
        w.focus_set()

    def _close_pack_popup(self):
        if self.pack_busy:
            return
        if self.pack_win is not None:
            self.pack_win.destroy()
        self.pack_win = None

    def _fill_pack_popup(self, msg=None, msg_color=None):
        b = self.pack_body
        for c in b.winfo_children():
            c.destroy()
        st = self.pack_st or stress_pack.status(autotuner.WORK_DIR)
        cands = st.get("local_candidates") or {}

        tk.Label(b, text=_("Stress Pack & PawnIO"), font=F_HEAD, fg=TEXT, bg=SURFACE, anchor="w").pack(fill="x")
        tk.Label(b, text=_(
            "Built-in zen5_stress.exe (native 512-bit AVX-512F + VNNI AI-GEMM, 4K–64K FFT, Boost-Trap, C6 Transients & "
            "Cross-CCD Core-Hopping) is ready out of the box. Everything below downloads from official sources with one click."
        ), font=F_SMALL, fg=MUTED, bg=SURFACE, anchor="w", justify="left", wraplength=450).pack(fill="x", pady=(4, 8))

        all_ready = st.get("pawnio_ok") and st.get("prime95_ok") and st.get("ycruncher_ok")
        if not all_ready:
            self.button(b, _("1-Click Setup All (PawnIO + Prime95 + y-cruncher)"),
                        lambda: self._run_pack_job(stress_pack.install_all_packs), primary=True).pack(fill="x", padx=16, pady=(0, 8))

        self._group(b, _("1. PawnIO Driver & RyzenSMU Module (Required for Live SMU)"))
        p_ok = st.get("pawnio_ok")
        tk.Label(b, text=(_("Status: Ready") if p_ok else _("PawnIO driver / RyzenSMU.bin setup needed.")),
                 font=F_SMALL, fg=TAG_OK if p_ok else TAG_WARN, bg=SURFACE, anchor="w").pack(fill="x", padx=16, pady=(0, 4))
        prow = tk.Frame(b, bg=SURFACE)
        prow.pack(fill="x", padx=16, pady=(0, 6))
        if not p_ok:
            self.button(prow, _("Download & install PawnIO"), lambda: self._run_pack_job(stress_pack.install_pawnio)).pack(side="left", fill="x", expand=True, padx=(0, 4))
            self.button(prow, _("Download RyzenSMU.bin"), lambda: self._run_pack_job(stress_pack.download_ryzensmu_module)).pack(side="left", fill="x", expand=True, padx=(4, 0))
        else:
            self.button(prow, _("Update RyzenSMU.bin"), lambda: self._run_pack_job(stress_pack.download_ryzensmu_module)).pack(side="left", fill="x", expand=True)

        self._group(b, _("2. Prime95 SSE Engine (Recommended – peak single-core boost)"))
        tk.Label(b, text=_("Status: Installed") if st.get("prime95_ok") else _("Status: Not installed (optional)"),
                 font=F_SMALL, fg=TAG_OK if st.get("prime95_ok") else MUTED, bg=SURFACE, anchor="w").pack(fill="x", padx=16, pady=(0, 4))
        r95 = tk.Frame(b, bg=SURFACE)
        r95.pack(fill="x", padx=16, pady=(0, 6))
        if not st.get("prime95_ok"):
            self.button(r95, _("Download Prime95"), lambda: self._run_pack_job(stress_pack.install_prime95)).pack(side="left", fill="x", expand=True, padx=(0, 4))
            if cands.get("prime95"):
                self.button(r95, _("Import local Prime95"), lambda p=cands["prime95"]: self._import_pack("prime95", p)).pack(side="left", fill="x", expand=True, padx=(0, 4))
            self.button(r95, _("Select folder …"), lambda: self._browse_pack("prime95")).pack(side="left", fill="x", expand=True)
        else:
            self.button(r95, _("Remove Prime95"), lambda: self._remove_pack("prime95")).pack(side="left", fill="x", expand=True)

        self._group(b, _("3. y-cruncher Zen 5 AVX-512 (Recommended – BKT / BBP / SFTv4 / VT3)"))
        tk.Label(b, text=_("Status: Installed") if st.get("ycruncher_ok") else _("Status: Not installed (optional)"),
                 font=F_SMALL, fg=TAG_OK if st.get("ycruncher_ok") else MUTED, bg=SURFACE, anchor="w").pack(fill="x", padx=16, pady=(0, 4))
        ryc = tk.Frame(b, bg=SURFACE)
        ryc.pack(fill="x", padx=16, pady=(0, 8))
        if not st.get("ycruncher_ok"):
            self.button(ryc, _("Download y-cruncher"), lambda: self._run_pack_job(stress_pack.install_ycruncher)).pack(side="left", fill="x", expand=True, padx=(0, 4))
            if cands.get("ycruncher"):
                self.button(ryc, _("Import local y-cruncher"), lambda p=cands["ycruncher"]: self._import_pack("ycruncher", p)).pack(side="left", fill="x", expand=True, padx=(0, 4))
            self.button(ryc, _("Select folder …"), lambda: self._browse_pack("ycruncher")).pack(side="left", fill="x", expand=True)
        else:
            self.button(ryc, _("Remove y-cruncher"), lambda: self._remove_pack("ycruncher")).pack(side="left", fill="x", expand=True)

        self.pack_bar = AppleProgressBar(b, height=8, bg=SURFACE)
        self.pack_msg = tk.Label(b, text=msg or "", font=F_SMALL, fg=msg_color or MUTED, bg=SURFACE,
                                 anchor="w", justify="left", wraplength=450)
        if msg:
            self.pack_msg.pack(fill="x", padx=16, pady=(2, 6))

        foot = tk.Frame(b, bg=SURFACE)
        foot.pack(fill="x", padx=16, pady=(6, 0))
        self.pack_foot = foot
        self.button(foot, _("Self-test zen5_stress (5 s)"), self._selftest_stress).pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.button(foot, _("Close"), self._close_pack_popup).pack(side="left", fill="x", expand=True, padx=(4, 0))

    def _run_pack_job(self, fn):
        if self.pack_busy or self.is_running:
            return
        self.pack_busy = True
        if self.pack_win:
            self.pack_msg.config(text=_("Downloading & setting up …"), fg=MUTED)
            self.pack_msg.pack(fill="x", padx=16, pady=(2, 4), before=self.pack_foot)
            self.pack_bar.pack(fill="x", padx=16, pady=(0, 8), before=self.pack_foot)
            self.pack_bar.set(0.05)

        def prog(frac, text):
            self._ui(lambda: (self.pack_bar.set(frac), self.pack_msg.config(text=text, fg=MUTED)) if self.pack_win else None)

        def work():
            ok, msg = fn(autotuner.WORK_DIR, progress=prog, log=self.append_log)
            st = stress_pack.status(autotuner.WORK_DIR)
            def done():
                self.pack_busy = False
                self._apply_pack_status(st)
                self.refresh_status()
                self.write_log(f"[PACK] {msg}")
                if self.pack_win:
                    self._fill_pack_popup(msg, TAG_OK if ok else TAG_ERR)
            self._ui(done)
        threading.Thread(target=work, daemon=True).start()

    def _import_pack(self, kind, src):
        ok, msg = stress_pack.import_folder(autotuner.WORK_DIR, kind, src)
        self.write_log(f"[PACK] {msg}")
        self.refresh_pack_status()
        if self.pack_win:
            self.root.after(150, lambda: self._fill_pack_popup(msg, TAG_OK if ok else TAG_ERR))

    def _browse_pack(self, kind):
        folder = filedialog.askdirectory(title=f"Select {kind} folder", parent=self.pack_win)
        if folder:
            self._import_pack(kind, folder)

    def _remove_pack(self, kind):
        stress_pack.remove_pack(autotuner.WORK_DIR, kind)
        self.write_log(f"[PACK] Removed {kind}.")
        self.refresh_pack_status()

    def _selftest_stress(self):
        self.pack_busy = True
        if self.pack_win:
            self._fill_pack_popup(_("Running 5 s bit-exact AVX-512/AI self-test on zen5_stress.exe …"), MUTED)
        def work():
            try:
                p = subprocess.run([autotuner.STRESS_EXE, "--mode", "full", "--core", "0", "--seconds", "5"],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                                   creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0)
                lines = [l for l in (p.stdout or "").splitlines() if l.startswith("{")]
                r = json.loads(lines[-1]) if lines else {"ok": False, "failed_stage": "no output"}
            except Exception as e:
                r = {"ok": False, "failed_stage": str(e)}
            def done():
                self.pack_busy = False
                if r.get("ok"):
                    m = _("OK – {cycles} cycles verified bit-for-bit ({gops:.1f} GOPS, AVX-512={a}, 0 errors).").format(
                        cycles=r.get("cycles", 0), gops=r.get("gops", 0.0), a="ON" if r.get("avx512") else "OFF")
                    self.write_log(f"[OK] zen5_stress self-test: {m}")
                    if self.pack_win:
                        self._fill_pack_popup(m, TAG_OK)
                else:
                    m = _("Self-test failed: {why}").format(why=r.get("failed_stage", "error"))
                    self.write_log(f"[ERROR] {m}")
                    if self.pack_win:
                        self._fill_pack_popup(m, TAG_ERR)
            self._ui(done)
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------------ selection & status
    def select_goal(self, key):
        if self.is_running:
            return
        self.goal = key
        for k, _name, hint in _goals():
            b = self.goal_btns[k]
            on = k == key
            b._border = ACCENT if on else LINE
            b.config(bg=ACCENT_SOFT if on else SUNKEN, activebackground=ACCENT_SOFT_HI if on else LINE_STRONG,
                     fg=ACCENT_INK if on else MUTED, activeforeground=ACCENT_INK if on else TEXT,
                     font=F_BODY_B if on else F_BODY)
            if on:
                self.goal_hint.config(text=hint)
        self._update_start_hint()

    def select_preset(self, key, confirm=True):
        if self.is_running:
            return
        if confirm and key != "safe" and not self._edge_optin:
            if not self._edge_search_optin():
                return
        self.preset = key
        for k, _name, hint in _presets():
            b = self.preset_btns[k]
            on = k == key
            b._border = ACCENT if on else LINE
            b.config(bg=ACCENT_SOFT if on else SUNKEN, activebackground=ACCENT_SOFT_HI if on else LINE_STRONG,
                     fg=ACCENT_INK if on else MUTED, activeforeground=ACCENT_INK if on else TEXT,
                     font=F_BODY_B if on else F_BODY)
            if on:
                self.preset_hint.config(text=hint)
        self._update_start_hint()

    def _update_start_hint(self):
        try:
            mins = smart_engine.estimate_minutes(self.preset, power_mode=self.power_mode)
        except Exception:
            mins = 130
        h, m = divmod(int(mins), 60)
        span = f"{h} h {m:02d} min" if h else f"{m} min"
        self.start_hint.config(text=_("Estimated time: about {m} (16 cores · Dual-CCD). Leave the PC idle while tuning.").format(m=span))

    def refresh_status(self):
        def work():
            info = autotuner.detect_cpu_info()
            self._ui(lambda: self._apply_status(info))
        threading.Thread(target=work, daemon=True).start()

    def _apply_status(self, info):
        self.cpu_info = info or {}
        if not info or not info.get("ok"):
            self.status_led.set(LED_BAD)
            self.status_lbl.config(text=_("Bridge missing or failed"), fg=TAG_ERR)
            return
        brand = info.get("brand") or "Unknown CPU"
        if not info.get("is_supported"):
            self.status_led.set(LED_BAD)
            self.status_lbl.config(text=_("Unsupported CPU: {cpu}").format(cpu=brand[:28]), fg=TAG_ERR)
            self.start_btn.config(state="disabled")
            self.set_headline(
                _("Unsupported CPU"),
                _("v1.1 is hardware-verified for AMD Ryzen 9 9950X (more Ryzen 9000 CPUs follow one by one).\nDetected: {cpu}").format(cpu=brand),
            )
            return
        self.start_btn.config(state="normal")
        if not info.get("admin"):
            self.status_led.set(LED_WARN)
            self.status_lbl.config(text=_("Ryzen 9 9950X · Run as Administrator"), fg=TAG_WARN)
            if not self.is_running:
                self.start_btn.config(text=_("Restart as Administrator"), command=self.relaunch_as_admin)
        elif not info.get("pawnio_ready"):
            self.status_led.set(LED_WARN)
            self.status_lbl.config(text=_("Ryzen 9 9950X · Set up PawnIO"), fg=TAG_WARN)
            if not self.is_running:
                self.start_btn.config(text=_("1-Click Setup (PawnIO)"), command=self.open_pack_popup)
        else:
            self.status_led.set(LED_OK)
            avx = "AVX-512" if info.get("has_avx512") else "AVX2"
            self.status_lbl.config(text=f"Ryzen 9 9950X · {avx} · " + _("Ready"), fg=TEXT)
            if not self.is_running:
                self.start_btn.config(text=_("Start"), command=self.start_tuning)

        # Pre-display AMD hardware CPPC ranks & active BIOS CO on idle cells
        ranks = info.get("cppc_ranks") or []
        bios_co = info.get("bios_co") or []
        if len(ranks) == 16 and not self._last_result and not self.is_running:
            for c in range(16):
                co_val = int(bios_co[c]) if len(bios_co) == 16 else 0
                self._render_core_cell({"id": c, "ccd": 0 if c < 8 else 1, "cppc": ranks[c], "co": co_val})
            if len(bios_co) == 16 and any(v != 0 for v in bios_co):
                c0 = sum(bios_co[:8]) / 8.0
                c1 = sum(bios_co[8:16]) / 8.0
                self.metric["active_co"].set(f"{c0:.1f} / {c1:.1f}")

    def set_headline(self, title, sub=""):
        self.headline.config(text=title)
        self.subline.config(text=sub)

    def set_phase(self, active_key):
        order = [k for k, _ in _phases()]
        idx = order.index(active_key) if active_key in order else -1
        for i, key in enumerate(order):
            led, lbl, _txt = self.phase_w[key]
            if idx < 0:
                led.set(LED_OFF)
                lbl.config(fg=FAINT)
            elif i < idx or active_key == "completed":
                led.set(LED_OK)
                lbl.config(fg=TEXT)
            elif i == idx:
                led.set(ACCENT)
                lbl.config(fg=ACCENT_INK)
            else:
                led.set(LED_OFF)
                lbl.config(fg=FAINT)
        pt = _phase_text()
        if active_key in pt and active_key != "completed":
            self.set_headline(*pt[active_key])

    # ------------------------------------------------------------------ 16-Core Dual-CCD Matrix live updates
    def _render_core_cell(self, cs):
        c = int(cs.get("id", 0))
        if c not in self.core_cells:
            return
        self._core_cache[c].update(cs)
        cell = self.core_cells[c]
        co = int(self._core_cache[c].get("co", 0))
        tier = self._core_cache[c].get("tier", "–")
        cppc = self._core_cache[c].get("cppc")
        st = self._core_cache[c].get("status", "idle")

        cell["co"].config(text=f"{co:+d}" if co != 0 else "0", fg=ACCENT_INK if co < 0 else TEXT)
        tier_colors = {"Gold": LED_OK, "Silver": ACCENT_INK, "Bronze": "#E09F5A"}
        cell["tier"].config(text=_(tier) if tier in tier_colors else "–", fg=tier_colors.get(tier, FAINT))
        cell["sub"].config(text=f"#{cppc}" if cppc is not None else "")

        led_map = {
            "idle": LED_OFF, "testing": ACCENT, "done": LED_OK, "adjusted": LED_WARN,
        }
        cell["led"].set(led_map.get(st, LED_OFF))
        border_col = ACCENT if st == "testing" else (LED_WARN if st == "adjusted" else LINE)
        cell["box"].config(highlightbackground=border_col)

    def on_core_update(self, cs):
        self._ui(lambda d=dict(cs): self._render_core_cell(d))

    def on_telemetry(self, t):
        def upd():
            if t.get("tdie_c"):
                self.metric["tdie_c"].set(f"{t['tdie_c']:.1f} °C")
            if t.get("pkg_power_w"):
                self.metric["pkg_power_w"].set(f"{t['pkg_power_w']:.0f} W")
            if t.get("max_mhz"):
                self.metric["max_mhz"].set(f"{t['max_mhz']:.0f} MHz")
            cores = t.get("cores") or []
            if len(cores) >= 16:
                c0 = sum(int(x.get("co", 0)) for x in cores[:8]) / 8.0
                c1 = sum(int(x.get("co", 0)) for x in cores[8:16]) / 8.0
                self.metric["active_co"].set(f"{c0:.1f} / {c1:.1f}")
        self._ui(upd)

    def on_progress(self, frac, stage, rem_s):
        def upd():
            self.progress.set(frac)
            self.progress_pct.config(text=f"{int(round(frac * 100))} %")
            if rem_s > 60:
                self.eta_lbl.config(text=_("~{m} min left").format(m=max(1, rem_s // 60)))
            elif rem_s > 0:
                self.eta_lbl.config(text=_("~{s} s left").format(s=rem_s))
            else:
                self.eta_lbl.config(text="")
            if stage:
                self.set_phase(stage)
        self._ui(upd)

    # ------------------------------------------------------------------ logging
    def write_log(self, msg):
        tag = None
        if "[OK]" in msg or "COMPLETE" in msg or "PASS" in msg:
            tag = "ok"
        elif "[ERROR]" in msg or "FAIL" in msg:
            tag = "err"
        elif "[STRETCH]" in msg or "[WARN]" in msg or "[SELF-HEAL]" in msg or "[WHEA" in msg or "[WALL]" in msg or "[GUARD]" in msg:
            tag = "warn"
        elif "===" in msg or "---" in msg:
            tag = "hdr"
        elif "GOPS" in msg or "[CCD" in msg or "[Prime95" in msg or "[y-cruncher" in msg:
            tag = "tele"
        self.log_text.config(state="normal")
        self.log_text.insert("end", msg + "\n", tag)
        self.log_text.see("end")
        self.log_text.config(state="disabled")
        self.lastline.config(text=msg[:115])

    def append_log(self, msg):
        self._ui(lambda m=msg: self.write_log(m))

    def toggle_details(self):
        self.details_open = not self.details_open
        if self.details_open:
            self.log_frame.pack(fill="both", expand=True, pady=(0, 4))
            self.details_lbl.config(text=_("▾  Hide technical details"))
        else:
            self.log_frame.pack_forget()
            self.details_lbl.config(text=_("▸  Show technical details"))

    # ------------------------------------------------------------------ tuning execution
    def preflight_dialog(self):
        items = preflight.scan()
        if not items:
            return True
        listing = "\n".join(f"• {e['name']}: {e['reason']}" for e in items[:10])
        ans = messagebox.askyesnocancel(
            _("Background programs found"),
            _("These programs can distort Ryzen 9000 boost measurements or fight over SMU access:\n\n{list}\n\n"
              "Close them now? (Yes = close & start, No = start anyway, Cancel = abort)").format(list=listing),
            parent=self.root,
        )
        if ans is None:
            return False
        if ans:
            left = preflight.close(items)
            if left:
                self.write_log(f"[WARN] Still running after force-close: {', '.join(left)}")
                if not messagebox.askyesno(
                    _("Background programs found"),
                    _("Still running (protected/service): {left}\n\nStart tuning anyway?").format(left=", ".join(left)),
                    parent=self.root,
                ):
                    return False
        return True

    def start_tuning(self, auto=False):
        """auto=True: continuation after a reboot (the 30 s countdown already informed the user)."""
        if self.is_running:
            return
        if not autotuner.is_admin():
            messagebox.showwarning(_("Administrator required"), _("Please run Ryzen 9000 Sweet-Spot Tuner as Administrator."), parent=self.root)
            return
        info = autotuner.detect_cpu_info()
        self._apply_status(info)
        if not info.get("is_supported"):
            messagebox.showerror(_("Unsupported CPU"), _("v1.1 currently supports AMD Ryzen 9 9950X."), parent=self.root)
            return
        if not info.get("pawnio_ready"):
            self.open_pack_popup()
            return
        if not auto and self.preset == "safe" and info.get("bios_co") and all(int(v) >= 0 for v in info["bios_co"]):
            if not self._styled_confirm(
                    _("BIOS Curve Optimizer is 0"),
                    _("BIOS-safe validates your own BIOS Curve Optimizer values. On this PC they are 0 on every core, "
                      "so this run can only confirm stock stability - it will not gain any performance."),
                    _("To find better values, choose Safest, Standard or Maximum (edge search). Or set a Curve "
                      "Optimizer in the BIOS first and run BIOS-safe afterwards."),
                    ok_text=_("Start anyway"), cancel_text=_("Back")):
                return
        if not auto and not self.preflight_dialog():
            return
        if not auto and not messagebox.askokcancel(
            _("Before you start"),
            _("Please check two BIOS settings first:\n\n"
              "• Curve Shaper: set to Auto (no manual offsets). Its offsets add on top of the Curve Optimizer "
              "values this tool measures and can cause hard locks during the search.\n"
              "• Keep PBO limits, boost override and EXPO as you want to use them every day.\n\n"
              "The result is only valid with exactly these BIOS settings. A frozen PC during the edge search is "
              "possible and harmless: reboot, start the tuner again with the same settings – it continues "
              "where it stopped.\n\nStart now?"),
            parent=self.root,
        ):
            return

        self.is_running = True
        self._last_result = None
        self.share_row.pack_forget()
        self.info_bios_link.pack_forget()
        self.start_btn.config(text=_("Stop"), command=self.stop_tuning, bg=LED_BAD, activebackground="#C22B30", fg="#FFFFFF")
        self.log_text.config(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.config(state="disabled")
        for c in range(16):
            self._render_core_cell({"id": c, "ccd": 0 if c < 8 else 1, "tier": "–", "co": 0, "status": "idle"})

        try:
            co_floor = int(self.co_floor_val)
        except ValueError:
            co_floor = -50
        try:
            tcap = int(float(self.thermal_cap_val))
        except ValueError:
            tcap = 90
        try:
            man_lim = (int(self.man_ppt), int(self.man_tdc), int(self.man_edc))
        except ValueError:
            man_lim = smart_engine.STOCK_LIMITS

        settings = {
            "preset": self.preset, "goal": self.goal, "power_mode": self.power_mode, "co_floor": co_floor,
            "thermal_cap": tcap, "manual_limits": list(man_lim), "p95": self.opt_p95, "yc": self.opt_yc,
            "weak_first": self.opt_weak_first, "autostart": self.opt_auto,
        }
        if autotuner.save_resume_request(settings) and autotuner.register_resume_task():
            self.write_log("[i] Auto-resume armed: if the PC freezes, the tuner reopens after the next Windows logon "
                           "and continues after a 30 s countdown (can be cancelled).")

        def worker():
            res = err = None
            try:
                self.tuner = autotuner.AutoTuner(
                    preset=self.preset, goal=self.goal, co_floor=co_floor, thermal_cap_c=tcap,
                    power_mode=self.power_mode, manual_limits=man_lim,
                    use_prime95=self.opt_p95, use_ycruncher=self.opt_yc,
                    weak_first=self.opt_weak_first, autostart=self.opt_auto,
                    log_cb=self.append_log, progress_cb=self.on_progress,
                    tele_cb=self.on_telemetry, core_cb=self.on_core_update,
                )
                res = self.tuner.run_tuning()
            except Exception as e:
                err = str(e)
                self.append_log(f"[ERROR] {err}")
                try:
                    if not (self.tuner and self.tuner.restore_bios_snapshot()):
                        autotuner.run_bridge(["--reset"])
                except Exception:
                    pass
            autotuner.clear_resume_request()   # run is over (stable, stopped or failed) -> no auto-resume
            status = ("error" if err else "stable" if (res and res.get("ok") and res.get("stable"))
                      else "stopped" if (res and res.get("aborted")) else "not stable")
            autotuner.log_run_end(status)

            def finish():
                self.is_running = False
                self.start_btn.config(text=_("Start"), command=self.start_tuning, bg=ACCENT,
                                      activebackground=ACCENT_HI, fg=PRIMARY_FG, activeforeground=PRIMARY_FG)
                if err:
                    self.set_phase(None)
                    self.set_headline(_("Tuning stopped"), err)
                elif res and res.get("ok") and res.get("stable"):
                    self._last_result = res
                    self.show_result(res, last=False)
                elif res and res.get("aborted"):
                    self.set_phase(None)
                    self.set_headline(_("Stopped"), _("Tuning stopped safely – your original BIOS values were restored automatically."))
                else:
                    self.set_phase(None)
                    self.set_headline(_("Not stable"), _("Open technical details for diagnostics."))
            self._ui(finish)

        threading.Thread(target=worker, daemon=True).start()

    def stop_tuning(self):
        if self.tuner:
            self.tuner.stop()
            self.write_log("[i] Stop requested – finishing current step safely ...")

    def start_check(self):
        if self.is_running:
            return
        if not self.cpu_info.get("is_supported") or not autotuner.is_admin() or not self.cpu_info.get("pawnio_ready"):
            messagebox.showwarning(_("Not ready"), _("Run as Administrator on a supported Ryzen 9000 CPU with PawnIO ready."), parent=self.chk_win or self.root)
            return
        mode = self.check_mode
        try:
            mins = max(1, min(240, int(self.check_min_var.get())))
        except ValueError:
            mins = 5
        custom_co = [0] * 16
        custom_lim = smart_engine.STOCK_LIMITS
        if mode == "custom":
            try:
                parts = [int(x.strip()) for x in self.own_co_var.get().replace(" ", ",").split(",") if x.strip()]
                if len(parts) == 1:
                    custom_co = [max(-50, min(0, parts[0]))] * 16
                elif len(parts) == 16:
                    custom_co = [max(-50, min(0, v)) for v in parts]
                else:
                    raise ValueError
                custom_lim = (int(self.own_ppt_var.get()), int(self.own_tdc_var.get()), int(self.own_edc_var.get()))
            except ValueError:
                messagebox.showwarning(_("Stability check"), _("Enter 1 CO value (e.g. -20) or 16 comma-separated values (-50..0)."), parent=self.chk_win)
                return

        self.toggle_check()
        self.is_running = True
        self.start_btn.config(text=_("Stop"), command=self.stop_tuning, bg=LED_BAD, activebackground="#C22B30", fg="#FFFFFF")
        self.set_headline(_("Running Zen 5 stability check"), _("Torture-testing all 16 cores with AVX-512, AI-GEMM & Cross-CCD Core-Hopping ({m} min) ...").format(m=mins))

        def worker():
            res = None
            try:
                self.tuner = autotuner.AutoTuner(
                    autostart=self.opt_auto, log_cb=self.append_log,
                    progress_cb=self.on_progress, tele_cb=self.on_telemetry, core_cb=self.on_core_update,
                )
                res = self.tuner.run_check(mode=mode, custom_co=custom_co, custom_limits=custom_lim, minutes=mins)
            except Exception as e:
                self.append_log(f"[ERROR] Stability check failed: {e}")

            def done():
                self.is_running = False
                self.start_btn.config(text=_("Start"), command=self.start_tuning, bg=ACCENT,
                                      activebackground=ACCENT_HI, fg=PRIMARY_FG, activeforeground=PRIMARY_FG)
                if res and res.get("ok"):
                    self.set_phase("completed")
                    self.set_headline(_("Stability check: STABLE"),
                                      _("Zero bit errors & zero WHEA events in {m} min (max {t} °C).").format(m=mins, t=res.get("max_temp", 0)))
                    if mode == "custom" and messagebox.askyesno(
                        _("Keep these values?"),
                        _("All 16 cores passed.\n\nApply now and at every Windows start?"),
                        parent=self.root,
                    ):
                        threading.Thread(target=self.tuner.keep_checked_values, daemon=True).start()
                elif res and res.get("ok") is False:
                    self.set_phase(None)
                    self.set_headline(_("Stability check: NOT STABLE"), res.get("why", ""))
                else:
                    self.set_phase(None)
                    self.set_headline(_("Check stopped"), (res or {}).get("why", ""))
            self._ui(done)

        threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------------------ Results, factory reset & BIOS restore
    def show_result(self, r, last=False):
        co = r.get("co", [0] * 16)
        tiers = r.get("tiers") or ["Silver"] * len(co)
        cppc = r.get("cppc_ranks") or [0] * len(co)
        lim = r.get("limits", {"ppt_w": 230, "tdc_a": 160, "edc_a": 225})
        for c in range(min(16, len(co))):
            self._render_core_cell({
                "id": c, "ccd": 0 if c < 8 else 1, "tier": tiers[c], "cppc": cppc[c], "co": co[c], "status": "done",
            })
        if len(co) >= 16:
            c0 = sum(co[:8]) / 8.0
            c1 = sum(co[8:16]) / 8.0
            self.metric["active_co"].set(f"{c0:.1f} / {c1:.1f}")
        fin = r.get("final") or {}
        if fin:
            self.metric["tdie_c"].set(f"{fin.get('max_temp', 0):.1f} °C")
            self.metric["pkg_power_w"].set(f"{fin.get('avg_w', 0):.0f} W")
            self.metric["max_mhz"].set(f"{fin.get('eff_mhz', 0):.0f} MHz")

        self.set_phase("completed")
        self.progress.set(1.0)
        self.progress_pct.config(text="100 %")
        self.set_headline(
            _("Your Ryzen 9 9950X Sweet-Spot is active") if not last else _("Last verified Sweet-Spot active"),
            f"CCD0: {co[:8]}  ·  CCD1: {co[8:16]}  ·  {lim['ppt_w']}W / {lim['tdc_a']}A / {lim['edc_a']}A",
        )
        self.info_title.config(text=_("Measured before vs. after (32T Zen 5 AVX-512 / AI-GEMM)"))
        base = r.get("baseline") or {}
        self.info_text.config(text=_(
            "Speed: {b_g:.1f} → {f_g:.1f} GOPS ({gp:+.1f} %)  |  Power: {b_w:.0f} → {f_w:.0f} W ({dw:+.1f} W)  |  Temp: {b_t:.1f} → {f_t:.1f} °C ({dt:+.1f} °C)\n"
            "CCD0 (C0–C7): {c0}\n"
            "CCD1 (C8–C15): {c1}\n"
            "Applied silently at Windows logon & sleep resume (crash canary + WHEA / unexpected-shutdown self-healing), or enter them in BIOS from BIOS_Manuelle_Werte.txt."
        ).format(
            b_g=base.get("gops", 0), f_g=fin.get("gops", 0), gp=r.get("gain_pct", 0.0),
            b_w=base.get("avg_w", 0), f_w=fin.get("avg_w", 0), dw=r.get("watt_delta", 0.0),
            b_t=base.get("max_temp", 0), f_t=fin.get("max_temp", 0), dt=r.get("temp_delta", 0.0),
            c0=", ".join(f"C{i}:{co[i]}" for i in range(min(8, len(co)))),
            c1=", ".join(f"C{i}:{co[i]}" for i in range(8, min(16, len(co)))),
        ))
        self.info_bios_link.pack(anchor="w", padx=18, pady=(0, 10))
        self.share_row.pack(fill="x", pady=(8, 0))

    def show_last_result(self):
        try:
            with open(autotuner.STATE_FILE, encoding="utf-8") as f:
                st = json.load(f)
            r = st.get("result_plain")
            if st.get("phase") == "completed" and isinstance(r, dict) and r.get("ok"):
                self._last_result = r
                self.show_result(r, last=True)
        except Exception:
            pass

    def show_interrupted_run(self):
        req = autotuner.load_resume_request()
        if req and not self.is_running:
            self._auto_resume_prompt(req)
            return
        if self._show_autostart_paused():
            return
        pr = smart_engine.load_profile(autotuner.WORK_DIR).get("in_flight")
        if not pr:
            return
        if int(pr.get("core", 0) or 0) < 0:
            msg = _("The previous run was interrupted during an all-core test ({mode}).\n\n"
                    "Press Start again with the same settings – the run continues where it stopped and all cores "
                    "get +1 more voltage as a precaution.").format(mode=pr.get("mode") or "soak")
        else:
            msg = _("The previous run was interrupted during a test on Core {c} at CO {co}.\n\n"
                    "Press Start again with the same settings – the run continues where it stopped, and the Crash "
                    "Guard keeps Core {c} at least 5 steps away from the value that crashed.").format(
                c=pr.get("core"), co=pr.get("co"))
        messagebox.showinfo(_("Last run interrupted"), msg, parent=self.root)

    def _show_autostart_paused(self):
        """v1.1.4: tells the user when the logon task did NOT apply the tuned values (BIOS/AGESA update or
        repeated field crashes) and offers the re-validation. Returns True when a dialog was shown."""
        st = autotuner.autostart_state()
        if not st or not st.get("disabled") or self.is_running:
            return False
        if st.get("reason") == "firmware_changed":
            title = _("BIOS update detected")
            body = _("Your tuned values were measured on a different BIOS / AGESA. To keep the PC stable they were "
                     "not applied at logon - the CPU runs with your BIOS values.")
            note = _("Changed: {d}. Run BIOS-safe or a new tuning once - afterwards the values are applied "
                     "automatically again.").format(d=st.get("detail") or "-")
        else:
            title = _("Daily values paused")
            body = _("After repeated crashes or WHEA errors the tuned values are no longer applied at logon - the CPU "
                     "runs with your BIOS values.")
            note = _("Run BIOS-safe or a new tuning once to validate them again.")
        if self._styled_confirm(title, body, note, ok_text=_("Choose BIOS-safe"), cancel_text=_("Later")):
            self.select_preset("safe")
        return True

    def _styled_confirm(self, title, body, note="", ok_text=None, cancel_text=None, led=LED_WARN):
        """Modal yes/no dialog in the app's own look (logo header, version pill, LED note box, round buttons)."""
        w = tk.Toplevel(self.root)
        w.withdraw()
        w.title(title)
        w.configure(bg=LINE_STRONG)
        w.transient(self.root)
        w.resizable(False, False)
        inner = tk.Frame(w, bg=SURFACE)
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        top = tk.Frame(inner, bg=SURFACE)
        top.pack(fill="x", padx=22, pady=(16, 10))
        SpawnItemsLogo(top, size=22, bg=SURFACE).pack(side="left")
        tk.Label(top, text="SpawnItems", font=("Bahnschrift SemiBold Condensed", 14, "bold"),
                 fg=TEXT, bg=SURFACE).pack(side="left", padx=(7, 0))
        tk.Label(top, text="  " + APP_VERSION + "  ", font=("Segoe UI Semibold", 8),
                 fg=ACCENT_INK, bg=ACCENT_SOFT, pady=3).pack(side="right")
        tk.Frame(inner, bg=LINE, height=1).pack(fill="x", padx=22)
        tk.Label(inner, text=title, font=("Bahnschrift SemiBold Condensed", 21, "bold"),
                 fg=TEXT, bg=SURFACE, anchor="w").pack(fill="x", padx=22, pady=(14, 0))
        tk.Label(inner, text=body, font=F_BODY, fg=MUTED, bg=SURFACE, anchor="w", justify="left",
                 wraplength=440).pack(fill="x", padx=22, pady=(4, 0))
        if note:
            row_l = tk.Frame(inner, bg=SUNKEN, highlightbackground=LINE, highlightthickness=1)
            row_l.pack(fill="x", padx=22, pady=(12, 0))
            Led(row_l, led, bg=SUNKEN, size=14).pack(side="left", padx=(10, 8), pady=10)
            tk.Label(row_l, text=note, font=F_SMALL, fg=TEXT, bg=SUNKEN, anchor="w", justify="left",
                     wraplength=390).pack(side="left", fill="x", expand=True, pady=8, padx=(0, 10))
        row = tk.Frame(inner, bg=SURFACE)
        row.pack(fill="x", padx=22, pady=(18, 18))
        res = {"ok": False}

        def ok():
            res["ok"] = True
            w.destroy()

        self.button(row, cancel_text or _("Cancel"), w.destroy).pack(side="right", padx=(8, 0), ipadx=10)
        ok_btn = self.button(row, ok_text or _("OK"), ok, primary=True)
        ok_btn.pack(side="right", fill="x", expand=True)
        w.protocol("WM_DELETE_WINDOW", w.destroy)
        w.bind("<Escape>", lambda _e: w.destroy())
        w.bind("<Return>", lambda _e: ok())
        w.update_idletasks()
        x = max(20, self.root.winfo_rootx() + (self.root.winfo_width() - w.winfo_reqwidth()) // 2)
        y = max(20, self.root.winfo_rooty() + 80)
        w.geometry(f"+{x}+{y}")
        apply_titlebar_theme(w)
        w.deiconify()
        w.lift()
        ok_btn.focus_set()
        try:
            w.grab_set()
        except tk.TclError:
            pass
        self.root.wait_window(w)
        return res["ok"]

    def _edge_search_optin(self):
        """v1.1.4: the edge search (Safest / Standard / Maximum) is opt-in - asked once per app start."""
        ok = self._styled_confirm(
            _("Enable edge search?"),
            _("The edge search finds the real limit of every core and then adds a safety margin. That gives more "
              "performance than your BIOS values, but every core has to touch its limit once."),
            _("Expect several freezes during the run (on a 16-core CPU typically 5 to 10). They are harmless: "
              "press reset and log in, the tuner continues by itself and never re-tests a value that failed. "
              "BIOS-safe has no such risk."),
            ok_text=_("Enable edge search"), cancel_text=_("Stay on BIOS-safe"))
        if ok:
            self._edge_optin = True
            self.write_log("[i] Edge search enabled by the user (opt-in).")
        return ok

    def _auto_resume_prompt(self, req, seconds=30):
        """Hint + 30 s countdown before an interrupted run continues by itself (v1.1.4), in the app's own look
        (same frame, logo header, fonts, round buttons and progress pill as the startup banner)."""
        pr = smart_engine.load_profile(autotuner.WORK_DIR).get("in_flight") or {}
        last = ""
        try:
            if pr.get("core") is not None and int(pr["core"]) >= 0:
                last = _("Last test: Core {c} at CO {co}. The Crash Guard keeps this core at least 5 steps "
                         "away from that value.").format(c=pr.get("core"), co=pr.get("co"))
        except (TypeError, ValueError):
            pass
        w = tk.Toplevel(self.root)
        w.withdraw()
        w.title(_("Continue tuning"))
        w.configure(bg=LINE_STRONG)
        w.transient(self.root)
        w.resizable(False, False)
        inner = tk.Frame(w, bg=SURFACE)
        inner.pack(fill="both", expand=True, padx=1, pady=1)

        top = tk.Frame(inner, bg=SURFACE)
        top.pack(fill="x", padx=22, pady=(16, 10))
        SpawnItemsLogo(top, size=22, bg=SURFACE).pack(side="left")
        tk.Label(top, text="SpawnItems", font=("Bahnschrift SemiBold Condensed", 14, "bold"),
                 fg=TEXT, bg=SURFACE).pack(side="left", padx=(7, 0))
        tk.Label(top, text="  " + APP_VERSION + "  ", font=("Segoe UI Semibold", 8),
                 fg=ACCENT_INK, bg=ACCENT_SOFT, pady=3).pack(side="right")
        tk.Frame(inner, bg=LINE, height=1).pack(fill="x", padx=22)

        tk.Label(inner, text=_("Continue tuning"), font=("Bahnschrift SemiBold Condensed", 21, "bold"),
                 fg=TEXT, bg=SURFACE, anchor="w").pack(fill="x", padx=22, pady=(14, 0))
        tk.Label(inner, text=_("The last tuning run was interrupted - most likely the PC froze during the edge search. "
                               "This is expected and harmless."),
                 font=F_BODY, fg=MUTED, bg=SURFACE, anchor="w", justify="left", wraplength=440).pack(fill="x", padx=22, pady=(4, 0))
        if last:
            row_l = tk.Frame(inner, bg=SUNKEN, highlightbackground=LINE, highlightthickness=1)
            row_l.pack(fill="x", padx=22, pady=(12, 0))
            Led(row_l, LED_WARN, bg=SUNKEN, size=14).pack(side="left", padx=(10, 8), pady=10)
            tk.Label(row_l, text=last, font=F_SMALL, fg=TEXT, bg=SUNKEN, anchor="w", justify="left",
                     wraplength=390).pack(side="left", fill="x", expand=True, pady=8, padx=(0, 10))

        cnt = tk.Label(inner, text="", font=F_BODY_B, fg=ACCENT_INK, bg=SURFACE, anchor="w")
        cnt.pack(fill="x", padx=22, pady=(16, 6))
        bar = AppleProgressBar(inner, height=7, bg=SURFACE)
        bar.pack(fill="x", padx=22)

        row = tk.Frame(inner, bg=SURFACE)
        row.pack(fill="x", padx=22, pady=(16, 18))
        state = {"left": int(seconds), "job": None, "done": False}

        def close():
            state["done"] = True
            if state["job"] is not None:
                try:
                    w.after_cancel(state["job"])
                except Exception:
                    pass
            w.destroy()

        def go():
            if state["done"]:
                return
            close()
            self._resume_with(req.get("settings") or {})

        def cancel():
            if state["done"]:
                return
            close()
            autotuner.clear_resume_request()
            self.write_log("[i] Auto-resume cancelled. Press Start with the same settings to continue manually.")

        self.button(row, _("Cancel"), cancel).pack(side="right", padx=(8, 0), ipadx=10)
        go_btn = self.button(row, _("Continue now"), go, primary=True)
        go_btn.pack(side="right", fill="x", expand=True)

        def tick():
            if state["done"]:
                return
            if state["left"] <= 0:
                go()
                return
            cnt.config(text=_("Continuing automatically in {s} s with the same settings ...").format(s=state["left"]))
            bar.set(1.0 - (state["left"] - 1) / float(max(1, seconds)))
            state["left"] -= 1
            state["job"] = w.after(1000, tick)

        w.protocol("WM_DELETE_WINDOW", cancel)
        w.bind("<Escape>", lambda _e: cancel())
        w.bind("<Return>", lambda _e: go())
        w.update_idletasks()
        x = max(20, self.root.winfo_rootx() + (self.root.winfo_width() - w.winfo_reqwidth()) // 2)
        y = max(20, self.root.winfo_rooty() + 80)
        w.geometry(f"+{x}+{y}")
        apply_titlebar_theme(w)
        w.deiconify()
        w.lift()
        go_btn.focus_set()
        tick()

    def _arm_resume_test(self):
        """Dry run of the auto-resume chain on ANY PC (no Ryzen 9000 needed): logon task -> app -> countdown.
        Start: Ryzen9000_SweetSpot_Tuner.exe --test-resume, then restart Windows and log in."""
        if not autotuner.is_admin():
            messagebox.showwarning(_("Administrator required"), _("Please run Ryzen 9000 Sweet-Spot Tuner as Administrator."), parent=self.root)
            return
        ok = autotuner.save_resume_request({"dry_run": True}) and autotuner.register_resume_task()
        self.write_log(f"[TEST] Auto-resume test armed: {'OK' if ok else 'FAILED (task could not be created)'}")
        if ok:
            messagebox.showinfo(_("Auto-resume test"), _("Test armed. Restart Windows and log in: within about 30 s the tuner should open by itself "
                                                         "and show the countdown. Nothing is tuned in this test."), parent=self.root)
        else:
            messagebox.showerror(_("Auto-resume test"), _("The Windows logon task could not be created."), parent=self.root)

    def _resume_with(self, st):
        """Restores the settings of the interrupted run and starts it without the confirmation dialogs."""
        if st.get("dry_run"):
            autotuner.clear_resume_request()
            self.write_log("[TEST] Auto-resume test PASSED: logon task opened the tuner and the countdown finished.")
            messagebox.showinfo(_("Auto-resume test"), _("Test passed: the tuner reopened after logon and the countdown worked. "
                                                         "The logon task has been removed."), parent=self.root)
            return
        try:
            if st.get("preset"):
                self.select_preset(st["preset"], confirm=False)
            if st.get("goal"):
                self.select_goal(st["goal"])
        except Exception:
            pass
        if st.get("power_mode"):
            try:
                self.select_power(st["power_mode"])
            except Exception:
                self.power_mode = st["power_mode"]
        self.co_floor_val = str(st.get("co_floor", self.co_floor_val))
        self.thermal_cap_val = str(st.get("thermal_cap", self.thermal_cap_val))
        ml = st.get("manual_limits") or []
        if len(ml) == 3:
            self.man_ppt, self.man_tdc, self.man_edc = (str(int(x)) for x in ml)
        self.opt_p95 = bool(st.get("p95", self.opt_p95))
        self.opt_yc = bool(st.get("yc", self.opt_yc))
        self.opt_weak_first = bool(st.get("weak_first", self.opt_weak_first))
        self.opt_auto = bool(st.get("autostart", self.opt_auto))
        self.start_tuning(auto=True)

    def restore_bios_snapshot(self):
        if self.is_running:
            return
        t = self.tuner or autotuner.AutoTuner()
        ok = t.restore_bios_snapshot()
        autotuner.remove_autostart()
        if ok:
            self.write_log("[OK] Restored starting BIOS CO & PPT/TDC/EDC snapshot and removed logon task.")
            self.set_headline(_("BIOS snapshot restored"), _("Your original BIOS Curve Optimizer and PBO limits are active again."))
        else:
            self.write_log("[WARN] No BIOS snapshot saved yet; reboot restores BIOS values cleanly.")

    def reset_to_factory(self):
        if self.is_running:
            return
        r = autotuner.run_bridge(["--reset"])
        autotuner.remove_autostart()
        autotuner.clear_resume_request()   # v1.1.4: also removes the auto-resume logon task
        self._last_result = None
        self.share_row.pack_forget()
        self.info_bios_link.pack_forget()
        for c in range(16):
            self._render_core_cell({"id": c, "ccd": 0 if c < 8 else 1, "tier": "–", "co": 0, "status": "idle"})
        self.set_phase(None)
        self.progress.set(0.0)
        self.progress_pct.config(text="0 %")
        if r.get("ok"):
            self.write_log("[OK] Restored factory settings (CO 0 all 16 cores, 230 W / 160 A / 225 A) and removed startup task.")
            self.set_headline(_("Back to factory"), _("All 16 cores set to CO 0, AMD stock limits restored and startup task removed."))
        else:
            self.write_log(f"[WARN] Startup task removed; SMU reset note: {r.get('error', 'PawnIO not active')}")
            self.set_headline(_("Startup task removed"), _("On next reboot your CPU runs at BIOS defaults."))

    # ------------------------------------------------------------------ Export / Copy / Share
    def open_bios_file(self):
        if os.path.isfile(autotuner.BIOS_EXPORT_FILE):
            os.startfile(autotuner.BIOS_EXPORT_FILE)
        else:
            messagebox.showinfo(_("BIOS values"), _("Run tuning first to generate BIOS_Manuelle_Werte.txt."), parent=self.root)

    def open_debug_log(self):
        if os.path.isfile(autotuner.LOG_FILE):
            os.startfile(autotuner.LOG_FILE)

    def export_report(self):
        import datetime as _dt
        name = f"Ryzen9000_Tuner_Report_{_dt.datetime.now().strftime('%Y%m%d_%H%M')}.zip"
        dest = filedialog.asksaveasfilename(parent=self.root, initialdir=autotuner.WORK_DIR, initialfile=name,
                                            defaultextension=".zip", filetypes=[("ZIP", "*.zip")])
        if not dest:
            return
        try:
            cons = autotuner.export_report(dest)
        except OSError as e:
            messagebox.showerror(_("Export report"), str(e), parent=self.root)
            return
        self.write_log(f"[i] Report saved: {dest} | logs {cons['logs']}, interrupted {cons['interrupted_logs']}, "
                       f"guard locks {cons['guard_locks']}, other interruptions {cons['other_interruptions']}, "
                       f"consistent {'yes' if cons['ok'] else 'NO'}")
        self.lastline.config(text=_("Report saved."))

    def copy_log(self):
        txt = self.log_text.get("1.0", "end-1c")[-4000:]
        self.root.clipboard_clear()
        self.root.clipboard_append(txt)
        self.lastline.config(text=_("Log copied to clipboard."))

    def copy_result(self):
        r = self._last_result
        if not r:
            return
        co = r["co"]
        lim = r["limits"]
        txt = (
            f"AMD Ryzen 9000 Sweet-Spot Tuner {APP_VERSION} ({r.get('cpu')} · {r.get('preset')} / {r.get('goal')})\n"
            f"CCD0 (C0-C7): {', '.join(f'C{i}:{co[i]}' for i in range(8))}\n"
            f"CCD1 (C8-C15): {', '.join(f'C{i}:{co[i]}' for i in range(8, 16))}\n"
            f"Limits: PPT {lim['ppt_w']} W / TDC {lim['tdc_a']} A / EDC {lim['edc_a']} A\n"
            f"Measured: Speed {r.get('gain_pct', 0):+.1f}% | Power {r.get('watt_delta', 0):+.1f} W | Temp {r.get('temp_delta', 0):+.1f} °C"
        )
        self.root.clipboard_clear()
        self.root.clipboard_append(txt)
        self.lastline.config(text=_("Result copied to clipboard."))

    def share_gitlab(self):
        r = self._last_result
        if not r:
            return
        title = urllib.parse.quote(f"9950X Result ({r.get('preset')} / {r.get('goal')})")
        body = urllib.parse.quote(
            f"CPU: `{r.get('cpu')}`\n"
            f"CCD0 CO: `{r['co'][:8]}`\n"
            f"CCD1 CO: `{r['co'][8:16]}`\n"
            f"Limits: `{r['limits']}`\n"
            f"Speed: `{r.get('gain_pct', 0):+.1f}%` | Power: `{r.get('watt_delta', 0):+.1f} W` | Temp: `{r.get('temp_delta', 0):+.1f} °C`\n"
        )
        webbrowser.open(f"{GITLAB_REPO_URL}/-/issues/new?issue[title]={title}&issue[description]={body}")


def main():
    if os.name == "nt":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    Ryzen9000SweetSpotApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
