"""ClaudeAPI: 사용자가 직접 발급한 API 키로 Anthropic API를 부른다 (ADR-0008). ClaudeCodeCLI와 같은 이음매다.

- 모델은 Claude Code와 같은 이름(opus, sonnet, haiku)으로 받아 API 모델 id로 바꾼다.
- 구조화 출력: `output_config.format` (json_schema). 모든 객체에 additionalProperties: false가 필요해서 붙인다.
- 노력치: `output_config.effort`. 생각은 모델 기본값(적응형)을 그대로 쓴다.
- 거절(`stop_reason: refusal`)은 그대로 Refused로 올린다. 다른 모델로 넘기는 서버 쪽 대체는 쓰지 않는다
  (product-decisions "오류와 한도": 거절되면 모델을 바꾸지 않는다).
- 사용량: 응답의 토큰 수 × 요금표 (API 환산이 곧 실제 청구액이다).
"""

from __future__ import annotations

import copy
import json
import time

import anthropic

from ..i18n import tr
from .provider import AuthRequired, BadOutput, Block, Completion, LimitReached, Refused, Transient

# Claude Code의 모델 별칭 → API 모델 id (2026-11 기준 최신)
MODELS = {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5"}
# 100만 토큰당 달러 (입력, 출력). Haiku는 10만 토큰 이하 요청의 값
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}
MAX_TOKENS = 32000  # 작품 분석 응답이 길다. 스트리밍으로 받으므로 시간 초과 걱정은 없다


def strict(schema: dict) -> dict:
    """구조화 출력 규칙: 모든 객체에 additionalProperties: false."""
    out = copy.deepcopy(schema)

    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                node.setdefault("additionalProperties", False)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(out)
    return out


def cost(model: str, usage) -> float | None:
    price = PRICES.get(model)
    if price is None or usage is None:
        return None
    inp = (usage.input_tokens or 0) + (getattr(usage, "cache_read_input_tokens", 0) or 0) * 0.1 \
        + (getattr(usage, "cache_creation_input_tokens", 0) or 0) * 1.25
    return round((inp * price[0] + (usage.output_tokens or 0) * price[1]) / 1_000_000, 6)


class ClaudeAPI:
    def __init__(self, api_key: str, client: anthropic.Anthropic | None = None, timeout: float = 900):
        self.client = client or anthropic.Anthropic(api_key=api_key, timeout=timeout, max_retries=2)

    def check(self) -> None:
        """키가 쓸 수 있는지 (요금이 들지 않는 모델 조회로). 안 되면 AuthRequired."""
        try:
            self.client.models.retrieve(MODELS["sonnet"])
        except anthropic.AuthenticationError as e:
            raise AuthRequired(tr("API 키가 올바르지 않습니다 (401). 키를 다시 확인하세요.",
                                   "The API key is not valid (401). Check the key.",
                                   "APIキーが正しくありません (401)。キーを確認してください。")) from e
        except anthropic.PermissionDeniedError as e:
            raise AuthRequired(tr("이 키로는 모델을 쓸 수 없습니다 (403). 키의 권한을 확인하세요.",
                                   "This key can't use the models (403). Check the key's permissions.",
                                   "このキーではモデルを使えません (403)。キーの権限を確認してください。")) from e
        except anthropic.APIConnectionError as e:
            raise Transient(tr("연결할 수 없습니다: {e}", "Can't connect: {e}", "接続できません: {e}", e=e)) from e

    def complete(self, system: str, content: list[Block], schema: dict, model: str, effort: str) -> Completion:
        model_id = MODELS.get(model, model)
        t = time.monotonic()
        try:
            with self.client.messages.stream(
                model=model_id,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=[{"role": "user", "content": content}],
                output_config={"effort": effort, "format": {"type": "json_schema", "schema": strict(schema)}},
            ) as stream:
                msg = stream.get_final_message()
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
            raise AuthRequired(tr("API 키 오류: {m}", "API key error: {m}", "APIキーのエラー: {m}", m=e.message)) from e
        except (anthropic.PaymentRequiredError, anthropic.EnforcedSpendLimitReachedError) as e:
            raise LimitReached(tr("크레딧이나 지출 한도가 부족합니다: {m}", "Out of credits or over the spend limit: {m}",
                                   "クレジットか支出上限が不足しています: {m}", m=e.message)) from e
        except anthropic.RateLimitError as e:  # SDK가 두 번 재시도한 뒤에도
            raise LimitReached(tr("사용 한도: {m}", "Usage limit: {m}", "使用上限: {m}", m=e.message), _retry_at(e)) from e
        except (anthropic.APIConnectionError, anthropic.APITimeoutError, anthropic.InternalServerError) as e:
            raise Transient(tr("일시적 오류: {e}", "Temporary error: {e}", "一時的なエラー: {e}", e=e)) from e
        except anthropic.BadRequestError as e:
            raise BadOutput(tr("요청 오류: {m}", "Request error: {m}", "リクエストのエラー: {m}", m=e.message)) from e
        except anthropic.APIStatusError as e:
            if e.status_code >= 500 or e.status_code in (408, 409):
                raise Transient(tr("API 오류 {c}: {m}", "API error {c}: {m}", "APIエラー {c}: {m}", c=e.status_code,
                                   m=e.message)) from e
            raise BadOutput(tr("API 오류 {c}: {m}", "API error {c}: {m}", "APIエラー {c}: {m}", c=e.status_code,
                               m=e.message)) from e
        wall = round(time.monotonic() - t, 1)
        if msg.stop_reason == "refusal":
            raise Refused(getattr(msg.stop_details, "explanation", None) or "refused")
        if msg.stop_reason == "max_tokens":
            raise BadOutput(tr("응답이 최대 길이에서 잘렸습니다", "The response was cut off at the maximum length",
                               "応答が最大長で途切れました"))
        text = next((b.text for b in msg.content if b.type == "text"), "")
        try:
            out = json.loads(text)
        except json.JSONDecodeError as e:
            raise BadOutput(tr("JSON이 아닌 응답: {t}", "Not a JSON response: {t}", "JSONではない応答: {t}", t=text[:200])) from e
        if not isinstance(out, dict):
            raise BadOutput(tr("객체가 아닌 응답", "The response is not an object", "オブジェクトではない応答"))
        usage = msg.usage.model_dump() if hasattr(msg.usage, "model_dump") else {}
        return Completion(out, model, wall, cost(model_id, msg.usage), usage)


def _retry_at(e: anthropic.APIStatusError) -> float | None:
    try:
        return time.time() + float(e.response.headers.get("retry-after", ""))
    except (TypeError, ValueError, AttributeError):
        return None
