"""기록. 누가 무엇을 승인하거나 거절했고, 도구가 어떻게 끝났는지 파일에 한 줄씩 남긴다."""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from langchain.agents.middleware import AgentMiddleware
from langchain.messages import ToolMessage
from langgraph.errors import GraphBubbleUp

from .approval import Tool


class Record:
    def __init__(self, path: str | Path, user: str, secrets: list[str]):
        self.path, self.user, self.secrets = Path(path), user, secrets

    def mask(self, text: str) -> str:
        for s in self.secrets:
            text = text.replace(s, "[가림]")
        return text

    def write(self, event: str, tool: Tool, args: dict, **more):
        """승인은 실행하기 전에, 실행 결과는 끝난 뒤에 남긴다. 실행하다 프로그램이 꺼져도 승인한 사실은 남는다."""
        line = {"at": datetime.now().astimezone().isoformat(timespec="seconds"), "event": event, "user": self.user,
                "server": tool.server, "tool": tool.name, "args": args, **more}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(self.mask(json.dumps(line, ensure_ascii=False, default=str)) + "\n")

    def read(self, last: int = 200) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(x) for x in self.path.read_text(encoding="utf-8").splitlines()[-last:] if x.strip()]


class RecordCalls(AgentMiddleware):
    """실제로 실행한 도구 호출을 기록한다. 거절한 호출은 여기까지 오지 않는다."""

    def __init__(self, record: Record, tools: dict[str, Tool]):
        super().__init__()
        self.record, self.by_name = record, tools

    async def awrap_tool_call(self, request, handler):
        call, started = request.tool_call, time.monotonic()
        tool = self.by_name.get(call["name"], Tool(call["name"]))
        try:
            message = await handler(request)
        except GraphBubbleUp:              # 사람에게 묻느라 멈춘 것이지 실패가 아니다
            raise
        except Exception as e:             # 도구 하나가 실패해도 대화는 이어 간다
            message = ToolMessage(f"도구를 실행하다 오류가 났다({type(e).__name__}). 처리됐는지 알 수 없으니 "
                                  "다시 실행하기 전에 조회로 확인한다",
                                  tool_call_id=call["id"], name=call["name"], status="error")
        failed = getattr(message, "status", "") == "error"
        self.record.write("실행", tool, call["args"], id=call["id"], result="실패" if failed else "성공",
                          ms=round((time.monotonic() - started) * 1000))
        return message
