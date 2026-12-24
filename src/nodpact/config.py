"""설정. 연결할 MCP 서버와 모델을 정한다. 키는 설정 파일에 적지 않고 환경 변수(.env)에서 읽는다."""
from __future__ import annotations

import getpass
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import find_dotenv, load_dotenv


@dataclass(frozen=True)
class Server:
    """연결할 MCP 서버 하나."""
    name: str                                        # 화면과 기록에 나오는 이름
    url: str                                         # http(s)로 시작하는 주소. 프로그램을 실행하는 방식(stdio)은 받지 않는다
    key: str = field(default="", repr=False)         # 직원 키. Authorization 헤더로 보낸다
    login: bool = False                              # 브라우저로 로그인하는 서버(OAuth)
    trusted: bool = False                            # 믿는 서버. 읽기 전용이라고 표시한 도구는 묻지 않고 실행한다
    tools: tuple[str, ...] = ()                      # 쓸 도구. 비우면 모두 쓴다
    always_ask: tuple[str, ...] = ()                 # 읽기 전용이라도 늘 물을 도구
    client_id: str = ""                              # 로그인에 쓸 OAuth 클라이언트. 비우면 서버에 스스로 등록한다
    client_secret: str = field(default="", repr=False)
    issuer: str = ""                                 # client_id를 발급한 로그인 서버. client_secret을 다른 곳에 보내지 않게 한다
    scopes: tuple[str, ...] = ()

    def __post_init__(self):
        for name in ("tools", "always_ask", "scopes"):   # 목록으로 적어도 받는다
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if not self.url.startswith(("http://", "https://")):
            raise ValueError(f"{self.name}: 서버 주소는 http:// 나 https:// 로 시작해야 합니다")
        if self.client_secret and not self.issuer:
            raise ValueError(f"{self.name}: client_secret을 쓰려면 issuer(로그인 서버 주소)도 적어야 합니다")


@dataclass(frozen=True)
class Model:
    """대화에 쓸 모델."""
    name: str
    provider: str = "openai"                         # openai, google_genai, anthropic
    key: str = field(default="", repr=False)
    base_url: str = ""                               # 사내 모델 서버의 주소(OpenAI 호환). 비우면 그 회사의 API를 쓴다

    @classmethod
    def from_env(cls) -> Model:
        load_dotenv(find_dotenv(usecwd=True))
        name = os.environ.get("LLM_MODEL", "")
        if not name:
            raise ValueError("LLM_MODEL이 비어 있습니다. .env에 쓸 모델 이름을 적으세요")
        return cls(name, os.environ.get("LLM_PROVIDER") or "openai", os.environ.get("LLM_API_KEY", ""), os.environ.get("LLM_BASE_URL", ""))


@dataclass(frozen=True)
class Settings:
    servers: list[Server]
    model: Model | None = None                       # 비우면 .env에서 읽는다
    user: str = ""                                   # 기록에 남길 이름. 비우면 컴퓨터 사용자 이름
    log: str = "logs/nodpact.jsonl"
    instructions: str = ""                           # 회사가 더하는 지침

    def __post_init__(self):
        object.__setattr__(self, "user", self.user or getpass.getuser())
        names = [s.name for s in self.servers]
        if len(set(names)) != len(names):
            raise ValueError("서버 이름이 겹칩니다. 서버마다 다른 이름을 적으세요")

    def secrets(self) -> list[str]:
        """화면과 기록에 나오면 안 되는 값."""
        found = [x for s in self.servers for x in (s.key, s.client_secret)] + [self.model.key if self.model else ""]
        return [x for x in found if len(x) >= 6]


def load(path: str | Path = "nodpact.toml") -> Settings:
    """설정 파일을 읽는다. key_env처럼 _env로 끝나는 항목에는 값이 든 환경 변수의 이름을 적는다."""
    load_dotenv(find_dotenv(usecwd=True))
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    servers = []
    for raw in data.pop("servers", []):
        for item in ("key", "client_id", "client_secret"):
            if item in raw and item != "client_id":
                raise ValueError(f"{raw.get('name')}: {item}는 설정 파일에 적지 않습니다. .env에 두고 {item}_env에 변수 이름을 적으세요")
            variable = raw.pop(f"{item}_env", None)
            if variable:
                if not os.environ.get(variable):
                    raise ValueError(f"{raw.get('name')}: 환경 변수 {variable}가 비어 있습니다. .env를 확인하세요")
                raw[item] = os.environ[variable]
        servers.append(Server(**raw))
    return Settings(servers=servers, model=Model.from_env(), **data)
