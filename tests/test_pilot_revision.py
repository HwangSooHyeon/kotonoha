"""M4 완료 기준: 시험 번역에서 멈추고, 이름 표기를 바꾸면 해당 대사만 다시 번역되고 조사도 맞게 바뀐다.

시험 묶음은 3쪽 (tests/fakes.py): 1쪽에 하루토를 부르는 대사, 2쪽 글자 없음, 3쪽에 이름이 없는 대사.
"""

import pytest

from kotonoha import bible as B
from kotonoha.ai import FLAG_PARTICLE, FLAG_STALE
from kotonoha.ai.provider import Refused
from kotonoha.jobs import Runner, enqueue
from kotonoha.library import DONE, PAUSED, PILOT_APPROVED, PILOT_PENDING, QUEUED, BibleConflict, JobSpec, Library
from kotonoha.typesetting import FontBook

from .fakes import FakeProvider, FakeVision, make_bundle, no_inpaint, region, texts

pytestmark = pytest.mark.fonts

ANALYSIS = {
    "summary": "남매 이야기",
    "stories": [{"id": "s1", "title": "첫 편", "summary": ""}],
    "segments": [{"story": "s1", "start_page": 1}],
    "characters": [
        {"id": "haruto", "name_source": "春人", "name_target": "하루토", "aliases": [], "description": "오빠",
         "visual_cues": ""},
        {"id": "mayu", "name_source": "まゆ", "name_target": "마유", "aliases": [], "description": "여동생",
         "visual_cues": ""},
    ],
    "address_relations": [{"story": "s1", "from": "mayu", "to": "haruto", "speech_level": "casual",
                           "form_of_address": "春人", "target_rendering": "이름으로 부르고 반말"}],
    "terms": [],
    "style_notes": "",
    "line_attribution_cautions": [],
    "appearances": [{"character": "haruto", "page": 1, "region": 1, "face": [10, 10, 20, 20]},
                    {"character": "ghost", "page": 1, "region": 1, "face": []}],  # 설정집에 없는 인물은 버림
}
P1 = {"regions": [region(1, translation="하루토는 어디 있어?", mentions=["haruto"], speaker_confidence="high")],
      "missing_regions": []}
P3 = {"regions": [region(1, translation="괜찮아", speaker="haruto", addressee="mayu")], "missing_regions": []}


@pytest.fixture
def env(tmp_path):
    root, dets = make_bundle(tmp_path / "vol")
    lib = Library(tmp_path / "lib")
    yield root, dets, lib
    lib.close()


def run(lib, provider, dets=()):
    dets = list(dets)
    return Runner(lib, provider, vision=lambda _: FakeVision(dets), fonts=FontBook.for_target, inpaint=no_inpaint,
                  sleep=lambda s: None).run()


def text_of(lib, job_id, page_idx):
    c = lib.job_canvases(job_id)[page_idx].canvas
    (t,) = lib.translations(job_id, c.id).values()
    return t.result


def finished(env, pilot=0):
    root, dets, lib = env
    job, _ = enqueue(lib, root, JobSpec(pilot=pilot))
    assert run(lib, FakeProvider(ANALYSIS, P1, P3), dets) == "idle"
    assert lib.job(job.id).status == DONE
    return lib.job(job.id)


def rename(lib, work_id, cid, name):
    rec = lib.latest_bible(work_id, "ko")
    data = B.normalize(rec.data)
    B.character(data, cid)["name_target"] = name
    return B.plan_edit(lib, work_id, "ko", data, rec.version)


