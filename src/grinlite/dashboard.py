"""Live dashboard: what the agent is doing and why, with a STOP button.

Bound to 127.0.0.1 only. The kill endpoint requires a custom header, so a web page on
another origin cannot trigger it with a plain form post (custom headers force a CORS
preflight, which this server never approves).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections import deque
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from .config import Settings
from .events import EventBus
from .killswitch import KillSwitch

PAGE = Path(__file__).with_name("dashboard.html")


class Hub:
    """Buffers recent events and fans them out to connected browsers."""

    def __init__(self, bus: EventBus, maxlen: int = 3000):
        self.buffer: deque = deque(maxlen=maxlen)
        self.clients: set[asyncio.Queue] = set()
        self.loop = asyncio.get_running_loop()
        bus.subscribe(self._on_event)

    def _on_event(self, event: dict) -> None:
        self.loop.call_soon_threadsafe(self._publish, event)

    def _publish(self, event: dict) -> None:
        if event.get("type") == "run.started":
            self.buffer.clear()  # the page shows one run at a time
        self.buffer.append(event)
        for q in list(self.clients):
            if q.qsize() < 5000:
                q.put_nowait(event)


def build_app(hub: Hub, ks: KillSwitch, settings: Settings, desktop: dict | None = None) -> Starlette:
    desktop = desktop or {}
    async def index(request: Request):
        return HTMLResponse(PAGE.read_text(encoding="utf-8"))

    async def events(request: Request):
        q: asyncio.Queue = asyncio.Queue()
        for ev in list(hub.buffer):
            q.put_nowait(ev)
        hub.clients.add(q)

        async def stream():
            try:
                yield "retry: 1000\n\n"
                while True:
                    try:
                        ev = await asyncio.wait_for(q.get(), timeout=15)
                        yield f"data: {json.dumps(ev, default=str)}\n\n"
                    except asyncio.TimeoutError:
                        yield ": keep-alive\n\n"
            finally:
                hub.clients.discard(q)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})

    async def state(request: Request):
        return JSONResponse({"killed": ks.killed, "reason": ks.reason, "desktop": bool(desktop),
                             "shortcuts": desktop.get("shortcuts", {}), "mode": desktop.get("mode", "")})

    async def kill(request: Request):
        if request.headers.get("x-grinlite") != "stop":
            return JSONResponse({"error": "missing X-Grinlite header"}, status_code=403)
        killed = ks.trigger(request.headers.get("x-grinlite-source") or "dashboard Stop button")
        return JSONResponse({"killed": True, "killed_pids": killed})

    async def wallpaper(request: Request):
        """The desktop wallpaper, which the window blurs as its glass (desktop app only, local only)."""
        path = desktop.get("wallpaper")
        if not path or not Path(path).is_file():
            return Response(status_code=404)
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    async def desktop_action(request: Request):
        """Window actions for the desktop app (also how a second launch toggles the first)."""
        if request.headers.get("x-grinlite") != "desktop":
            return JSONResponse({"error": "missing X-Grinlite header"}, status_code=403)
        action = request.path_params["action"]
        fn = desktop.get(action)
        if not callable(fn):
            return JSONResponse({"error": f"no desktop action {action!r}"}, status_code=404)
        fn()
        return JSONResponse({"ok": True})

    return Starlette(routes=[
        Route("/", index),
        Route("/events", events),
        Route("/state", state),
        Route("/kill", kill, methods=["POST"]),
        Route("/desktop/{action}", desktop_action, methods=["POST"]),
        Route("/wallpaper", wallpaper),
    ])


class _QuietServer(uvicorn.Server):
    """Uvicorn without its own signal handling: Ctrl+C belongs to the kill switch."""

    def install_signal_handlers(self) -> None:  # older uvicorn
        pass

    @contextlib.contextmanager
    def capture_signals(self):  # newer uvicorn
        yield


async def serve_dashboard(bus: EventBus, ks: KillSwitch, settings: Settings, desktop: dict | None = None) -> None:
    hub = Hub(bus)
    app = build_app(hub, ks, settings, desktop)
    config = uvicorn.Config(app, host="127.0.0.1", port=settings.dashboard_port, log_level="warning", lifespan="off")
    server = _QuietServer(config)
    bus.emit("watch.dashboard", message=f"dashboard: http://127.0.0.1:{settings.dashboard_port}")
    await server.serve()
