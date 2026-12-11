"""
SmilesPopup - select a SMILES string anywhere in Windows, press Ctrl+Alt+S,
and see the structure in a popup at the mouse cursor. Runs in the system tray.

Usage:
  SmilesPopup.exe                 normal (tray) mode
  SmilesPopup.exe --demo "CCO"    just show one popup for the given text (testing)

Settings: %APPDATA%\\SmilesPopup\\settings.json   Log: %APPDATA%\\SmilesPopup\\log.txt
Everything runs locally; structures never leave the machine.
"""
import base64
import json
import logging
import os
import queue
import sys
import threading
import traceback
import tkinter as tk
from tkinter import font as tkfont

import smiles_core as core

IS_WIN = sys.platform == "win32"
if IS_WIN:
    import winapi as w

APP = "SmilesPopup"
DATA_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP)
SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")
DEFAULTS = {
    "hotkey": "ctrl+alt+s",
    "show_properties": True,
    "watch_clipboard": False,
    "image_scale": 1.0,
}

os.makedirs(DATA_DIR, exist_ok=True)
logging.basicConfig(filename=os.path.join(DATA_DIR, "log.txt"), level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(APP)

BG = "#ffffff"
BAR = "#f3f4f6"
FG = "#1f2937"
MUTED = "#6b7280"
ACCENT = "#2563eb"
BORDER = "#c7cbd1"


# ====================================================================== settings
def load_settings():
    s = dict(DEFAULTS)
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            s.update(json.load(f))
    except FileNotFoundError:
        save_settings(s)
    except Exception:
        log.exception("Bad settings file; using defaults")
    return s


def save_settings(s):
    try:
        with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=2)
    except Exception:
        log.exception("Could not save settings")


