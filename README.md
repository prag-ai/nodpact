# Nodpact

**Nothing changes without your nod.**

회사의 MCP 서버에 연결해 쓰는 작은 업무 에이전트입니다. 직원이 말로 요청하면 회사 시스템에서 찾아 주고, 데이터를 바꾸거나 밖으로 내보내는 일은 직원이 승인해야 실행합니다.

![승인 화면. 마우스 2개를 신청하기 전에 보낼 값과 금액을 보여 주고 승인을 기다린다](https://raw.githubusercontent.com/prag-ai/nodpact/main/docs/images/approval.png)

- **승인:** 승인 창에 모델이 쓴 설명이 아니라 서버로 보낼 실제 값과, 그 값이 나온 서버의 결과를 보여 줍니다.
- **기록:** 누가 무엇을 승인하거나 거절했는지 파일에 남습니다.
- **셸과 파일 접근이 없습니다.** 설정에 적은 MCP 서버의 도구만 씁니다.
- **모델을 고를 수 있습니다.** OpenAI, Gemini, Claude의 API나 OpenAI 호환 사내 모델 서버를 씁니다.

## 써 보기

Python 3.11 이상과 [uv](https://docs.astral.sh/uv/)가 필요합니다. 저장소에 들어 있는 비품 신청 서버로 승인까지 해 볼 수 있습니다.

```bash
git clone https://github.com/prag-ai/nodpact && cd nodpact
uv sync
cp .env.example .env                       # 모델 이름과 API 키를 적습니다
cp nodpact.example.toml nodpact.toml
uv run python examples/supplies_server.py  # 터미널 1
uv run nodpact                             # 터미널 2
```

브라우저가 열리면 이렇게 요청해 보세요.

> 무선 마우스 2개 신청해 줘

미리보기로 금액을 확인한 뒤 아래쪽 입력칸이 노란 승인 칸으로 바뀝니다. 「거절」을 누르면 아무것도 신청되지 않습니다.

Gemini나 Claude를 쓰려면 `uv sync --extra gemini`나 `uv sync --extra claude`로 설치합니다.

## 회사 서버에 연결하기

```bash
uv tool install nodpact     # Gemini는 "nodpact[gemini]", Claude는 "nodpact[claude]"
```

빈 폴더에 [nodpact.example.toml](https://github.com/prag-ai/nodpact/blob/main/nodpact.example.toml)을 `nodpact.toml`로, [.env.example](https://github.com/prag-ai/nodpact/blob/main/.env.example)을 `.env`로 저장해 고친 뒤, 그 폴더에서 `nodpact`를 실행합니다. `nodpact.toml`에는 서버를 적습니다.

| 항목 | 뜻 |
|---|---|
| `name`, `url` | 화면에 나올 이름과 MCP 서버 주소(Streamable HTTP) |
| `key_env` | 직원 키가 든 환경 변수의 이름. 키는 `.env`에 둡니다 |
| `trusted` | 믿는 서버인지. `true`면 읽기 전용 도구는 묻지 않습니다 |
| `tools` | 쓸 도구. 비우면 모두 씁니다 |
| `always_ask` | 읽기 전용이라도 늘 물을 도구 |
| `login` | 브라우저로 로그인하는 서버(OAuth). Notion, Gmail, Drive에 씁니다 |

Notion, Gmail, Drive를 연결하는 예는 `nodpact.example.toml`에 있습니다.

### 회사에 맞게 고치기

기본 지시문은 어느 회사에서나 같은 규칙입니다. 숫자는 도구가 준 값만 쓰고, 승인을 대신 판단하지 않습니다. 회사마다 다른 것은 아래 자리에 적습니다.

| 고칠 것 | 적는 곳 |
|---|---|
| 말투, 회사 용어, 보고서 양식 | `nodpact.toml`의 `instructions` |
| 업무 규칙, 용어의 뜻, 꼭 알려 줄 값 | MCP 서버의 안내문과 도구 설명, 도구 결과 |
| 권한, 계산 | MCP 서버의 코드. 지시문에만 적으면 모델이 어길 수 있습니다 |

`instructions`는 짧게 적습니다. 「짧게 답한다」고 적을 때는 빼면 안 되는 내용도 함께 적으세요.

## 무엇을 승인받나

- 읽기 전용이 아닌 도구는 **항상** 묻습니다. 이것을 끄는 설정은 없습니다.
- 읽기 전용 도구는 믿는 서버일 때만 묻지 않습니다.
- 서버가 「파괴적이지 않음」이라고 표시했어도 묻습니다. 메일 보내기 도구에도 그렇게 표시한 서버가 있기 때문입니다.

승인은 실수를 막을 뿐 권한을 대신하지 않습니다. 누가 무엇을 할 수 있는지는 MCP 서버가 검사해야 합니다.

## 알아둘 점

- 화면은 이 PC에서만 접속됩니다. 한 사람이 자기 PC에서 쓰는 방식입니다.
- 외부 API 모델을 쓰면 질문과 도구 결과가 그 회사로 전송됩니다. Notion이나 Google에 만든 글도 그 회사에 저장됩니다.
- `logs/nodpact.jsonl`에는 도구에 보낸 값이 그대로 남습니다. 개인정보가 들어갈 수 있으니 보관 기간을 정하세요. 키는 남기지 않습니다.
- 로그인해서 받은 토큰은 운영체제의 자격 증명 저장소에 둡니다.

## 파이썬에서 쓰기

```python
import asyncio
from nodpact import Nodpact, load

async def main():
    async with Nodpact(load()) as agent:
        answer = await agent.ask("재고가 가장 적은 비품이 뭐야?")   # decide를 주지 않으면 승인할 일은 모두 거절합니다
        print(answer.text)

asyncio.run(main())
```

화면을 직접 실행하면서 승인 규칙을 바꾸려면 `run(settings, rule=...)`을 씁니다. 규칙은 읽기 전용 도구에만 적용됩니다.

## English

Nodpact is a small work agent for MCP servers that runs on your own PC, with a browser UI. Employees ask in plain language; it looks things up through your company's MCP servers, and anything that changes data or leaves the company waits for the person's approval. The approval screen shows the exact values about to be sent, not the model's summary of them. Works with OpenAI-compatible servers (including self-hosted vLLM), OpenAI, Gemini, and Claude. The interface is in Korean.

## 라이선스

Apache-2.0. 화면 글꼴 Pretendard는 SIL Open Font License 1.1을 따릅니다(`src/nodpact/font/LICENSE.txt`).
