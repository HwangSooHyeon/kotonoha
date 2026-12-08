"""M7: 연결 — Claude Code 상태·설치·로그인, API 키, 프리셋 추천, ClaudeAPI 어댑터."""

import json
import subprocess
import sys
import time
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from kotonoha import connect as C
from kotonoha.ai.claude_api import MODELS, ClaudeAPI, strict
from kotonoha.ai.provider import AuthRequired, BadOutput, LimitReached, Refused


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("KOTONOHA_DATA_DIR", str(tmp_path / "data"))
    return tmp_path / "data"


def done(cmd, out="", code=0):
    return subprocess.CompletedProcess(cmd, code, out, "")


def test_claude_status_reads_plan_and_expiry_without_account_details():
    soon = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() + 3 * 86400))
    status = {"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "max", "planTier": "max_20x",
              "loginExpiresAt": soon, "email": "someone@example.com", "orgName": "x"}

    def run(cmd):
        return done(cmd, "2.1.332 (Claude Code)\n") if "--version" in cmd else done(cmd, json.dumps(status))

    s = C.claude_status("/x/claude", run)
    assert (s["installed"], s["version"], s["logged_in"], s["plan"], s["expiring"]) == (True, "2.1.332", True,
                                                                                        "max_20x", True)
    assert "email" not in json.dumps(s) and "someone" not in json.dumps(s)
    assert C.recommend("claude_code", s) == "quality"

    out = C.claude_status("/x/claude", lambda cmd: done(cmd, json.dumps({"loggedIn": False}), 1))
    assert out["installed"] and not out["logged_in"]
    assert C.claude_status.__defaults__  # exe를 주지 않으면 찾는다


@pytest.mark.parametrize(("sub", "plan", "want"), [("pro", "pro", "economy"), ("max", "max_5x", "balanced"),
                                                   ("max", "max_20x", "quality"), ("team", "", "balanced")])
def test_recommendation_follows_the_plan(sub, plan, want):
    assert C.recommend("claude_code", {"subscription": sub, "plan": plan}) == want
    assert C.recommend("api_key", {"subscription": sub, "plan": plan}) == "balanced"


FAKE_LOGIN = r"""
import sys
url = "https://claude.ai/oauth/authorize?code=true&state=abc"
sys.stdout.write("Opening browser to sign in...\n")
sys.stdout.write("If the browser didn't open, visit: \x1b]8;;" + url + "\x07" + url + "\x1b]8;;\x07\n")
sys.stdout.write("Paste code here if prompted > ")
sys.stdout.flush()
code = sys.stdin.readline().strip()
if code == "good-code":
    print("\nLogin successful.")
    sys.exit(0)
print("\nInvalid code")
sys.exit(1)
"""