def test_pilot_pauses_after_the_first_pages_of_a_new_story_then_continues(env):
    root, dets, lib = env
    job, _ = enqueue(lib, root, JobSpec(pilot=1))
    assert run(lib, FakeProvider(ANALYSIS, P1), dets) == "idle"  # 3쪽 번역 호출은 아직 없다
    j = lib.job(job.id)
    assert (j.status, j.pause_reason, j.pilot) == (PAUSED, "pilot", PILOT_PENDING)
    p = lib.progress(job.id)
    assert (p["pilot"], p["pilot_rendered"], p["translated"]) == (1, 1, 1)
    assert not j.output.exists()  # 확인 전에는 내보내지 않는다
    # 설정집 화면의 얼굴과 근거 장면: 1쪽 600×800의 (10%, 10%, 20%, 20%)
    (scene,) = lib.scenes(j.work_id)
    assert scene.character == "haruto" and scene.tag == 1 and scene.face == (60.0, 80.0, 180.0, 240.0)
    assert scene.job_id == job.id

    assert lib.approve_pilot(job.id) and lib.job(job.id).status == QUEUED
    assert run(lib, FakeProvider(P3)) == "idle"
    j = lib.job(job.id)
    assert (j.status, j.pilot) == (DONE, PILOT_APPROVED) and j.output.exists()
    assert lib.usage(job.id)["calls"] == 3  # 시험분은 그대로 최종 결과에 쓴다 (다시 번역하지 않음)


def test_small_bundle_does_not_stop_for_a_pilot(env):
    assert finished(env, pilot=10).pilot == ""  # 시험분이 묶음 전체면 멈출 까닭이 없다


def test_renaming_retranslates_only_the_lines_with_that_name(env):
    """M4 완료 기준: 하루토 → 하룬. 1쪽 대사만 다시 번역되고(조사 는 → 은), 3쪽은 그대로."""
    _, _, lib = env
    job = finished(env)
    before = {n: (job.output / n).read_bytes() for n in ("1.png", "2.png", "3.png")}

    plan = rename(lib, job.work_id, "haruto", "하룬")
    assert plan.summary()["lines"] == 1 and plan.summary()["pages"] == 1 and plan.summary()["jobs"] == [job.id]
    assert [c["kind"] for c in plan.summary()["changes"]] == ["name"]
    v = B.apply_edit(lib, plan)
    assert lib.job(job.id).status == QUEUED and lib.job(job.id).bible_version == v

    fake = FakeProvider({"items": [{"id": 1, "translation": "하룬은 어디 있어?", "memo": ""}]})
    assert run(lib, fake) == "idle"
    j = lib.job(job.id)
    assert j.status == DONE and lib.usage(job.id)["calls"] == 4  # 다시 번역 호출 하나만 더
    req = texts(fake.requests[0])
    assert 'from "하루토" to "하룬"' in req and "하루토는 어디 있어?" in req and "괜찮아" not in req
    assert all(b["type"] == "text" for b in fake.requests[0]["content"])  # 이미지 없이
    r1 = text_of(lib, job.id, 0)
    assert r1.translation == "하룬은 어디 있어?" and FLAG_PARTICLE not in r1.flags
    assert text_of(lib, job.id, 2).translation == "괜찮아"
    # 1쪽만 다시 그렸고, 3쪽은 지난번 출력 그대로 (다 그린 페이지 파일은 지워 두었으므로 출력에서 다시 꺼냄)
    assert (j.output / "1.png").read_bytes() != before["1.png"]
    assert (j.output / "3.png").read_bytes() == before["3.png"]
    assert (j.output / "2.png").read_bytes() == before["2.png"]
    assert lib.stale_count(job.id, j.bible_version) == 0 and not lib.staging_dir(job.id).exists()


def test_wrong_particle_after_the_new_name_is_fixed_or_flagged(env):
    _, _, lib = env
    job = finished(env)
    B.apply_edit(lib, rename(lib, job.work_id, "haruto", "하룬"))
    assert run(lib, FakeProvider({"items": [{"id": 1, "translation": "하룬는 어디 있어?", "memo": ""}]})) == "idle"
    r = text_of(lib, job.id, 0)
    assert r.translation == "하룬은 어디 있어?" and FLAG_PARTICLE not in r.flags  # 꼴이 정해진다: 고친다
    B.apply_edit(lib, rename(lib, job.work_id, "haruto", "하윤"))
    assert run(lib, FakeProvider({"items": [{"id": 1, "translation": "하윤야, 어디 있어?", "memo": ""}]})) == "idle"
    r = text_of(lib, job.id, 0)
    assert r.translation == "하윤야, 어디 있어?" and FLAG_PARTICLE in r.flags  # 하윤아/하윤이야: 정할 수 없다


