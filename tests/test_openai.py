"""GPT 연결: OpenAI Responses 어댑터, ChatGPT 로그인(Sign in with ChatGPT), 모델 이름으로 회사 가르기.
실제 OpenAI에는 보내지 않는다 (httpx.MockTransport, 시험용 RSA 키)."""

import json
import threading
import time
import urllib.parse

import httpx
import pytest

from kotonoha import chatgpt as G
from kotonoha import connect as C
from kotonoha.ai import openai_responses as O
from kotonoha.ai.provider import AuthRequired, BadOutput, LimitReached, Refused, Transient

SCHEMA = {"type": "object", "properties": {"a": {"type": "string"}, "xs": {"type": "array", "items": {
    "type": "object", "properties": {"b": {"type": "string"}}, "required": ["b"]}}}, "required": ["a", "xs"]}
IMAGE = {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "QUJD"}}


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("KOTONOHA_DATA_DIR", str(tmp_path / "data"))
    return tmp_path / "data"


# ---------- 요청 ----------
def test_request_follows_what_the_chatgpt_plan_route_accepts():
    b = O.request_body("SYS", [{"type": "text", "text": "hi"}, IMAGE], SCHEMA, "gpt-6.2-sol", "high")
    assert b["instructions"] == "SYS"  # system 역할 항목은 요금제 연결이 거절한다
    assert not any(i.get("role") == "system" for i in b["input"])
    assert b["input"] == [{"role": "user", "content": [
        {"type": "input_text", "text": "hi"},
        {"type": "input_image", "image_url": "data:image/jpeg;base64,QUJD", "detail": "high"}]}]
    fmt = b["text"]["format"]
    assert fmt["type"] == "json_schema" and fmt["strict"] is True
    assert fmt["schema"]["additionalProperties"] is False
    assert fmt["schema"]["properties"]["xs"]["items"]["additionalProperties"] is False
    assert b["reasoning"] == {"effort": "high"} and b["store"] is False and b["stream"] is True
    for banned in ("temperature", "max_output_tokens", "top_p", "metadata", "user", "previous_response_id"):
        assert banned not in b
    with pytest.raises(BadOutput):
        O.to_input([{"type": "document"}])


# ---------- 스트림 ----------
def sse(*events) -> list[str]:
    out = []
    for e in events:
        out += [f"event: {e['type']}", f"data: {json.dumps(e)}", ""]
    return out


def completed(obj=None, text=None):
    text = json.dumps(obj if obj is not None else {"a": "x", "xs": []}) if text is None else text
    return {"type": "response.completed", "response": {
        "model": "gpt-6.2-sol", "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15, "x": 1},
        "output": [{"type": "reasoning"}, {"type": "message", "content": [{"type": "output_text", "text": text}]}]}}


def test_stream_ends_only_on_completed_and_maps_failures():
    resp = O.read_stream(sse({"type": "response.created"}, {"type": "response.output_text.delta", "delta": "{"},
                             completed()))
    assert O.output_of(resp) == {"a": "x", "xs": []}
    failed = {"type": "response.failed", "response": {"error": {"code": "subscription_sharing_usage_limit_exceeded",
                                                                 "message": "limit"}}}
    with pytest.raises(LimitReached) as e:
        O.read_stream(sse(failed))
    assert e.value.reset_at is None and "chatgpt.com/settings/usage" in str(e.value)  # 풀리는 시각을 추측하지 않는다
    with pytest.raises(Transient):
        O.read_stream(sse({"type": "response.failed", "response": {"error": {
            "code": "subscription_sharing_usage_unavailable"}}}))
    with pytest.raises(BadOutput):
        O.read_stream(sse({"type": "error", "error": {"code": "bad_thing", "message": "m"}}))
    with pytest.raises(Refused):
        O.read_stream(sse({"type": "response.incomplete", "response": {"incomplete_details": {"reason": "content_filter"}}}))
    with pytest.raises(BadOutput):
        O.read_stream(sse({"type": "response.incomplete", "response": {"incomplete_details": {"reason": "max_output_tokens"}}}))
    with pytest.raises(Transient):  # 끝을 받지 못하고 끊김
        O.read_stream(sse({"type": "response.created"}, {"type": "response.output_text.delta", "delta": "{}"}))


def test_output_refusal_and_bad_json():
    with pytest.raises(Refused):
        O.output_of({"output": [{"type": "message", "content": [{"type": "refusal", "refusal": "no"}]}]})
    with pytest.raises(BadOutput):
        O.output_of(completed(text="not json")["response"])
    with pytest.raises(BadOutput):
        O.output_of(completed(text="[1]")["response"])


# ---------- 호출 ----------
def client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def stream_response(*events, status=200):
    return httpx.Response(status, text="\n".join(sse(*events)) + "\n", headers={"content-type": "text/event-stream"})


