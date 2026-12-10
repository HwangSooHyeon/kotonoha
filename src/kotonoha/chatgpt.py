"""ChatGPT 요금제 연결 (Sign in with ChatGPT, ADR-0008). OpenAI가 오픈소스·로컬 앱에 문서로 허용한 방식만 쓴다.

    login = ChatGPTLogin(store, on_change); login.start()   # 브라우저 로그인 → 루프백 콜백 → 토큰
    auth = ChatGPTAuth(store); auth.token()                  # 액세스 토큰 (만료가 가까우면 refresh)

흐름 (https://developers.openai.com/siwc/token-sharing-open-source/sign-in, 2026-12-08 확인·실제 호출):
- 처음에는 client_id=dynamic_agent_client로 등록하고, 콜백이 돌려준 발급 client_id(oaiapp_…)를 저장해 다시 쓴다.
- 루프백 http://127.0.0.1:<포트>/auth/callback (localhost 아님), PKCE S256, state·nonce는 시도마다 새로.
- 코드 교환에 invalid_grant가 오면 그 코드는 버리고 발급 client_id로 다시 로그인한다 (문서의 안내).
- 요금제 사용 권한은 토큰 응답의 scope에 chatgpt.tokens.use.direct가 있어야 있다 (ID 토큰만으로는 아님).
- 무료 플랜은 동의 화면에서 막힌다 (2026-12-08 실제로 확인: "현재 워크스페이스와 플랜으로 계속할 수 없습니다").

보관: refresh 토큰만 운영체제 키체인에 둔다 (Windows 자격 증명 관리자의 한 칸 크기 제한 때문에 조각으로 나눈다).
액세스 토큰(1시간)은 메모리에만. client_id·기기 id·계정 표시용 이메일은 비밀이 아니라서 앱 데이터 폴더에 둔다.
토큰은 로그·화면·주소에 남기지 않는다.
"""

from __future__ import annotations

import base64
import hashlib
import html
import http.server
import json
import os
import secrets
import socket
import threading
import time
import urllib.parse
import uuid
import webbrowser
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from types import SimpleNamespace

import httpx

from .ai.provider import AuthRequired, Transient
from .i18n import no_keyring, tr

AUTHORIZE = "https://auth.openai.com/api/accounts/authorize"
TOKEN = "https://auth.openai.com/api/accounts/oauth/token"
DISCOVERY = "https://auth.openai.com/.well-known/openid-configuration"
ISSUER = "https://auth.openai.com"
RESOURCE = "https://api.openai.com/v1"
SCOPE = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
CALLBACK_PATH = "/auth/callback"
PREFERRED_PORT = 1455
APP_NAME = "Kotonoha"  # agent_name_hint: 앱의 실제 이름을 늘 같게
KEYRING_SERVICE = "Kotonoha"
KEYRING_USER = "chatgpt-refresh-token"
CHUNK = 900  # Windows 자격 증명 한 칸은 2560바이트(UTF-16): 넉넉히 나눈다
REFRESH_EARLY = 120  # 액세스 토큰이 이만큼 남으면 미리 새로 받는다
LOGIN_TIMEOUT = 600
REFRESH_LIFETIME = 30 * 86400  # refresh 토큰은 30일. 새로 받을 때마다 다시 30일 (OpenAI SIWC 토큰 문서)
# refresh가 이렇게 실패하면 토큰을 버리고 다시 로그인해야 한다 (errors-and-recovery)
DEAD_REFRESH = {"invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired",
                "refresh_token_invalidated", "refresh_token_reused"}


