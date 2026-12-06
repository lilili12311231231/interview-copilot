from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .pipeline import Pipeline

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class Hub:
    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()

    async def broadcast(self, payload: dict) -> None:
        if not self.clients:
            return
        data = json.dumps(payload, ensure_ascii=False)
        for ws in list(self.clients):
            try:
                await ws.send_text(data)
            except Exception:  # noqa: BLE001
                self.clients.discard(ws)


def create_app(cfg: dict, demo: bool = False) -> FastAPI:
    hub = Hub()
    pipeline = Pipeline(cfg, hub.broadcast, demo=demo)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await pipeline.start()
        try:
            yield
        finally:
            await pipeline.stop()

    app = FastAPI(title="副屏面试助手", lifespan=lifespan)
    app.state.pipeline = pipeline

    @app.middleware("http")
    async def no_cache(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        return response

    if WEB_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(str(WEB_DIR / "index.html"))

    @app.get("/favicon.ico")
    async def favicon():
        from fastapi import Response
        return Response(status_code=204)

    @app.get("/net", response_class=None)
    async def net_page():
        return FileResponse(WEB_DIR / "net.html")

    @app.get("/api/net")
    async def net_info():
        from .netutil import lan_ips
        ips = lan_ips()
        port = int(cfg["ui"].get("port", 8777))
        hints = []
        for ip in ips:
            if ip.startswith("192.168.43."):
                hints.append("安卓手机热点")
            elif ip.startswith("192.168.137."):
                hints.append("Windows 移动热点")
            elif ip.startswith("172.20.10."):
                hints.append("iPhone 热点")
            elif ip.startswith("192.168.64.") or ip.startswith("192.168.174."):
                hints.append("虚拟机网卡")
            else:
                hints.append("WiFi / 局域网")
        return {"ips": ips, "port": port, "hints": hints,
                "urls": [f"http://{ip}:{port}" for ip in ips]}

    @app.get("/api/info")
    async def info() -> dict:
        return pipeline.describe()

    async def handle(msg: dict) -> None:
        kind = msg.get("type")
        if kind == "ask":
            await pipeline.ask(str(msg.get("text", "")), str(msg.get("style", "normal")))
        elif kind == "set_auto":
            pipeline.set_auto(bool(msg.get("value")))
            await hub.broadcast({"type": "auto", "value": pipeline.auto})
        elif kind == "clear":
            pipeline.clear()
            await hub.broadcast({"type": "cleared"})
        elif kind == "set_source":
            pipeline.set_source(str(msg.get("value", "loopback")))
            await hub.broadcast({"type": "source", "value": pipeline.cfg["audio"]["source"]})
        elif kind == "refine":
            await pipeline.refine_last()
        elif kind == "regen":
            if pipeline.last_question:
                await pipeline.ask(pipeline.last_question, str(msg.get("style", "normal")))
            else:
                await hub.broadcast({"type": "error", "msg": "还没有问题——等面试官说话，或在下面手动输入"})
        elif kind == "ping":
            await hub.broadcast({"type": "pong"})

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        await ws.accept()
        hub.clients.add(ws)
        try:
            await ws.send_text(json.dumps({"type": "hello", **pipeline.describe()},
                                          ensure_ascii=False))
            await ws.send_text(json.dumps(pipeline.snapshot(), ensure_ascii=False))
            while True:
                raw = await ws.receive_text()
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if isinstance(msg, dict):
                    await handle(msg)
        except WebSocketDisconnect:
            pass
        finally:
            hub.clients.discard(ws)

    return app