def test_complete_sends_bearer_and_returns_structured_output():
    seen = []

    def handler(req: httpx.Request):
        seen.append((req.url.path, req.headers["authorization"], json.loads(req.content)))
        return stream_response(completed({"a": "번역", "xs": [{"b": "1"}]}))

    p = O.OpenAIResponses(lambda: "TOKEN", client=client(handler))
    c = p.complete("S", [{"type": "text", "text": "t"}], SCHEMA, "gpt-6.2-sol", "medium")
    assert c.output == {"a": "번역", "xs": [{"b": "1"}]} and c.model == "gpt-6.2-sol" and c.cost_usd is None
    assert c.usage == {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
    assert seen[0][0] == "/v1/responses" and seen[0][1] == "Bearer TOKEN" and seen[0][2]["model"] == "gpt-6.2-sol"


def test_an_expired_access_token_is_refreshed_once():
    calls, refreshed = [], []

    def handler(req):
        calls.append(req.headers["authorization"])
        if req.headers["authorization"] == "Bearer OLD":
            return httpx.Response(401, json={"error": {"code": "invalid_token", "message": "expired"}})
        return stream_response(completed())

    p = O.OpenAIResponses(lambda: "OLD", refresh=lambda: refreshed.append(1) or "NEW", client=client(handler))
    p.complete("S", [], SCHEMA, "gpt-6.2-sol", "low")
    assert calls == ["Bearer OLD", "Bearer NEW"] and refreshed == [1]
    # 새 토큰도 401이면 로그인이 필요하다 (끝없이 다시 받지 않는다)
    p = O.OpenAIResponses(lambda: "OLD", refresh=lambda: "OLD", client=client(handler))
    with pytest.raises(AuthRequired):
        p.complete("S", [], SCHEMA, "gpt-6.2-sol", "low")


@pytest.mark.parametrize(("status", "body", "err"), [
    (429, {"error": {"code": "subscription_sharing_usage_limit_exceeded", "message": "m"}}, LimitReached),
    (429, {"error": {"code": "insufficient_quota", "message": "m"}}, LimitReached),
    (429, {"error": {"code": "rate_limit_exceeded", "message": "m"}}, LimitReached),
    (403, {"error": {"code": "subscription_sharing_user_not_eligible", "message": "m"}}, AuthRequired),
    (403, {"detail": "admission denied"}, AuthRequired),  # 스트림이 열리기 전의 {"detail": ...}
    (401, {"error": {"code": "subscription_sharing_invalid_user", "message": "m"}}, AuthRequired),
    (503, {"detail": "busy"}, Transient),
    (400, {"error": {"code": "subscription_sharing_unsupported_capability", "param": "x", "message": "m"}}, BadOutput),
])
def test_http_errors_map_to_app_errors(status, body, err):
    p = O.OpenAIResponses(lambda: "T", client=client(lambda req: httpx.Response(status, json=body)))
    with pytest.raises(err):
        p.complete("S", [], SCHEMA, "gpt-6.2-sol", "low")


@pytest.mark.parametrize(("code", "err", "words"), [
    # 검증 리뷰 12-09: 상태 코드 없이(스트림 안의 오류) 코드만으로도 같은 종류가 된다
    ("subscription_sharing_usage_limit_exceeded", LimitReached, "이 앱에 정한 사용 한도"),
    ("insufficient_quota", LimitReached, "크레딧"),
    ("subscription_sharing_user_not_eligible", AuthRequired, "워크스페이스 정책"),
    ("subscription_sharing_invalid_user", AuthRequired, "다시 해 주세요"),
    ("server_is_overloaded", Transient, "일시적"),
])
def test_error_codes_inside_the_stream_map_without_a_status(code, err, words):
    lines = [f'data: {json.dumps({"type": "response.failed", "response": {"error": {"code": code, "message": "m"}}})}']
    with pytest.raises(err) as e:
        O.read_stream(lines)
    assert words in str(e.value)


@pytest.mark.parametrize(("status", "err"), [(408, Transient), (409, Transient), (500, Transient), (404, BadOutput)])
def test_timeouts_and_conflicts_are_temporary(status, err):
    p = O.OpenAIResponses(lambda: "T", client=client(lambda req: httpx.Response(status, json={"detail": "x"})))
    with pytest.raises(err):
        p.complete("S", [], SCHEMA, "gpt-6.2-sol", "low")


def test_plan_usage_limit_keeps_retry_after_when_it_comes():
    resp = httpx.Response(429, json={"error": {"code": "subscription_sharing_usage_limit_exceeded"}},
                          headers={"retry-after": "60"})
    p = O.OpenAIResponses(lambda: "T", client=client(lambda req: resp))
    with pytest.raises(LimitReached) as e:
        p.complete("S", [], SCHEMA, "gpt-6.2-sol", "low")
    assert e.value.reset_at and 50 < e.value.reset_at - time.time() <= 61


def test_retry_after_becomes_the_reset_time():
    resp = httpx.Response(429, json={"error": {"code": "rate_limit_exceeded"}}, headers={"retry-after": "30"})
    p = O.OpenAIResponses(lambda: "T", client=client(lambda req: resp))
    with pytest.raises(LimitReached) as e:
        p.complete("S", [], SCHEMA, "gpt-6.2-sol", "low")
    assert 25 < e.value.reset_at - time.time() <= 30


def test_network_errors_are_temporary():
    def boom(req):
        raise httpx.ConnectError("down")

    with pytest.raises(Transient):
        O.OpenAIResponses(lambda: "T", client=client(boom)).complete("S", [], SCHEMA, "gpt-6.2-sol", "low")


def test_model_lists_for_plan_and_api_key():
    plan = {"models": [
        {"slug": "gpt-6.2-sol", "display_name": "GPT-6.2-Sol", "visibility": "list", "input_modalities": ["text", "image"],
         "supported_reasoning_levels": [{"effort": "low"}, {"effort": "high"}]},
        {"slug": "gpt-hidden", "visibility": "hide"},
        {"slug": "gpt-text-only", "visibility": "list", "input_modalities": ["text"]}]}  # 페이지 이미지를 못 받는다
    got = O.list_models("T", plan=True, client=client(lambda req: httpx.Response(200, json=plan)))
    assert got == [{"id": "gpt-6.2-sol", "name": "GPT-6.2-Sol", "efforts": ["low", "high"]}]
    api = {"data": [{"id": "gpt-6.1-sol", "created": 1}, {"id": "gpt-6.2-sol", "created": 2},
                    {"id": "gpt-6-realtime", "created": 3}, {"id": "text-embedding-3", "created": 4}]}
    got = O.list_models("sk-x", plan=False, client=client(lambda req: httpx.Response(200, json=api)))
    assert [m["id"] for m in got] == ["gpt-6.2-sol", "gpt-6.1-sol"]
    with pytest.raises(AuthRequired):
        O.list_models("bad", plan=False, client=client(lambda req: httpx.Response(401, json={"error": {"code": "invalid_api_key"}})))


# ---------- ID 토큰 ----------
@pytest.fixture(scope="module")
def rsa_key():
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    n = key.public_key().public_numbers()
    def b(i):
        return G.b64url(i.to_bytes((i.bit_length() + 7) // 8, "big"))

    return key, {"keys": [{"kty": "RSA", "kid": "k1", "n": b(n.n), "e": b(n.e)}]}


def id_token(key, claims, kid="k1"):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding

    head = G.b64url(json.dumps({"alg": "RS256", "kid": kid}).encode())
    body = G.b64url(json.dumps(claims).encode())
    sig = key.sign(f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{head}.{body}.{G.b64url(sig)}"


def good_claims(**over):
    return {"iss": "https://auth.openai.com", "aud": "oaiapp_1", "exp": time.time() + 600, "nonce": "N",
            "sub": "user-1", "email": "a@example.com", **over}


def test_id_token_checks_signature_issuer_audience_expiry_and_nonce(rsa_key):
    key, jwks = rsa_key
    assert G.verify_id_token(id_token(key, good_claims()), "oaiapp_1", "N", jwks)["sub"] == "user-1"
    assert G.verify_id_token(id_token(key, good_claims(aud=["x", "oaiapp_1"])), "oaiapp_1", "N", jwks)
    for bad in (good_claims(aud="other"), good_claims(iss="https://evil"), good_claims(nonce="M"),
                good_claims(exp=time.time() - 3600)):
        with pytest.raises(AuthRequired):
            G.verify_id_token(id_token(key, bad), "oaiapp_1", "N", jwks)
    tok = id_token(key, good_claims())
    head, _, sig = tok.split(".")
    forged = G.b64url(json.dumps(good_claims(sub="attacker")).encode())
    with pytest.raises(AuthRequired):
        G.verify_id_token(f"{head}.{forged}.{sig}", "oaiapp_1", "N", jwks)
    with pytest.raises(AuthRequired):
        G.verify_id_token(id_token(key, good_claims(), kid="unknown"), "oaiapp_1", "N", jwks)


# ---------- 보관 ----------
def test_refresh_token_is_kept_in_the_keyring_in_chunks(tmp_path, memory_keyring):
    store = G.ChatGPTStore(tmp_path / "chatgpt.json")
    long = "r" * 3000  # 상수와 따로 정한 길이 (검증 리뷰 12-09: 상수를 키우면 함께 커지던 검사)
    store.save_refresh_token(long)
    assert store.refresh_token() == long
    parts = [v for (s, u), v in memory_keyring.items.items() if not u.endswith("#n")]
    # Windows 자격 증명 한 칸은 2560바이트(UTF-16, 글자당 2바이트): 조각마다 1280자 아래
    assert len(parts) >= 3 and all(len(v) <= 1280 for v in parts)
    one = next(k for k in memory_keyring.items if k[1].endswith("#1"))
    kept = memory_keyring.items.pop(one)
    assert store.refresh_token() is None  # 조각 하나가 없으면 토큰 일부가 아니라 없음
    memory_keyring.items[one] = kept
    store.save_refresh_token("short")  # 짧아지면 남은 조각을 지운다
    assert store.refresh_token() == "short"
    assert not any(u.endswith(("#1", "#2")) for _, u in memory_keyring.items)
    store.delete_refresh_token()
    assert store.refresh_token() is None and not memory_keyring.items
    assert "r" * 50 not in (tmp_path / "chatgpt.json").read_text() if (tmp_path / "chatgpt.json").exists() else True
    h = store.host_id()
    assert h.startswith("urn:uuid:") and store.host_id() == h  # 기기마다 한 번 만들어 늘 같게


# ---------- 토큰 갱신 ----------
def test_access_token_refreshes_before_expiry_and_rotates_the_refresh_token(tmp_path):
    store = G.ChatGPTStore(tmp_path / "c.json")
    store.save_info(client_id="oaiapp_1")
    store.save_refresh_token("R1")
    now = [1000.0]
    posts = []

    def handler(req):
        form = dict(urllib.parse.parse_qsl(req.content.decode()))
        posts.append(form)
        return httpx.Response(200, json={"access_token": f"A{len(posts)}", "refresh_token": f"R{len(posts) + 1}",
                                         "expires_in": 3600, "scope": G.SCOPE})

    auth = G.ChatGPTAuth(store, http=client(handler), clock=lambda: now[0])
    assert auth.token() == "A1"
    assert posts[0] == {"grant_type": "refresh_token", "client_id": "oaiapp_1", "refresh_token": "R1",
                        "resource": "https://api.openai.com/v1"}  # scope는 보내지 않는다
    assert store.refresh_token() == "R2"
    now[0] += 3000
    assert auth.token() == "A1"  # 아직 여유가 있다
    now[0] += 500  # 만료 2분 안쪽
    assert auth.token() == "A2" and posts[1]["refresh_token"] == "R2"
    # 새 refresh 토큰을 받을 때마다 로그인 기한이 30일 뒤로 늘어난다 (화면의 「로그인은 …까지」)
    assert store.info()["refresh_expires_at"] == round(now[0] + 30 * 86400)


def test_a_dead_refresh_token_is_dropped_and_asks_to_sign_in_again(tmp_path):
    store = G.ChatGPTStore(tmp_path / "c.json")
    store.save_info(client_id="oaiapp_1")
    store.save_refresh_token("R1")
    auth = G.ChatGPTAuth(store, http=client(lambda req: httpx.Response(400, json={"error": "refresh_token_reused"})))
    with pytest.raises(AuthRequired):
        auth.token()
    assert store.refresh_token() is None and not auth.connected()
    store.save_refresh_token("R1")  # 잠깐 서버가 아프면 토큰은 둔다
    auth = G.ChatGPTAuth(store, http=client(lambda req: httpx.Response(503, text="busy")))
    with pytest.raises(Transient):
        auth.token()
    assert store.refresh_token() == "R1"


def test_refreshes_do_not_race(tmp_path):
    store = G.ChatGPTStore(tmp_path / "c.json")
    store.save_info(client_id="oaiapp_1")
    store.save_refresh_token("R0")
    used, inside, most = [], [0], [0]

    def handler(req):
        rt = dict(urllib.parse.parse_qsl(req.content.decode()))["refresh_token"]
        used.append(rt)
        inside[0] += 1
        most[0] = max(most[0], inside[0])
        time.sleep(0.15)  # 다른 스레드가 들어올 틈
        inside[0] -= 1
        return httpx.Response(200, json={"access_token": "A", "refresh_token": rt + "+", "expires_in": 3600})

    auth = G.ChatGPTAuth(store, http=client(handler))
    ts = [threading.Thread(target=auth.refresh) for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    # 회전하는 refresh 토큰을 둘이 같이 쓰면 OpenAI가 재사용으로 보고 연결을 끊는다: 한 번에 하나씩, 회전한 토큰으로
    assert most[0] == 1 and used == ["R0", "R0+", "R0++"]


def test_disconnect_revokes_and_forgets_tokens_but_keeps_the_registration(tmp_path):
    store = G.ChatGPTStore(tmp_path / "c.json")
    store.save_info(client_id="oaiapp_1", account="a@example.com")
    store.save_refresh_token("R1")
    seen = []

    def handler(req):
        seen.append((req.method, str(req.url)))
        if req.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"revocation_endpoint": "https://auth.openai.com/oauth/revoke"})
        seen.append(dict(urllib.parse.parse_qsl(req.content.decode())))
        return httpx.Response(200)

    assert G.ChatGPTAuth(store, http=client(handler)).disconnect() is True
    assert {"token": "R1", "token_type_hint": "refresh_token", "client_id": "oaiapp_1"} in seen
    assert store.refresh_token() is None and store.info()["client_id"] == "oaiapp_1" and store.info()["account"] == ""
    assert store.info()["revoke_unconfirmed"] is False


@pytest.mark.parametrize(("answers", "revoked", "posts"), [
    ([503, 200], True, 2),  # 5xx는 조금 쉬었다 다시 묻는다 (profiles-and-sessions)
    ([httpx.ConnectError, 200], True, 2),
    ([503, 503, 503], False, 3),  # 끝내 확인받지 못하면 화면이 알린다
    ([400], False, 1),  # 4xx는 다시 물어도 같다
])
def test_disconnect_retries_revocation_and_says_when_it_was_not_confirmed(tmp_path, answers, revoked, posts):
    # 주장 리뷰 12-09: 폐기 요청 결과를 보지 않고 「폐기한다」고 했다
    store = G.ChatGPTStore(tmp_path / "c.json")
    store.save_info(client_id="oaiapp_1", account="a@example.com")
    store.save_refresh_token("R1")
    left, sent, naps = list(answers), [], []

    def handler(req: httpx.Request):
        if req.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"revocation_endpoint": "https://auth.openai.com/oauth/revoke"})
        sent.append(1)
        a = left.pop(0)
        if isinstance(a, type):
            raise a("down", request=req)
        return httpx.Response(a)

    auth = G.ChatGPTAuth(store, http=client(handler), sleep=naps.append)
    assert auth.disconnect() is revoked and len(sent) == posts and len(naps) == posts - 1
    assert store.refresh_token() is None and store.info()["revoke_unconfirmed"] is (not revoked)
    if not revoked:  # 다음 로그인이 지운다
        auth.accept({"access_token": "A", "refresh_token": "R2", "expires_in": 3600})
        assert store.info()["revoke_unconfirmed"] is False


# ---------- 로그인 ----------
class FakeOpenAI:
    """auth.openai.com 흉내: 등록·코드 교환·JWKS. 브라우저 대신 콜백 주소를 바로 부른다."""

    def __init__(self, key, jwks, *, callback_extra=None, exchange_error=None, scope=G.SCOPE):
        self.key, self.jwks = key, jwks
        self.callback_extra = callback_extra or {}
        self.exchange_error, self.scope = exchange_error, scope
        self.authorize: dict = {}
        self.exchange: dict = {}
        self.page = ""
        self.tab: threading.Thread | None = None

    def open(self, url: str):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
        self.authorize = q
        cb = {"code": "CODE", "state": q["state"], "scope": self.scope.replace(" ", "+"), **self.callback_extra}
        if q["client_id"] == "dynamic_agent_client":
            cb.setdefault("client_id", "oaiapp_1")
        cb = {k: v for k, v in cb.items() if v is not None}
        def visit():  # 브라우저 탭: 앱이 그려 준 확인 화면을 받는다
            self.page = httpx.get(q["redirect_uri"] + "?" + urllib.parse.urlencode(cb), timeout=30).text

        self.tab = threading.Thread(target=visit, daemon=True)
        self.tab.start()

    def handler(self, req: httpx.Request):
        if req.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"jwks_uri": "https://auth.openai.com/jwks"})
        if req.url.path.endswith("/jwks"):
            return httpx.Response(200, json=self.jwks)
        self.exchange = dict(urllib.parse.parse_qsl(req.content.decode()))
        if self.exchange_error:
            return httpx.Response(400, json={"error": self.exchange_error})
        claims = good_claims(aud=self.exchange["client_id"], nonce=self.authorize["nonce"])
        return httpx.Response(200, json={"access_token": "A", "refresh_token": "R", "expires_in": 3600,
                                         "id_token": id_token(self.key, claims), "scope": self.scope})