def wait_for(pred, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


@pytest.mark.parametrize(("code", "state"), [("good-code", "done"), ("bad", "failed")])
def test_login_shows_the_url_then_takes_a_pasted_code(tmp_path, code, state):
    script = tmp_path / "claude_login.py"
    script.write_text(FAKE_LOGIN)
    login = C.Login()
    login._start([sys.executable, str(script)])
    assert wait_for(lambda: login.state == "waiting")
    assert login.url == "https://claude.ai/oauth/authorize?code=true&state=abc"  # 하이퍼링크 꾸밈을 걷어 냄
    assert login.send(code)
    assert wait_for(lambda: login.state in ("done", "failed"))
    assert login.state == state and "\x1b" not in login.output


def test_installer_runs_the_given_command_and_checks_that_claude_is_there(tmp_path, monkeypatch):
    found = []
    monkeypatch.setattr(C, "find_claude", lambda: found[0] if found else None)
    inst = C.Installer(command=[sys.executable, "-c", "print('Claude Code successfully installed!')"])
    inst.start()
    assert wait_for(lambda: inst.state in ("done", "failed")) and inst.state == "failed"  # 설치했는데 claude가 없음
    found.append("/home/u/.local/bin/claude")
    inst.start()
    assert wait_for(lambda: inst.state == "done") and "successfully installed" in inst.output
    bad = C.Installer(command=[sys.executable, "-c", "import sys; print('curl: (6) Could not resolve'); sys.exit(6)"])
    bad.start()
    assert wait_for(lambda: bad.state == "failed") and "Could not resolve" in bad.error


class MemoryKeys(C.KeyStore):
    def __init__(self):
        self.key = None

    def get(self):
        return self.key

    def save(self, key):
        self.key = key

    def delete(self):
        self.key = None


def test_settings_api_key_and_provider_switch(data_dir):
    keys = MemoryKeys()
    conn = C.Connection(keys=keys, status=lambda: {"installed": False, "logged_in": False})
    assert conn.settings.connection == "claude_code"
    conn.update(connection="api_key", preset="economy", custom={"analysis": "opus:high", "translation": "haiku:low"},
                notice_seen=True)
    again = C.Settings.load()
    assert (again.connection, again.preset, again.notice_seen) == ("api_key", "economy", True)
    assert again.custom == {"analysis": "opus:high", "translation": "haiku:low"}
    assert json.loads((data_dir / "settings.json").read_text())["preset"] == "economy"
    with pytest.raises(ValueError):
        conn.update(custom={"analysis": "gpt:high", "translation": "haiku:low"})
    with pytest.raises(ValueError):
        conn.save_key("not-a-key", check=lambda k: None)

    assert not conn.ready()  # API 키 연결인데 키가 없다
    from kotonoha.ai.provider import AuthRequired

    with pytest.raises(AuthRequired):  # 로그인된 Claude Code가 있어도 대신 부르지 않는다
        conn.switch.complete("s", [], {}, "opus", "high")
    checked = []
    conn.save_key("  sk-ant-api03-abcdefghijklmnop  ", check=checked.append)
    assert checked == ["sk-ant-api03-abcdefghijklmnop"] and conn.ready()
    d = conn.to_dict()
    assert d["api_key"] == {"saved": True, "hint": "sk-ant-…mnop"} and "abcdefgh" not in json.dumps(d)
    assert isinstance(conn.switch.current().claude, ClaudeAPI)
    conn.update(connection="claude_code")
    from kotonoha.ai.claude_cli import ClaudeCodeCLI

    assert isinstance(conn.switch.current().claude, ClaudeCodeCLI)
    conn.delete_key()
    assert keys.key is None


# ---------- ClaudeAPI ----------
def message(text="", stop="end_turn", out_tokens=1000):
    usage = SimpleNamespace(input_tokens=5000, output_tokens=out_tokens, cache_read_input_tokens=0,
                            cache_creation_input_tokens=0, model_dump=lambda: {"input_tokens": 5000})
    return SimpleNamespace(content=[SimpleNamespace(type="thinking"), SimpleNamespace(type="text", text=text)],
                           stop_reason=stop, stop_details=None, usage=usage)


class FakeMessages:
    def __init__(self, result):
        self.result, self.calls = result, []

    def stream(self, **kw):
        self.calls.append(kw)
        result = self.result

        class Ctx:
            def __enter__(self):
                if isinstance(result, Exception):
                    raise result
                return SimpleNamespace(get_final_message=lambda: result)

            def __exit__(self, *a):
                return False

        return Ctx()


def api_with(result):
    fake = FakeMessages(result)
    return ClaudeAPI("sk-test", client=SimpleNamespace(messages=fake)), fake


SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
    "id": {"type": "integer"}}}}}, "required": ["items"]}


def test_api_adapter_sends_structured_output_and_reports_cost():
    api, fake = api_with(message('{"items": [{"id": 1}]}'))
    c = api.complete("sys", [{"type": "text", "text": "hi"}], SCHEMA, "sonnet", "medium")
    assert c.output == {"items": [{"id": 1}]} and c.model == "sonnet"
    assert c.cost_usd == pytest.approx((5000 * 2 + 1000 * 10) / 1e6)
    (kw,) = fake.calls
    assert kw["model"] == MODELS["sonnet"] == "claude-sonnet-5-5" and kw["system"] == "sys"
    fmt = kw["output_config"]["format"]
    assert kw["output_config"]["effort"] == "medium" and fmt["type"] == "json_schema"
    assert fmt["schema"]["additionalProperties"] is False
    assert fmt["schema"]["properties"]["items"]["items"]["additionalProperties"] is False
    assert "additionalProperties" not in SCHEMA  # 원래 스키마는 그대로
    assert strict({"type": "string"}) == {"type": "string"}


def status_error(cls, status, headers=None):
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("boom", response=httpx2.Response(status, headers=headers or {}, request=req), body=None)