# ====================================================================== popup window
class Popup:
    def __init__(self, app, result, at=None):
        self.app = app
        self.pinned = False
        self.closed = False
        self.was_foreground = False
        self.win = win = tk.Toplevel(app.root)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=BORDER)

        x, y = at or app.cursor()
        self.mon = app.monitor(x, y)
        scale = self.mon[4] * float(app.settings.get("image_scale", 1.0))

        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=1, pady=1)

        # ---- title bar (drag to move)
        bar = tk.Frame(body, bg=BAR)
        bar.pack(fill="x")
        found = result.found
        if found:
            title = found[0].canonical if len(found) == 1 else f"{len(found)} structures"
        else:
            title = "SMILES Popup"
        if len(title) > 60:
            title = title[:57] + "..."
        tl = tk.Label(bar, text=title, bg=BAR, fg=MUTED, font=app.f_small, anchor="w")
        tl.pack(side="left", padx=(8, 4), pady=3, fill="x", expand=True)
        self.pin_btn = self._bar_button(bar, "\U0001F4CC", self.toggle_pin, "Keep open")
        self._bar_button(bar, "✕", self.close, "Close (Esc)")
        for wdg in (bar, tl):
            wdg.bind("<ButtonPress-1>", self._drag_start)
            wdg.bind("<B1-Motion>", self._drag_move)

        if found:
            mols = [f.mol for f in found]
            try:
                png = core.render_png(mols, scale=scale)
            except Exception as e:
                log.exception("render failed")
                png = None
                found = []
                result.error = f"Could not draw structure:\n{e}"
        if found and png:
            self.png = png
            self.photo = tk.PhotoImage(data=base64.b64encode(png).decode("ascii"))
            tk.Label(body, image=self.photo, bg=BG, bd=0).pack(padx=6, pady=(4, 0))
            if app.settings.get("show_properties", True) and len(found) == 1:
                tk.Label(body, text=core.properties_line(found[0].mol), bg=BG, fg=FG,
                         font=app.f_small).pack(padx=8, pady=(2, 0))
            btns = tk.Frame(body, bg=BG)
            btns.pack(fill="x", padx=6, pady=6)
            self._button(btns, "Copy image", lambda: self.copy_image())
            self._button(btns, "Copy SMILES",
                         lambda: self.copy_text("\n".join(f.canonical for f in found), "SMILES"))
            if len(found) == 1:
                self._button(btns, "Copy molfile",
                             lambda: self.copy_text(core.mol_block(found[0].mol), "Molfile"))
            self.status = tk.Label(btns, text="", bg=BG, fg=ACCENT, font=app.f_small)
            self.status.pack(side="right", padx=4)
        else:
            tk.Label(body, text=result.error, bg=BG, fg=FG, font=app.f_normal,
                     justify="left", wraplength=int(420 * self.mon[4])).pack(padx=12, pady=10)
            win.after(5000, self.close)

        win.bind("<Escape>", lambda e: self.close())
        self._place(x, y)
        win.deiconify()
        win.lift()
        win.focus_force()
        if IS_WIN:
            win.after(10, lambda: w.bring_to_front(win))

    # ---- widgets
    def _bar_button(self, parent, text, cmd, tip):
        b = tk.Label(parent, text=text, bg=BAR, fg=MUTED, font=self.app.f_small,
                     padx=6, cursor="hand2")
        b.pack(side="right")
        b.bind("<Button-1>", lambda e: cmd())
        b.bind("<Enter>", lambda e: b.configure(fg=FG))
        b.bind("<Leave>", lambda e: b.configure(fg=ACCENT if (b is getattr(self, "pin_btn", None)
                                                                and self.pinned) else MUTED))
        return b

    def _button(self, parent, text, cmd):
        b = tk.Button(parent, text=text, command=cmd, font=self.app.f_small, relief="flat",
                      bg=BAR, fg=FG, activebackground="#e5e7eb", bd=0, padx=8, pady=3,
                      cursor="hand2")
        b.pack(side="left", padx=(0, 6))
        return b

    # ---- placement: next to the cursor, flipped/clamped to stay on the monitor
    def _place(self, x, y):
        self.win.update_idletasks()
        wdt, hgt = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        left, top, right, bottom, scale = self.mon
        off = int(16 * scale)
        px = x + off if x + off + wdt <= right else x - off - wdt
        py = y + off if y + off + hgt <= bottom else y - off - hgt
        px = max(left, min(px, right - wdt))
        py = max(top, min(py, bottom - hgt))
        self.win.geometry(f"+{px}+{py}")

    def _drag_start(self, e):
        self._dx, self._dy = e.x_root - self.win.winfo_x(), e.y_root - self.win.winfo_y()

    def _drag_move(self, e):
        self.win.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

    # ---- actions
    def toggle_pin(self):
        self.pinned = not self.pinned
        self.pin_btn.configure(fg=ACCENT if self.pinned else MUTED)

    def flash(self, msg):
        if hasattr(self, "status"):
            self.status.configure(text=msg)
            self.win.after(1500, lambda: (not self.closed) and self.status.configure(text=""))

    def copy_image(self):
        try:
            if IS_WIN:
                w.set_image(self.png)
                self.app.note_own_clipboard_write()
            self.flash("Image copied")
        except Exception as e:
            log.exception("copy image")
            self.flash(f"Copy failed: {e}")

    def copy_text(self, text, what):
        try:
            if IS_WIN:
                w.set_text(text)
                self.app.note_own_clipboard_write()
            else:
                self.app.root.clipboard_clear()
                self.app.root.clipboard_append(text)
            self.flash(f"{what} copied")
        except Exception as e:
            log.exception("copy text")
            self.flash(f"Copy failed: {e}")

    def contains_cursor(self):
        x, y = self.app.cursor()
        wx, wy = self.win.winfo_rootx(), self.win.winfo_rooty()
        return wx <= x < wx + self.win.winfo_width() and wy <= y < wy + self.win.winfo_height()

    def close(self):
        if not self.closed:
            self.closed = True
            self.win.destroy()