def run_login(tmp_path, fake, store=None):
    store = store or G.ChatGPTStore(tmp_path / "c.json")
    got, done = [], threading.Event()
    login = G.ChatGPTLogin(store, got.append, lambda: done.set() if login.state in ("done", "failed") else None,
                           http=client(fake.handler), open_url=fake.open)
    login.start()
    assert done.wait(10), login.to_dict()
    return login, store, got


def test_first_sign_in_registers_the_app_and_keeps_the_issued_client_id(tmp_path, rsa_key):
    fake = FakeOpenAI(*rsa_key)
    login, store, got = run_login(tmp_path, fake)
    assert login.state == "done", login.error
    a = fake.authorize
    assert a["client_id"] == "dynamic_agent_client" and a["agent_name_hint"] == "Kotonoha"
    assert a["ext_agent_host_id"].startswith("urn:uuid:") and a["code_challenge_method"] == "S256"
    assert a["redirect_uri"].startswith("http://127.0.0.1:") and a["redirect_uri"].endswith("/auth/callback")
    assert a["scope"] == G.SCOPE and a["resource"] == "https://api.openai.com/v1" and a["state"] and a["nonce"]
    ex = fake.exchange
    assert ex["client_id"] == "oaiapp_1" and ex["grant_type"] == "authorization_code" and ex["code"] == "CODE"
    assert ex["redirect_uri"] == a["redirect_uri"] and ex["resource"] == a["resource"]  # 같은 주소·같은 resource
    import hashlib

    assert G.b64url(hashlib.sha256(ex["code_verifier"].encode()).digest()) == a["code_challenge"]
    assert got and got[0]["access_token"] == "A"
    fake.tab.join(10)  # 브라우저 탭: 결과가 정해진 뒤에 그린 확인 화면 (토큰·코드는 싣지 않는다)
    assert "ChatGPT를 연결했어요" in fake.page and "a@example.com" in fake.page
    assert 'class="note"' not in fake.page  # 성공 화면에는 덧붙이는 줄이 없다
    assert "CODE" not in fake.page and fake.exchange["code_verifier"] not in fake.page
    assert store.info()["client_id"] == "oaiapp_1" and store.info()["account"] == "a@example.com"
    # 다시 로그인: 발급 client_id로, 이름 힌트 없이, 같은 기기 id로
    host = a["ext_agent_host_id"]
    fake2 = FakeOpenAI(*rsa_key)
    login2, _, _ = run_login(tmp_path, fake2, store)
    assert login2.state == "done"
    assert fake2.authorize["client_id"] == "oaiapp_1" and "agent_name_hint" not in fake2.authorize
    assert fake2.authorize["ext_agent_host_id"] == host