def test_refused_revision_keeps_the_old_line_flags_it_and_is_not_sent_again(env):
    # 내용 때문에 거절: 옛 번역문을 두고 표시만 한다. 작업 끝에 다시 보내지 않는다 (우회 재시도 안 함)
    from kotonoha.ai import FLAG_REFUSED

    _, _, lib = env
    job = finished(env)
    B.apply_edit(lib, rename(lib, job.work_id, "haruto", "하룬"))
    fake = FakeProvider(Refused("no"))
    assert run(lib, fake) == "idle"
    r1 = text_of(lib, job.id, 0)
    assert r1.translation == "하루토는 어디 있어?" and {FLAG_STALE, FLAG_REFUSED} <= set(r1.flags)
    assert lib.job(job.id).status == DONE and len(fake.requests) == 1


def test_revision_missing_from_the_answer_is_retried_once_at_the_end(env):
    # 응답에서 빠짐(그 자리에서 한 번 더 물어도): 작업 끝에 한 번 더. 그래도 빠지면 옛 번역문을 두고 끝낸다
    _, _, lib = env
    job = finished(env)
    B.apply_edit(lib, rename(lib, job.work_id, "haruto", "하룬"))
    none = {"items": []}
    fake = FakeProvider(none, none, none, none)
    assert run(lib, fake) == "idle"
    r1 = text_of(lib, job.id, 0)
    assert r1.translation == "하루토는 어디 있어?" and FLAG_STALE in r1.flags
    assert lib.job(job.id).status == DONE and len(fake.requests) == 4
    assert "older version of the series bible" in texts(fake.requests[2])


def test_revision_retried_at_the_end_can_succeed(env):
    _, _, lib = env
    job = finished(env)
    B.apply_edit(lib, rename(lib, job.work_id, "haruto", "하룬"))
    none = {"items": []}
    fake = FakeProvider(none, none, {"items": [{"id": 1, "translation": "하룬은 어디 있어?", "memo": ""}]})
    assert run(lib, fake) == "idle"
    r1 = text_of(lib, job.id, 0)
    assert r1.translation == "하룬은 어디 있어?" and FLAG_STALE not in r1.flags
    assert lib.job(job.id).status == DONE and len(fake.requests) == 3


def test_an_edit_that_touches_no_line_does_not_requeue(env):
    _, _, lib = env
    job = finished(env)
    rec = lib.latest_bible(job.work_id, "ko")
    data = B.normalize(rec.data)
    B.character(data, "mayu")["description"] = "고친 설명"
    plan = B.plan_edit(lib, job.work_id, "ko", data, rec.version)
    assert plan.summary()["lines"] == 0
    v = B.apply_edit(lib, plan)
    j = lib.job(job.id)
    assert j.status == DONE and j.bible_version == v and lib.stale_count(job.id, v) == 0
    with pytest.raises(BibleConflict):  # 옛 버전에서 고치기 시작한 것
        B.plan_edit(lib, job.work_id, "ko", data, rec.version)


def test_editing_during_the_pilot_retranslates_then_waits_again(env):
    root, dets, lib = env
    job, _ = enqueue(lib, root, JobSpec(pilot=1))
    run(lib, FakeProvider(ANALYSIS, P1), dets)
    B.apply_edit(lib, rename(lib, lib.job(job.id).work_id, "haruto", "하룬"))
    assert lib.job(job.id).status == QUEUED
    run(lib, FakeProvider({"items": [{"id": 1, "translation": "하룬은 어디 있어?", "memo": ""}]}))
    j = lib.job(job.id)
    assert (j.status, j.pause_reason) == (PAUSED, "pilot") and text_of(lib, job.id, 0).translation == "하룬은 어디 있어?"