# ====================================================================== application
class App:
    def __init__(self, demo_text=None):
        if IS_WIN:
            w.enable_dpi_awareness()
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.report_callback_exception = self._tk_error
        self.f_small = tkfont.Font(family="Segoe UI", size=9)
        self.f_normal = tkfont.Font(family="Segoe UI", size=10)
        self.settings = load_settings()
        self.q = queue.Queue()
        self.popups = []
        self.hotkey = None
        self.icon = None
        self.hotkey_vk = None
        self._own_seq = None
        self._last_seq = w.clipboard_seq() if IS_WIN else None
        self._mouse_was_down = False
        self.demo = demo_text is not None
        self._shown = False
        if self.demo:
            self.root.after(50, lambda: self.show(demo_text))
        self.root.after(30, self._tick)

    # ---- platform helpers
    def cursor(self):
        return w.cursor_pos() if IS_WIN else self.root.winfo_pointerxy()

    def monitor(self, x, y):
        if IS_WIN:
            return w.monitor_at(x, y)
        return 0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight(), 1.0

    def note_own_clipboard_write(self):
        self._own_seq = self._last_seq = w.clipboard_seq()

    # ---- showing popups
    def show(self, text, at=None, source=None):
        result = core.find_smiles(text or "")
        if not result.found and source == "clipboard":
            result.error = ("Couldn't copy the selection from this program"
                            + (", and the clipboard has no text." if not (text or "").strip()
                               else f".\nThe clipboard holds no SMILES either.")
                            + "\nWorkaround: press Ctrl+C yourself, then the hotkey.")
        # a new popup replaces any unpinned one
        for p in self.popups:
            if not p.pinned:
                p.close()
        self.popups = [p for p in self.popups if not p.closed]
        self.popups.append(Popup(self, result, at=at))
        self._shown = True

    # ---- hotkey thread callback (runs off the Tk thread; does the slow clipboard dance)
    def _on_hotkey(self):
        w.mask_menu_key()                        # must happen while Alt is still held
        x, y = w.cursor_pos()
        text, source = w.grab_selection(self.hotkey_vk)
        self._last_seq = w.clipboard_seq()       # don't let watch-mode react to our own restore
        log.info("hotkey: source=%s text=%r", source, (text or "")[:200])
        self.q.put(("show", text, (x, y), source))

    # ---- main-loop tick: queue, clipboard watch, click-away
    def _tick(self):
        try:
            while True:
                item = self.q.get_nowait()
                if item[0] == "show":
                    self.show(item[1], at=item[2], source=item[3] if len(item) > 3 else None)
                elif item[0] == "call":
                    item[1]()
        except queue.Empty:
            pass

        if IS_WIN and self.settings.get("watch_clipboard") and not self.demo:
            seq = w.clipboard_seq()
            if seq != self._last_seq:
                self._last_seq = seq
                if seq != self._own_seq:
                    try:
                        t = w.get_text()
                    except OSError:
                        t = None
                    if t and core.looks_like_smiles(t):
                        self.show(t)

        # close unpinned popups when the user clicks somewhere else
        if IS_WIN:
            down = w.mouse_button_down()
            if down and not self._mouse_was_down:
                for p in self.popups:
                    if not p.closed and not p.pinned and not p.contains_cursor():
                        p.close()
            self._mouse_was_down = down
        self.popups = [p for p in self.popups if not p.closed]
        if self.demo and self._shown and not self.popups:
            self.root.destroy()
            return
        self.root.after(40, self._tick)

    # ---- tray
    def _build_tray(self):
        import pystray
        from PIL import Image, ImageDraw

        def toggle(key):
            def fn(icon, item):
                self.settings[key] = not self.settings.get(key)
                save_settings(self.settings)
                if key == "watch_clipboard":
                    self._last_seq = w.clipboard_seq()
            return fn

        def autostart(icon, item):
            w.set_autostart(not w.get_autostart())

        def from_clipboard(icon, item):
            try:
                t = w.get_text()
            except OSError:
                t = None
            self.q.put(("show", t, None))

        def open_settings(icon, item):
            os.startfile(SETTINGS_PATH)

        def quit_(icon, item):
            self.q.put(("call", self.quit))

        hk = self.settings["hotkey"].upper().replace("CTRL", "Ctrl").replace("ALT", "Alt") \
            .replace("SHIFT", "Shift").replace("WIN", "Win")
        menu = pystray.Menu(
            pystray.MenuItem(f"SMILES Popup  ({hk})", lambda i, it: None, enabled=False),
            pystray.MenuItem("Show structure from clipboard", from_clipboard, default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Show properties", toggle("show_properties"),
                             checked=lambda i: self.settings.get("show_properties")),
            pystray.MenuItem("Pop up when a SMILES is copied", toggle("watch_clipboard"),
                             checked=lambda i: self.settings.get("watch_clipboard")),
            pystray.MenuItem("Start with Windows", autostart, checked=lambda i: w.get_autostart()),
            pystray.MenuItem("Edit settings file (restart to apply hotkey)", open_settings),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", quit_),
        )
        self.icon = pystray.Icon(APP, make_icon_image(), f"SMILES Popup ({hk})", menu)
        threading.Thread(target=self.icon.run, daemon=True).start()

    def notify(self, msg):
        log.info("notify: %s", msg)
        try:
            if self.icon:
                self.icon.notify(msg, "SMILES Popup")
        except Exception:
            pass

    def _tk_error(self, *args):
        log.error("Tk error:\n%s", "".join(traceback.format_exception(*args)))

    def run(self):
        if not self.demo:
            self._build_tray()
            try:
                mods, vk = w.parse_hotkey(self.settings["hotkey"])
            except ValueError as e:
                log.error(str(e))
                self.root.after(1500, lambda: self.notify(f"{e}. Using Ctrl+Alt+S."))
                mods, vk = w.parse_hotkey(DEFAULTS["hotkey"])
            self.hotkey_vk = vk
            self.hotkey = w.HotkeyThread(mods, vk, self._on_hotkey)
            self.hotkey.start()
            self.hotkey.ready.wait(2)
            if not self.hotkey.ok:
                msg = (f"Hotkey {self.settings['hotkey']} is already used by another program. "
                       "Change it in the settings file and restart.")
                log.error(msg)
                self.root.after(1500, lambda: self.notify(msg))
            else:
                log.info("started; hotkey %s", self.settings["hotkey"])
                self.root.after(1500, lambda: self.notify(
                    f"Running. Select a SMILES and press {self.settings['hotkey'].title()}."))
        self.root.mainloop()

    def quit(self):
        if self.hotkey:
            self.hotkey.stop()
        if self.icon:
            self.icon.stop()
        self.root.destroy()