def test_returning_sign_in_uses_the_issued_client(tmp_path, rsa_key):
    store = G.ChatGPTStore(tmp_path / "c.json")
    store.save_info(client_id="oaiapp_1")
    host = store.host_id()
    fake = FakeOpenAI(*rsa_key)
    login, _, _ = run_login(tmp_path, fake, store)
    assert login.state == "done", login.error
    assert fake.authorize["client_id"] == "oaiapp_1" and "agent_name_hint" not in fake.authorize
    assert fake.authorize["ext_agent_host_id"] == host
    # 다시 로그인에서 다른 client_id가 오면 받지 않는다
    login, _, got = run_login(tmp_path, FakeOpenAI(*rsa_key, callback_extra={"client_id": "oaiapp_2"}), store)
    assert login.state == "failed" and not got and store.info()["client_id"] == "oaiapp_1"


@pytest.mark.parametrize(("kw", "words"), [
    ({"callback_extra": {"error": "access_denied", "code": None}}, "유료 요금제"),  # 무료 플랜: 동의 화면에서 막힘
    ({"exchange_error": "invalid_grant"}, "한 번 더"),
    ({"scope": "openid profile email offline_access"}, "유료 요금제"),
])
def test_sign_in_failures_explain_what_to_do(tmp_path, rsa_key, kw, words):
    fake = FakeOpenAI(*rsa_key, **kw)
    login, store, got = run_login(tmp_path, fake)
    assert login.state == "failed" and words in login.error and not got
    fake.tab.join(10)  # 브라우저 탭에도 같은 이유를 보여 준다
    assert "연결하지 못했어요" in fake.page and words in fake.page
    assert "다시 로그인" in fake.page  # 실패 화면은 앱으로 돌아가 할 일을 알려 준다
    assert store.refresh_token() is None


