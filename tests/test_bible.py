"""설정집: 옛 모양 읽기, 이어 쓰기, 바뀐 항목과 영향받는 대사, 한국어 조사 검사."""

import re

import pytest

from kotonoha import bible as B
from kotonoha.korean import particle_errors

OLD_SHAPE = {  # M2·M3에서 만든 설정집 (이야기·별명 없음)
    "summary": "s",
    "characters": [{"id": "haruto", "name_source": "春人", "name_target": "하루토", "description": "d", "visual_cues": ""}],
    "address_relations": [{"from": "mayu", "to": "haruto", "speech_level": "casual", "form_of_address": "お兄ちゃん",
                           "target_rendering": "오빠, 반말"}],
    "terms": [{"source": "魔法", "target": "마법", "note": ""}],
    "style_notes": "",
    "line_attribution_cautions": [],
}


def test_old_shape_is_read_and_gaps_are_filled():
    b = B.normalize(OLD_SHAPE)
    assert b["stories"] == [] and b["characters"][0]["aliases"] == []
    assert b["address_relations"][0]["story"] == ""  # 모든 이야기
    assert B.normalize(None)["characters"] == []
    dup = B.normalize({"characters": [{"id": "a", "name_source": "x"}, {"id": "a", "name_source": "y"}]})
    assert [c["id"] for c in dup["characters"]] == ["a", "a2"]  # 겹친 id는 새로 붙인다


def test_merge_keeps_renderings_and_recognises_renamed_characters():
    old = B.normalize(OLD_SHAPE)
    old["characters"][0]["name_target"] = "하룬"  # 사람이 고친 표기
    new = B.normalize({
        "summary": "s2",
        "characters": [
            {"id": "haruto_k", "name_source": "春人", "name_target": "하루토", "aliases": ["ハル"], "description": "d2"},
            {"id": "kai", "name_source": "カイ", "name_target": "카이"},
        ],
        "address_relations": [{"from": "haruto_k", "to": "kai", "target_rendering": "반말"}],
        "terms": [{"source": "魔法", "target": "마술"}, {"source": "剣", "target": "검"}],
        "stories": [{"id": "s1", "title": "t"}],
        "style_notes": "새 방침",
    })
    m = B.merge(old, new)
    haruto = B.character(m, "haruto")
    assert haruto["name_target"] == "하룬" and haruto["aliases"] == ["ハル"] and haruto["description"] == "d2"
    assert [c["id"] for c in m["characters"]] == ["haruto", "kai"]
    assert {(r["from"], r["to"]) for r in m["address_relations"]} == {("mayu", "haruto"), ("haruto", "kai")}
    assert [(t["source"], t["target"]) for t in m["terms"]] == [("魔法", "마법"), ("剣", "검")]
    assert m["style_notes"] == "새 방침"  # 비어 있던 방침만 채운다 (사람이 쓴 방침은 그대로)
    assert m["summary"] == "s2" and m["stories"][0]["id"] == "s1"


def line(**kw):
    base = {"speaker": "mayu", "addressee": "haruto", "story": "", "source_text": "", "translation": "",
            "mentions": [], "terms": []}
    return B.Line(**(base | kw))


def test_a_name_change_affects_only_lines_that_name_the_character():
    old = B.normalize(OLD_SHAPE)
    new = B.normalize(OLD_SHAPE)
    new["characters"][0]["name_target"] = "하룬"
    changes = B.diff(old, new)
    assert [(c.kind, c.key, c.before, c.after) for c in changes] == [(B.NAME, "haruto", "하루토", "하룬")]
    assert B.affected(changes, line(mentions=["haruto"], translation="오빠는?"), old)  # AI가 알려 줌
    assert B.affected(changes, line(translation="하루토는 어디 있어?"), old)  # 옛 표기가 번역문에
    assert B.affected(changes, line(source_text="春人くん!", translation="군!"), old)  # 원문에 이름
    assert not B.affected(changes, line(speaker="haruto", translation="알았어"), old)  # 그 인물이 말할 뿐


def test_relation_term_and_policy_changes():
    old = B.normalize(OLD_SHAPE)
    new = B.normalize(OLD_SHAPE)
    new["address_relations"][0]["target_rendering"] = "오라버니, 존댓말"
    new["terms"][0]["target"] = "마술"
    new["characters"][0]["description"] = "다른 설명"  # 앞으로 번역할 페이지에만
    changes = B.diff(old, new)
    kinds = {c.kind for c in changes}
    assert kinds == {B.RELATION, B.TERM, B.INFO}
    rel = [c for c in changes if c.kind == B.RELATION]
    assert B.affected(rel, line(), old)  # mayu → haruto
    assert not B.affected(rel, line(speaker="haruto", addressee="mayu"), old)
    term = [c for c in changes if c.kind == B.TERM]
    assert B.affected(term, line(source_text="魔法だ"), old) and not B.affected(term, line(source_text="剣だ"), old)
    style = B.diff(old, {**old, "style_notes": "사투리는 표준어로"})
    assert B.affected(style, line(speaker="x"), old)  # 방침 메모는 모든 대사


