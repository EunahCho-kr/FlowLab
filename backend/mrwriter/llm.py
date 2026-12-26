"""LLM 호출 한 곳. SSAFY GMS(OpenAI 호환 /chat/completions). 키는 .env GMS_KEY.

- 키가 없으면 AiUnavailable(503), 30초 넘으면 AiTimeout(504), 그 밖의 실패는 AiError(502).
- 답은 JSON 하나로 받는다(response_format json_object). 풀어서 dict로 돌려준다.
"""

import json
import logging
import urllib.error
import urllib.request
from dataclasses import dataclass

from django.conf import settings

from config.exceptions import AiError, AiTimeout, AiUnavailable

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 30
# 추론 모델은 생각하는 데도 토큰을 쓴다. 초안 자체는 2000토큰 안쪽(#32 요약·세부 포함)
MAX_COMPLETION_TOKENS = 6000


@dataclass
class Reply:
    data: dict
    model: str  # 실제로 답한 모델 (예: gpt-5.4-mini-2026-03-17)
    tokens: int | None = None  # 이번 호출에 쓴 토큰 (usage.total_tokens). 설정 연결 상태의 "이번 주 토큰"


def chat_json(messages: list[dict]) -> Reply:
    if not settings.GMS_KEY:
        raise AiUnavailable()
    payload = {
        "model": settings.LLM_MODEL,
        "messages": messages,
        "response_format": {"type": "json_object"},
        "max_completion_tokens": MAX_COMPLETION_TOKENS,
    }
    req = urllib.request.Request(
        f"{settings.GMS_BASE_URL}/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {settings.GMS_KEY}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as res:
            body = json.loads(res.read())
    except TimeoutError as e:
        raise AiTimeout() from e
    except urllib.error.HTTPError as e:
        logger.warning("LLM HTTP %s: %s", e.code, e.read()[:500])
        raise AiError() from e
    except urllib.error.URLError as e:
        if isinstance(e.reason, TimeoutError):  # socket.timeout도 TimeoutError다
            raise AiTimeout() from e
        logger.warning("LLM 연결 실패: %s", e)
        raise AiError() from e
    except json.JSONDecodeError as e:
        raise AiError() from e

    try:
        choice = body["choices"][0]
        content = choice["message"]["content"]
        data = json.loads(content)
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as e:
        logger.warning("LLM 답을 못 알아봄: %s", str(body)[:500])
        raise AiError() from e
    if not isinstance(data, dict):
        raise AiError()
    usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
    tokens = usage.get("total_tokens")
    return Reply(
        data=data,
        model=str(body.get("model") or settings.LLM_MODEL)[:50],
        tokens=tokens if isinstance(tokens, int) else None,
    )