def idle_login(tmp_path, handler=None, store=None):
    """브라우저를 열지 않는 로그인 (콜백은 테스트가 직접 부른다)."""
    got, opened = [], []
    login = G.ChatGPTLogin(store or G.ChatGPTStore(tmp_path / "c.json"), got.append,
                           http=client(handler or (lambda r: httpx.Response(500))), open_url=opened.append)
    return login, got, opened


def callback_url(opened: list[str]) -> tuple[str, dict]:
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(opened[-1]).query))
    return q["redirect_uri"], q


def port_open(url: str) -> bool:
    import socket

    p = urllib.parse.urlparse(url)
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex((p.hostname, p.port)) == 0


def test_callback_with_a_wrong_state_is_turned_away_and_the_real_one_still_works(tmp_path, rsa_key):
    # 보안 리뷰 12-09: 상태(state)가 다른 요청 하나로 로그인이 끝나면 안 된다 (다른 프로그램·지난 로그인 탭)
    fake = FakeOpenAI(*rsa_key)
    login, got, opened = idle_login(tmp_path, fake.handler)
    login.start()
    redirect, q = callback_url(opened)
    fake.authorize = q
    assert httpx.get(redirect.replace("/auth/callback", "/favicon.ico"), timeout=5).status_code == 404
    r = httpx.get(redirect, params={"code": "X", "state": "forged", "client_id": "oaiapp_9"}, timeout=5)
    assert r.status_code == 400 and "지난 로그인" in r.text and "다시 로그인" not in r.text
    assert login.state == "waiting" and not got
    page = httpx.get(redirect, params={"code": "CODE", "state": q["state"], "client_id": "oaiapp_1",
                                       "scope": G.SCOPE}, timeout=30).text
    assert login.state == "done" and got and "ChatGPT를 연결했어요" in page
    deadline = time.time() + 5
    while port_open(redirect) and time.time() < deadline:
        time.sleep(0.05)
    assert not port_open(redirect)  # 끝나면 포트를 놓는다


