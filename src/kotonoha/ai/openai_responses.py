"""OpenAIResponses: OpenAI Responses API로 GPT를 부른다 (ADR-0008). ClaudeCodeCLI·ClaudeAPI와 같은 이음매다.

ChatGPT 요금제 연결(Sign in with ChatGPT)과 API 키가 같은 요청을 쓰고, 다른 것은 Authorization에 넣는 값뿐이다.
2026-12-08 ChatGPT Plus 계정과 gpt-6.2-sol로 실제 호출해 확인한 것:
- `instructions`(system 역할 대신), `text.format`의 json_schema(strict), `reasoning.effort`,
  `input_image`(data URL, detail high) 모두 된다.
- 요금제 연결은 `store: false`, `stream: true`가 필수이고 temperature·max_output_tokens 등은 받지 않는다
  (https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations). 그래서 둘 다 쓰지 않는다.
- 성공은 `response.completed`를 받았을 때뿐이다. 그 전에 스트림이 끝나면 일시적 오류로 본다.
- 요금제 한도(`subscription_sharing_usage_limit_exceeded`)는 코드만으로 풀리는 시각을 짐작하지 않는다 (문서: 이 앱에만
  정한 한도일 수도 있다). Retry-After가 오면 그 시각을, 없으면 시각 없는 한도로 올린다.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable

import httpx

from ..i18n import tr
from .claude_api import strict
from .provider import AuthRequired, BadOutput, Block, Completion, LimitReached, Refused, Transient

API = "https://api.openai.com/v1"
EFFORTS = ("low", "medium", "high")  # 앱의 노력치 (모델은 xhigh·max도 받지만 앱은 세 단계만 쓴다)


def to_input(content: list[Block]) -> list[dict]:
    """앱의 블록(Anthropic 모양) → Responses 입력 항목."""
    out = []
    for b in content:
        if b.get("type") == "text":
            out.append({"type": "input_text", "text": b["text"]})
        elif b.get("type") == "image" and (b.get("source") or {}).get("type") == "base64":
            s = b["source"]
            out.append({"type": "input_image", "image_url": f"data:{s['media_type']};base64,{s['data']}", "detail": "high"})
        else:
            raise BadOutput(f"unsupported block {b.get('type')}")
    return out


def request_body(system: str, content: list[Block], schema: dict, model: str, effort: str) -> dict:
    return {
        "model": model,
        "instructions": system,
        "input": [{"role": "user", "content": to_input(content)}],
        "text": {"format": {"type": "json_schema", "name": "output", "schema": strict(schema), "strict": True}},
        "reasoning": {"effort": effort},
        "store": False,
        "stream": True,
    }


def _msg(e: dict | None) -> str:
    e = e or {}
    return (e.get("message") or e.get("detail") or e.get("code") or json.dumps(e, ensure_ascii=False))[:300]


def raise_for_code(code: str, message: str, status: int | None = None, retry_at: float | None = None):
    """오류 코드(HTTP 응답이든 스트림 안의 response.failed든) → 앱의 오류 종류."""
    if code == "subscription_sharing_usage_limit_exceeded":
        raise LimitReached(tr("ChatGPT 요금제나 이 앱에 정한 사용 한도에 걸렸습니다. https://chatgpt.com/settings/usage 에서 확인하세요.",
                               "Hit a usage limit of the ChatGPT plan or of this app. See https://chatgpt.com/settings/usage.",
                               "ChatGPT プランかこのアプリの使用上限に達しました。https://chatgpt.com/settings/usage で確認してください。"),
                           retry_at)
    if code == "subscription_sharing_user_not_eligible":
        raise AuthRequired(tr("이 ChatGPT 계정·요금제로는 쓸 수 없습니다 (무료 플랜이거나 워크스페이스 정책으로 막혀 있을 수 있습니다). {m}",
                               "This ChatGPT account or plan can't be used (it may be a free plan, or blocked by a workspace "
                               "policy). {m}",
                               "この ChatGPT アカウント・プランでは使えません (無料プランか、ワークスペースのポリシーで"
                               "止められている可能性があります)。{m}", m=message))
    if code in ("subscription_sharing_invalid_user", "invalid_api_key") or status == 401:
        raise AuthRequired(tr("OpenAI 연결을 다시 해 주세요: {m}", "Reconnect to OpenAI: {m}", "OpenAI に接続し直してください: {m}",
                               m=message))
    if code == "insufficient_quota":
        raise LimitReached(tr("OpenAI 크레딧이 부족합니다: {m}", "Out of OpenAI credits: {m}", "OpenAI のクレジットが不足しています: {m}",
                               m=message))
    if code in ("rate_limit_exceeded",) or status == 429:
        raise LimitReached(tr("사용 한도: {m}", "Usage limit: {m}", "使用上限: {m}", m=message), retry_at)
    if code in ("subscription_sharing_usage_unavailable", "subscription_sharing_user_unavailable", "server_error",
                "server_is_overloaded") or (status is not None and (status >= 500 or status in (408, 409))):
        raise Transient(tr("일시적 오류: {m}", "Temporary error: {m}", "一時的なエラー: {m}", m=message))
    if status == 403:
        raise AuthRequired(tr("이 연결로는 쓸 수 없습니다 (403): {m}", "Not allowed with this connection (403): {m}",
                               "この接続では使えません (403): {m}", m=message))
    raise BadOutput(tr("OpenAI 오류 {c}: {m}", "OpenAI error {c}: {m}", "OpenAI エラー {c}: {m}", c=code or status, m=message))


def read_stream(lines: Iterable[str]) -> dict:
    """SSE 줄에서 끝 응답(response 객체)을 꺼낸다. 성공(response.completed)이 아니면 종류별 오류로 올린다."""
    for line in lines:
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data or data == "[DONE]":
            continue
        try:
            ev = json.loads(data)
        except ValueError:
            continue
        kind = ev.get("type")
        if kind == "response.completed":
            return ev.get("response") or {}
        if kind == "response.failed":
            err = (ev.get("response") or {}).get("error") or {}
            raise_for_code(err.get("code") or "", _msg(err))
        if kind == "error":
            err = ev.get("error") or ev
            raise_for_code(err.get("code") or "", _msg(err))
        if kind == "response.incomplete":
            reason = ((ev.get("response") or {}).get("incomplete_details") or {}).get("reason", "")
            if reason == "content_filter":
                raise Refused("content_filter")
            raise BadOutput(tr("응답이 끝까지 오지 않았습니다: {r}", "The response was incomplete: {r}", "応答が途中で終わりました: {r}",
                               r=reason or "?"))
    raise Transient(tr("응답이 끝나기 전에 연결이 끊겼습니다", "The connection closed before the response finished",
                       "応答が終わる前に接続が切れました"))


def output_of(resp: dict) -> dict:
    """끝난 응답에서 구조화 출력(JSON 객체)을 꺼낸다. 모델이 거절했으면 Refused."""
    text = ""
    for item in resp.get("output") or []:
        if item.get("type") != "message":
            continue
        for part in item.get("content") or []:
            if part.get("type") == "refusal":
                raise Refused(part.get("refusal") or "refused")
            if part.get("type") == "output_text":
                text += part.get("text") or ""
    try:
        out = json.loads(text)
    except ValueError as e:
        raise BadOutput(tr("JSON이 아닌 응답: {t}", "Not a JSON response: {t}", "JSONではない応答: {t}", t=text[:200])) from e
    if not isinstance(out, dict):
        raise BadOutput(tr("객체가 아닌 응답", "The response is not an object", "オブジェクトではない応答"))
    return out


class OpenAIResponses:
    """token(): 지금 쓸 Bearer 값 (API 키, 또는 요금제 연결의 액세스 토큰). refresh(): 401을 받았을 때 한 번 새로 받는다."""

    def __init__(self, token: Callable[[], str], refresh: Callable[[], str] | None = None,
                 client: httpx.Client | None = None, timeout: float = 900):
        self.token = token
        self.refresh = refresh
        self.client = client or httpx.Client(timeout=httpx.Timeout(timeout, connect=30))

    def complete(self, system: str, content: list[Block], schema: dict, model: str, effort: str) -> Completion:
        body = request_body(system, content, schema, model, effort)
        t = time.monotonic()
        token = self.token()
        for attempt in (0, 1):
            try:
                with self.client.stream("POST", f"{API}/responses", json=body,
                                        headers={"Authorization": f"Bearer {token}", "Accept": "text/event-stream"}) as r:
                    if r.status_code == 401 and attempt == 0 and self.refresh is not None:
                        token = self.refresh()  # 액세스 토큰이 막 만료됐을 수 있다: 한 번 새로 받아 다시
                        continue
                    if r.status_code != 200:
                        r.read()
                        self._fail(r)
                    resp = read_stream(r.iter_lines())
                    break
            except httpx.TransportError as e:
                raise Transient(tr("연결할 수 없습니다: {e}", "Can't connect: {e}", "接続できません: {e}", e=e)) from e
        out = output_of(resp)
        usage = resp.get("usage") or {}
        return Completion(out, model, round(time.monotonic() - t, 1), None,
                          {k: usage[k] for k in ("input_tokens", "output_tokens", "total_tokens") if k in usage})

    @staticmethod
    def _fail(r: httpx.Response):
        try:
            d = r.json()
        except ValueError:
            d = {"detail": r.text[:300]}
        err = d.get("error") if isinstance(d.get("error"), dict) else d
        retry_at = None
        try:
            retry_at = time.time() + float(r.headers.get("retry-after", ""))
        except ValueError:
            pass
        raise_for_code(err.get("code") or "", _msg(err), r.status_code, retry_at)


def list_models(token: str, plan: bool, client: httpx.Client | None = None) -> list[dict]:
    """고를 수 있는 GPT 모델 [{"id", "name", "efforts"}]. 요금이 들지 않는 조회라서 연결 확인에도 쓴다.
    요금제 연결: models[] 가운데 visibility "list" (서버 순서 그대로). API 키: data[] 가운데 글 모델(gpt-…)을 새것부터."""
    c = client or httpx.Client(timeout=30)
    try:
        r = c.get(f"{API}/models", headers={"Authorization": f"Bearer {token}"})
    except httpx.TransportError as e:
        raise Transient(tr("연결할 수 없습니다: {e}", "Can't connect: {e}", "接続できません: {e}", e=e)) from e
    if r.status_code != 200:
        OpenAIResponses._fail(r)
    d = r.json()
    if plan:
        return [{"id": m["slug"], "name": m.get("display_name") or m["slug"],
                 "efforts": [e.get("effort") for e in m.get("supported_reasoning_levels") or []]}
                for m in d.get("models") or [] if m.get("visibility") == "list" and "image" in (m.get("input_modalities") or ["image"])]
    skip = ("audio", "realtime", "image", "tts", "transcribe", "search", "embedding", "moderation", "codex", "instruct")
    ids = sorted((m for m in d.get("data") or [] if str(m.get("id", "")).startswith("gpt-")
                  and not any(k in m["id"] for k in skip)), key=lambda m: m.get("created", 0), reverse=True)
    return [{"id": m["id"], "name": m["id"], "efforts": list(EFFORTS)} for m in ids]