def b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def b64url_decode(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


# ---------- 보관 ----------
class ChatGPTStore:
    """비밀 아닌 연결 정보(파일)와 refresh 토큰(키체인)."""

    def __init__(self, path: Path | None = None, keyring_mod=None):
        if path is None:
            from .assets import data_dir

            path = data_dir() / "chatgpt.json"
        self.path = path
        self._kr = keyring_mod

    def _keyring(self):
        if self._kr is None:
            import keyring

            self._kr = keyring
        return self._kr

    def info(self) -> dict:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_info(self, **changes) -> dict:
        d = {**self.info(), **changes}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{self.path.name}.part")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)
        return d

    def host_id(self) -> str:
        """이 기기의 ext_agent_host_id: 한 번 만들어 늘 같게 (불투명한 값, 이메일·사용자 id를 쓰지 않는다)."""
        if h := self.info().get("host_id"):
            return h
        return self.save_info(host_id=f"urn:uuid:{uuid.uuid4()}")["host_id"]

    def refresh_token(self) -> str | None:
        kr = self._keyring()
        try:
            n = kr.get_password(KEYRING_SERVICE, f"{KEYRING_USER}#n")
            if not n:
                return None
            parts = [kr.get_password(KEYRING_SERVICE, f"{KEYRING_USER}#{i}") for i in range(int(n))]
        except Exception:  # noqa: BLE001 — 키체인을 쓸 수 없는 환경
            return None
        return "".join(parts) if all(parts) else None

    def save_refresh_token(self, token: str) -> None:
        from keyring.errors import KeyringError

        kr = self._keyring()
        parts = [token[i:i + CHUNK] for i in range(0, len(token), CHUNK)]
        try:
            old = kr.get_password(KEYRING_SERVICE, f"{KEYRING_USER}#n")
            for i, p in enumerate(parts):
                kr.set_password(KEYRING_SERVICE, f"{KEYRING_USER}#{i}", p)
            kr.set_password(KEYRING_SERVICE, f"{KEYRING_USER}#n", str(len(parts)))
        except KeyringError as e:  # 키체인이 없다: 로그인 실패로 보이고 무엇을 할지 안내한다
            raise no_keyring(e) from e
        for i in range(len(parts), int(old or 0)):  # 전보다 짧아졌으면 남은 조각을 지운다
            with suppress(Exception):
                kr.delete_password(KEYRING_SERVICE, f"{KEYRING_USER}#{i}")

    def delete_refresh_token(self) -> None:
        kr = self._keyring()
        with suppress(Exception):
            n = int(kr.get_password(KEYRING_SERVICE, f"{KEYRING_USER}#n") or 0)
            for i in range(n):
                with suppress(Exception):
                    kr.delete_password(KEYRING_SERVICE, f"{KEYRING_USER}#{i}")
            kr.delete_password(KEYRING_SERVICE, f"{KEYRING_USER}#n")


# ---------- ID 토큰 ----------
def verify_id_token(id_token: str, client_id: str, nonce: str, jwks: dict, now: float | None = None) -> dict:
    """RS256 서명(OpenAI JWKS), 발급자, 대상(발급 client_id), 만료, nonce를 확인하고 내용을 돌려준다."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    try:
        head_b64, body_b64, sig_b64 = id_token.split(".")
        head = json.loads(b64url_decode(head_b64))
        claims = json.loads(b64url_decode(body_b64))
    except ValueError as e:
        raise AuthRequired("malformed id_token") from e
    if head.get("alg") != "RS256":
        raise AuthRequired(f"unexpected id_token alg {head.get('alg')}")
    key = next((k for k in jwks.get("keys", []) if k.get("kid") == head.get("kid") and k.get("kty") == "RSA"), None)
    if key is None:
        raise AuthRequired("id_token key not found")
    pub = rsa.RSAPublicNumbers(int.from_bytes(b64url_decode(key["e"]), "big"),
                               int.from_bytes(b64url_decode(key["n"]), "big")).public_key()
    try:
        pub.verify(b64url_decode(sig_b64), f"{head_b64}.{body_b64}".encode(), padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature as e:
        raise AuthRequired("id_token signature is invalid") from e
    aud = claims.get("aud")
    if claims.get("iss") != ISSUER or (client_id not in aud if isinstance(aud, list) else aud != client_id):
        raise AuthRequired("id_token issuer or audience mismatch")
    if float(claims.get("exp", 0)) < (now if now is not None else time.time()) - 60:
        raise AuthRequired("id_token expired")
    if claims.get("nonce") != nonce:
        raise AuthRequired("id_token nonce mismatch")
    return claims


# ---------- 로그인 ----------
class _CallbackServer(http.server.ThreadingHTTPServer):
    """콜백 서버. 다른 프로그램(예: 같은 1455를 쓰는 다른 로그인)과 포트를 나눠 쓰지 않는다:
    Windows에서는 SO_REUSEADDR이 같은 포트를 겹쳐 잡게 하므로 끄고 독점으로 잡는다 (잡지 못하면 다른 포트로)."""

    allow_reuse_address = False
    daemon_threads = True  # 닫을 때 브라우저 탭을 기다리던 처리를 기다리지 않는다 (요청마다 따로 돌아 서로 막지도 않는다)

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class ChatGPTLogin:
    """브라우저 로그인 한 번. 상태: idle | waiting(사용자가 브라우저에서 로그인) | done | failed | cancelled.
    끝나면 auth.accept(토큰 응답)으로 넘긴다."""

    def __init__(self, store: ChatGPTStore, on_done: Callable[[dict], None], on_change: Callable[[], None] = lambda: None,
                 http: httpx.Client | None = None, open_url: Callable[[str], object] = webbrowser.open):
        self.store, self.on_done, self.on_change = store, on_done, on_change
        self.http = http or httpx.Client(timeout=30)
        self.open_url = open_url
        self.state, self.error, self.url = "idle", "", ""
        # 지금 시도 (srv, wake, cancelled). 취소·다시 시작한 옛 시도는 상태를 바꾸지 못한다
        self._attempt: SimpleNamespace | None = None
        self._lock = threading.Lock()  # 시작
        self._commit = threading.Lock()  # 취소 ↔ 연결 완료 (둘 중 하나만)

    def to_dict(self) -> dict:
        return {"state": self.state, "error": self.error, "url": self.url if self.state == "waiting" else ""}

    def _set(self, state: str, error: str = "") -> None:
        self.state, self.error = state, error
        self.on_change()

    def cancel(self) -> None:
        """지금 시도를 멈춘다. 코드 교환 중이어도 연결을 마치지 않는다 (기다리지 않고 바로 돌아온다)."""
        with self._commit:
            a = self._attempt
            if a is None:
                return
            a.cancelled.set()
            a.wake.set()
            if self.state == "waiting":
                self._set("cancelled")
        _close(a.srv)

    def start(self) -> None:
        with self._lock:
            if self.state == "waiting":
                return
            verifier = b64url(secrets.token_bytes(48))
            state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
            got: dict = {}
            arrived, settled = threading.Event(), threading.Event()
            outcome: dict = {}
            login = self
            a = SimpleNamespace(srv=None, wake=threading.Event(), cancelled=threading.Event())
            mine = lambda: self._attempt is a and not a.cancelled.is_set()

            class Callback(http.server.BaseHTTPRequestHandler):
                def do_GET(self):
                    u = urllib.parse.urlparse(self.path)
                    if u.path != CALLBACK_PATH:
                        self.send_response(404)
                        self.end_headers()
                        return
                    q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
                    if not secrets.compare_digest(q.get("state", ""), state):
                        # 이 시도의 응답이 아니다 (옛 로그인 탭·다른 프로그램): 받지 않고 진짜 응답을 계속 기다린다
                        self._page(400, callback_page(False, error=tr(
                            "이 탭은 지난 로그인 시도예요. 가장 최근에 열린 탭에서 로그인해 주세요.",
                            "This tab is from an earlier sign-in attempt. Sign in from the most recently opened tab.",
                            "このタブは前のログインです。最後に開いたタブでログインしてください。"), icon=app_icon(), note=""))
                        return
                    if not arrived.is_set():
                        got.update(q)
                        arrived.set()
                        a.wake.set()
                    settled.wait(60)  # 코드 교환이 끝나야 성공인지 안다
                    self._page(200, callback_page(outcome.get("ok", False), login.store.info().get("account", ""),
                                                  outcome.get("error", ""), app_icon()))

                def _page(self, code: int, page: str):
                    self.send_response(code)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(page.encode())

                def log_message(self, *a):  # 콜백 주소(코드)를 로그에 남기지 않는다
                    pass

            try:
                srv = _CallbackServer(("127.0.0.1", PREFERRED_PORT), Callback)
            except OSError:  # 다른 앱이 쓰고 있다: 포트만 바꿔도 된다 (경로·호스트는 같게)
                srv = _CallbackServer(("127.0.0.1", 0), Callback)
            a.srv = srv
            self._attempt = a
            redirect = f"http://127.0.0.1:{srv.server_address[1]}{CALLBACK_PATH}"
            info = self.store.info()
            issued = info.get("client_id")
            q = {
                "client_id": issued or "dynamic_agent_client",
                **({} if issued else {"agent_name_hint": APP_NAME}),
                "ext_agent_host_id": self.store.host_id(),
                "response_type": "code",
                "redirect_uri": redirect,
                "scope": SCOPE,
                "resource": RESOURCE,
                "state": state,
                "nonce": nonce,
                "code_challenge_method": "S256",
                "code_challenge": b64url(hashlib.sha256(verifier.encode()).digest()),
            }
            self.url = f"{AUTHORIZE}?{urllib.parse.urlencode(q)}"
            threading.Thread(target=srv.serve_forever, name="kotonoha-chatgpt-callback", daemon=True).start()
            self._set("waiting")
            self.open_url(self.url)

            def fail(msg: str) -> None:
                outcome["error"] = msg
                with self._commit:
                    if mine():
                        self._set("failed", msg)

            def finish() -> None:
                try:
                    if not a.wake.wait(LOGIN_TIMEOUT):
                        fail(tr("로그인 시간이 지났어요. 다시 시도해 주세요.", "Sign-in timed out. Try again.",
                                "ログインの時間が切れました。もう一度お試しください。"))
                        return
                    if a.cancelled.is_set():
                        return
                    outcome["ok"] = self._finish(got, state, nonce, verifier, redirect, issued, a)
                    if not outcome["ok"]:
                        outcome["error"] = tr("로그인을 취소했어요.", "Sign-in was cancelled.", "ログインをキャンセルしました。")
                except Exception as e:  # noqa: BLE001 — 화면에 보이고 다시 시도하게
                    fail(str(e))
                finally:
                    settled.set()  # 기다리던 브라우저 탭에 결과를 그린 뒤에 서버를 닫는다
                    _close(srv)

            threading.Thread(target=finish, name="kotonoha-chatgpt-login", daemon=True).start()

    def _finish(self, got: dict, state: str, nonce: str, verifier: str, redirect: str, issued: str | None,
                attempt: SimpleNamespace) -> bool:
        """코드를 토큰으로 바꾸고 연결을 마친다. 그 사이 취소됐으면 연결하지 않고 False."""
        if not secrets.compare_digest(got.get("state", ""), state):
            raise AuthRequired("state mismatch")
        if "error" in got:
            raise AuthRequired(tr("ChatGPT가 연결을 허락하지 않았어요. 유료 요금제(Plus, Pro, Business 등) 계정이 필요해요. ({e})",
                                   "ChatGPT didn't allow the connection. A paid plan (Plus, Pro, Business and so on) is required. ({e})",
                                   "ChatGPT が接続を許可しませんでした。有料プラン (Plus、Pro、Business など) のアカウントが必要です。({e})",
                                   e=got["error"]))
        client_id = issued or got.get("client_id")
        if not client_id or (issued and got.get("client_id") not in (None, issued)):
            raise AuthRequired("client_id missing or changed")
        if not issued:
            self.store.save_info(client_id=client_id)
        r = self.http.post(TOKEN, data={"grant_type": "authorization_code", "client_id": client_id, "code": got["code"],
                                        "code_verifier": verifier, "redirect_uri": redirect, "resource": RESOURCE})
        if r.status_code != 200:
            err = _error_code(r)
            if err == "invalid_grant":  # 문서: 코드를 버리고 발급 client_id로 다시 로그인
                raise AuthRequired(tr("로그인을 마치지 못했어요. 한 번 더 연결해 주세요.", "Couldn't finish signing in. Connect once more.",
                                       "ログインを完了できませんでした。もう一度接続してください。"))
            raise AuthRequired(f"token exchange failed ({r.status_code} {err})")
        tok = r.json()
        if PLAN_SCOPE not in (tok.get("scope") or "").split():
            raise AuthRequired(tr("이 ChatGPT 계정의 요금제로는 쓸 수 없어요. 유료 요금제로 다시 로그인해 주세요.",
                                   "This ChatGPT account's plan can't be used. Sign in again with a paid plan.",
                                   "この ChatGPT アカウントのプランでは使えません。有料プランでログインし直してください。"))
        jwks_uri = self.http.get(DISCOVERY).json()["jwks_uri"]
        claims = verify_id_token(tok.get("id_token", ""), client_id, nonce, self.http.get(jwks_uri).json())
        with self._commit:
            if self._attempt is not attempt or attempt.cancelled.is_set():
                return False
            self.store.save_info(account=claims.get("email") or "", sub=claims.get("sub") or "")
            self.on_done(tok)
            self._set("done")
        return True


def _close(srv: http.server.HTTPServer | None) -> None:
    """콜백 서버를 멈추고 포트를 놓는다 (몇 번 불러도 된다)."""
    if srv is None:
        return
    with suppress(Exception):
        srv.shutdown()
    with suppress(Exception):
        srv.server_close()


def _error_code(r: httpx.Response) -> str:
    try:
        d = r.json()
    except ValueError:
        return ""
    e = d.get("error")
    return (e.get("code") if isinstance(e, dict) else e) or ""


# ---------- 로그인 뒤 브라우저 화면 ----------
def app_icon() -> bytes:
    """앱 아이콘 PNG (화면 빌드 ui/dist에 들어 있다). 없으면 빈 값: 확인 화면은 글자 아이콘으로 그린다."""
    from .desktop import resource_dir

    try:
        return (resource_dir() / "ui" / "dist" / "app-icon.png").read_bytes()
    except OSError:
        return b""


def callback_page(ok: bool, account: str = "", error: str = "", icon: bytes = b"", note: str | None = None) -> str:
    """로그인을 마친 브라우저 탭에 보여 줄 확인 화면 (Figma 「AI 연결 — 브라우저」). 앱 창은 따로 앞으로 온다."""
    if ok:
        title = tr("ChatGPT를 연결했어요", "ChatGPT is connected", "ChatGPT を接続しました")
        # 줄마다 한 덩어리 (QA 12-09): 계정 / 연결했어요 / 탭은 닫아도 돼요
        body = [*([tr("{a} 계정으로", "Signed in as {a}", "{a} のアカウントで", a=account)] if account else []),
                tr("Kotonoha에 연결했어요.", "and connected to Kotonoha.", "Kotonoha に接続しました。") if account else
                tr("Kotonoha에 연결했어요.", "Connected to Kotonoha.", "Kotonoha に接続しました。"),
                tr("이 탭은 닫아도 돼요.", "You can close this tab.", "このタブは閉じてかまいません。")]
        note = ""
    else:
        title = tr("연결하지 못했어요", "Couldn't connect", "接続できませんでした")
        body = [error or tr("로그인을 마치지 못했어요.", "Couldn't finish signing in.", "ログインを完了できませんでした。")]
        note = note if note is not None else tr("Kotonoha로 돌아가 「다시 로그인」을 누르면 돼요.",
                                                "Go back to Kotonoha and press “Sign in again”.",
                                                "Kotonoha に戻って「ログインし直す」を押してください。")
    mark = ("<path d='M5 10.5l3.2 3.2L15 7'/>" if ok else "<path d='M6.5 6.5l7 7M13.5 6.5l-7 7'/>")
    e = html.escape
    face = (f"<img src='data:image/png;base64,{base64.b64encode(icon).decode()}' alt=''>" if icon else "言")
    return f"""<!doctype html><html lang="{e(tr("ko", "en", "ja"))}"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Kotonoha · {e(title)}</title>
<style>
:root{{color-scheme:light dark;--bg:#e8ecf3;--card:rgba(255,255,255,.62);--line:rgba(255,255,255,.9);--text:#1d2133;--muted:#5a6075;
--b:#c7d6ff;--p:#ffd8ea;--m:#d6f1ea;--accent:#5764f2;--ok:#1f9d55;--err:#d93a3a}}
@media (prefers-color-scheme:dark){{:root{{--bg:#0e1015;--card:rgba(255,255,255,.08);--line:rgba(255,255,255,.16);--text:#f2f3f8;
--muted:#a3a9bb;--b:#28336a;--p:#4b2a4a;--m:#1d403a}}}}
*{{box-sizing:border-box}}html,body{{margin:0;height:100%}}
body{{background:var(--bg);color:var(--text);font:15px/1.6 -apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Malgun Gothic",
"Hiragino Sans","Segoe UI",system-ui,sans-serif;word-break:keep-all;overflow-wrap:anywhere;overflow:hidden}}
.g{{position:fixed;border-radius:50%;filter:blur(140px);z-index:0}}
.card{{position:fixed;left:50%;top:50%;transform:translate(-50%,-50%);z-index:1;width:min(440px,calc(100vw - 32px));padding:40px 40px 36px;border-radius:24px;text-align:center;
background:var(--card);border:1px solid var(--line);backdrop-filter:blur(24px) saturate(1.6);-webkit-backdrop-filter:blur(24px) saturate(1.6);
box-shadow:0 18px 48px rgba(20,24,40,.14)}}
.icon img{{width:84px;height:84px;border-radius:20px;display:block}}
.icon{{position:relative;width:84px;height:84px;margin:0 auto 14px;border-radius:20px;display:grid;place-items:center;
background:linear-gradient(160deg,#7b6cf0,#5a49c9);color:#fff;font-size:38px;font-weight:700;box-shadow:0 10px 28px rgba(87,100,242,.35)}}
.badge{{position:absolute;right:-8px;bottom:-8px;width:30px;height:30px;border-radius:50%;display:grid;place-items:center;
background:var({"--ok" if ok else "--err"});border:3px solid #fff}}
.badge svg{{width:16px;height:16px;fill:none;stroke:#fff;stroke-width:2.4;stroke-linecap:round;stroke-linejoin:round}}
h1{{font-size:20px;line-height:1.4;margin:0 0 10px}}p{{margin:0;color:var(--muted)}}.note{{font-size:13px;margin-top:12px}}
.foot{{position:fixed;bottom:20px;left:0;right:0;text-align:center;font-size:13px;color:var(--muted);z-index:1}}
</style>
<body><div class="g" style="left:-260px;top:-240px;width:760px;height:480px;background:var(--b)"></div>
<div class="g" style="right:-300px;top:-180px;width:640px;height:420px;background:var(--p)"></div>
<div class="g" style="left:24%;bottom:-260px;width:640px;height:460px;background:var(--m)"></div>
<main class="card"><div class="icon" aria-hidden="true">{face}<span class="badge"><svg viewBox="0 0 20 20">{mark}</svg></span></div>
<h1>{e(title)}</h1><p>{"<br>".join(e(x) for x in body)}</p>{f'<p class="note">{e(note)}</p>' if note else ""}</main>
<div class="foot">Kotonoha · 言の葉</div></body></html>"""


# ---------- 토큰 ----------
class ChatGPTAuth:
    """요금제 연결의 액세스 토큰. refresh는 한 번에 하나씩 (회전하는 refresh 토큰이 엇갈리지 않게)."""

    def __init__(self, store: ChatGPTStore, http: httpx.Client | None = None, clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep):
        self.store = store
        self.http = http or httpx.Client(timeout=30)
        self.clock, self.sleep = clock, sleep
        self._access: tuple[str, float] | None = None  # (토큰, 만료 시각)
        self._lock = threading.Lock()

    def connected(self) -> bool:
        return bool(self.store.info().get("client_id")) and bool(self.store.refresh_token())

    def accept(self, tok: dict) -> None:
        """로그인이나 refresh의 토큰 응답을 받아 둔다 (refresh 토큰은 키체인, 액세스 토큰은 메모리)."""
        if rt := tok.get("refresh_token"):
            self.store.save_refresh_token(rt)
            # 로그인이 언제까지 이어지는지 보여 주려고 (비밀 아님): 받은 시각 + 30일
            self.store.save_info(refresh_expires_at=round(self.clock() + REFRESH_LIFETIME), revoke_unconfirmed=False)
        self._access = (tok["access_token"], self.clock() + float(tok.get("expires_in") or 3600))

    def token(self) -> str:
        a = self._access
        if a and a[1] - self.clock() > REFRESH_EARLY:
            return a[0]
        return self.refresh()

    def refresh(self) -> str:
        with self._lock:
            client_id, rt = self.store.info().get("client_id"), self.store.refresh_token()
            if not client_id or not rt:
                raise AuthRequired(tr("ChatGPT에 로그인해 주세요.", "Sign in with ChatGPT.", "ChatGPT でログインしてください。"))
            try:
                r = self.http.post(TOKEN, data={"grant_type": "refresh_token", "client_id": client_id, "refresh_token": rt,
                                                "resource": RESOURCE})
            except httpx.TransportError as e:
                raise Transient(f"token refresh: {e}") from e
            if r.status_code != 200:
                code = _error_code(r)
                if code in DEAD_REFRESH or r.status_code in (400, 401):
                    self.store.delete_refresh_token()
                    self._access = None
                    raise AuthRequired(tr("ChatGPT 로그인이 끝났습니다. 다시 로그인해 주세요.", "Your ChatGPT sign-in ended. Sign in again.",
                                           "ChatGPT のログインが切れました。もう一度ログインしてください。"))
                raise Transient(f"token refresh failed ({r.status_code} {code})")
            self.accept(r.json())
            return self._access[0]

    def disconnect(self) -> bool:
        """연결 끊기: OpenAI에 refresh 토큰 폐기를 요청하고, 결과와 상관없이 이 기기에서 지운다.
        문서(profiles-and-sessions)대로 빈 200이면 폐기된 것, 연결 실패·5xx는 조금 쉬었다 다시 묻는다.
        끝내 확인받지 못하면 False (revoke_unconfirmed를 남겨 화면이 ChatGPT 설정에서 지우라고 알린다).
        발급 client_id는 다음 로그인에 다시 쓴다."""
        with self._lock:
            rt, client_id = self.store.refresh_token(), self.store.info().get("client_id")
            revoked = not (rt and client_id) or self._revoke(rt, client_id)
            self.store.delete_refresh_token()
            self.store.save_info(account="", sub="", refresh_expires_at=0, revoke_unconfirmed=not revoked)
            self._access = None
            return revoked

    def _revoke(self, rt: str, client_id: str, tries: int = 3) -> bool:
        for i in range(tries):
            if i:
                self.sleep(0.5 * 2 ** (i - 1))
            try:
                rev = self.http.get(DISCOVERY).json().get("revocation_endpoint")
                if not rev:
                    return False
                r = self.http.post(rev, data={"token": rt, "token_type_hint": "refresh_token", "client_id": client_id})
            except (httpx.TransportError, ValueError):
                continue
            if r.status_code == 200:
                return True
            if r.status_code < 500:  # 4xx: 다시 물어도 같다
                return False
        return False