def test_cancel_then_start_again_leaves_the_new_attempt_alone(tmp_path, monkeypatch):
    # 정확성 리뷰 12-09: 취소한 시도가 다음 시도를 「시간이 지났어요」로 바꾸거나 그 서버를 놓치면 안 된다
    login, _, opened = idle_login(tmp_path)
    login.start()
    first, _ = callback_url(opened)
    login.start()
    assert len(opened) == 1  # 기다리는 중에 다시 누르면 같은 시도
    login.cancel()
    assert login.state == "cancelled" and not port_open(first)
    deadline = time.time() + 2  # 취소한 시도는 시간 제한(10분)까지 기다리지 않고 바로 끝난다
    while any(t.name == "kotonoha-chatgpt-login" for t in threading.enumerate()) and time.time() < deadline:
        time.sleep(0.05)
    assert not any(t.name == "kotonoha-chatgpt-login" for t in threading.enumerate())
    monkeypatch.setattr(G, "LOGIN_TIMEOUT", 0.5)
    login.start()
    login.cancel()
    monkeypatch.setattr(G, "LOGIN_TIMEOUT", 30)
    login.start()
    second, _ = callback_url(opened)
    time.sleep(1)  # 첫 시도의 시간 제한이 지나도
    assert login.state == "waiting" and port_open(second)
    login.cancel()
    assert login.state == "cancelled" and not port_open(second)


def test_sign_in_times_out_with_a_reason(tmp_path, monkeypatch):
    login, _, opened = idle_login(tmp_path)
    monkeypatch.setattr(G, "LOGIN_TIMEOUT", 0.3)
    login.start()
    redirect, _ = callback_url(opened)
    deadline = time.time() + 5
    while (login.state == "waiting" or port_open(redirect)) and time.time() < deadline:
        time.sleep(0.05)
    assert login.state == "failed" and "시간이 지났어요" in login.error and not port_open(redirect)


def test_cancel_during_the_code_exchange_does_not_connect_and_does_not_hang(tmp_path, rsa_key):
    # 정확성 리뷰 12-09: 승인 직후(코드 교환 중) 취소·연결 끊기는 바로 돌아오고, 연결을 마치지 않는다
    fake = FakeOpenAI(*rsa_key)
    exchanging = threading.Event()

    def slow(req):
        if req.url.path.endswith("/token"):
            exchanging.set()
            time.sleep(1.5)
        return fake.handler(req)

    login, got, opened = idle_login(tmp_path, slow)
    login.start()
    redirect, q = callback_url(opened)
    fake.authorize = q
    page: list[str] = []
    tab = threading.Thread(target=lambda: page.append(httpx.get(redirect, params={
        "code": "CODE", "state": q["state"], "client_id": "oaiapp_1", "scope": G.SCOPE}, timeout=30).text), daemon=True)
    tab.start()
    assert exchanging.wait(5)
    t = time.monotonic()
    login.cancel()
    assert time.monotonic() - t < 1 and login.state == "cancelled"
    tab.join(10)
    assert login.state == "cancelled" and not got and login.store.refresh_token() is None
    assert page and "취소" in page[0]


@pytest.mark.parametrize("restart", [False, True])
def test_a_cancelled_attempt_that_fails_late_changes_nothing(tmp_path, rsa_key, restart):
    # 취소한 시도의 코드 교환이 늦게 실패해도 「취소함」은 그대로, 그 사이 새로 시작한 로그인도 그대로 기다린다
    fake = FakeOpenAI(*rsa_key, exchange_error="server_error")
    exchanging, release = threading.Event(), threading.Event()

    def slow(req):
        if req.url.path.endswith("/token"):
            exchanging.set()
            release.wait(5)
        return fake.handler(req)

    login, _, opened = idle_login(tmp_path, slow)
    login.start()
    redirect, q = callback_url(opened)
    fake.authorize = q
    threading.Thread(target=lambda: httpx.get(redirect, params={"code": "CODE", "state": q["state"], "client_id": "oaiapp_1",
                                                                 "scope": G.SCOPE}, timeout=30), daemon=True).start()
    assert exchanging.wait(5)
    login.cancel()
    if restart:
        login.start()  # 새 시도
    release.set()
    time.sleep(0.5)
    assert (login.state, login.error) == ("waiting" if restart else "cancelled", "")
    login.cancel()


# ---------- 연결 상태 ----------
def test_models_route_to_their_company():
    calls = []

    class P:
        def __init__(self, name):
            self.name = name

        def complete(self, *a):
            calls.append((self.name, a[3]))

    r = C.Router(P("claude"), P("openai"))
    for m in ("opus", "gpt-6.2-sol", "haiku"):
        r.complete("s", [], {}, m, "low")
    assert calls == [("claude", "opus"), ("openai", "gpt-6.2-sol"), ("claude", "haiku")]


