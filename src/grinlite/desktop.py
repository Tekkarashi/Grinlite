"""`grinlite desktop`: the run monitor as a glass window on the desktop, driven by shortcuts.

One process holds everything: the watcher and agent (background event loop), the dashboard
server, the kill switch, the system-wide shortcuts and the window. So the kill shortcut stops
the run in-process, without a network hop, even when the window is hidden.

  Ctrl+Alt+G          show or hide the window (also starts Grinlite, via the Start-menu shortcut)
  Ctrl+Alt+Backspace  kill switch: stop the run now, from anywhere

Windows 11 (build 22621+) gets real acrylic: the desktop shows through, blurred. Older Windows
and other systems get a solid window with the same layout.
"""

from __future__ import annotations

import asyncio
import ctypes
import json
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

from .config import Settings
from .console import console
from .hotkeys import Hotkeys, pretty

DEFAULT_TOGGLE = "ctrl+alt+g"
DEFAULT_KILL = "ctrl+alt+backspace"
WIDTH, HEIGHT, MARGIN = 440, 800, 20


def glass_supported() -> bool:
    return sys.platform == "win32" and sys.getwindowsversion().build >= 22621


def system_uses_light_theme() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return bool(winreg.QueryValueEx(k, "AppsUseLightTheme")[0])
    except OSError:
        return False


