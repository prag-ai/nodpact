"""서버 없이 확인하는 것: 승인 규칙, 미리보기 찾기, 숫자 확인, 설정, 기록에서 키 가리기."""
import json

import pytest

from nodpact.approval import Tool, find_preview, must_ask, unknown_numbers, visible
from nodpact.config import Model, Server, Settings, load
from nodpact.record import Record


@pytest.mark.parametrize("tool, ask", [
    (Tool("조회", read_only=True, destructive=False, trusted=True), False),
    (Tool("조회", read_only=True, destructive=False), True),                                  # 믿지 않는 서버는 조회도 묻는다
    (Tool("조회", read_only=True, trusted=True, always_ask=True), True),
    (Tool("메일 보내기", read_only=False, destructive=False, trusted=True), True),            # 「파괴적이지 않음」을 믿지 않는다
    (Tool("표시 없음", trusted=True), True)])
def test_must_ask(tool, ask):
    assert must_ask(tool) is ask


def test_rule_cannot_skip_changes():
    """규칙은 조회에만 적용된다. 무엇을 돌려주든 바꾸는 도구는 묻는다."""
    never = lambda tool: False
    assert must_ask(Tool("조회", read_only=True), never) is False
    assert must_ask(Tool("배차", read_only=False, trusted=True), never) is True
    assert must_ask(Tool("조회", read_only=True, always_ask=True), never) is True


def test_find_preview():
    listing = '{"orders": ["TO-1", "TO-2"], "carrier": "평진운수"}'
    preview = '{"order_id": "TO-1", "carrier": "평진운수", "confirm_token": "AS-9F"}'
    later = '{"order_id": "TO-1", "carrier": "평진운수", "status": "배차중"}'
    args = {"order_id": "TO-1", "carrier": "평진운수", "confirm_token": "AS-9F"}
    assert find_preview(args, [listing, preview, later]) == preview       # 나중 결과보다 확정 번호가 있는 결과를 고른다
    assert find_preview({"memo": "처음 보는 말"}, [listing]) == ""
    assert find_preview({}, [listing]) == ""


def test_unknown_numbers():
    known = ['{"count": 87, "total": 25132000}', "3월 16일까지 정리해 줘"]
    assert unknown_numbers({"body": "총 87건, 25,132,000원, 16일 기준"}, known) == []
    assert unknown_numbers({"body": "총 88건, 25,132,000원", "list": [{"n": 4521}]}, known) == ["88", "4521"]


def test_visible():
    assert visible({"to": "a@b.example\u200b"}) == {"to": "a@b.example[U+200B]"}
    assert visible(["줄\n바꿈", 3]) == ["줄\n바꿈", 3]


def test_load(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LLM_MODEL", "m")
    monkeypatch.setenv("MY_KEY", "staff-secret-1")
    p = tmp_path / "nodpact.toml"
    p.write_text('user = "박서준"\n[[servers]]\nname = "직원용"\nurl = "http://127.0.0.1:1/mcp"\nkey_env = "MY_KEY"\ntools = ["a"]\n', encoding="utf-8")
    s = load(p)
    assert (s.user, s.servers[0].key, s.servers[0].tools, s.model.name) == ("박서준", "staff-secret-1", ("a",), "m")
    assert "staff-secret-1" not in repr(s)
    p.write_text('[[servers]]\nname = "직원용"\nurl = "http://127.0.0.1:1/mcp"\nkey = "staff-secret-1"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="적지 않습니다") as e:
        load(p)
    assert "staff-secret-1" not in str(e.value)
    monkeypatch.delenv("MY_KEY")
    p.write_text('[[servers]]\nname = "직원용"\nurl = "http://127.0.0.1:1/mcp"\nkey_env = "MY_KEY"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="MY_KEY"):
        load(p)


def test_bad_settings():
    with pytest.raises(ValueError, match="http"):
        Server("a", "python server.py")
    with pytest.raises(ValueError, match="issuer"):
        Server("a", "https://a.example/mcp", client_secret="x")
    with pytest.raises(ValueError, match="겹칩니다"):
        Settings([Server("a", "http://a"), Server("a", "http://b")])


def test_example_settings(tmp_path, monkeypatch):
    """예시 파일은 그대로 읽히고, 주석을 풀어도 읽힌다."""
    from helpers import ROOT
    monkeypatch.chdir(tmp_path)
    for k in ("LLM_MODEL", "SUPPLIES_KEY", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"):
        monkeypatch.setenv(k, "value-1234")
    text = (ROOT / "nodpact.example.toml").read_text(encoding="utf-8")
    p = tmp_path / "n.toml"
    p.write_text(text, encoding="utf-8")
    assert [s.name for s in load(p).servers] == ["비품 신청"]
    p.write_text("\n".join(x[2:] if x.startswith(("# [[", "# name", "# url", "# login", "# client", "# issuer", "# scopes", "# tools")) else x
                           for x in text.splitlines()), encoding="utf-8")
    s = load(p)
    assert [x.name for x in s.servers] == ["비품 신청", "Notion", "Gmail", "Drive"] and s.servers[2].tools == ("create_draft",)


def test_record_masks_keys(tmp_path):
    s = Settings([Server("a", "http://a", key="staff-secret-1")], Model("m", key="model-secret-1"))
    r = Record(tmp_path / "x" / "log.jsonl", "박서준", s.secrets())
    r.write("승인", Tool("t", server="a"), {"memo": "staff-secret-1 와 model-secret-1"})
    text = (tmp_path / "x" / "log.jsonl").read_text(encoding="utf-8")
    assert "secret" not in text and json.loads(text)["user"] == "박서준" and r.read()[0]["event"] == "승인"
