"""AI 단계: 가짜 제공자로 결정적으로 돌린다 (v1-plan 5. 테스트 방침)."""

import json
import sys

import numpy as np
import pytest

from kotonoha.ai import (
    ANALYSIS_MAX_IMAGES,
    FLAG_REFUSED,
    FLAG_SPEAKER,
    FLAG_TEXT_ONLY,
    FLAG_UNTRANSLATED,
    PageInput,
    RegionInput,
    Translator,
)
from kotonoha.ai.claude_cli import parse_stream
from kotonoha.ai.provider import AuthRequired, BadOutput, LimitReached, Refused, Transient

from .fakes import FakeProvider, region, texts


def page(n=1, ids=(1, 2, 3)):
    regs = [RegionInput(i, (10.0 * i, 10, 10.0 * i + 8, 40), "bubble_text", f"ocr{i}", 12) for i in ids]
    return PageInput(n, np.full((200, 150, 3), 255, np.uint8), regs)


def test_missing_ids_are_requested_again_and_merged():
    fake = FakeProvider(
        {"regions": [region(1), region(3, translation="여러\n줄"), region(99)], "missing_regions": []},
        {"regions": [region(2)], "missing_regions": []},
    )
    res = Translator(fake, "ja", "ko").translate_page(page(), {"characters": []})
    assert set(res.regions) == {1, 2, 3}  # 모르는 번호(99)는 버림
    assert res.regions[3].translation == "여러 줄"
    assert "Answer only for these region ids: [2]" in texts(fake.requests[1])


def test_low_speaker_confidence_gets_review_flag():
    fake = FakeProvider({"regions": [region(1, speaker_confidence="low"), region(2), region(3)], "missing_regions": []})
    res = Translator(fake, "ja", "ko").translate_page(page(), {})
    assert res.regions[1].flags == [FLAG_SPEAKER] and res.regions[2].flags == []


def test_missing_text_found_by_ai_is_kept_for_location_check():
    miss = {
        "location_hint": "TV screen",
        "kind": "scene_text",
        "source_text": "地域活性化",
        "translation": "지역 활성화",
    }
    fake = FakeProvider({"regions": [region(1), region(2), region(3)], "missing_regions": [miss]})
    res = Translator(fake, "ja", "ko").translate_page(page(n=4), {})
    assert [(m.page, m.source_text) for m in res.missing] == [(4, "地域活性化")]


def test_refused_page_is_retried_once_as_text_only_without_image():
    fake = FakeProvider(Refused("no"), {"regions": [region(1), region(2), region(3)], "missing_regions": []})
    res = Translator(fake, "ja", "ko").translate_page(page(), {})
    assert all(r.flags == [FLAG_TEXT_ONLY] for r in res.regions.values())
    second = fake.requests[1]
    assert not any(b["type"] == "image" for b in second["content"])
    assert "ocr1" in texts(second) and "published comic" in second["system"]
    assert second["model"] == fake.requests[0]["model"]  # 모델을 바꾸지 않는다


def test_refused_twice_leaves_source_untranslated():
    fake = FakeProvider(Refused("no"), Refused("no"))
    res = Translator(fake, "ja", "ko").translate_page(page(), {})
    # 내용 때문에 거절됨: 작업 끝에 다시 보내지 않게 따로 표시한다 (제품 결정 "오류와 한도": 우회 재시도 안 함)
    assert all(r.flags == [FLAG_UNTRANSLATED, FLAG_REFUSED] and r.translation == "" for r in res.regions.values())
    assert len(fake.requests) == 2


def test_transient_errors_retry_with_backoff_then_give_up():
    slept = []
    ok = {"regions": [region(1), region(2), region(3)], "missing_regions": []}
    tr = Translator(FakeProvider(Transient("x"), Transient("x"), ok), "ja", "ko", sleep=slept.append)
    assert len(tr.translate_page(page(), {}).regions) == 3 and slept == [2.0, 8.0]
    tr = Translator(FakeProvider(Transient("x"), Transient("x"), Transient("x")), "ja", "ko", sleep=slept.append)
    with pytest.raises(Transient):
        tr.translate_page(page(), {})


def test_limit_reached_is_not_retried():
    fake = FakeProvider(LimitReached("limit", 123.0))
    with pytest.raises(LimitReached):
        Translator(fake, "ja", "ko").translate_page(page(), {})
    assert len(fake.requests) == 1