def test_next_volume_waits_for_the_pilot_then_continues_the_bible(env, tmp_path):
    root, dets, lib = env
    job, _ = enqueue(lib, root, JobSpec(pilot=1), work_title="남매", volume=1)
    root2, dets2 = make_bundle(tmp_path / "vol2")
    job2, _ = enqueue(lib, root2, JobSpec(pilot=1), work_title="남매", volume=2)
    run(lib, FakeProvider(ANALYSIS, P1), dets)
    assert lib.job(job.id).pause_reason == "pilot"
    assert lib.next_job(0) is None and lib.held_for_pilot(job2.id)  # 2권은 1권 시험 번역 확인을 기다린다

    # 1권을 승인하고 끝낸 뒤 2권: 이어지는 이야기(s1)라 시험 번역 없이 끝까지, 기존 설정집을 이어 쓴다
    lib.approve_pilot(job.id)
    vol2 = {**ANALYSIS, "characters": [{**ANALYSIS["characters"][0], "id": "haru", "name_target": "하루"}]}
    fake = FakeProvider(P3, vol2, P1, P3)
    run(lib, fake, dets2)
    j2 = lib.job(job2.id)
    assert j2.status == DONE and j2.pilot == ""
    assert "Existing series bible" in fake.requests[1]["system"] and '"하루토"' in fake.requests[1]["system"]
    b = B.normalize(lib.bible(j2))
    assert [c["id"] for c in b["characters"]] == ["haruto", "mayu"]  # 같은 원문 이름 → 기존 인물, 표기도 그대로
    assert B.character(b, "haruto")["name_target"] == "하루토"


def test_a_new_story_in_a_later_volume_gets_its_own_pilot(env, tmp_path):
    root, dets, lib = env
    enqueue(lib, root, JobSpec(pilot=0), work_title="단편집", volume=1)
    run(lib, FakeProvider(ANALYSIS, P1, P3), dets)
    root2, dets2 = make_bundle(tmp_path / "vol2")
    job2, _ = enqueue(lib, root2, JobSpec(pilot=1), work_title="단편집", volume=2)
    vol2 = {**ANALYSIS, "stories": [{"id": "s2", "title": "둘째 편", "summary": ""}],
            "segments": [{"story": "s1", "start_page": 1}, {"story": "s2", "start_page": 3}]}
    run(lib, FakeProvider(vol2, P3), dets2)
    j2 = lib.job(job2.id)
    assert (j2.status, j2.pause_reason) == (PAUSED, "pilot")
    pages = lib.job_canvases(job2.id)
    assert [(p.story, p.pilot, p.translated) for p in pages] == [("s1", False, False), ("s1", False, False),
                                                                 ("s2", True, True)]


def test_rerendering_does_not_reshorten_unchanged_lines(tmp_path):
    """다시 그릴 때 넘치는 대사가 그대로면 더 짧은 번역을 다시 받지 않는다 (그 대사가 바뀌지 않게)."""
    from kotonoha.ai import PageInput, RegionInput, RegionResult, Translator
    from kotonoha.canvas import Canvas
    from kotonoha.importing import read_bundle
    from kotonoha.pipeline import FLAG_OVERFLOW, RegionStyle, render_page

    root, dets = make_bundle(tmp_path / "vol")
    canvas = Canvas(read_bundle(root).images[0])
    img = canvas.image()
    page = PageInput(1, img, [RegionInput(1, dets[0][0].box, "bubble_text", "ABCD", 0)])
    long = region(1, translation="가" * 1000)  # 음절마다 끊어도 들어가지 않는다: 반드시 넘친다
    tr = Translator(FakeProvider(), "ja", "ko")  # 부르면 AssertionError
    _, reports = render_page(canvas, img, dets[0], page, {1: RegionResult(**long)}, "ko", FontBook.korean, tr,
                             no_inpaint, styles={1: RegionStyle(pinned=22)})  # 지난번에 22px로 그림
    assert FLAG_OVERFLOW in reports[0].flags and reports[0].translation == long["translation"]


