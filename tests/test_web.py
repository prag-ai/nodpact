"""화면이 쓰는 주소를 확인한다. 다른 웹사이트가 승인을 대신 누르지 못해야 한다."""
import time

import pytest
from fastapi.testclient import TestClient
from test_agent import order, settings

from nodpact import Nodpact
from nodpact.web import create_app


@pytest.fixture
def client(tmp_path, supplies):
    app = create_app(Nodpact(settings(tmp_path, supplies), model=order()))
    with TestClient(app, base_url="http://127.0.0.1:8200", headers={"X-Nodpact": app.state.token}) as c:
        yield c


def wait(c):
    for _ in range(100):
        s = c.get("/api/state").json()
        if not s["busy"]:
            return s
        time.sleep(0.05)
    raise AssertionError("끝나지 않는다")


def test_ask_approve(client, supplies):
    assert client.post("/api/ask", json={"text": "무선 마우스 2개 신청해 줘"}).status_code == 200
    s = wait(client)
    card = s["events"][-1]
    assert [e["type"] for e in s["events"]] == ["user", "tool", "result", "tool", "approval"] and card["title"] == "비품 신청"
    assert client.post("/api/ask", json={"text": "다른 일"}).status_code == 409
    assert client.post("/api/decide", json={"id": "x", "approve": True}).status_code == 409
    assert client.post("/api/decide", json={"id": card["id"], "approve": True}).status_code == 200
    s = wait(client)
    assert s["events"][-1]["text"] == "끝났습니다" and s["events"][4]["decision"] == "승인"
    assert client.post("/api/decide", json={"id": card["id"], "approve": True}).status_code == 409
    assert [r["event"] for r in client.get("/api/records").json()] == ["실행", "승인", "실행"]
    assert supplies.key not in client.get("/api/state").text + client.get("/").text


def test_new_talk_drops_waiting(client):
    client.post("/api/ask", json={"text": "신청"})
    wait(client)
    assert client.post("/api/new", json={}).status_code == 200
    assert client.get("/api/state").json()["events"] == []
    assert [r["event"] for r in client.get("/api/records").json()] == ["실행"]


def test_only_this_page(client):
    for path, body in [("ask", {"text": "a"}), ("decide", {"id": "a", "approve": True}), ("connect", {"name": "비품"}), ("new", {})]:
        assert client.post(f"/api/{path}", json=body, headers={"X-Nodpact": ""}).status_code == 403
    assert client.get("/api/state", headers={"X-Nodpact": "틀림".encode()}).status_code == 403
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 400
    assert "script-src 'nonce-" in client.get("/").headers["content-security-policy"]