def existing_instance(port: int) -> bool:
    """True if a Grinlite desktop window is already running; it is asked to toggle."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/state", timeout=0.6) as r:
            state = json.loads(r.read())
    except (OSError, ValueError):
        return False
    if not state.get("desktop"):
        raise SystemExit(f"Port {port} is already used by another Grinlite process (not the desktop app). Stop it first.")
    req = urllib.request.Request(f"http://127.0.0.1:{port}/desktop/toggle", method="POST", headers={"X-Grinlite": "desktop"})
    urllib.request.urlopen(req, timeout=2).read()
    return True


class _Glass:
    """Windows DWM calls that turn the frameless window into acrylic glass."""

    @staticmethod
    def apply(window, light: bool) -> bool:
        if sys.platform != "win32":
            return False
        import ctypes.wintypes as wt

        class MARGINS(ctypes.Structure):
            _fields_ = [("l", ctypes.c_int), ("r", ctypes.c_int), ("t", ctypes.c_int), ("b", ctypes.c_int)]

        dwm = ctypes.windll.dwmapi
        form = window.native
        hwnd = wt.HWND(int(str(form.Handle.ToInt64())))

        def attr(a: int, v: int) -> int:
            val = ctypes.c_int(v)
            return dwm.DwmSetWindowAttribute(hwnd, ctypes.c_uint(a), ctypes.byref(val), ctypes.sizeof(val))

        attr(20, 0 if light else 1)  # DWMWA_USE_IMMERSIVE_DARK_MODE: match the system theme
        attr(33, 2)                  # DWMWA_WINDOW_CORNER_PREFERENCE: round
        if not glass_supported():
            return False
        import clr  # noqa: F401  (pythonnet, installed with pywebview on Windows)
        from System import Action
        from System.Drawing import Color
        # Black client area + frame extended over it = "show the system backdrop here".
        form.Invoke(Action(lambda: setattr(form, "BackColor", Color.Black)))
        dwm.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(MARGINS(-1, -1, -1, -1)))
        return attr(38, 3) == 0      # DWMWA_SYSTEMBACKDROP_TYPE = transient window (acrylic)

    @staticmethod
    def focus(window) -> None:
        """Acrylic only renders while the window is active, so bring it forward when shown."""
        if sys.platform != "win32":
            return
        import ctypes.wintypes as wt
        u = ctypes.windll.user32
        try:
            hwnd = wt.HWND(int(str(window.native.Handle.ToInt64())))
        except Exception:
            return
        u.keybd_event(0x12, 0, 0, 0)
        u.keybd_event(0x12, 0, 2, 0)
        u.SetForegroundWindow(hwnd)


class _Api:
    """Exposed to the page as window.pywebview.api.*"""

    def __init__(self, app: "DesktopApp"):
        self._app = app

    def hide(self):
        self._app.hide()

    def quit(self):
        self._app.quit()

    def pin(self, on: bool):
        if self._app.window:
            self._app.window.on_top = bool(on)


class DesktopApp:
    def __init__(self, settings: Settings, scenario: str | None, repo: Path | None, test_cmd: list[str] | None,
                 toggle_key: str, kill_key: str, delay: float):
        self.s = settings
        self.scenario = scenario
        self.repo = repo
        self.test_cmd = test_cmd
        self.toggle_key = toggle_key
        self.kill_key = kill_key
        self.delay = delay
        self.window = None
        self.visible = True
        self.loop = asyncio.new_event_loop()
        self.server_ready = threading.Event()
        self.hotkeys = Hotkeys()

    # -- window actions (called from the hotkey thread, the page, or a second launch) --------
    def show(self) -> None:
        if self.window:
            self.window.show()
            self.visible = True
            _Glass.focus(self.window)

    def hide(self) -> None:
        if self.window:
            self.window.hide()
            self.visible = False

    def toggle(self) -> None:
        self.hide() if self.visible else self.show()

    def kill(self) -> None:
        self.loop.call_soon_threadsafe(self.ks.trigger, f"keyboard shortcut {pretty(self.kill_key)}")
        self.show()

    def quit(self) -> None:
        if self.window:
            self.window.destroy()

    # -- the agent side ----------------------------------------------------------------------------
    def _agent_thread(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_until_complete(self._agent_main())

    async def _agent_main(self) -> None:
        from .dashboard import serve_dashboard
        from .scenarios import apply_break, load_scenario, prepare_repo
        from .testrun import default_test_command
        from .watch import watch_local

        shortcuts = {"toggle": pretty(self.toggle_key), "kill": pretty(self.kill_key),
                     "toggle_status": self.hk_status.get("toggle", "?"), "kill_status": self.hk_status.get("kill", "?")}
        actions = {"toggle": self.toggle, "hide": self.hide, "show": self.show, "shortcuts": shortcuts}
        services = [asyncio.ensure_future(self.ks.watch_stop_file()),
                    asyncio.ensure_future(serve_dashboard(self.bus, self.ks, self.s, actions))]
        await asyncio.sleep(0.6)
        self.server_ready.set()
        try:
            if self.scenario:
                sc = load_scenario(self.scenario)
                dest = Path(tempfile.mkdtemp(prefix=f"grinlite-demo-{sc.name}-"))
                git = prepare_repo(sc, dest)
                ci_log = sc.ci_log
                context = {"description": sc.pr_description} if sc.pr_description else {}
                watcher = asyncio.ensure_future(watch_local(dest, self.runner, self.bus, self.ks, default_test_command(),
                                                            sc.env, once=True, interval=0.5, external_ci_log=ci_log, context=context))
                await asyncio.sleep(self.delay)
                apply_break(sc, git, None)
                await watcher
            elif self.repo:
                await watch_local(self.repo, self.runner, self.bus, self.ks, self.test_cmd or default_test_command(), {},
                                  once=False, interval=2.0)
            await asyncio.Event().wait()  # keep serving the window after the run
        except asyncio.CancelledError:
            pass
        finally:
            for s in services:
                s.cancel()

    # -- run --------------------------------------------------------------------------------------
    def run(self) -> int:
        import webview

        from .cli import _setup

        if sys.platform == "win32":
            try:  # crisp at any display scaling, and window sizes in real pixels
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except (AttributeError, OSError):
                pass
        if existing_instance(self.s.dashboard_port):
            console.print("Grinlite is already running; toggled its window.")
            return 0
        self.bus, self.ks, self.runner = _setup(self.s)
        self.hotkeys.add("toggle", self.toggle_key, self.toggle)
        self.hotkeys.add("kill", self.kill_key, self.kill)
        self.hk_status = self.hotkeys.start()
        if self.hk_status.get("toggle") == "taken" and shortcut_path().exists():
            # The Start-menu shortcut owns this key: each press launches Grinlite, which toggles us.
            self.hk_status["toggle"] = "shortcut"
        for name, st in self.hk_status.items():
            combo = self.toggle_key if name == "toggle" else self.kill_key
            console.print(f"[dim]shortcut {pretty(combo)} ({name}): {st}[/dim]")

        agent = threading.Thread(target=self._agent_thread, name="grinlite-agent", daemon=True)
        agent.start()
        self.server_ready.wait(10)

        light = system_uses_light_theme()
        glass = glass_supported()
        url = f"http://127.0.0.1:{self.s.dashboard_port}/?desktop=1&glass={int(glass)}"
        sw = ctypes.windll.user32.GetSystemMetrics(0) if sys.platform == "win32" else 1440
        self.window = webview.create_window(
            "Grinlite", url, width=WIDTH, height=HEIGHT, x=max(0, sw - WIDTH - MARGIN), y=MARGIN,
            frameless=True, transparent=True, on_top=True, min_size=(380, 520), js_api=_Api(self),
            background_color="#000000",
        )

        def on_shown():
            try:
                ok = _Glass.apply(self.window, light)
                console.print(f"[dim]window glass: {'acrylic' if ok else 'solid fallback'}[/dim]")
            except Exception as exc:
                console.print(f"[yellow]glass not applied: {exc}[/yellow]")
            _Glass.focus(self.window)

        self.window.events.shown += on_shown
        webview.start()
        # window closed: shut everything down
        self.hotkeys.stop()
        self.loop.call_soon_threadsafe(lambda: [t.cancel() for t in asyncio.all_tasks(self.loop)])
        return 0


def run_desktop(settings: Settings, scenario: str | None = None, repo: Path | None = None,
                test_cmd: list[str] | None = None, toggle_key: str = DEFAULT_TOGGLE,
                kill_key: str = DEFAULT_KILL, delay: float = 6.0) -> int:
    return DesktopApp(settings, scenario, repo, test_cmd, toggle_key, kill_key, delay).run()


# --------------------------------------------------------------------------- Start-menu shortcut

def shortcut_path(name: str = "Grinlite") -> Path:
    return Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / f"{name}.lnk"


def install_shortcut(args: list[str], hotkey: str = DEFAULT_TOGGLE, name: str = "Grinlite") -> Path:
    """A Start-menu shortcut that starts `grinlite desktop <args>` with a system hotkey.
    Windows handles shortcut hotkeys itself, so this works when Grinlite is not running.
    Pressing it again while Grinlite runs launches a second process that toggles the first."""
    if sys.platform != "win32":
        raise SystemExit("install-shortcut is Windows-only; on macOS, bind `grinlite desktop` with the Shortcuts app.")
    import subprocess

    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    target = pyw if pyw.exists() else exe
    lnk = shortcut_path(name)
    arguments = " ".join(["-m", "grinlite.cli", "desktop", *args])
    hk = "+".join(p.upper() for p in hotkey.split("+"))
    icon = Path(__file__).with_name("grinlite.ico")
    ps = (
        "$w = New-Object -ComObject WScript.Shell;"
        f"$s = $w.CreateShortcut('{lnk}');"
        f"$s.TargetPath = '{target}';"
        f"$s.Arguments = '{arguments}';"
        f"$s.WorkingDirectory = '{Path.cwd()}';"
        f"$s.Hotkey = '{hk}';"
        "$s.Description = 'Grinlite: CI first responder';"
        + (f"$s.IconLocation = '{icon}';" if icon.exists() else "")
        + "$s.Save()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
    return lnk