def test_api_adapter_maps_refusals_limits_and_auth():
    with pytest.raises(Refused):
        api_with(message("", stop="refusal"))[0].complete("s", [], SCHEMA, "opus", "high")
    with pytest.raises(BadOutput):
        api_with(message('{"items": [', stop="max_tokens"))[0].complete("s", [], SCHEMA, "opus", "high")
    with pytest.raises(LimitReached) as e:
        api_with(status_error(anthropic.RateLimitError, 429, {"retry-after": "30"}))[0].complete(
            "s", [], SCHEMA, "opus", "high")
    assert e.value.reset_at == pytest.approx(time.time() + 30, abs=5)
    with pytest.raises(AuthRequired):
        api_with(status_error(anthropic.AuthenticationError, 401))[0].complete("s", [], SCHEMA, "opus", "high")


# ---------- 조합 비교 ----------
@pytest.mark.fonts
def test_comparison_runs_each_combo_on_the_sample_without_touching_the_library(tmp_path):
    from kotonoha.ai import ModelChoice
    from kotonoha.compare import CompareService
    from kotonoha.jobs import Runner
    from kotonoha.library import Library
    from kotonoha.typesetting import FontBook

    from .fakes import BIBLE, PAGE1, PAGE3, FakeProvider, FakeVision, make_bundle, no_inpaint

    root, dets = make_bundle(tmp_path / "vol")
    lib = Library(tmp_path / "lib")
    fake = FakeProvider(BIBLE, PAGE1, PAGE3, BIBLE, PAGE1, PAGE3)
    vision = FakeVision(dets + dets)  # 조합마다 임시 저장소에서 다시 감지한다
    runner = Runner(lib, fake, vision=lambda _: vision, fonts=FontBook.for_target, inpaint=no_inpaint)
    events = []
    svc = CompareService(tmp_path / "compare", runner, on_change=events.append)
    combos = [(ModelChoice("opus", "high"), ModelChoice("sonnet", "medium")),
              (ModelChoice("sonnet", "high"), ModelChoice("haiku", "medium"))]
    cmp = svc.start(root, combos, "ko", "ja", "paged")
    assert wait_for(lambda: cmp.state in ("done", "failed"), timeout=30), cmp.state
    d = svc.to_dict()
    assert d["state"] == "done", (d["error"], [(c["state"], c["error"]) for c in d["combos"]])
    assert d["total_pages"] == 3 and len(d["sample"]) == 3
    a, b = d["combos"]
    assert (a["state"], b["state"]) == ("done", "done") and a["calls"] == b["calls"] == 3
    assert [r["model"] for r in fake.requests] == ["opus", "sonnet", "sonnet", "sonnet", "haiku", "haiku"]
    assert a["relative"] == b["relative"] == 1.0 and a["estimate"]["calls"] == 3
    assert a["lines"][0]["translation"] == "오늘은 일찍 들어가고 싶은데"
    assert cmp.output_file(0, 0).exists() and cmp.output_file(1, 0).exists() and cmp.sample_file(2).exists()
    assert lib.works(kept=True) == [] and lib.jobs() == []  # 서재·설정집에 섞이지 않는다 (권 없는 작품도)
    assert events
    svc.cancel()
    lib.close()


def test_estimate_counts_the_analysis_once_and_scales_translation_by_pages(tmp_path):
    """실측(M7): 작품 분석 사용량은 이미지 수가 늘어도 거의 그대로 → 쪽 수로 늘리지 않는다."""
    from pathlib import PurePosixPath

    from kotonoha.ai import ModelChoice
    from kotonoha.compare import Comparison

    cmp = Comparison(tmp_path, tmp_path, [(ModelChoice("sonnet", "high"), ModelChoice("haiku", "medium"))])
    cmp.sample, cmp.total_pages = [PurePosixPath(f"{i}.jpg") for i in range(3)], 12
    r = cmp.results[0]
    r.state, r.calls, r.cost_usd, r.analysis_cost, r.wall_s, r.analysis_wall = "done", 4, 0.1859, 0.1716, 212.1, 113.6
    assert cmp.estimate(r) == {"cost_usd": 0.23, "wall_s": 508, "calls": 13}  # 같은 조합 10쪽 실제: $0.24


def test_pilot_choice_is_kept_in_settings(data_dir):
    # 가져오기 화면의 "시험 번역에서 멈추기": 앱 창은 켤 때마다 주소가 바뀌어 브라우저 저장소로는 잊힌다
    conn = C.Connection(keys=MemoryKeys(), status=lambda: {"installed": False, "logged_in": False})
    assert conn.to_dict()["pilot"] is True  # 처음에는 멈춘다
    conn.update(pilot=False)
    assert C.Settings.load().pilot is False
    assert C.Connection(keys=MemoryKeys(), status=dict).to_dict()["pilot"] is False
