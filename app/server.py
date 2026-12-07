from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .llm import LLM, LLMError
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
        from .netutil import lan_entries
        entries = lan_entries()
        ips = [e["ip"] for e in entries]
        hints = [e["hint"] for e in entries]
        port = int(cfg["ui"].get("port", 8777))
        return {"ips": ips, "port": port, "hints": hints,
                "urls": [f"http://{ip}:{port}" for ip in ips]}

    @app.get("/api/qr")
    async def qr_svg(text: str = ""):
        from fastapi import Response
        from .qr import to_svg
        payload = text.strip()
        if not payload or len(payload.encode("utf-8")) > 106:
            return Response(status_code=400, content="invalid qr text")
        return Response(content=to_svg(payload), media_type="image/svg+xml")

    @app.get("/api/info")
    async def info() -> dict:
        return pipeline.describe()

    @app.get("/api/audio/devices")
    async def audio_devices() -> dict:
        from .audio import list_devices
        devs = await asyncio.to_thread(list_devices)
        return {
            **devs,
            "source": pipeline.cfg["audio"].get("source", "loopback"),
            "device": pipeline.cfg["audio"].get("device", ""),
            "active_device": pipeline.audio.device_name,
            "error": pipeline.audio.error,
        }

    @app.post("/api/audio/device")
    async def set_audio_device(request: Request):
        body = await request.json()
        source = str(body.get("source") or pipeline.cfg["audio"].get("source") or "loopback")
        device = str(body.get("device") if body.get("device") is not None else "")
        await asyncio.to_thread(pipeline.set_source, source, device)
        await hub.broadcast({"type": "source", "value": pipeline.cfg["audio"]["source"]})
        await hub.broadcast({"type": "hello", **pipeline.describe()})
        return {
            "ok": True,
            "source": pipeline.cfg["audio"]["source"],
            "device": pipeline.cfg["audio"].get("device", ""),
            "active_device": pipeline.audio.device_name,
        }

    @app.post("/api/settings")
    async def save_settings(request: Request):
        body = await request.json()
        base_url = str(body.get("base_url") or "").strip()
        model = str(body.get("model") or "").strip()
        api_key = body.get("api_key")
        api_key_str = str(api_key).strip() if api_key is not None else None
        temp = body.get("temperature")
        if api_key_str and not api_key_str.isascii():
            return JSONResponse({"ok": False, "error": "API Key 只能包含英文和数字字符"}, status_code=400)
        info_llm = pipeline.update_llm(
            base_url=base_url,
            model=model,
            api_key=api_key_str,
            temperature=float(temp) if temp is not None else None,
        )
        await hub.broadcast({"type": "hello", **pipeline.describe()})
        return {"ok": True, "llm": info_llm, "version": __version__}

    @app.post("/api/settings/test")
    async def test_settings(request: Request):
        body = await request.json()
        base_url = str(body.get("base_url") or pipeline.cfg["llm"].get("base_url") or "").strip()
        model = str(body.get("model") or pipeline.cfg["llm"].get("model") or "").strip()
        raw_key = str(body.get("api_key") or "").strip()
        api_key = raw_key or str(pipeline.cfg["llm"].get("api_key") or "").strip()
        if not api_key or not api_key.isascii():
            return JSONResponse({"ok": False, "error": "请先填入有效的 API Key"}, status_code=400)
        probe = LLM({"base_url": base_url, "model": model, "api_key": api_key, "max_tokens": 16})
        try:
            chunks = []
            async for piece in probe.stream([{"role": "user", "content": "回复OK"}]):
                chunks.append(piece)
                if len("".join(chunks)) >= 4:
                    break
            return {"ok": True, "reply": "".join(chunks).strip() or "OK"}
        except LLMError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"ok": False, "error": str(exc) or type(exc).__name__}, status_code=400)

    @app.post("/api/profile/import")
    async def import_profile(request: Request):
        """从网页直接导入简历文本或 GitHub 仓库，生成/更新 profile.md。"""
        body = await request.json()
        resume_text = str(body.get("resume") or "").strip()
        github_user = str(body.get("github") or "").strip()
        if not resume_text and not github_user:
            return JSONResponse({"ok": False, "error": "请粘贴简历文本或填写 GitHub 用户名"}, status_code=400)
        from . import profile as profile_mod
        gh = None
        if github_user:
            try:
                gh = await asyncio.to_thread(profile_mod.fetch_github, github_user, None, 8)
            except Exception as exc:  # noqa: BLE001
                return JSONResponse({"ok": False, "error": f"GitHub 拉取失败：{exc}"}, status_code=400)
        if not resume_text and pipeline.profile.get("resume"):
            resume_text = pipeline.profile["resume"]
        md = profile_mod.build_markdown(resume_text, gh, pipeline.cfg.get("profile", {}).get("style", ""))
        pipeline.profile_path.write_text(md, encoding="utf-8")
        pipeline._reload_profile()
        return {"ok": True, "profile": pipeline.profile_view()}

    async def handle(msg: dict) -> None:
        kind = msg.get("type")
        if kind == "ask":
            st = msg.get("style")
            await pipeline.ask(str(msg.get("text", "")), str(st) if st else None)
        elif kind == "set_auto":
            pipeline.set_auto(bool(msg.get("value")))
            await hub.broadcast({"type": "auto", "value": pipeline.auto})
        elif kind == "set_style":
            st = pipeline.set_style(str(msg.get("style", "normal")))
            await hub.broadcast({"type": "style", "value": st})
            if msg.get("regen", True) and pipeline.last_question:
                await pipeline.ask(pipeline.last_question, st)
        elif kind == "clear":
            pipeline.clear()
            await hub.broadcast({"type": "cleared"})
        elif kind == "set_source":
            await asyncio.to_thread(pipeline.set_source, str(msg.get("value", "loopback")))
            await hub.broadcast({"type": "source", "value": pipeline.cfg["audio"]["source"]})
        elif kind == "refine":
            await pipeline.refine_last()
        elif kind == "regen":
            st = str(msg.get("style") or pipeline.style)
            pipeline.set_style(st)
            await hub.broadcast({"type": "style", "value": pipeline.style})
            if pipeline.last_question:
                await pipeline.ask(pipeline.last_question, pipeline.style)
            else:
                await hub.broadcast({"type": "error", "msg": "已切换模式；等面试官提问或在下方输入问题后生效"})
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