def test_page_translation_fixes_a_wrong_particle_after_a_name(env):
    root, dets, lib = env
    job, _ = enqueue(lib, root, JobSpec(pilot=0))
    p1 = {"regions": [region(1, translation="마유가 하루토을 불렀어", mentions=["haruto"])], "missing_regions": []}
    assert run(lib, FakeProvider(ANALYSIS, p1, P3), dets) == "idle"
    r = text_of(lib, job.id, 0)
    assert r.translation == "마유가 하루토를 불렀어" and FLAG_PARTICLE not in r.flags


def test_a_line_left_untranslated_is_sent_again_once_at_the_end(env):
    # 응답에서 빠진 대사는 그 자리에서 한 번 더 묻고(Translator), 그래도 빠지면 작업 끝에 한 번 더 보낸다
    from kotonoha.ai import FLAG_UNTRANSLATED

    root, dets, lib = env
    job, _ = enqueue(lib, root, JobSpec(pilot=0))
    empty = {"regions": [], "missing_regions": []}
    fake = FakeProvider(ANALYSIS, empty, empty, P3, P1)
    assert run(lib, fake, dets) == "idle"
    r = text_of(lib, job.id, 0)
    assert r.translation == "하루토는 어디 있어?" and FLAG_UNTRANSLATED not in r.flags
    assert lib.job(job.id).status == DONE and len(fake.requests) == 5


def test_a_line_that_fails_again_at_the_end_is_not_sent_a_third_time(env):
    from kotonoha.ai import FLAG_UNTRANSLATED

    root, dets, lib = env
    job, _ = enqueue(lib, root, JobSpec(pilot=0))
    empty = {"regions": [], "missing_regions": []}
    fake = FakeProvider(ANALYSIS, empty, empty, P3, empty, empty)
    assert run(lib, fake, dets) == "idle"
    assert FLAG_UNTRANSLATED in text_of(lib, job.id, 0).flags
    assert lib.job(job.id).status == DONE and len(fake.requests) == 6


def test_a_page_refused_for_its_content_is_not_sent_again_at_the_end(env):
    from kotonoha.ai import FLAG_REFUSED, FLAG_UNTRANSLATED

    root, dets, lib = env
    job, _ = enqueue(lib, root, JobSpec(pilot=0))
    fake = FakeProvider(ANALYSIS, Refused("no"), Refused("no"), P3)  # 페이지, 대사만 다시: 둘 다 거절
    assert run(lib, fake, dets) == "idle"
    assert {FLAG_UNTRANSLATED, FLAG_REFUSED} <= set(text_of(lib, job.id, 0).flags)
    assert lib.job(job.id).status == DONE and len(fake.requests) == 4


def test_revision_retried_at_the_end_also_fixes_the_particle_after_a_name(env):
    _, _, lib = env
    job = finished(env)
    B.apply_edit(lib, rename(lib, job.work_id, "haruto", "하룬"))
    none = {"items": []}
    assert run(lib, FakeProvider(none, none, {"items": [{"id": 1, "translation": "하룬는 어디 있어?", "memo": ""}]})) == "idle"
    r1 = text_of(lib, job.id, 0)
    assert r1.translation == "하룬은 어디 있어?" and FLAG_PARTICLE not in r1.flags


