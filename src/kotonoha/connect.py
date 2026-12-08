"""연결 (product-decisions "AI 연결", ADR-0001·0002·0008): Claude를 어떻게 부를지 정하고 그 연결을 준비한다.

    s = Settings.load()                    # 앱 데이터 폴더의 settings.json (연결 방식, 기본 프리셋)
    claude_status()                        # Claude Code 설치·로그인·요금제·만료
    Installer().start()                    # 공식 설치 프로그램 (사용자가 동의한 뒤에만)
    Login(exe).start(); .submit(code)      # `claude auth login`: 브라우저 로그인, 콜백이 안 되면 코드 붙여 넣기
    KeyStore().save(key)                   # API 키는 운영체제 키체인에만
    ProviderSwitch(make)                   # 연결 방식을 바꾸면 다음 호출부터 새 제공자로

앱은 로그인 정보를 읽거나 저장하거나 중계하지 않는다. 로그인은 Claude Code 자체 흐름으로만 하고, 앱은 그 프로세스를
띄우고 출력에 나온 주소를 보여 줄 뿐이다(ADR-0001).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from .ai import PRESETS
from .ai.claude_cli import ClaudeCodeCLI, find_claude
from .ai.provider import Block, Completion
from .backdrop import MODES as BACKDROP_MODES
from .backdrop import version as backdrop_version
from .i18n import tr

EXPIRY_WARN_DAYS = 7  # 0단계 검증 1: 로그인은 약 4주 뒤 만료된다. 이만큼 남으면 다시 로그인하라고 알린다
KEYRING_SERVICE = "Kotonoha"
KEYRING_USER = "anthropic-api-key"
CONNECTIONS = ("claude_code", "api_key")

# 공식 설치 프로그램 (https://code.claude.com/docs/en/setup.md, 2026-11-30 확인). 관리자 권한이 필요 없다.
INSTALL_COMMAND = (
    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "irm https://claude.ai/install.ps1 | iex"]
    if sys.platform == "win32" else ["/bin/bash", "-c", "curl -fsSL https://claude.ai/install.sh | bash"]
)

# 프리셋 (product-decisions "모델 조합"): 이름, 설명. 모델은 ai.PRESETS
def preset_info(pid: str) -> tuple[str, str]:
    """(이름, 설명): 화면 언어로"""
    return {
        "quality": (tr("품질 우선", "Quality", "品質優先"),
                    tr("작품 분석과 번역 모두 Opus. 사용량이 가장 많아요.",
                       "Opus for both analysis and translation. Uses the most.",
                       "作品分析も翻訳もOpus。使用量がいちばん多くなります。")),
        "balanced": (tr("균형", "Balanced", "バランス"),
                     tr("작품 분석은 Opus, 번역은 Sonnet. 화자 판단이 정확하고 사용량이 적당해요.",
                        "Opus analyzes, Sonnet translates. Accurate speakers at moderate usage.",
                        "作品分析はOpus、翻訳はSonnet。話者の判断が正確で、使用量はほどほどです。")),
        "economy": (tr("절약", "Economy", "節約"),
                    tr("작품 분석은 Sonnet, 번역은 Haiku. 사용량이 가장 적어요. 먼저 조합 비교로 품질을 확인하세요.",
                       "Sonnet analyzes, Haiku translates. Uses the least. Compare profiles first to check quality.",
                       "作品分析はSonnet、翻訳はHaiku。使用量がいちばん少なくなります。先に組み合わせ比較で品質を確認してください。")),
    }[pid]


PRESET_IDS = ("quality", "balanced", "economy")


# ---------- 설정 ----------
PREFS = ("connection", "preset", "custom", "notice_seen", "ui_lang", "reduce_transparency", "check_updates", "pilot",
         "backdrop")


@dataclass
class Settings:
    connection: str = "claude_code"  # claude_code (구독 로그인) | api_key
    preset: str = ""  # 기본 프리셋. 비어 있으면 추천을 쓴다
    custom: dict | None = None  # {"analysis": "opus:high", "translation": "sonnet:medium"} (직접 고른 조합)
    notice_seen: bool = False  # "이미지와 글자가 AI 제공자로 전송된다" 안내와 저작권 안내를 확인함
    ui_lang: str = ""  # 화면 언어 ko | en | ja. 비어 있으면 운영체제 언어
    reduce_transparency: bool = False  # 투명도 줄이기 (유리 효과 대신 불투명한 바탕)
    check_updates: bool = True  # 켤 때 새 버전 확인 (GitHub Releases)
    pilot: bool = True  # 가져올 때 새 이야기는 시험 번역에서 멈춘다 (가져오기 화면에서 마지막에 고른 것)
    backdrop: str = "cover"  # 배경: cover (작품 표지를 따라감) | image (고른 이미지) | none (기본) — backdrop.py
    extra: dict = field(default_factory=dict)

    @staticmethod
    def path() -> Path:
        from .assets import data_dir

        return data_dir() / "settings.json"

    @classmethod
    def load(cls) -> Settings:
        try:
            d = json.loads(cls.path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        known = {k: d[k] for k in PREFS if k in d}
        s = cls(**known, extra={k: v for k, v in d.items() if k not in known})
        if s.connection not in CONNECTIONS:
            s.connection = "claude_code"
        if s.backdrop not in BACKDROP_MODES:
            s.backdrop = "cover"
        return s

    def save(self) -> None:
        p = self.path()
        p.parent.mkdir(parents=True, exist_ok=True)
        d = {**self.extra, **{k: v for k, v in asdict(self).items() if k != "extra"}}
        tmp = p.with_name(f".{p.name}.part")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, p)


# ---------- Claude Code ----------
def _run(cmd: list[str], timeout: float = 20) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=timeout, check=False,
                          stdin=subprocess.DEVNULL)


def claude_status(exe: str | None = None, run: Callable[[list[str]], subprocess.CompletedProcess] = _run) -> dict:
    """Claude Code 설치·로그인 상태. 이메일 같은 계정 정보는 가져오지 않는다(요금제와 만료만)."""
    exe = exe or find_claude()
    if not exe:
        return {"installed": False, "logged_in": False}
    out: dict = {"installed": True, "path": exe, "logged_in": False}
    try:
        v = run([exe, "--version"])
        out["version"] = (v.stdout or "").strip().split(" ")[0]
        st = run([exe, "auth", "status"])
    except (OSError, subprocess.TimeoutExpired) as e:
        out["error"] = str(e)
        return out
    try:
        d = json.loads(st.stdout or "{}")
    except ValueError:
        d = {}
    out["logged_in"] = bool(d.get("loggedIn")) and st.returncode == 0
    out["auth_method"] = d.get("authMethod", "")
    out["subscription"] = d.get("subscriptionType") or ""
    out["plan"] = d.get("planTier") or ""
    if exp := d.get("loginExpiresAt"):
        try:
            ts = datetime.fromisoformat(exp).timestamp()  # 3.11+는 끝의 Z를 읽는다
            out["expires_at"] = ts
            out["expiring"] = ts - time.time() < EXPIRY_WARN_DAYS * 86400
        except ValueError:
            pass
    return out


def recommend(connection: str, status: dict | None) -> str:
    """요금제를 보고 프리셋 하나 (product-decisions "모델 조합"). API 키는 사용량만큼 청구되므로 균형."""
    if connection == "api_key" or not status:
        return "balanced"
    plan, sub = (status.get("plan") or "").lower(), (status.get("subscription") or "").lower()
    if "20x" in plan or "ultra" in plan or sub == "ultra":
        return "quality"
    if sub == "pro" or plan.startswith("pro"):
        return "economy"
    return "balanced"


_ESC = re.compile(r"\x1b\]8;;[^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")
_URL = re.compile(r"https://\S+")


def clean_output(text: str) -> str:
    """터미널 꾸밈(색, OSC 8 하이퍼링크)을 걷어 낸다 (0단계 검증 1: 주소에 섞여 나온다)."""
    return _ESC.sub("", text).replace("\r", "")


class Task:
    """백그라운드 하위 프로세스 하나 (설치, 로그인). 출력을 모으고, 상태가 바뀔 때마다 알린다.
    상태: idle | running | waiting(사용자 차례: 브라우저 로그인) | done | failed | cancelled"""

    def __init__(self, on_change: Callable[[], None] = lambda: None):
        self.on_change = on_change
        self.state = "idle"
        self.output = ""
        self.error = ""
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def to_dict(self) -> dict:
        return {"state": self.state, "output": self.output[-4000:], "error": self.error}

    @property
    def busy(self) -> bool:
        return self.state in ("running", "waiting")

    def _start(self, cmd: list[str], env: dict | None = None) -> None:
        with self._lock:
            if self.busy:
                return
            self.state, self.output, self.error = "running", "", ""
            try:
                self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                              stderr=subprocess.STDOUT, env=env)
            except OSError as e:
                self.state, self.error = "failed", str(e)
                self.on_change()
                return
        self.on_change()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        p = self._proc
        assert p is not None and p.stdout is not None
        while chunk := p.stdout.read1(4096) if hasattr(p.stdout, "read1") else p.stdout.read(4096):
            self.output += clean_output(chunk.decode("utf-8", "replace"))
            self._saw()
        code = p.wait()
        with self._lock:
            if self.state != "cancelled":
                self._finished(code)
        self.on_change()

    def _saw(self) -> None:
        """출력이 늘었을 때 (하위 클래스가 상태를 바꾼다)."""

    def _finished(self, code: int) -> None:
        self.state = "done" if code == 0 else "failed"
        if code:
            self.error = self.output.strip().splitlines()[-1] if self.output.strip() else f"exit {code}"

    def send(self, text: str) -> bool:
        p = self._proc
        if not p or p.poll() is not None or not p.stdin:
            return False
        try:
            p.stdin.write((text.strip() + "\n").encode())
            p.stdin.flush()
        except OSError:
            return False
        return True

    def cancel(self) -> None:
        with self._lock:
            if self._proc and self._proc.poll() is None:
                self.state = "cancelled"
                self._proc.terminate()
        self.on_change()


class Installer(Task):
    """공식 설치 프로그램으로 Claude Code를 설치한다 (product-decisions "AI 연결": 사용자 동의를 받은 뒤)."""

    def __init__(self, on_change: Callable[[], None] = lambda: None, command: list[str] | None = None):
        super().__init__(on_change)
        # KOTONOHA_CLAUDE_INSTALLER: 개발·시험용 설치 명령 (실제 설치본을 건드리지 않고 화면 흐름을 시험)
        env = os.environ.get("KOTONOHA_CLAUDE_INSTALLER")
        self.command = command or (shlex.split(env) if env else INSTALL_COMMAND)

    def start(self) -> None:
        self._start(self.command)

    def _finished(self, code: int) -> None:
        super()._finished(code)
        if code == 0 and not find_claude():
            self.state, self.error = "failed", tr("설치는 끝났지만 claude를 찾을 수 없습니다",
                                                 "Installed, but claude was not found",
                                                 "インストールは完了しましたが、claude が見つかりません")


class Login(Task):
    """`claude auth login`을 stdin을 연 채로 띄운다 (0단계 검증 1). 브라우저가 열리고, 출력에 주소가 나오면
    waiting으로 바꿔 화면이 주소와 코드 입력칸을 보이게 한다. 로그인이 끝나면 프로세스가 0으로 끝난다."""

    def __init__(self, on_change: Callable[[], None] = lambda: None):
        super().__init__(on_change)
        self.url = ""

    def start(self, exe: str | None = None) -> None:
        exe = exe or find_claude()
        if not exe:
            self.state, self.error = "failed", tr("Claude Code를 찾을 수 없습니다", "Claude Code was not found",
                                                 "Claude Code が見つかりません")
            self.on_change()
            return
        self.url = ""
        self._start([exe, "auth", "login"])

    def _saw(self) -> None:
        if not self.url and (m := _URL.search(self.output)):
            self.url = m.group(0).rstrip(".,)")
            if self.state == "running":
                self.state = "waiting"
            self.on_change()

    def to_dict(self) -> dict:
        return {**super().to_dict(), "url": self.url}


# ---------- API 키 ----------
class KeyStore:
    """API 키는 운영체제의 안전한 저장소(키체인, 자격 증명 관리자)에만 둔다 (ADR-0008)."""

    def get(self) -> str | None:
        import keyring

        try:
            return keyring.get_password(KEYRING_SERVICE, KEYRING_USER)
        except Exception:  # noqa: BLE001 — 키체인을 쓸 수 없는 환경
            return None

    def save(self, key: str) -> None:
        import keyring

        keyring.set_password(KEYRING_SERVICE, KEYRING_USER, key)

    def delete(self) -> None:
        import keyring

        with suppress(Exception):  # 없으면 그만
            keyring.delete_password(KEYRING_SERVICE, KEYRING_USER)


def key_hint(key: str | None) -> str:
    return f"{key[:7]}…{key[-4:]}" if key and len(key) > 12 else ""


# ---------- 제공자 ----------
class ProviderSwitch:
    """작업 실행기가 쥐는 제공자. 연결 방식을 바꾸면 reset() → 다음 호출부터 새로 만든다."""

    def __init__(self, make: Callable[[], object]):
        self._make = make
        self._current = None
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self._current = None

    def current(self):
        with self._lock:
            if self._current is None:
                self._current = self._make()
            return self._current

    def complete(self, system: str, content: list[Block], schema: dict, model: str, effort: str) -> Completion:
        return self.current().complete(system, content, schema, model, effort)


class NoKey:
    """API 키 연결을 골랐는데 키가 없다: 부르면 로그인 필요 오류 (작업은 멈추고 화면이 키를 넣으라고 알린다).
    Claude Code로 대신 부르지 않는다: 사용자가 고르지 않은 계정의 사용량을 쓰게 되므로."""

    def complete(self, *a, **kw) -> Completion:
        from .ai.provider import AuthRequired

        raise AuthRequired(tr("API 키가 없습니다. 설정에서 키를 넣으세요.", "No API key. Add one in Settings.",
                              "APIキーがありません。設定でキーを入力してください。"))


def make_provider(settings: Callable[[], Settings], keys: KeyStore):
    """설정대로 제공자를 만든다: 구독 연결이면 Claude Code, API 키 연결이면 그 키 (없으면 NoKey)."""

    def make():
        s = settings()
        if s.connection == "api_key":
            if key := keys.get():
                from .ai.claude_api import ClaudeAPI

                return ClaudeAPI(key)
            return NoKey()
        return ClaudeCodeCLI()

    return make


def presets() -> list[dict]:
    return [{"id": k, "label": preset_info(k)[0], "help": preset_info(k)[1],
             "analysis": f"{a.model}:{a.effort}", "translation": f"{t.model}:{t.effort}"}
            for k, (a, t) in PRESETS.items() if k in PRESET_IDS]


# ---------- 앱이 쥐는 연결 상태 ----------
class AssetDownload:
    """모델·글꼴 받기 (첫 실행, 모델 관리 화면, 처음 쓰는 언어의 작업). 진행 상황을 알린다.
    source_dir: 같은 구조로 받아 둔 폴더(개발용)."""

    def __init__(self, on_change: Callable[[], None] = lambda: None, source_dir: Path | None = None):
        self.on_change = on_change
        self.source_dir = source_dir
        self.state = "idle"  # idle | running | done | failed
        self.error = ""
        self.done_bytes = 0
        self.total_bytes = 0
        self.current = ""
        self._last = 0.0
        self._file = threading.Lock()  # 같은 파일을 두 곳(화면, 작업)에서 동시에 받지 않게

    def to_dict(self) -> dict:
        from . import assets

        miss = assets.missing(assets.BASE)
        return {"state": self.state, "error": self.error, "missing": [a.name for a in miss],
                "missing_bytes": sum(a.size for a in miss), "done_bytes": self.done_bytes,
                "total_bytes": self.total_bytes, "current": self.current,
                "packs": [assets.pack_info(p) for p in assets.PACKS]}

    def _fetch(self, files: list) -> None:
        """files를 차례로 받는다 (부른 스레드에서). 진행 상황은 이 객체에 모인다."""
        from . import assets

        finished = self.done_bytes

        def progress(a, done: int, total: int) -> None:
            self.current = a.name
            self.done_bytes = finished + done
            if time.monotonic() - self._last > 0.5:
                self._last = time.monotonic()
                self.on_change()

        for a in files:
            with self._file:
                if assets.missing([a]):
                    assets.fetch([a], progress=progress, source_dir=self.source_dir)
            finished += a.size
            self.done_bytes = finished

    def start(self, packs: list[str] | None = None) -> None:
        """packs(기본: 공통)의 빠진 파일을 뒤에서 받는다."""
        if self.state == "running":
            return
        from . import assets

        unknown = [p for p in packs or [] if p not in assets.PACKS]
        if unknown:
            raise ValueError(f"unknown packs: {unknown}")
        files = list(dict.fromkeys(a for p in packs or ["base"] for a in assets.PACKS[p]))
        miss = assets.missing(files)
        self.state, self.error = "running", ""
        self.total_bytes, self.done_bytes = sum(a.size for a in miss), 0
        self.on_change()

        def run() -> None:
            try:
                self._fetch(miss)
                self.state = "done"
            except Exception as e:  # noqa: BLE001 — 네트워크, 체크섬 등: 화면에 보이고 다시 시도하게
                self.state, self.error = "failed", f"{type(e).__name__}: {e}"
            self.current = ""
            self.on_change()

        threading.Thread(target=run, name="kotonoha-assets", daemon=True).start()

    def fetch_for_job(self, files: list) -> None:
        """작업 실행기가 부른다 (처음 쓰는 언어): 이 스레드에서 받고, 화면에도 진행 상황을 보인다."""
        from . import assets

        miss = assets.missing(files)
        if not miss:
            return
        busy = self.state == "running"
        if not busy:
            self.state, self.error = "running", ""
            self.total_bytes, self.done_bytes = sum(a.size for a in miss), 0
            self.on_change()
        try:
            self._fetch(miss)
        except Exception as e:
            if not busy:
                self.state, self.error = "failed", f"{type(e).__name__}: {e}"
            raise
        finally:
            if not busy:
                self.state = "done" if self.state == "running" else self.state
                self.current = ""
                self.on_change()


class Connection:
    """앱의 연결 상태 한곳: 설정, 키체인, 제공자 바꾸기, 설치·로그인 작업, 모델 받기."""

    def __init__(self, on_change: Callable[[str], None] = lambda _: None, keys: KeyStore | None = None,
                 installer: Installer | None = None, assets_from: Path | None = None,
                 status: Callable[[], dict] = claude_status):
        self.keys = keys or KeyStore()
        self._status = status
        self.settings = Settings.load()
        self.switch = ProviderSwitch(make_provider(lambda: self.settings, self.keys))
        self.on_change = on_change
        self.installer = installer or Installer()
        self.installer.on_change = self._install_changed
        self.login = Login(lambda: self._login_changed())
        self.download = AssetDownload(lambda: on_change("assets"), assets_from)
        self._status_cache: tuple[float, dict] | None = None

    def _install_changed(self) -> None:
        if self.installer.state == "done":
            self._status_cache = None  # 방금 설치했다: 상태를 다시 읽게
        self.on_change("install")

    def _login_changed(self) -> None:
        if self.login.state == "done":
            self._status_cache = None
            self.switch.reset()
        self.on_change("login")

    def claude(self, fresh: bool = False) -> dict:
        """Claude Code 상태 (몇 초 동안은 지난 결과를 쓴다: claude를 매번 띄우지 않게)."""
        if fresh or self._status_cache is None or time.monotonic() - self._status_cache[0] > 10:
            self._status_cache = (time.monotonic(), self._status())
        return self._status_cache[1]

    def ready(self) -> bool:
        """번역을 시작할 수 있게 연결됐나."""
        if self.settings.connection == "api_key":
            return bool(self.keys.get())
        c = self.claude()
        return c.get("installed", False) and c.get("logged_in", False)

    def to_dict(self) -> dict:
        s = self.settings
        claude = self.claude()
        key = self.keys.get()
        rec = recommend(s.connection, claude)
        return {
            "connection": s.connection, "preset": s.preset or rec, "recommended": rec, "custom": s.custom,
            "notice_seen": s.notice_seen, "ready": self.ready(), "claude": claude,
            "ui_lang": s.ui_lang, "reduce_transparency": s.reduce_transparency, "check_updates": s.check_updates,
            "pilot": s.pilot, "backdrop": s.backdrop, "backdrop_image": backdrop_version(),
            "api_key": {"saved": bool(key), "hint": key_hint(key)}, "presets": presets(),
            "install": self.installer.to_dict(), "login": self.login.to_dict(), "assets": self.download.to_dict(),
        }

    def update(self, **changes) -> None:
        s = self.settings
        if "connection" in changes:
            if changes["connection"] not in CONNECTIONS:
                raise ValueError(f"bad connection {changes['connection']}")
            s.connection = changes["connection"]
            self.switch.reset()
        if "preset" in changes:
            if changes["preset"] and changes["preset"] not in PRESETS:
                raise ValueError(f"bad preset {changes['preset']}")
            s.preset = changes["preset"] or ""
        if "custom" in changes:
            s.custom = valid_combo(changes["custom"]) if changes["custom"] else None
        if "notice_seen" in changes:
            s.notice_seen = bool(changes["notice_seen"])
        if "ui_lang" in changes:
            if changes["ui_lang"] not in ("", "ko", "en", "ja"):
                raise ValueError(f"bad ui_lang {changes['ui_lang']}")
            s.ui_lang = changes["ui_lang"]
        if "backdrop" in changes:
            if changes["backdrop"] not in BACKDROP_MODES:
                raise ValueError(f"bad backdrop {changes['backdrop']}")
            s.backdrop = changes["backdrop"]
        for k in ("reduce_transparency", "check_updates", "pilot"):
            if k in changes:
                setattr(s, k, bool(changes[k]))
        s.save()

    def save_key(self, key: str, check: Callable[[str], None] | None = None) -> None:
        """키가 쓸 수 있는지 먼저 확인하고(요금이 들지 않는 조회) 키체인에 넣는다."""
        key = key.strip()
        if not key.startswith("sk-"):
            raise ValueError(tr("Anthropic API 키는 sk-로 시작합니다", "Anthropic API keys start with sk-",
                                 "Anthropic の APIキーは sk- で始まります"))
        if check is None:
            from .ai.claude_api import ClaudeAPI

            ClaudeAPI(key).check()
        else:
            check(key)
        self.keys.save(key)
        self.switch.reset()

    def delete_key(self) -> None:
        self.keys.delete()
        self.switch.reset()


def valid_combo(c: dict) -> dict:
    """직접 고른 조합: {"analysis": "모델:노력치", "translation": "모델:노력치"}."""
    from .ai import EFFORTS, MODEL_NAMES

    out = {}
    for k in ("analysis", "translation"):
        model, _, effort = str(c.get(k, "")).partition(":")
        if model not in MODEL_NAMES or effort not in EFFORTS:
            raise ValueError(f"bad {k} {c.get(k)}")
        out[k] = f"{model}:{effort}"
    return out
