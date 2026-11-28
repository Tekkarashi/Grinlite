"""System-wide keyboard shortcuts.

On Windows this uses the native RegisterHotKey API: no keyboard hook, no admin rights, nothing
for antivirus software to flag, and Windows tells us if another app already owns the combination.
On other systems it falls back to pynput's GlobalHotKeys when installed (macOS needs the
Accessibility permission for that).
"""

from __future__ import annotations

import ctypes
import sys
import threading
from dataclasses import dataclass, field
from typing import Callable

MODS = {"ctrl": 0x2, "control": 0x2, "alt": 0x1, "shift": 0x4, "win": 0x8}
MOD_NOREPEAT = 0x4000
NAMED_KEYS = {"backspace": 0x08, "tab": 0x09, "enter": 0x0D, "esc": 0x1B, "escape": 0x1B, "space": 0x20,
              "pause": 0x13, "delete": 0x2E, "home": 0x24, "end": 0x23}
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012


def parse(combo: str) -> tuple[int, int]:
    """'ctrl+alt+backspace' -> (modifier flags, virtual-key code)."""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    if not parts:
        raise ValueError("empty shortcut")
    *mods, key = parts
    flags = 0
    for m in mods:
        if m not in MODS:
            raise ValueError(f"unknown modifier {m!r} in {combo!r}")
        flags |= MODS[m]
    if key in NAMED_KEYS:
        vk = NAMED_KEYS[key]
    elif len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x70 + int(key[1:]) - 1
    else:
        raise ValueError(f"unsupported key {key!r} in {combo!r}")
    if not flags:
        raise ValueError(f"{combo!r} needs at least one modifier (a bare key would fire while typing)")
    return flags, vk


def pretty(combo: str) -> str:
    names = {"ctrl": "Ctrl", "control": "Ctrl", "alt": "Alt", "shift": "Shift", "win": "Win"}
    return "+".join(names.get(p.lower(), p.capitalize() if len(p) > 1 else p.upper()) for p in combo.split("+"))


@dataclass
class Hotkeys:
    """Register shortcuts; call start(); callbacks run on the hotkey thread."""
    bindings: dict[str, tuple[str, Callable[[], None]]] = field(default_factory=dict)  # name -> (combo, callback)
    status: dict[str, str] = field(default_factory=dict)  # name -> "ok" | "taken" | "unsupported" | error
    _thread: threading.Thread | None = None
    _tid: int = 0
    _ready: threading.Event = field(default_factory=threading.Event)
    _pynput = None

    def add(self, name: str, combo: str, callback: Callable[[], None]) -> None:
        parse(combo)  # validate early
        self.bindings[name] = (combo, callback)

    def start(self) -> dict[str, str]:
        if sys.platform == "win32":
            self._thread = threading.Thread(target=self._win_loop, name="grinlite-hotkeys", daemon=True)
            self._thread.start()
            self._ready.wait(3)
        else:
            self._start_pynput()
        return dict(self.status)

    def stop(self) -> None:
        if sys.platform == "win32" and self._tid:
            ctypes.windll.user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
        if self._pynput:
            self._pynput.stop()

    # -- Windows ------------------------------------------------------------------
    def _win_loop(self) -> None:
        import ctypes.wintypes as wt

        user32 = ctypes.windll.user32
        self._tid = ctypes.windll.kernel32.GetCurrentThreadId()
        ids: dict[int, Callable[[], None]] = {}
        for i, (name, (combo, cb)) in enumerate(self.bindings.items(), start=1):
            flags, vk = parse(combo)
            if user32.RegisterHotKey(None, i, flags | MOD_NOREPEAT, vk):
                ids[i] = cb
                self.status[name] = "ok"
            else:
                self.status[name] = "taken"
        self._ready.set()
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in ids:
                try:
                    ids[msg.wParam]()
                except Exception:  # a failing callback must not kill the listener
                    pass
        for i in ids:
            user32.UnregisterHotKey(None, i)

    # -- other systems --------------------------------------------------------------
    def _start_pynput(self) -> None:
        try:
            from pynput import keyboard
        except ImportError:
            for name in self.bindings:
                self.status[name] = "unsupported (install pynput)"
            return
        mapping = {}
        for name, (combo, cb) in self.bindings.items():
            keys = "+".join(f"<{p}>" if len(p) > 1 else p for p in combo.lower().split("+"))
            mapping[keys.replace("<control>", "<ctrl>")] = cb
            self.status[name] = "ok"
        self._pynput = keyboard.GlobalHotKeys(mapping)
        self._pynput.start()