def test_for_story_keeps_only_that_storys_relations():
    b = B.normalize({
        "stories": [{"id": "s1", "title": "첫 편"}, {"id": "s2", "title": "둘째 편"}],
        "address_relations": [{"story": "s1", "from": "a", "to": "b"}, {"story": "s2", "from": "a", "to": "b"},
                              {"story": "", "from": "c", "to": "d"}],
    })
    sub = B.for_story(b, "s2")
    assert [r["story"] for r in sub["address_relations"]] == ["s2", ""]
    assert sub["current_story"]["title"] == "둘째 편" and "stories" not in sub


def test_particles_after_names():
    names = ["하룬", "하루토", "카일"]
    assert particle_errors("하룬는 어디 있어?", names) == [("하룬", "는")]
    assert particle_errors("하룬가 왔어. 하룬를 봤어", names) == [("하룬", "가"), ("하룬", "를")]
    assert particle_errors("하루토은 바보야", names) == [("하루토", "은")]
    ok = ["하룬은 어디 있어?", "하룬이가 왔어", "하룬 씨는?", "하룬아!", "하루토야!", "카일로 정했어", "하룬한테 줘",
          "마하룬는", "하룬"]
    assert all(particle_errors(t, names) == [] for t in ok)


def test_renaming_carries_the_new_name_into_bible_text_with_particles():
    from kotonoha.korean import rename

    assert rename("마유는 마유가 마유를 마유야! 마유로 아마유", "마유", "마윤") == "마윤은 마윤이 마윤을 마윤아! 마윤으로 아마유"
    assert rename("하룬은 하룬이가 하룬이 하룬아", "하룬", "하루토") == "하루토는 하루토가 하루토가 하루토야"
    assert rename("카일로", "카일", "하늘") == "하늘로"  # ㄹ 받침 뒤는 '로'

    old = B.normalize(OLD_SHAPE)
    old["address_relations"][0]["target_rendering"] = "반말, '하루토'라고 부름"
    new = B.normalize(old)
    new["characters"][0]["name_target"] = "하룬"
    carried = B.carry_renames(new, B.diff(old, new))
    assert carried["address_relations"][0]["target_rendering"] == "반말, '하룬'이라고 부름"
    # 이름만 따라 바뀐 호칭 설명은 따로 바뀐 항목이 아니다 (그 사이 대사를 모두 다시 번역하지 않는다)
    def revising(b):
        return [c.kind for c in B.diff(old, b) if c.kind in B.REVISING]

    assert revising(carried) == [B.NAME]
    carried["address_relations"][0]["target_rendering"] += ", 존댓말"
    assert revising(carried) == [B.NAME, B.RELATION]


def test_particle_check_looks_past_quotes():
    assert particle_errors("'하룬'라고 불러", ["하룬"]) == [("하룬", "라고")]
    assert particle_errors("「하룬」이라고 불러", ["하룬"]) == []


def test_wrong_particles_after_names_are_fixed_when_the_form_is_certain():
    from kotonoha.korean import fix_particles

    names = ["하룬", "하루토", "카일"]
    assert fix_particles("하룬는 어디 있어? 하룬를 봤어", names) == "하룬은 어디 있어? 하룬을 봤어"
    assert fix_particles("하루토은 하룬와 하루토과", names) == "하루토는 하룬과 하루토와"
    assert fix_particles("카일으로 정했어. '하룬'라고 불러", names) == "카일로 정했어. '하룬'이라고 불러"
    assert fix_particles("하룬가 왔어. 하룬예요. 하루토이에요", names) == "하룬이 왔어. 하룬이에요. 하루토예요"
    # 받침 뒤 「야」: 부름(하룬아)인지 「이다」(하룬이야)인지 정할 수 없다 — 두고 표시
    assert fix_particles("하룬야!", names) == "하룬야!" and particle_errors("하룬야!", names)
    ok = ["하룬은 어디 있어?", "하룬이가 왔어", "하룬 씨는?", "하룬아!", "하루토야!", "카일로 정했어", "마하룬는"]
    assert all(fix_particles(t, names) == t for t in ok)


