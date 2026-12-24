"""MCP 서버에 연결한다. 아직 베타인 langchain.mcp를 쓰는 코드는 이 파일에만 둔다."""
from __future__ import annotations

import asyncio
import logging
import warnings

import httpx2
from fastmcp.client import Client
from fastmcp.client.auth import OAuth
from langchain_core._api import LangChainBetaWarning
from langchain_core.tools import BaseTool

from .approval import Tool
from .config import Server

with warnings.catch_warnings():
    warnings.simplefilter("ignore", LangChainBetaWarning)
    from langchain.mcp import MCPAdapter

log = logging.getLogger("nodpact")
logging.getLogger("fastmcp").setLevel(logging.WARNING)   # 로그인 주소를 화면에 찍지 않게 한다
TIMEOUT = 60   # 초. 도구 하나를 기다리는 시간


def token_storage():
    """로그인해서 받은 토큰을 운영체제의 자격 증명 저장소에 둔다. 없으면 프로그램이 끝날 때까지만 기억한다."""
    import keyring
    from key_value.aio.stores.keyring import KeyringStore
    from key_value.aio.stores.keyring.store import KeyringV1CollectionSanitizationStrategy, KeyringV1KeySanitizationStrategy
    if keyring.get_keyring().priority <= 0:
        log.warning("자격 증명 저장소가 없어 로그인을 저장하지 않습니다. 다음에 실행할 때 다시 로그인하세요")
        return None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)      # 저장 형식이 바뀔 수 있다는 알림. 바뀌면 다시 로그인하면 된다
        return KeyringStore(service_name="nodpact", key_sanitization_strategy=KeyringV1KeySanitizationStrategy(),
                            collection_sanitization_strategy=KeyringV1CollectionSanitizationStrategy())


class Connection:
    """서버 하나와의 연결. 연결을 열고 닫는 일은 한 작업(task) 안에서 끝나야 해서 따로 돌린다."""

    def __init__(self, server: Server, storage=None):
        self.server, self.storage = server, storage
        self.state, self.error = "연결 안 됨", ""
        self.tools: list[tuple[Tool, BaseTool]] = []
        self.missing: list[str] = []       # 설정에 적었지만 서버에 없는 도구
        self.instructions = ""             # 서버가 준 안내문
        self._task: asyncio.Task | None = None

    async def open(self):
        if self._task and not self._task.done():
            return
        self.state, self.error = "연결 중", ""
        self._ready, self._stop = asyncio.Event(), asyncio.Event()
        self._task = asyncio.create_task(self._hold())
        await self._ready.wait()

    async def close(self):
        if self._task:
            self._stop.set()
            if not self._ready.is_set():
                self._task.cancel()        # 로그인을 기다리는 중이면 그만둔다
            await asyncio.gather(self._task, return_exceptions=True)

    def _auth(self):
        s = self.server
        if not s.login:
            return s.key or None
        return OAuth(client_name="Nodpact", token_storage=self.storage or token_storage(), scopes=list(s.scopes) or None,
                     client_id=s.client_id or None, client_secret=s.client_secret or None, issuer=s.issuer or None)

    async def _hold(self):
        try:
            async with MCPAdapter(Client(self.server.url, auth=self._auth(), timeout=TIMEOUT)) as adapter:
                self._read(await adapter.client.list_tools(), await adapter.list_tools(), adapter.client.instructions)
                self.state = "연결됨"
                self._ready.set()
                await self._stop.wait()
            self.state = "연결 안 됨"
        except asyncio.CancelledError:
            self.state = "연결 안 됨"
            raise
        except Exception as e:
            log.debug("%s 연결 실패", self.server.name, exc_info=True)
            self.state, self.error = "오류", explain(e, self.server.login)
        finally:
            self._ready.set()

    def _read(self, listed, adapted, instructions):
        by_name = {t.name: t for t in adapted}
        self.instructions, self.tools = instructions or "", []
        for t in listed:
            if self.server.tools and t.name not in self.server.tools:
                continue                   # 설정에 없는 도구는 모델에게 보이지 않는다
            hints = t.annotations
            self.tools.append((Tool(
                name=t.name, title=t.title or (hints and hints.title) or t.name, server=self.server.name,
                read_only=bool(hints and hints.read_only_hint),
                destructive=not hints or hints.destructive_hint is not False,   # 표시가 없으면 되돌리기 어려운 것으로 본다
                trusted=self.server.trusted, always_ask=t.name in self.server.always_ask,
                labels={k: str(v.get("description") or v.get("title") or "") for k, v in (t.input_schema.get("properties") or {}).items()
                        if isinstance(v, dict)}), by_name[t.name]))
        have = {t.name for t in listed}
        self.missing = [n for n in (*self.server.tools, *self.server.always_ask) if n not in have]


def explain(error: BaseException, login: bool = False) -> str:
    """연결하지 못한 까닭을 한 문장으로 알린다. 원래 오류 문장에는 주소나 키가 들어 있을 수 있어 옮기지 않는다."""
    chain, seen = [error], []
    while chain:
        e = chain.pop()
        if e is None or e in seen:
            continue
        seen.append(e)
        chain += [e.__cause__, e.__context__, *getattr(e, "exceptions", ())]
    for e in seen:
        if isinstance(e, httpx2.HTTPStatusError) and e.response.status_code in (401, 403):
            return "서버가 접속을 거절했습니다. 키가 맞는지 확인하세요"
    if any(isinstance(e, httpx2.ConnectError) for e in seen):
        return "서버에 접속하지 못했습니다. 서버가 실행 중인지, 주소가 맞는지 확인하세요"
    if login:
        return "로그인을 마치지 못했습니다. 「연결」을 눌러 다시 로그인하세요"
    return f"연결하지 못했습니다. 주소와 키가 맞는지 확인하세요({type(error).__name__})"