def test_work_analysis_names_the_work_in_other_languages_for_search(env):
    """원문 제목만 있는 작품도 번역 언어·영어 제목으로 찾게: 작품 분석이 정하고, 서재의 제목을 실마리로 받는다."""
    root, dets, lib = env
    job, _ = enqueue(lib, root, JobSpec(pilot=0))
    with lib._tx() as db:
        db.execute("UPDATE work SET author='佐藤秀峰' WHERE id=?", (lib.job(job.id).work_id,))
    names = {"title_target": "블랙잭에게 안부를", "author_target": "사토 슈호",
             "title_english": "Give My Regards to Black Jack", "author_english": ""}
    provider = FakeProvider(ANALYSIS | {"work_names": names}, P1, P3)
    assert run(lib, provider, dets) == "idle"
    assert lib.work_names(lib.job(job.id).work_id) == {"ko": {"title": "블랙잭에게 안부를", "author": "사토 슈호"},
                                                       "en": {"title": "Give My Regards to Black Jack"}}
    title = lib.work(lib.job(job.id).work_id).title
    assert f'lists this work as "{title}" by 佐藤秀峰' in provider.requests[0]["system"]
    assert "work_names" in provider.requests[0]["system"]


def test_translating_into_english_keeps_one_english_name(env):
    root, dets, lib = env
    job, _ = enqueue(lib, root, JobSpec(target="en", pilot=0))
    names = {"title_target": "Give My Regards to Black Jack", "author_target": "",
             "title_english": "Say Hello to Black Jack", "author_english": "Shuho Sato"}
    assert run(lib, FakeProvider(ANALYSIS | {"work_names": names}, P1, P3), dets) == "idle"
    # 번역 언어 칸이 먼저, 빈 칸은 영어 칸으로
    assert lib.work_names(lib.job(job.id).work_id) == {"en": {"title": "Give My Regards to Black Jack",
                                                              "author": "Shuho Sato"}}


def test_a_line_the_user_types_while_the_bible_revision_waits_for_the_ai_is_kept(env):
    """설정집 반영이 AI 답을 기다리는 사이 사람이 그 대사를 직접 고치면, 옛 번역을 고친 AI 답으로 덮지 않는다."""
    from kotonoha import editing as E

    lib = env[2]
    job = finished(env)
    B.apply_edit(lib, rename(lib, job.work_id, "haruto", "하룬"))
    c = lib.job_canvases(job.id)[0].canvas
    (r,) = lib.regions(c.id)

    def user_types_meanwhile():
        E.edit_region(lib, job.id, c.id, r.tag, {"translation": "사람이 고친 대사"})
        return {"items": [{"id": 1, "translation": "하룬은 어디 있어?", "memo": ""}]}

    again = {"items": [{"id": 1, "translation": "사람이 고친 대사", "memo": ""}]}
    fake = FakeProvider(user_types_meanwhile, again)
    assert run(lib, fake) == "idle"
    assert text_of(lib, job.id, 0).translation == "사람이 고친 대사"
    assert "사람이 고친 대사" in texts(fake.requests[1])  # 옛 번역이 아니라 사람이 쓴 것을 새 설정집에 맞춘다
    j = lib.job(job.id)
    assert j.status == DONE and j.exported


def test_a_line_typed_before_and_retyped_during_the_bible_revision_keeps_the_new_text(env):
    """이미 손으로 쓴 대사를 설정집 반영이 AI 답을 기다리는 사이 또 고치면 (사람이 고친 표시·redo는 그대로),
    번역문이 바뀐 것만으로 알아보고 덮지 않는다."""
    from kotonoha import editing as E

    lib = env[2]
    job = finished(env)
    c = lib.job_canvases(job.id)[0].canvas
    (r,) = lib.regions(c.id)
    E.edit_region(lib, job.id, c.id, r.tag, {"translation": "하루토는 어디 있어?!"})
    B.apply_edit(lib, rename(lib, job.work_id, "haruto", "하룬"))

    def user_retypes_meanwhile():
        E.edit_region(lib, job.id, c.id, r.tag, {"translation": "사람이 다시 고친 대사"})
        return {"items": [{"id": 1, "translation": "AI 대사", "memo": ""}]}

    again = {"items": [{"id": 1, "translation": "사람이 다시 고친 대사", "memo": ""}]}
    assert run(lib, FakeProvider(user_retypes_meanwhile, again)) == "idle"
    assert text_of(lib, job.id, 0).translation == "사람이 다시 고친 대사"