def test_gpt_connection_settings_keys_and_readiness(data_dir, memory_keyring):
    conn = C.Connection(status=lambda: {"installed": True, "logged_in": True})
    assert conn.settings.openai == "" and conn.ready()  # 기본 조합은 Claude
    with pytest.raises(AuthRequired):  # GPT를 연결하지 않았으면 GPT 모델은 부르지 못한다
        conn.switch.complete("s", [], {}, "gpt-6.2-sol", "low")
    conn.update(custom={"analysis": "opus:high", "translation": "gpt-6.2-sol:medium"})
    assert C.Settings.load().custom["translation"] == "gpt-6.2-sol:medium"
    assert not conn.ready()  # 번역에 GPT를 골랐는데 GPT 연결이 없다
    with pytest.raises(ValueError):
        conn.update(custom={"analysis": "gpt-6.2-sol; rm:high", "translation": "opus:low"})
    with pytest.raises(ValueError):
        conn.update(openai="grok")
    with pytest.raises(ValueError):
        conn.save_openai_key("not-a-key", check=lambda k: None)
    checked = []
    conn.save_openai_key("  sk-proj-abcdefghijklmnop  ", check=checked.append)
    assert checked == ["sk-proj-abcdefghijklmnop"] and conn.settings.openai == "api_key" and conn.ready()
    d = conn.to_dict()["openai"]
    assert d["api_key"] == {"saved": True, "hint": "sk-proj…mnop"} and d["ready"]
    assert "abcdefgh" not in json.dumps(conn.to_dict())
    from kotonoha.ai.openai_responses import OpenAIResponses

    assert isinstance(conn.switch.current().openai, OpenAIResponses)
    assert ("Kotonoha", "anthropic-api-key") not in memory_keyring.items  # 회사마다 다른 칸
    conn.update(openai="chatgpt")
    assert not conn.ready()  # ChatGPT에 로그인하지 않았다 (API 키로 대신 부르지 않는다)
    with pytest.raises(AuthRequired):
        conn.switch.complete("s", [], {}, "gpt-6.2-sol", "low")
    conn.chatgpt_store.save_info(client_id="oaiapp_1")
    conn.chatgpt_store.save_refresh_token("R")
    conn.switch.reset()
    assert conn.ready() and conn.to_dict()["openai"]["chatgpt"]["connected"]
    assert isinstance(conn.switch.current().openai, OpenAIResponses)
    conn.delete_openai_key()
    assert conn.openai_keys.get() is None


def test_signing_in_with_chatgpt_switches_gpt_to_the_plan(data_dir):
    conn = C.Connection(status=lambda: {"installed": True, "logged_in": True})
    conn.chatgpt_store.save_info(client_id="oaiapp_1")
    conn._chatgpt_signed_in({"access_token": "A", "refresh_token": "R", "expires_in": 3600})
    assert conn.settings.openai == "chatgpt" and C.Settings.load().openai == "chatgpt"
    assert conn.chatgpt.token() == "A" and conn.chatgpt_store.refresh_token() == "R"
    g = conn.to_dict()["openai"]["chatgpt"]  # 화면에 Claude처럼 「로그인은 …까지」 (30일)
    assert 29 * 86400 < g["expires_at"] - time.time() <= 30 * 86400 + 1 and g["expiring"] is False
    conn.chatgpt_store.save_info(refresh_expires_at=round(time.time() + 3 * 86400))
    assert conn.to_dict()["openai"]["chatgpt"]["expiring"] is True  # 7일 안쪽이면 미리 알린다
    conn.chatgpt.http = client(lambda req: httpx.Response(404))  # 폐기 요청을 밖으로 보내지 않는다
    conn.chatgpt_disconnect()
    assert "expires_at" not in conn.to_dict()["openai"]["chatgpt"]  # 끊으면 기한도 지운다


def test_settings_file_never_holds_tokens(data_dir):
    conn = C.Connection(status=lambda: {"installed": True, "logged_in": True})
    conn.chatgpt_store.save_info(client_id="oaiapp_1")
    conn._chatgpt_signed_in({"access_token": "ACCESS-SECRET", "refresh_token": "REFRESH-SECRET", "expires_in": 3600})
    for f in data_dir.rglob("*"):
        if f.is_file():
            t = f.read_bytes()
            assert b"ACCESS-SECRET" not in t and b"REFRESH-SECRET" not in t, f


def test_server_endpoints_for_gpt(data_dir):
    from fastapi.testclient import TestClient

    from kotonoha.library import Library
    from kotonoha.server import AppState, create_app

    lib = Library(data_dir / "library")
    conn = C.Connection(status=lambda: {"installed": True, "logged_in": True})
    st = AppState(lib, conn=conn)
    c = TestClient(create_app("t", state=st))
    h = {"X-Kotonoha-Token": "t"}
    assert c.get("/api/connect", headers=h).json()["openai"]["connection"] == ""
    assert c.put("/api/connect/openai-key", json={"key": "nope"}, headers=h).status_code == 400
    assert c.get("/api/connect/openai/models", headers=h).json() == {"models": []}
    assert c.delete("/api/connect/chatgpt", headers=h).status_code == 200
    assert c.put("/api/connect/openai-key", json={"key": "sk-x"}).status_code in (401, 403)  # 토큰 없이는 안 됨
    lib.close()


