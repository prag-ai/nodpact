import pytest
from helpers import ROOT, free_port, start

from nodpact import Server


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def supplies():
    """비품 신청 서버를 새로 실행한다."""
    port = free_port()
    p = start([ROOT / "examples" / "supplies_server.py"], port, SUPPLIES_PORT=str(port))
    yield Server("비품", f"http://127.0.0.1:{port}/mcp", key="demo-staff-key", trusted=True)
    p.kill()
    p.wait()
