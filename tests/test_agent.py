"""비품 신청 서버에 실제로 연결해, 가짜 모델로 승인과 거절을 확인한다."""
import json

import pytest
from helpers import call, model
from langchain_core.messages import AIMessage

from nodpact import Nodpact, Server, Settings
from nodpact import agent as agent_module

pytestmark = pytest.mark.anyio


def settings(tmp_path, *servers, **kw):
    return Settings(list(servers), user="박서준", log=str(tmp_path / "log.jsonl"), **kw)


def token(messages):
    return json.loads(messages[-1].text)["confirm_token"]


def submit(messages):
    return call("submit_request", {"confirm_token": token(messages)}, "c2")


def order():
    return model(call("preview_request", {"item": "무선 마우스", "count": 2}), submit, "끝났습니다",
                 call("list_stock", id="c3"), "확인했습니다")


def left(answer):
    return next(x["left"] for x in json.loads(answer.calls[-1]["result"])["items"] if x["item"] == "무선 마우스")


async def test_approve(tmp_path, supplies):
    async with Nodpact(settings(tmp_path, supplies), model=order()) as a:
        assert len(a.tools) == 3 and a.connections[0].state == "연결됨"
        asked = []
        r = await a.ask("무선 마우스 2개 신청해 줘", decide=lambda x: asked.append(x) or True)
        assert r.text == "끝났습니다" and [c["ok"] for c in r.calls] == [True, True] and not r.error
        assert len(asked) == 1 and asked[0].tool.title == "비품 신청" and json.loads(asked[0].preview)["preview"]["total"] == 37800
        assert asked[0].unknown_numbers == []
        assert left(await a.ask("남은 개수는?")) == 5
        events = [(x["event"], x["tool"], x.get("result")) for x in a.record.read()]
        assert events == [("실행", "preview_request", "성공"), ("승인", "submit_request", None), ("실행", "submit_request", "성공"),
                          ("실행", "list_stock", "성공")]


@pytest.mark.parametrize("decide", [None, lambda x: False])
async def test_reject(tmp_path, supplies, decide):
    """거절하거나 물어볼 사람이 없으면 서버로 가지 않는다."""
    m = order()
    async with Nodpact(settings(tmp_path, supplies), model=m) as a:
        r = await a.ask("무선 마우스 2개 신청해 줘", decide=decide)
        assert r.calls[1]["ok"] is False and "거절했다" in m.seen[2][-1].text
        assert left(await a.ask("남은 개수는?")) == 7
        assert ("거절", "submit_request") in [(x["event"], x["tool"]) for x in a.record.read()]
        assert ("실행", "submit_request") not in [(x["event"], x["tool"]) for x in a.record.read()]


async def test_two_approvals_one_by_one(tmp_path, supplies):
    """한 번에 두 개를 요청해도 하나씩 묻고, 승인한 것만 실행한다."""
    def both(messages):
        tokens = [json.loads(m.text)["confirm_token"] for m in messages if m.type == "tool"]
        return AIMessage("", tool_calls=[{"name": "submit_request", "args": {"confirm_token": t}, "id": f"s{i}"} for i, t in enumerate(tokens)])
    previews = AIMessage("", tool_calls=[{"name": "preview_request", "args": {"item": i, "count": 1}, "id": i} for i in ("A4 용지", "무선 마우스")])
    async with Nodpact(settings(tmp_path, supplies), model=model(previews, both, "끝", call("list_stock", id="z"), "끝")) as a:
        r = await a.ask("둘 다 신청", decide=lambda x: "A4 용지" in x.preview)
        assert [ok for _, ok in r.approvals] in ([True, False], [False, True]) and len(r.approvals) == 2
        assert sorted(c["ok"] for c in r.calls if c["name"] == "submit_request") == [False, True]
        stock = json.loads((await a.ask("재고")).calls[-1]["result"])
        assert [x["left"] for x in stock["items"]] == [41, 7, 3] and stock["requests"] == 1


async def test_wait_then_decide_once(tmp_path, supplies):
    """승인을 기다리는 동안 새 요청을 받지 않고, 두 번 승인해도 한 번만 실행한다."""
    async with Nodpact(settings(tmp_path, supplies), model=order()) as a:
        first = [e async for e in a.send("신청")]
        wait = first[-1]["approval"]
        assert [e["type"] for e in await collect(a.send("다른 일"))] == ["error"]
        assert (await collect(a.decide(wait.id, True)))[-1]["text"] == "끝났습니다"
        assert "이미 처리한" in (await collect(a.decide(wait.id, True)))[0]["text"]
        assert left(await a.ask("재고")) == 5