def make_icon_image(size=64):
    """A small benzene hexagon for the tray / exe icon."""
    import math
    from PIL import Image, ImageDraw
    s = size * 4
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=s // 5, fill=(37, 99, 235, 255))
    cx = cy = s / 2
    r = s * 0.32
    pts = [(cx + r * math.cos(math.radians(90 + 60 * i)), cy + r * math.sin(math.radians(90 + 60 * i)))
           for i in range(6)]
    lw = max(2, s // 18)
    d.line(pts + [pts[0], pts[1]], fill="white", width=lw, joint="curve")
    d.ellipse([cx - r * 0.5, cy - r * 0.5, cx + r * 0.5, cy + r * 0.5], outline="white", width=lw)
    return img.resize((size, size), Image.LANCZOS)


def main():
    args = sys.argv[1:]
    demo = None
    if args and args[0] == "--demo":
        demo = " ".join(args[1:]) or "C[C@@H]1CCN(C[C@@H]1N(C)c1ncnc2[nH]ccc12)C(=O)CC#N"
    elif not IS_WIN:
        print("Tray mode needs Windows; use --demo SMILES to try the popup.")
        return
    if IS_WIN and demo is None and not w.single_instance():
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, "SMILES Popup is already running (see the tray).",
                                         "SMILES Popup", 0x40)
        return
    try:
        App(demo).run()
    except Exception:
        log.exception("fatal")
        raise


if __name__ == "__main__":
    main()