def test_bible_files_carry_text_only_and_refuse_what_they_cannot_read():
    f = B.to_file("作品: 1/2", "작가", {"ko": {"characters": [{"id": "a", "name_target": "에이"}]}, "xx": {}}, app="K 1")
    assert list(f["bibles"]) == ["ko"] and f["work"] == {"title": "作品: 1/2", "author": "작가"}
    assert B.read_file(f).bibles["ko"]["characters"][0]["name_target"] == "에이"
    assert B.file_name("作品: 1/2") == "作品 1 2.kotonoha-bible.json" and B.file_name("..") == "bible.kotonoha-bible.json"
    for bad in ({}, {"format": "x"}, {**f, "version": B.FILE_VERSION + 1}, {**f, "bibles": {}}, {**f, "bibles": {"de": {}}}):
        with pytest.raises(ValueError):
            B.read_file(bad)
    rf = B.read_file(f)
    assert B.for_target(rf, "en")["characters"][0]["name_target"] == ""  # 다른 언어: 원작 정보만
    with pytest.raises(ValueError):
        B.combine(None, {}, "append")


@pytest.mark.parametrize("bad", [7, True, "x", {"a": 1}])
def test_odd_values_in_list_fields_are_dropped_not_crashed(bad):
    from kotonoha import bible as B

    out = B.normalize({"characters": bad, "stories": bad, "address_relations": bad, "terms": bad})
    assert out["characters"] == out["stories"] == out["address_relations"] == out["terms"] == []


def test_a_huge_bible_is_cut_short_quickly():
    import time

    from kotonoha import bible as B

    t = time.monotonic()
    out = B.normalize({"characters": [{"name_source": "同じ"} for _ in range(50_000)]})
    assert len(out["characters"]) == B.LIST_MAX >= 20_000 and time.monotonic() - t < 5  # 긴 시리즈도 잘리지 않을 만큼


@pytest.mark.parametrize("bad", [7, True])
def test_odd_values_in_an_ai_localization_are_ignored(bad):
    from kotonoha import bible as B

    b = B.normalize({"characters": [{"id": "a", "name_source": "あ"}], "terms": [{"source": "x"}]})
    assert B.localize(b, {"characters": bad, "address_relations": bad, "terms": bad}) == b


def test_character_names_in_each_app_language_only_show_and_never_retranslate():
    from kotonoha.ai import prompts

    schema = prompts.ANALYSIS_SCHEMA["properties"]["characters"]["items"]
    assert "names" in schema["required"] and schema["properties"]["names"]["required"] == ["ko", "en", "ja"]
    assert "names" in prompts.analysis_system("ja", "ko", "en")

    # 예전 설정집에는 없다: 빈 값으로 채워 읽는다. 모르는 언어는 버린다
    old = B.normalize({"characters": [{"id": "saito", "name_source": "斉藤", "name_target": "사이토"}]})
    assert old["characters"][0]["names"] == {"ko": "", "en": "", "ja": ""}
    got = B.normalize({"characters": [{"id": "saito", "name_source": "斉藤", "name_target": "사이토",
                                       "names": {"en": "Saito", "fr": "x", "ko": 3}}]})
    assert got["characters"][0]["names"] == {"ko": "", "en": "Saito", "ja": ""}

    # 다음 권 분석은 빈 이름만 채운다 (이미 있는 것은 그대로)
    new = B.normalize({"characters": [{"id": "saito", "name_source": "斉藤", "name_target": "사이토",
                                       "names": {"ko": "사이토", "en": "Saito Eijiro", "ja": "斉藤"}}]})
    kept = B.merge(got, new)["characters"][0]["names"]
    assert kept == {"ko": "사이토", "en": "Saito", "ja": "斉藤"}

    # 화면용 이름만 바뀐 것은 바뀐 항목이 아니다 (다시 번역하지 않는다)
    assert B.diff(old, B.merge(old, new)) == []
    # 번역 호출에는 넣지 않는다
    assert all("names" not in c for c in B.for_story(new, "")["characters"])


def test_every_translation_call_gets_the_story_bible_without_display_names():
    # 화면용 이름(names)과 다른 이야기의 줄거리는 번역 호출에 넣지 않는다: 번역기에 설정집을 넘기는 자리는 모두 for_story를 거친다.
    # 새 호출 자리가 생기면 이 수가 바뀐다 → 그 자리도 for_story를 쓰는지 보고 고친다
    import inspect

    from kotonoha import pipeline

    src = inspect.getsource(pipeline)
    calls = [m.start() for m in re.finditer(r"self\.tr\.(translate_page|revise)\(", src)]
    assert len(calls) == 5
    for at in calls:
        call = src[at: src.index("\n\n", at)]
        assert "B.for_story(" in call, call[:120]
    # 그려 넣기(줄이기 호출)도 for_story를 거친 설정집을 받는다
    assert "bible = B.for_story(B.normalize(self.lib.bible(job)), jc.story)" in src