def test_the_chosen_gpt_connection_is_used_even_when_the_other_one_is_also_saved(tmp_path):
    """API 키와 ChatGPT 로그인이 둘 다 있어도 사용자가 고른 쪽만 쓴다 (몰래 다른 연결로 요금을 쓰지 않는다)."""

    class Keys:
        def get(self):
            return "sk-saved"

    class Plan:
        def connected(self):
            return True

        def token(self):
            return "PLAN"

        refresh = token

    for choice, bearer in (("api_key", "sk-saved"), ("chatgpt", "PLAN")):
        p = C.make_openai(C.Settings(openai=choice), Keys(), Plan())
        assert p.token() == bearer, choice
    assert isinstance(C.make_openai(C.Settings(openai=""), Keys(), Plan()), C.NoKey)  # 고르지 않았으면 부르지 않는다


def test_gpt_presets_mirror_the_claude_ones(data_dir):
    from kotonoha.ai import PRESETS

    assert [m.model for m in PRESETS["gpt-quality"]] == ["gpt-6.2-astra", "gpt-6.2-astra"]
    assert [m.model for m in PRESETS["gpt-balanced"]] == ["gpt-6.2-astra", "gpt-6.2-sol"]
    assert [m.model for m in PRESETS["gpt-economy"]] == ["gpt-6.2-sol", "gpt-6.1-terra"]  # Luna는 쪽 번호를 빠뜨렸다
    for k in C.GPT_PRESET_IDS:  # 노력치는 Claude 프리셋과 같게: 분석 high, 번역 medium
        assert [m.effort for m in PRESETS[k]] == ["high", "medium"] and all(C.is_gpt(m.model) for m in PRESETS[k])
        assert C.valid_combo({"analysis": f"{PRESETS[k][0].model}:high", "translation": f"{PRESETS[k][1].model}:low"})
    conn = C.Connection(status=lambda: {"installed": True, "logged_in": True})
    d = conn.to_dict()
    assert [p["id"] for p in d["presets"]] == ["quality", "balanced", "economy"]  # 지금 화면은 Claude 것만 본다
    assert [p["id"] for p in d["gpt_presets"]] == list(C.GPT_PRESET_IDS)
    assert "Terra" in d["gpt_presets"][2]["help"] and d["recommended"] == "balanced"
    conn.update(preset="gpt-balanced")
    assert conn.combo() == ("gpt-6.2-astra", "gpt-6.2-sol") and not conn.ready()  # GPT를 연결하지 않았다


def test_with_only_gpt_connected_the_gpt_preset_is_recommended(data_dir):
    conn = C.Connection(status=lambda: {"installed": False, "logged_in": False})
    assert conn.to_dict()["recommended"] == "balanced" and not conn.ready()
    conn.save_openai_key("sk-proj-abcdefghijklmnop", check=lambda k: None)
    d = conn.to_dict()
    assert d["recommended"] == "gpt-balanced" and d["preset"] == "gpt-balanced" and d["ready"]
    assert conn.combo() == ("gpt-6.2-astra", "gpt-6.2-sol")


def test_callback_page_shows_the_app_icon_and_escapes_what_it_shows():
    from kotonoha.chatgpt import callback_page

    ok = callback_page(True, "<b>a@example.com</b>", icon=b"\x89PNG")
    slot = 'aria-hidden="true">'
    assert slot + "<img src='data:image/png;base64,iVBORw==" in ok  # 아이콘이 있으면 그림을 넣는다
    assert "&lt;b&gt;a@example.com&lt;/b&gt;" in ok and "<b>a@" not in ok
    bad = callback_page(False, error="<script>x</script>")
    assert slot + "言" in bad and "<script>x" not in bad and "연결하지 못했어요" in bad  # 아이콘 파일이 없어도 그린다


def test_disconnecting_claude_only_stops_kotonoha_from_using_it(data_dir):
    # 「연결 끊기」(Claude 구독): Claude Code 로그인은 그대로 두고 이 앱만 Claude를 쓰지 않는다 (QA 12-09)
    conn = C.Connection(status=lambda: {"installed": True, "logged_in": True})
    conn.chatgpt_store.save_info(client_id="oaiapp_1")
    conn.chatgpt_store.save_refresh_token("R")
    conn.update(openai="chatgpt")
    assert conn.claude_ready() and conn.to_dict()["recommended"] == "balanced"
    conn.update(claude_off=True)
    assert C.Settings.load().claude_off is True
    d = conn.to_dict()
    assert not d["claude_ready"] and d["claude_off"] and d["recommended"] == "gpt-balanced"  # GPT만 남았다
    with pytest.raises(AuthRequired):  # 로그인돼 있는 Claude Code로 대신 부르지 않는다
        conn.switch.complete("s", [], {}, "opus", "low")
    conn.update(connection="api_key")  # API 키 연결은 따로: 키가 있으면 쓴다
    conn.save_key("sk-ant-test-0000", check=lambda k: None)
    assert conn.claude_ready()
    conn.update(connection="claude_code")
    conn.login.state = "done"  # 브라우저로 다시 로그인하면 다시 연결된다
    conn._login_changed()
    assert conn.claude_ready() and not C.Settings.load().claude_off


def test_status_names_the_company_the_default_profile_still_needs(data_dir):
    # 서재 알림: 기본 조합이 GPT인데 GPT가 없으면 "Claude를 연결하세요"가 아니라 GPT를 말한다 (12-09)
    conn = C.Connection(status=lambda: {"installed": True, "logged_in": True})
    assert conn.uses() == ["claude"] and conn.need() == []
    conn.update(preset="gpt-balanced")
    assert conn.uses() == ["gpt"] and conn.need() == ["gpt"] and not conn.ready()
    conn.update(preset="", custom={"analysis": "opus:high", "translation": "gpt-6.2-sol:medium"}, claude_off=True)
    assert conn.uses() == ["claude", "gpt"] and conn.need() == ["claude", "gpt"]