def test_analysis_sends_a_sample_of_images_but_all_ocr_text():
    pages = [page(n, ids=(n,)) for n in range(1, 41)]
    fake = FakeProvider({"summary": "", "characters": []})
    Translator(fake, "ja", "ko").analyze(pages)
    content = fake.requests[0]["content"]
    assert sum(b["type"] == "image" for b in content) == ANALYSIS_MAX_IMAGES
    assert all(f"ocr{n}" in texts(fake.requests[0]) for n in range(1, 41))


def test_analysis_sends_images_only_for_pages_that_have_one():
    """작업 실행기는 견본 페이지만 읽어서 넘긴다 (원고 수백 장을 메모리에 들고 있지 않도록)."""
    pages = [page(n, ids=(n,)) for n in range(1, 6)]
    for p in pages[1:4]:
        p.image = None
    fake = FakeProvider({"summary": "", "characters": []})
    Translator(fake, "ja", "ko").analyze(pages)
    assert sum(b["type"] == "image" for b in fake.requests[0]["content"]) == 2
    assert all(f"ocr{n}" in texts(fake.requests[0]) for n in range(1, 6))


def test_broken_output_twice_leaves_page_untranslated_instead_of_failing():
    fake = FakeProvider(BadOutput("x"), BadOutput("y"))
    res = Translator(fake, "ja", "ko").translate_page(page(), {})
    assert all(FLAG_UNTRANSLATED in r.flags and r.source_text == f"ocr{i}" for i, r in res.regions.items())


def test_previous_page_translations_are_sent_for_flow():
    fake = FakeProvider({"regions": [region(1), region(2), region(3)], "missing_regions": []})
    Translator(fake, "ja", "ko").translate_page(page(), {}, previous=["mayu: えー → 에~"])
    assert "mayu: えー → 에~" in texts(fake.requests[0])


# ---------- Claude CLI 출력 해석 ----------
def stream(*events):
    return "\n".join(json.dumps(e) for e in events)


RESULT_OK = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "result": "{}",
    "structured_output": {"ok": True},
    "total_cost_usd": 0.01,
    "usage": {},
}


def test_parse_success():
    c = parse_stream(stream({"type": "system"}, RESULT_OK), "", 0, "sonnet", 1.0)
    assert c.output == {"ok": True} and c.cost_usd == 0.01


def test_parse_translation_mentioning_login_is_still_success():
    ok = RESULT_OK | {"result": '{"t": "please /login"}', "structured_output": {"t": "please /login"}}
    assert parse_stream(stream(ok), "", 0, "sonnet", 1.0).output == {"t": "please /login"}


@pytest.mark.parametrize(
    ("events", "stderr", "error"),
    [
        (
            [
                {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1795986600}},
                RESULT_OK | {"is_error": True, "structured_output": None},
            ],
            "",
            LimitReached,
        ),
        (
            [{"type": "assistant", "message": {"stop_reason": "refusal"}}, RESULT_OK | {"structured_output": None}],
            "",
            Refused,
        ),
        ([RESULT_OK | {"is_error": True, "api_error_status": 529, "result": "Overloaded"}], "", Transient),
        ([RESULT_OK | {"is_error": True, "api_error_status": 401, "result": "Invalid API key"}], "", AuthRequired),
        ([], "Not logged in · Please run /login", AuthRequired),
        ([], "segfault", Transient),
        ([RESULT_OK | {"structured_output": None, "result": "I cannot"}], "", BadOutput),
    ],
)
def test_parse_errors_by_kind(events, stderr, error):
    with pytest.raises(error):
        parse_stream(stream(*events), stderr, 1, "sonnet", 1.0)


def test_limit_carries_reset_time():
    ev = {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1795986600}}
    with pytest.raises(LimitReached) as e:
        parse_stream(stream(ev), "", 1, "sonnet", 1.0)
    assert e.value.reset_at == 1795986600


def test_work_names_come_back_per_language():
    from kotonoha.pipeline import work_names

    full = {"work_names": {"title_target": " 블랙잭에게 안부를 ", "author_target": "사토 슈호",
                           "title_english": "Give My Regards to Black Jack", "author_english": "Shuho Sato"}}
    assert work_names(full, "ko") == {"ko": {"title": "블랙잭에게 안부를", "author": "사토 슈호"},
                                      "en": {"title": "Give My Regards to Black Jack", "author": "Shuho Sato"}}
    # 영어로 번역하면 한 칸: 번역 언어 칸이 먼저, 빈 칸은 영어 칸으로 채운다
    en = {"work_names": {"title_target": "Black Jack", "author_target": "", "title_english": "BJ",
                         "author_english": "Shuho Sato"}}
    assert work_names(en, "en") == {"en": {"title": "Black Jack", "author": "Shuho Sato"}}
    assert work_names({}, "ko") == {} and work_names({"work_names": "x"}, "ko") == {}  # 거절·깨진 응답
    assert work_names({"work_names": {"title_target": "  ", "title_english": 3}}, "ko") == {}