async def collect(stream):
    return [e async for e in stream]


async def test_untrusted_and_rule(tmp_path, supplies):
    """믿는 서버로 정하지 않으면 조회도 묻는다. 규칙으로 조회만 통과시킬 수 있다."""
    plain = Server(supplies.name, supplies.url, key=supplies.key)
    async with Nodpact(settings(tmp_path, plain), model=order()) as a:
        assert [x.tool.name for x, _ in (await a.ask("신청", decide=lambda x: True)).approvals] == ["preview_request", "submit_request"]
    async with Nodpact(settings(tmp_path, plain), model=order(), rule=lambda tool: not tool.read_only) as a:
        assert [x.tool.name for x, _ in (await a.ask("신청", decide=lambda x: True)).approvals] == ["submit_request"]


async def test_tool_list_and_instructions(tmp_path, supplies):
    m = model("네")
    some = Server(supplies.name, supplies.url, key=supplies.key, tools=["list_stock", "없는_도구"])
    async with Nodpact(settings(tmp_path, some, instructions="존댓말을 쓴다."), model=m) as a:
        await a.ask("안녕")
        assert list(a.tools) == ["list_stock"] and a.connections[0].missing == ["없는_도구"]
    system = m.seen[0][0].text
    assert "비품 재고를 찾고" in system and "존댓말을 쓴다." in system and supplies.key not in str(m.seen)


async def test_same_tool_name(tmp_path, supplies):
    """두 서버의 도구 이름이 같으면 뒤 서버의 이름을 바꿔 둘 다 쓴다."""
    two = Server("둘째", supplies.url, key=supplies.key, trusted=True, tools=["list_stock"])
    async with Nodpact(settings(tmp_path, supplies, two), model=model(call("s2_list_stock"), "끝")) as a:
        r = await a.ask("재고")
        assert len(a.tools) == 4 and (r.calls[0]["server"], r.calls[0]["ok"]) == ("둘째", True)


async def test_one_server_down(tmp_path, supplies):
    down = Server("꺼진 서버", "http://127.0.0.1:9/mcp")
    wrong = Server("틀린 키", supplies.url, key="wrong-key-123")
    async with Nodpact(settings(tmp_path, down, wrong, supplies), model=model(call("list_stock"), "끝")) as a:
        assert [c.state for c in a.connections] == ["오류", "오류", "연결됨"]
        assert "실행 중인지" in a.connections[0].error and "키" in a.connections[1].error and "wrong-key" not in a.connections[1].error
        assert (await a.ask("재고")).calls[0]["ok"] is True


async def test_errors_do_not_break_the_talk(tmp_path, supplies, monkeypatch):
    """서버의 거절은 모델에 전하고, 모델 오류 뒤에도 대화를 이어 간다. 오류 문장에 키를 남기지 않는다."""
    m = model(call("preview_request", {"item": "의자", "count": 1}), "없는 비품입니다", RuntimeError(f"bad {supplies.key}"))
    async with Nodpact(settings(tmp_path, supplies), model=m) as a:
        r = await a.ask("의자 신청")
        assert r.calls[0]["ok"] is False and "없는 비품" in r.calls[0]["result"] and r.text == "없는 비품입니다"
        r = await a.ask("다시")
        assert "RuntimeError" in r.error and supplies.key not in r.error
        a.model = model("이어 갑니다")
        a._build()
        assert (await a.ask("그럼?")).text == "이어 갑니다"
        monkeypatch.setattr(agent_module, "MAX_STEPS", 3)
        a.model = model(*[call("list_stock", id=f"r{i}") for i in range(9)])
        a._build()
        assert "나눠서" in (await a.ask("계속")).error


async def test_server_stops_midway(tmp_path):
    """쓰는 동안 서버가 꺼지면 실패로 알리고 프로그램은 멈추지 않는다."""
    from helpers import ROOT, free_port, start
    port = free_port()
    p = start([ROOT / "examples" / "supplies_server.py"], port, SUPPLIES_PORT=str(port))
    s = Server("비품", f"http://127.0.0.1:{port}/mcp", key="demo-staff-key", trusted=True)
    async with Nodpact(settings(tmp_path, s), model=model(call("list_stock"), "서버가 꺼져 있습니다")) as a:
        p.kill()
        p.wait()
        r = await a.ask("재고")
        assert r.calls[0]["ok"] is False and r.text == "서버가 꺼져 있습니다"
