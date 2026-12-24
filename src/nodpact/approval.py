"""승인. 무엇을 직원에게 물을지 정하고, 승인 창에 보여 줄 내용을 모은다."""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Tool:
    """승인 규칙이 보는 도구 정보. 읽기 전용인지는 서버가 스스로 적은 것이다."""
    name: str
    title: str = ""
    server: str = ""
    read_only: bool = False
    destructive: bool = True
    trusted: bool = False          # 설정에서 믿는 서버로 정했는지
    always_ask: bool = False
    labels: dict[str, str] = field(default_factory=dict)   # 입력값의 설명


@dataclass(frozen=True)
class Approval:
    """직원에게 보여 줄 승인 요청 하나."""
    id: str
    call: str                      # 어느 도구 호출을 묻는지
    tool: Tool
    args: dict                     # 서버로 보낼 실제 입력값
    preview: str = ""              # 이 입력값이 나온 서버의 결과
    unknown_numbers: list[str] = field(default_factory=list)   # 서버 결과와 대화 어디에도 없던 숫자


Rule = Callable[[Tool], bool]


def ask_unless_trusted(tool: Tool) -> bool:
    """기본 규칙. 믿는 서버의 조회만 묻지 않는다."""
    return not tool.trusted


def must_ask(tool: Tool, rule: Rule | None = None) -> bool:
    """이 도구를 쓸 때 직원에게 물을까. 규칙은 조회에만 적용한다.
    읽기 전용이 아닌 도구는 어떤 규칙을 주어도 묻는다. 「파괴적이지 않음」 표시도 믿지 않는다. 메일 보내기에도 그렇게 적혀 있다."""
    if not tool.read_only or tool.always_ask:
        return True
    return bool((rule or ask_unless_trusted)(tool))


def _values(x) -> list[str]:
    if isinstance(x, dict):
        return [v for y in x.values() for v in _values(y)]
    if isinstance(x, (list, tuple)):
        return [v for y in x for v in _values(y)]
    return [] if x is None or isinstance(x, bool) else [str(x)]


def find_preview(args: dict, results: list[str]) -> str:
    """입력값이 어느 결과에서 나왔는지 찾는다. 확정 번호처럼 한 결과에만 있는 값을 가장 크게 친다. 점수가 같으면 최근 것."""
    best, best_score = "", 0.0
    values = {v for v in _values(args) if len(v) >= 2}
    found = {v: sum(v in r for r in results) for v in values}
    for r in reversed(results):
        score = sum(1 / found[v] for v in values if v in r)
        if score > best_score + 1e-9:
            best, best_score = r, score
    return best


def _numbers(text: str) -> list[str]:
    return [n for n in (m.replace(",", "") for m in re.findall(r"\d[\d,]*(?:\.\d+)?", text)) if len(n) >= 2]


def unknown_numbers(args: dict, known: list[str]) -> list[str]:
    """보낼 내용에 있는 두 자리 이상 숫자 가운데 서버 결과와 직원의 말에 없던 것. 모델이 지어냈거나 직접 계산한 숫자다."""
    have = {n for text in known for n in _numbers(text)}
    return list(dict.fromkeys(n for v in _values(args) for n in _numbers(v) if n not in have))


def visible(x):
    """눈에 보이지 않는 글자를 드러낸다. 화면에 보이는 값과 실제로 보내는 값이 달라 보이지 않게 한다."""
    if isinstance(x, dict):
        return {visible(k): visible(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [visible(v) for v in x]
    if not isinstance(x, str):
        return x
    return "".join(f"[U+{ord(c):04X}]" if unicodedata.category(c) in ("Cf", "Cc") and c not in "\n\t\r" else c for c in x)