def test_work_analysis_must_answer_work_names():
    from kotonoha.ai.prompts import ANALYSIS_SCHEMA, LOCALIZE_SCHEMA, WORK_NAMES

    # 구조화 출력은 required가 아닌 칸을 빼먹을 수 있다: 이름 칸은 반드시 받는다 (모르면 빈 문자열)
    assert "work_names" in ANALYSIS_SCHEMA["required"] and ANALYSIS_SCHEMA["properties"]["work_names"] is WORK_NAMES
    assert set(WORK_NAMES["required"]) == set(WORK_NAMES["properties"]) == {
        "title_target", "author_target", "title_english", "author_english"}
    # 두 번째 번역 언어(작품 분석을 다시 하지 않음)도 그 언어의 이름을 반드시 답한다
    assert "work_names" in LOCALIZE_SCHEMA["required"]
    assert LOCALIZE_SCHEMA["properties"]["work_names"]["required"] == ["title_target", "author_target"]


@pytest.mark.skipif(sys.platform == "win32", reason="가짜 claude를 셔뱅 스크립트로 만든다 (윈도우는 실행하지 못한다)")
def test_cli_gets_the_system_prompt_from_a_file_not_the_command_line(tmp_path):
    """설정집이 든 긴 시스템 프롬프트는 파일로 넘긴다 (윈도우 명령줄 한도). 인자에는 프롬프트 글이 없어야 한다."""
    from kotonoha.ai.claude_cli import ClaudeCodeCLI

    seen = tmp_path / "seen.json"
    fake = tmp_path / "claude"
    fake.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "a = sys.argv[1:]\n"
        "f = a[a.index('--system-prompt-file') + 1]\n"
        f"json.dump({{'args': a, 'prompt': open(f, encoding='utf-8').read()}}, open({str(seen)!r}, 'w', encoding='utf-8'))\n"
        "sys.stdin.read()\n"
        "print(json.dumps({'type': 'result', 'structured_output': {'ok': 1}, 'usage': {}}))\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    system = "設定集 \" & calc & \" %PATH%\n" + "x" * 40_000
    c = ClaudeCodeCLI(str(fake)).complete(system, [{"type": "text", "text": "hi"}], {"type": "object"}, "sonnet", "low")
    got = json.loads(seen.read_text(encoding="utf-8"))
    assert c.output == {"ok": 1}
    assert got["prompt"] == system
    assert "--system-prompt" not in got["args"] and not any("設定集" in x for x in got["args"])


def test_windows_uses_claude_exe_not_the_npm_cmd_shim(monkeypatch, tmp_path):
    from kotonoha.ai import claude_cli

    asked = []
    monkeypatch.delenv("KOTONOHA_CLAUDE", raising=False)
    monkeypatch.setattr(claude_cli.sys, "platform", "win32")
    monkeypatch.setattr(claude_cli.shutil, "which", lambda name: asked.append(name) or None)
    monkeypatch.setattr(claude_cli.Path, "home", lambda: tmp_path)
    npm = tmp_path / "AppData" / "Roaming" / "npm" / "claude.cmd"
    npm.parent.mkdir(parents=True)
    npm.write_text("@echo off")
    assert claude_cli.find_claude() != str(npm)
    assert asked == ["claude.exe"]


@pytest.mark.parametrize("subtype", ["error_max_structured_output_retries", "error_max_turns", "error_max_budget_usd"])
def test_claude_code_giving_up_is_bad_output_not_a_temporary_error(subtype):
    """형식을 끝내 못 맞춘 결과는 같은 입력이면 또 그렇다: 일시적 오류로 보고 되풀이하면 돈만 든다."""
    ev = RESULT_OK | {"subtype": subtype, "is_error": True, "structured_output": None, "result": ""}
    with pytest.raises(BadOutput):
        parse_stream(stream(ev), "", 1, "sonnet", 1.0)


def test_an_answer_that_came_back_is_kept_even_if_the_limit_was_just_reached():
    ev = {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1795986600}}
    assert parse_stream(stream(ev, RESULT_OK), "", 0, "sonnet", 1.0).output == {"ok": True}
