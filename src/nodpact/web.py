"""화면. 이 PC의 브라우저에서만 접속한다."""
from __future__ import annotations

import argparse
import asyncio
import logging
import secrets
import socket
import sys
import webbrowser
from contextlib import asynccontextmanager
from importlib.resources import files
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .agent import Nodpact
from .approval import Approval, Rule, Tool, must_ask
from .config import Settings, load

HOST, PORT = "127.0.0.1", 8200


class Ask(BaseModel):
    text: str


class Decide(BaseModel):
    id: str
    approve: bool


class Connect(BaseModel):
    name: str


class Screen:
    """화면에 보여 줄 대화. 새로 고쳐도 남도록 서버가 기억한다."""

    def __init__(self, agent: Nodpact):
        self.agent, self.events, self.thread, self.busy = agent, [], 1, False
        self._task: asyncio.Task | None = None

    def start(self, stream):
        """에이전트를 뒤에서 실행한다. 브라우저를 닫아도 실행하던 도구가 중간에 끊기지 않는다."""
        if self.busy:
            raise HTTPException(409, "앞의 요청을 처리하는 중입니다")
        self.busy = True
        self._task = asyncio.create_task(self._follow(stream))

    async def _follow(self, stream):
        try:
            async for e in stream:
                self.events.append(self._card(e["approval"]) if e["type"] == "approval" else e)
        finally:
            self.busy = False

    @staticmethod
    def _card(a: Approval) -> dict:
        return {"type": "approval", "id": a.id, "call": a.call, "title": a.tool.title or a.tool.name, "name": a.tool.name,
                "server": a.tool.server, "read_only": a.tool.read_only, "destructive": a.tool.destructive, "args": a.args,
                "labels": a.tool.labels, "preview": a.preview, "unknown_numbers": a.unknown_numbers, "decision": None}

    def pending(self) -> dict | None:
        return next((e for e in self.events if e["type"] == "approval" and e["decision"] is None), None)

    def _tool(self, t: Tool) -> dict:
        return {"name": t.name, "title": t.title or t.name, "ask": must_ask(t, self.agent.rule), "labels": t.labels}

    def state(self) -> dict:
        servers = [{"name": c.server.name, "state": c.state, "error": c.error, "login": c.server.login, "missing": c.missing,
                    "tools": [self._tool(t) for t, _ in c.tools]} for c in self.agent.connections]
        return {"user": self.agent.settings.user, "model": self.agent.model_name, "thread": self.thread, "busy": self.busy,
                "events": self.events, "servers": servers}


def create_app(agent: Nodpact, port: int = PORT) -> FastAPI:
    screen, token = Screen(agent), secrets.token_urlsafe(24)

    @asynccontextmanager
    async def life(_):
        # 로그인이 필요한 서버는 직원이 「연결」을 누를 때 브라우저 로그인 창을 연다
        await agent.connect([c.server.name for c in agent.connections if not c.server.login])
        yield
        await agent.__aexit__()

    app = FastAPI(lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])   # 다른 이름으로 들어온 요청을 막는다
    app.state.token = token

    async def mine(x_nodpact: str = Header("")):
        """이 화면에서 보낸 요청만 받는다. 같은 브라우저에 열린 다른 웹사이트는 이 값을 알 수 없어 승인을 대신 누르지 못한다."""
        if not secrets.compare_digest(x_nodpact.encode(), token.encode()):
            raise HTTPException(403, "이 화면에서 보낸 요청이 아닙니다. 새로 고치세요")

    @app.get("/", response_class=HTMLResponse)
    async def page():
        nonce = secrets.token_urlsafe(16)
        html = files("nodpact").joinpath("page.html").read_text(encoding="utf-8").replace("{{token}}", token).replace("{{nonce}}", nonce)
        return HTMLResponse(html, headers={
            "Content-Security-Policy": f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
                                       "connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"})

    @app.get("/font/{name}")
    async def font(name: Literal["Pretendard-Regular.woff2", "Pretendard-Bold.woff2"]):
        path = Path(__file__).parent / "font" / name
        return FileResponse(path, media_type="font/woff2", headers={"Cache-Control": "max-age=86400"})

    @app.get("/api/state", dependencies=[Depends(mine)])
    async def state():
        return screen.state()

    @app.get("/api/records", dependencies=[Depends(mine)])
    async def records():
        return agent.record.read()

    @app.post("/api/ask", dependencies=[Depends(mine)])
    async def ask(body: Ask):
        text = body.text.strip()
        if not text:
            raise HTTPException(400, "요청을 입력하세요")
        if screen.pending():
            raise HTTPException(409, "먼저 승인하거나 거절하세요")
        screen.start(agent.send(text, str(screen.thread)))
        screen.events.append({"type": "user", "text": text})

    @app.post("/api/decide", dependencies=[Depends(mine)])
    async def decide(body: Decide):
        card = screen.pending()
        if not card or card["id"] != body.id:
            raise HTTPException(409, "이미 처리한 승인 요청입니다")
        screen.start(agent.decide(body.id, body.approve, str(screen.thread)))
        card["decision"] = "승인" if body.approve else "거절"

    @app.post("/api/connect", dependencies=[Depends(mine)])
    async def connect(body: Connect):
        if screen.busy or screen.pending():
            raise HTTPException(409, "진행 중인 일을 끝낸 뒤 연결하세요")
        await agent.connect([body.name])

    @app.post("/api/new", dependencies=[Depends(mine)])
    async def new():
        """새 대화. 승인을 기다리던 일은 실행하지 않고 버린다."""
        if screen.busy:
            raise HTTPException(409, "앞의 요청을 처리하는 중입니다")
        screen.thread, screen.events = screen.thread + 1, []

    return app


def run(settings: Settings | str | Path = "nodpact.toml", *, rule: Rule | None = None, port: int = PORT, open_browser: bool = True):
    """업무 에이전트를 실행하고 브라우저 화면을 연다."""
    settings = settings if isinstance(settings, Settings) else load(settings)
    with socket.socket() as s:
        if s.connect_ex((HOST, port)) == 0:
            raise SystemExit(f"{port}번 포트를 다른 프로그램이 쓰고 있습니다. 먼저 실행한 Nodpact를 끄거나 다른 포트를 지정하세요")
    app, address = create_app(Nodpact(settings, rule=rule), port), f"http://{HOST}:{port}"
    print(f"Nodpact: {address}  (끝내려면 Ctrl+C)", flush=True)
    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=port, log_level="warning"))

    async def serve():
        task = asyncio.create_task(server.serve())
        while not server.started and not task.done():
            await asyncio.sleep(0.05)
        if open_browser and server.started:
            webbrowser.open(address)
        await task

    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        pass


def main():
    p = argparse.ArgumentParser(prog="nodpact", description="회사의 MCP 서버에 연결해 쓰는 업무 에이전트")
    p.add_argument("--config", default="nodpact.toml", help="설정 파일(기본값 nodpact.toml)")
    p.add_argument("--port", type=int, default=PORT)
    p.add_argument("--no-browser", action="store_true", help="브라우저를 자동으로 열지 않는다")
    a = p.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    try:
        run(a.config, port=a.port, open_browser=not a.no_browser)
    except FileNotFoundError:
        sys.exit(f"설정 파일이 없습니다: {a.config}")
    except (ValueError, TypeError) as e:
        sys.exit(f"설정을 확인하세요. {e}")


if __name__ == "__main__":
    main()
