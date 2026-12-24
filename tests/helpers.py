"""테스트에서 함께 쓰는 것. 모델 자리에는 정해진 답만 내는 가짜 모델을 넣어 요금이 들지 않는다."""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

ROOT = Path(__file__).resolve().parent.parent


class Script(GenericFakeChatModel):
    """차례로 답하는 가짜 모델. 답 자리에 함수를 넣으면 그때까지의 대화를 보고 답을 만든다."""
    seen: list = []

    def bind_tools(self, tools, **_):
        return self

    def _generate(self, messages, *a, **k):
        self.seen.append(messages)
        return super()._generate(messages, *a, **k)


def model(*steps):
    seen = []

    def replies():
        for s in steps:
            s = s(seen[-1]) if callable(s) else s
            if isinstance(s, Exception):
                raise s
            yield AIMessage(s) if isinstance(s, str) else s
    return Script.model_construct(messages=replies(), seen=seen)


def call(name, args=None, id="c1"):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args or {}, "id": id}])


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start(args, port, cwd=ROOT, **env) -> subprocess.Popen:
    p = subprocess.Popen([sys.executable, *map(str, args)], cwd=cwd, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **env},
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    for _ in range(100):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return p
        if p.poll() is not None:
            break
        time.sleep(0.1)
    p.kill()
    raise RuntimeError(p.stderr.read().decode()[-800:])
