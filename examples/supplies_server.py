"""예제 MCP 서버: 비품 신청. Nodpact를 회사 서버 없이 써 볼 때 실행한다.

실행: python examples/supplies_server.py   →  http://127.0.0.1:8300/mcp   (직원 키 demo-staff-key)
데이터는 메모리에만 있어 서버를 끄면 처음으로 돌아간다.
"""
from __future__ import annotations

import os
import secrets
from typing import Annotated, Any

from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

PORT = int(os.environ.get("SUPPLIES_PORT", "8300"))
STOCK = {"A4 용지": {"left": 42, "price": 5400}, "무선 마우스": {"left": 7, "price": 18900}, "노트북 거치대": {"left": 3, "price": 32000}}
PREVIEWS: dict[str, dict] = {}
REQUESTS: list[dict] = []

READ = ToolAnnotations(read_only_hint=True, destructive_hint=False)
Item = Annotated[str, Field(description="비품 이름. 예: A4 용지")]
Count = Annotated[int, Field(ge=1, le=100, description="개수")]


class Keys(TokenVerifier):
    async def verify_token(self, token: str) -> AccessToken | None:
        return AccessToken(token=token, client_id="staff", scopes=[]) if token == "demo-staff-key" else None


mcp = MCPServer(name="supplies", title="비품 신청", token_verifier=Keys(), log_level="WARNING",
                auth=AuthSettings.model_validate({"issuer_url": f"http://127.0.0.1:{PORT}", "resource_server_url": None}),
                instructions="비품 재고를 찾고 신청한다. 신청하기 전에 반드시 미리보기로 금액을 확인한다.")


@mcp.tool(title="재고 보기", annotations=READ)
def list_stock() -> dict[str, Any]:
    """비품마다 남은 개수와 가격(원)."""
    return {"items": [{"item": k, **v} for k, v in STOCK.items()], "requests": len(REQUESTS)}


@mcp.tool(title="비품 신청 미리보기", annotations=READ)
def preview_request(item: Item, count: Count) -> dict[str, Any]:
    """신청할 비품의 금액을 계산하고 확정 번호를 준다. 아직 신청되지 않는다."""
    if item not in STOCK:
        raise ToolError(f"없는 비품이다. 있는 것: {', '.join(STOCK)}")
    if count > STOCK[item]["left"]:
        raise ToolError(f"재고가 {STOCK[item]['left']}개뿐이다")
    token = "RQ-" + secrets.token_hex(3).upper()
    PREVIEWS[token] = {"item": item, "count": count, "total": STOCK[item]["price"] * count}
    return {"preview": PREVIEWS[token], "confirm_token": token, "note": "아직 신청되지 않았다. 확정 번호로 신청을 마친다"}


@mcp.tool(title="비품 신청", annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False))
def submit_request(confirm_token: Annotated[str, Field(description="미리보기가 준 확정 번호")]) -> dict[str, Any]:
    """미리보기한 내용으로 신청한다. 재고가 줄어든다."""
    p = PREVIEWS.pop(confirm_token, None)
    if p is None:
        raise ToolError("확정 번호가 없거나 이미 썼다. 미리보기를 다시 한다")
    if p["count"] > STOCK[p["item"]]["left"]:
        raise ToolError("그 사이 재고가 줄었다. 미리보기를 다시 한다")
    STOCK[p["item"]]["left"] -= p["count"]
    REQUESTS.append(p)
    return {"done": p, "left": STOCK[p["item"]]["left"]}


if __name__ == "__main__":
    print(f"비품 신청 MCP 서버: http://127.0.0.1:{PORT}/mcp", flush=True)
    mcp.run(transport="streamable-http", host="127.0.0.1", port=PORT, json_response=True, stateless_http=True)
