"""M5 완료 기준: 놓친 말풍선을 그려서 추가하면 그 영역만 번역되고 식자된다. 그 밖의 편집 1~3단계.

시험 묶음(tests/fakes.py make_edit_bundle): 1쪽 말풍선 둘(감지는 위 A만), 2쪽 글자 없음, 3쪽 말풍선 하나.
"""

import time

import numpy as np
import pytest
from PIL import Image

from kotonoha import editing as E
from kotonoha.ai import FLAG_SPEAKER
from kotonoha.ai.provider import LimitReached
from kotonoha.jobs import EditWorker, Runner, enqueue
from kotonoha.library import CANCELLED, DONE, FAILED, PAUSED, QUEUED, JobSpec, Library
from kotonoha.typesetting import FontBook

from .fakes import (
    BUBBLE_A,
    BUBBLE_B,
    DRAWN_B,
    EditVision,
    FakeProvider,
    has_image,
    make_edit_bundle,
    no_inpaint,
    region,
    texts,
)

pytestmark = pytest.mark.fonts

BIBLE = {"summary": "s", "characters": [
    {"id": "mayu", "name_source": "まゆ", "name_target": "마유", "aliases": [], "description": "", "visual_cues": ""},
    {"id": "ani", "name_source": "兄", "name_target": "오빠", "aliases": [], "description": "", "visual_cues": ""},
]}
P1 = {"regions": [region(1, translation="오늘은 일찍 들어가고 싶은데")], "missing_regions": [
    {"location_hint": "아래 말풍선", "kind": "dialogue", "source_text": "EFG", "translation": "새 말풍선"}]}
P3 = {"regions": [region(1, translation="괜찮아", speaker="ani", addressee="mayu")], "missing_regions": []}


@pytest.fixture
def done(tmp_path):
    """끝난 작업 하나 (1쪽은 말풍선 A만 번역됨)."""
    root, dets = make_edit_bundle(tmp_path / "vol")
    lib = Library(tmp_path / "lib")
    job, _ = enqueue(lib, root, JobSpec(pilot=0))
    vision = EditVision(dets)
    Runner(lib, FakeProvider(BIBLE, P1, P3), vision=lambda _: vision, fonts=FontBook.for_target, inpaint=no_inpaint,
           sleep=lambda s: None).run()
    assert lib.job(job.id).status == DONE
    yield lib, lib.job(job.id), root
    lib.close()


def editor(lib, *responses, can_run=True):
    vision = EditVision()
    fake = FakeProvider(*responses)
    runner = Runner(lib, fake, vision=lambda _: vision, fonts=FontBook.for_target, inpaint=no_inpaint, sleep=lambda s: None)
    return EditWorker(runner, can_run=lambda: can_run), fake, vision


def page(lib, job, i):
    return lib.job_canvases(job.id)[i].canvas


def output(job) -> dict[str, np.ndarray]:
    return {p.name: np.array(Image.open(p).convert("RGB")) for p in sorted(job.output.iterdir())}


def line(lib, job, canvas, tag):
    r = next(r for r in lib.regions(canvas.id) if r.tag == tag)
    return lib.translation(job.id, r.id)


def changed_box(a: np.ndarray, b: np.ndarray):
    ys, xs = np.nonzero(np.any(a != b, axis=2))
    return (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1) if len(ys) else None


def inside(box, outer) -> bool:
    return box[0] >= outer[0] and box[1] >= outer[1] and box[2] <= outer[2] and box[3] <= outer[3]


def test_drawing_a_missed_bubble_translates_and_typesets_only_that_region(done):
    lib, job, root = done
    c1 = page(lib, job, 0)
    before = output(job)
    a_before = line(lib, job, c1, 1)

    tag = E.add_region(lib, job.id, c1.id, DRAWN_B)
    assert tag == 2
    w, fake, vision = editor(lib, {"regions": [region(2, translation="이것도 번역해 줘", speaker="ani")],
                                   "missing_regions": []})
    w.drain(job.id)

    # 그 영역만: 호출 하나, 이미지와 함께 2번만 묻고, 같은 페이지의 다른 대사를 흐름으로 보낸다
    assert vision.reads == [DRAWN_B]
    (req,) = fake.requests
    assert has_image(req)
    assert "Answer only for these region ids: [2]" in texts(req)
    assert "#1 mayu: src1 → 오늘은 일찍 들어가고 싶은데" in texts(req)
    b = line(lib, job, c1, 2)
    assert b.result.translation == "이것도 번역해 줘" and b.treatment == "replace" and b.font_size > 0
    assert b.result.source_text == "src2"
    a = line(lib, job, c1, 1)
    assert (a.result.translation, a.font_size) == (a_before.result.translation, a_before.font_size)
    assert lib.missing_regions(job.id, c1.id) == []  # 놓친 글자 안내가 풀렸다

    # 끝난 작업은 그대로 끝남, 다시 내보냄. 바뀐 픽셀은 말풍선 B 안에만, 다른 쪽은 그대로
    j = lib.job(job.id)
    assert j.status == DONE and j.exported
    after = output(j)
    assert after["2.png"].tobytes() == before["2.png"].tobytes()
    assert after["3.png"].tobytes() == before["3.png"].tobytes()
    assert inside(changed_box(before["1.png"], after["1.png"]), BUBBLE_B)
    src = np.array(Image.open(root / "1.png").convert("RGB"))
    ink = src[560:620, 240:360].max(axis=2) < 100  # 원문 EFG 글자 픽셀
    assert ink.any() and (after["1.png"][560:620, 240:360][ink] != src[560:620, 240:360][ink]).any()


def test_editing_the_text_redraws_without_ai_or_cleaning_again(done, monkeypatch):
    lib, job, _ = done
    c1 = page(lib, job, 0)
    before = output(job)
    import kotonoha.pipeline as P

    monkeypatch.setattr(P, "clean", lambda *a, **k: (_ for _ in ()).throw(AssertionError("cleaned again")))
    E.edit_region(lib, job.id, c1.id, 1, {"translation": " 고친  번역\n두 줄로 "})
    w, _, _ = editor(lib)  # 부르면 AssertionError
    w.drain(job.id)
    t = line(lib, job, c1, 1)
    assert t.result.translation == "고친 번역\n두 줄로" and t.edit["text"] is True and t.font_size > 0
    after = output(lib.job(job.id))
    assert inside(changed_box(before["1.png"], after["1.png"]), BUBBLE_A)


def test_layout_edits_size_box_and_reset(done):
    lib, job, _ = done
    c1 = page(lib, job, 0)
    auto = line(lib, job, c1, 1).font_size
    fixed = 30 if auto != 30 else 26
    w, _, _ = editor(lib)
    E.edit_region(lib, job.id, c1.id, 1, {"size": fixed, "box": [100, 60, 500, 340]})
    w.drain(job.id)
    t = line(lib, job, c1, 1)
    assert t.font_size == fixed and t.edit["size"] == fixed and t.edit["box"] == [100.0, 60.0, 500.0, 340.0]
    assert inside(t.text_bbox, (100, 60, 500, 340))
    E.edit_region(lib, job.id, c1.id, 1, {"reset_layout": True})
    w.drain(job.id)
    t = line(lib, job, c1, 1)
    assert "size" not in t.edit and "box" not in t.edit and t.font_size == auto


def test_ignore_puts_the_original_back_and_auto_brings_the_translation_back(done, tmp_path):
    lib, job, root = done
    c1 = page(lib, job, 0)
    w, _, _ = editor(lib)
    src = np.array(Image.open(root / "1.png").convert("RGB"))
    E.edit_region(lib, job.id, c1.id, 1, {"treatment": "ignore"})
    w.drain(job.id)
    assert output(lib.job(job.id))["1.png"].tobytes() == src.tobytes()
    E.edit_region(lib, job.id, c1.id, 1, {"treatment": ""})
    w.drain(job.id)
    assert inside(changed_box(src, output(lib.job(job.id))["1.png"]), BUBBLE_A)


def test_changing_the_speaker_retranslates_that_line_without_the_image(done):
    lib, job, _ = done
    c1 = page(lib, job, 0)
    E.edit_region(lib, job.id, c1.id, 1, {"speaker": "ani", "addressee": "mayu"})
    w, fake, _ = editor(lib, {"items": [{"id": 1, "translation": "오늘은 일찍 들어가고 싶다", "memo": ""}]})
    w.drain(job.id)
    (req,) = fake.requests
    assert not has_image(req)
    assert "the speaker was corrected to 오빠" in texts(req) and "as if 마유 said it" in texts(req)
    t = line(lib, job, c1, 1)
    assert (t.result.speaker, t.result.translation, t.redo) == ("ani", "오늘은 일찍 들어가고 싶다", {})
    assert FLAG_SPEAKER not in t.result.flags and t.edit["speaker"] is True


def test_retranslate_keeps_the_people_and_layout_chosen_by_hand(done):
    lib, job, _ = done
    c1 = page(lib, job, 0)
    E.edit_region(lib, job.id, c1.id, 1, {"speaker": "ani", "translation": "직접 씀", "size": 28})
    E.edit_region(lib, job.id, c1.id, 1, {"retranslate": True})
    w, fake, _ = editor(lib, {"regions": [region(1, translation="다시 받은 번역", speaker="mayu")],
                              "missing_regions": []})
    w.drain(job.id)
    assert "Answer only for these region ids: [1]" in texts(fake.requests[0])
    t = line(lib, job, c1, 1)
    assert (t.result.translation, t.result.speaker, t.edit.get("size"), t.font_size) == ("다시 받은 번역", "ani", 28, 28)
    assert "text" not in t.edit


def test_removing_a_region_restores_the_original_page(done):
    lib, job, root = done
    c1 = page(lib, job, 0)
    E.remove_region(lib, job.id, c1.id, 1)
    w, _, _ = editor(lib)
    w.drain(job.id)
    assert [r.tag for r in lib.regions(c1.id)] == []
    assert (job.output / "1.png").read_bytes() == (root / "1.png").read_bytes()  # 원본 그대로 복사
    assert E.add_region(lib, job.id, c1.id, DRAWN_B) == 2  # 지운 번호는 다시 쓰지 않는다


def test_merging_two_regions_translates_only_the_merged_one(done):
    lib, job, _ = done
    c1 = page(lib, job, 0)
    E.add_region(lib, job.id, c1.id, DRAWN_B)
    w, fake, _ = editor(lib, {"regions": [region(2)], "missing_regions": []},
                        {"regions": [region(3, translation="합친 번역")], "missing_regions": []})
    w.drain(job.id)
    assert E.merge_regions(lib, job.id, c1.id, [2, 1]) == 3
    w.drain(job.id)
    assert "Answer only for these region ids: [3]" in texts(fake.requests[1])
    (r,) = lib.regions(c1.id)
    assert r.tag == 3 and r.ocr_text == "ABCDEFG" and r.bubble_box == (60.0, 40.0, 540.0, 710.0)
    assert line(lib, job, c1, 3).result.translation == "합친 번역"


def test_mask_brush_erases_outside_regions_and_keeps_what_you_protect(done):
    lib, job, root = done
    c1 = page(lib, job, 0)
    w, _, _ = editor(lib)
    src = np.array(Image.open(root / "1.png").convert("RGB"))
    # 아래 말풍선 B의 글자(영역 없음)를 지울 곳으로 칠한다
    E.paint(lib, job.id, c1.id, [{"mode": "erase", "r": 22, "points": [[240, 590], [360, 590]]}])
    w.drain(job.id)
    out = output(lib.job(job.id))["1.png"]
    ink = src[575:605, 250:350].max(axis=2) < 100
    assert ink.any() and (out[575:605, 250:350][ink] > 200).all()  # 흰 바탕으로 메움
    changed = np.any(out != src, axis=2)
    allowed = np.zeros_like(changed)
    allowed[40:360, 60:540] = True  # 말풍선 A (번역문)
    allowed[590 - 23 : 590 + 24, 240 - 23 : 360 + 24] = True  # 칠한 곳
    assert not (changed & ~allowed).any()

    # 남길 곳으로 칠하면 그 픽셀은 지우지 않는다 (A 글자의 왼쪽 절반)
    a = lib.regions(c1.id)[0].box
    E.paint(lib, job.id, c1.id, [{"mode": "keep", "r": 30, "points": [[a[0] + 10, (a[1] + a[3]) / 2]]}])
    E.edit_region(lib, job.id, c1.id, 1, {"treatment": "ignore"})  # 번역문이 덮지 않게
    E.edit_region(lib, job.id, c1.id, 1, {"treatment": "replace", "box": [400, 280, 530, 350]})
    w.drain(job.id)
    out = output(lib.job(job.id))["1.png"]
    x, y = int(a[0]) + 10, int((a[1] + a[3]) / 2)
    keep = (src[y - 20 : y + 20, x - 20 : x + 20].max(axis=2) < 100)
    assert keep.any() and (out[y - 20 : y + 20, x - 20 : x + 20][keep] == src[y - 20 : y + 20, x - 20 : x + 20][keep]).all()

    E.clear_brush(lib, job.id, c1.id)
    assert lib.brush(c1.id) is None


def test_brush_clear_mode_erases_marks_and_empty_brush_is_dropped():
    from kotonoha.cleaning import ERASE, paint

    b = paint(None, [{"mode": "erase", "r": 3, "points": [[10, 10], [20, 10]]}], (100, 100))
    assert b is not None and (b.mask == ERASE).sum() > 0 and (b.x, b.y) == (7, 7)
    assert paint(b, [{"mode": "clear", "r": 10, "points": [[15, 10]]}], (100, 100)) is None


def test_edits_wait_in_the_queue_when_they_cannot_run_here(done):
    """한도에 걸리거나 다른 실행기가 돌면 끝난 작업을 대기열로 돌려, 실행기가 마저 한다."""
    lib, job, _ = done
    c1 = page(lib, job, 0)
    E.add_region(lib, job.id, c1.id, DRAWN_B)
    w, _, _ = editor(lib, LimitReached("limit", None))
    w.drain(job.id)
    assert lib.job(job.id).status == QUEUED
    vision = EditVision()
    fake = FakeProvider({"regions": [region(2)], "missing_regions": []})
    Runner(lib, fake, vision=lambda _: vision, fonts=FontBook.for_target, inpaint=no_inpaint, sleep=lambda s: None).run()
    j = lib.job(job.id)
    assert j.status == DONE and j.exported and line(lib, job, c1, 2).font_size > 0

    E.edit_region(lib, job.id, c1.id, 2, {"translation": "다른 실행기가 돎"})
    w2, _, _ = editor(lib, can_run=False)
    w2.poke(job.id)
    assert lib.job(job.id).status == QUEUED


def test_edit_validation(done):
    lib, job, _ = done
    c1 = page(lib, job, 0)
    with pytest.raises(E.EditError):
        E.edit_region(lib, job.id, c1.id, 99, {"translation": "x"})
    with pytest.raises(E.EditError):
        E.edit_region(lib, job.id, c1.id, 1, {"treatment": "burn"})
    with pytest.raises(E.EditError):
        E.add_region(lib, job.id, c1.id, [10, 10, 12, 12])
    with pytest.raises(E.EditError):
        E.merge_regions(lib, job.id, c1.id, [1])
    with pytest.raises(E.EditError):
        E.paint(lib, job.id, c1.id, [{"mode": "spray", "r": 3, "points": [[1, 1]]}])
    lib.reopen(job.id)
    lib.cancel(job.id)  # 한 번 끝난 작업은 취소해도 결과를 버리지 않고 완료로 돌아온다
    assert lib.job(job.id).status == DONE
    lib._set(job.id, (DONE,), status=CANCELLED)  # 처음부터 취소된 작업 (끝난 적 없음)과 같게
    with pytest.raises(E.EditError):
        E.edit_region(lib, job.id, c1.id, 1, {"translation": "x"})


def test_reviewed_hides_flags_until_the_text_changes(done):
    lib, job, _ = done
    c3 = page(lib, job, 2)
    E.edit_region(lib, job.id, c3.id, 1, {"translation": "가" * 1000})  # 음절마다 끊어도 넘친다
    w, _, _ = editor(lib)
    w.drain(job.id)
    assert "overflow" in line(lib, job, c3, 1).result.flags
    E.edit_region(lib, job.id, c3.id, 1, {"reviewed": True, "size": 20})
    w.drain(job.id)
    assert line(lib, job, c3, 1).result.flags == []  # 확인한 뒤 다시 그려도 넘침 표시를 붙이지 않는다
    E.edit_region(lib, job.id, c3.id, 1, {"translation": "나" * 1000})
    w.drain(job.id)
    assert "overflow" in line(lib, job, c3, 1).result.flags


@pytest.mark.parametrize("op", ["remove", "add", "merge", "paint", "clear"])
def test_region_edits_redraw_every_target_language_of_the_volume(done, tmp_path, op):
    """영역·붓은 권에 속한다: 한국어 작업에서 고치면 같은 권의 영어 작업도 그 페이지를 다시 그리고 다시 내보낸다.
    다른 권의 작업과 취소한 작업은 건드리지 않는다."""
    lib, job, _ = done
    c1 = page(lib, job, 0)
    if op == "merge":
        E.add_region(lib, job.id, c1.id, DRAWN_B)
        editor(lib, {"regions": [region(2)], "missing_regions": []})[0].drain(job.id)  # 그린 영역을 읽어 둔다
    en = lib.create_job(job.bundle_id, JobSpec(target="en", pilot=0), tmp_path / "vol [en]")
    gone = lib.create_job(job.bundle_id, JobSpec(target="ja", pilot=0), tmp_path / "vol [ja]")
    lib.cancel(gone.id)
    other_root, _ = make_edit_bundle(tmp_path / "other")
    other, _ = enqueue(lib, other_root, JobSpec(pilot=0))
    for j in (en, other):
        lib.claim(j.id)
        lib.finish(j.id)
    lib._update("UPDATE job SET exported_at=1")
    assert E.sharing_jobs(lib, job.id) == [en.id]
    {"remove": lambda: E.remove_region(lib, job.id, c1.id, 1),
     "add": lambda: E.add_region(lib, job.id, c1.id, DRAWN_B),
     "merge": lambda: E.merge_regions(lib, job.id, c1.id, [1, 2]),
     "paint": lambda: E.paint(lib, job.id, c1.id, [{"mode": "erase", "r": 5, "points": [[100, 100]]}]),
     "clear": lambda: E.clear_brush(lib, job.id, c1.id)}[op]()
    assert lib.unexported_done() == sorted([job.id, en.id])


def test_edits_left_unexported_when_the_app_quit_are_exported_at_the_next_start(done):
    lib, job, _ = done
    lib._update("UPDATE job SET exported_at=NULL WHERE id=?", (job.id,))
    w, _, _ = editor(lib)
    poked = []
    w.poke = lambda job_id, requeue=True: poked.append((job_id, requeue))
    w.start()
    w.stop()
    assert poked == [(job.id, False)]  # 밀린 내보내기만: 지금 못 하면 대기열로 돌리지 않는다


def test_a_finished_job_settled_by_the_runner_is_exported(done):
    """고치기를 그만둬 실행기가 '완료'로 돌린 작업: 고친 것이 남아 있으면 마저 내보낸다."""
    from kotonoha.jobs import JobEvent

    lib, job, _ = done
    w, _, _ = editor(lib)
    poked = []
    w.poke = lambda job_id, requeue=True: poked.append((job_id, requeue))
    w.start()
    lib._update("UPDATE job SET exported_at=NULL WHERE id=?", (job.id,))
    w.runner.events.publish(JobEvent(job.id, "status", DONE))
    w.stop()
    assert poked[-1:] == [(job.id, False)]


def test_stopping_a_revision_does_not_come_back_when_the_app_cannot_run_it_now(done):
    """로그인이 풀려 실행기가 멈춘 동안 '고치기 그만두기'를 눌러도, 그만둔 다시 번역이 대기열로 돌아오지 않는다."""
    lib, job, _ = done
    other, _ = enqueue(lib, make_edit_bundle(lib.root.parent / "other")[0], JobSpec(pilot=0))
    vision = EditVision(make_edit_bundle(lib.root.parent / "other2")[1])
    Runner(lib, FakeProvider(BIBLE, P1, P3), vision=lambda _: vision, fonts=FontBook.for_target, inpaint=no_inpaint,
           sleep=lambda s: None).run()
    lib._update("UPDATE translation SET bible_version=0")  # 두 작업 다 옛 설정집으로 번역한 대사
    stale_other = lib.stale_count(other.id, lib.job(other.id).bible_version)
    assert stale_other > 0
    lib.reopen(job.id)
    lib._update("UPDATE job SET exported_at=NULL WHERE id=?", (job.id,))
    assert lib.stale_count(job.id, lib.job(job.id).bible_version) > 0
    assert lib.cancel(job.id) and lib.job(job.id).status == DONE
    assert lib.stale_count(job.id, lib.job(job.id).bible_version) == 0  # 지금 번역을 새 설정집 것으로 친다
    assert lib.stale_count(other.id, lib.job(other.id).bible_version) == stale_other  # 다른 작업은 그대로
    w, _, _ = editor(lib, can_run=False)
    w.poke(job.id, requeue=False)
    assert lib.job(job.id).status == DONE


def test_only_finished_unexported_jobs_are_left_to_export(done, tmp_path):
    lib, job, _ = done
    failed, _ = enqueue(lib, make_edit_bundle(tmp_path / "f")[0], JobSpec(pilot=0))
    lib.claim(failed.id)
    lib.fail(failed.id, "x")
    assert lib.unexported_done() == []  # 끝나서 내보낸 작업, 실패한 작업은 빼고
    lib._update("UPDATE job SET exported_at=NULL WHERE id=?", (job.id,))
    assert lib.unexported_done() == [job.id]


def test_the_editor_only_exports_jobs_the_runner_finished(done):
    from kotonoha.jobs import JobEvent

    lib, job, _ = done
    w, _, _ = editor(lib)
    poked = []
    w.poke = lambda job_id, requeue=True: poked.append(job_id)
    w.start()
    lib._update("UPDATE job SET exported_at=NULL WHERE id=?", (job.id,))
    poked.clear()
    w.runner.events.publish(JobEvent(job.id, "status", PAUSED))
    lib._update("UPDATE job SET exported_at=1 WHERE id=?", (job.id,))
    w.runner.events.publish(JobEvent(job.id, "status", DONE))  # 이미 내보냈으면 할 일 없음
    w.stop()
    assert poked == []


def test_stopping_a_revision_while_it_runs_settles_to_done_when_the_runner_stops(done):
    """고치는 중에 '고치기 그만두기': 실행기는 그 단계를 마치고 멈추며, 작업은 결과 그대로 완료로 돌아간다."""
    from types import SimpleNamespace

    lib, job, _ = done
    w, _, _ = editor(lib)
    lib.reopen(job.id)
    lib.claim(job.id)

    class Pipe:
        def next_step(self):
            return SimpleNamespace(stage="revise", index=1, total=1, label="", run=lambda: lib.cancel(job.id))

    w.runner.pipeline = lambda job_id, note: Pipe()
    w.runner._run_job(job.id)
    k = lib.job(job.id)
    assert (k.status, k.pause_reason) == (DONE, "")


def test_an_unexpected_job_error_goes_to_the_local_error_log(done, capsys):
    from types import SimpleNamespace

    lib, job, _ = done
    w, _, _ = editor(lib)
    lib.reopen(job.id)
    lib.claim(job.id)

    def boom():
        raise RuntimeError("deep inside")

    w.runner.pipeline = lambda job_id, note: SimpleNamespace(
        next_step=lambda: SimpleNamespace(stage="x", index=1, total=1, label="", run=boom))
    w.runner._run_job(job.id)
    assert lib.job(job.id).status == FAILED and "Traceback" in capsys.readouterr().err  # 오류 기록(stderr → kotonoha.log)


def test_stopping_a_revision_over_the_limit_does_not_bounce_back_into_the_queue(done):
    """한도에 걸려 고치러 대기열에 든 작업을 '그만두기': 편집 일꾼이 남은 일에서 또 한도에 걸려도 대기열로 돌리지 않는다."""
    from kotonoha.ai.provider import LimitReached

    lib, job, _ = done
    w, _, _ = editor(lib, LimitReached("limit", None))
    c1 = page(lib, job, 0)
    E.add_region(lib, job.id, c1.id, DRAWN_B)  # 아직 읽지 않은 영역: 편집 일꾼의 남은 일
    lib.reopen(job.id)
    assert lib.cancel(job.id) and lib.job(job.id).status == DONE
    w.start()  # 앱과 같은 내보내기 지연: 첫 일은 '바쁜' 단계(다시 그리기만)에서 한다
    w.poke(job.id, requeue=False)
    deadline = time.monotonic() + 5
    while job.id in w._todo and time.monotonic() < deadline:
        time.sleep(0.02)
    time.sleep(0.2)
    w.stop()
    assert lib.job(job.id).status == DONE


@pytest.mark.parametrize("second", [{"translation": "둘째 고침"}, {"reviewed": True}])
def test_an_edit_made_while_the_page_is_being_redrawn_is_not_overwritten(done, second):
    """고치고 바로 또 고치는 것은 흔하다. 첫 고침을 그리는 사이에 고친 것은 그 그림이 끝날 때 옛 것으로 덮이지 않는다."""
    lib, job, _ = done
    c1 = page(lib, job, 0)
    w, _, _ = editor(lib)
    E.edit_region(lib, job.id, c1.id, 1, {"translation": "첫째 고침"})
    real = lib.save_render
    calls = []

    def slow_render(*a, **k):
        if not calls:  # 첫 그림이 끝나기 직전에 사람이 또 고친다
            E.edit_region(lib, job.id, c1.id, 1, second)
        calls.append(1)
        return real(*a, **k)

    lib.save_render = slow_render
    w.drain(job.id)
    lib.save_render = real
    r = line(lib, job, c1, 1)
    want = second.get("translation", "첫째 고침")
    assert r.result.translation == want and len(calls) >= 2  # 버리고 다시 그렸다
    assert lib.job_canvases(job.id)[0].rendered and lib.job(job.id).exported
    if "reviewed" in second:
        assert r.edit.get("reviewed") == "첫째 고침"


def test_deleting_a_work_right_after_an_edit_does_not_stop_the_editor(done, tmp_path):
    """고친 직후(내보내기를 기다리는 사이) 그 작품을 지워도, 편집 일꾼은 다른 작품의 고친 것을 계속 그린다."""
    lib, job, _ = done
    other, _ = enqueue(lib, make_edit_bundle(tmp_path / "other")[0], JobSpec(pilot=0))
    vision = EditVision(make_edit_bundle(tmp_path / "other2")[1])
    Runner(lib, FakeProvider(BIBLE, P1, P3), vision=lambda _: vision, fonts=FontBook.for_target, inpaint=no_inpaint,
           sleep=lambda s: None).run()
    w, _, _ = editor(lib)
    w.delay = 0.3
    w.start()
    E.edit_region(lib, job.id, page(lib, job, 0).id, 1, {"translation": "고침"})
    w.poke(job.id)
    lib.delete_work(job.work_id, keep_bible=False)
    time.sleep(0.6)
    assert w._thread.is_alive()
    c = page(lib, other, 0)
    E.edit_region(lib, other.id, c.id, 1, {"translation": "다른 작품 고침"})
    w.poke(other.id)
    deadline = time.monotonic() + 5
    while not lib.job(other.id).exported and time.monotonic() < deadline:
        time.sleep(0.05)
    w.stop()
    assert lib.job(other.id).exported


def test_a_user_edit_turns_a_pending_export_only_poke_into_a_real_one(done):
    lib, job, _ = done
    w, _, _ = editor(lib)
    w.poke(job.id, requeue=False)
    assert job.id in w._export_only
    w.poke(job.id)  # 그사이 사람이 고쳤다: 못 하면 대기열로 넘긴다
    assert job.id not in w._export_only
    w.poke(job.id, requeue=False)  # 이미 사람이 고친 일이 기다리는 중이면 그대로
    assert job.id not in w._export_only


def test_an_edit_made_while_exporting_is_exported_too(done, monkeypatch):
    """내보내는 사이(큰 PDF·zip은 몇 초) 고친 것도 결국 내보낸다: '내보냄'으로 표시해 놓고 빠뜨리지 않는다."""
    import kotonoha.pipeline as P

    lib, job, _ = done
    c1 = page(lib, job, 0)
    w, _, _ = editor(lib)
    E.edit_region(lib, job.id, c1.id, 1, {"translation": "첫째 고침"})
    real = P.export
    calls = []

    def slow_export(*a, **k):
        if not calls:
            E.edit_region(lib, job.id, c1.id, 1, {"translation": "내보내는 중에 고침"})
        calls.append(1)
        return real(*a, **k)

    monkeypatch.setattr(P, "export", slow_export)
    w.drain(job.id)
    assert len(calls) == 2 and lib.job(job.id).exported  # 다시 그리고 또 내보냈다
    assert line(lib, job, c1, 1).result.translation == "내보내는 중에 고침"


def test_a_user_edit_made_while_a_drawn_region_is_translated_is_kept(done):
    lib, job, _ = done
    c1 = page(lib, job, 0)
    lib.update_line(job.id, next(r for r in lib.regions(c1.id) if r.tag == 1).id, redo={"kind": "translate"})
    r1 = next(r for r in lib.regions(c1.id) if r.tag == 1)
    lib.dirty(job.id, c1.id)

    def user_types_meanwhile():  # '다시 번역'을 기다리는 사이 사람이 직접 쓴다
        E.edit_region(lib, job.id, c1.id, 1, {"translation": "사람이 먼저 쓴 번역"})
        return {"regions": [region(1, translation="AI 번역")], "missing_regions": []}

    w, _, _ = editor(lib, user_types_meanwhile)
    w.drain(job.id)
    assert lib.translation(job.id, r1.id).result.translation == "사람이 먼저 쓴 번역"


def test_an_edit_landing_while_the_page_is_drawn_discards_that_drawing(done):
    """실제 경쟁: 그리기가 번역을 읽은 뒤(지우기·식자에 몇 초) 사람이 고친다. 읽기 전 edit_v로 그 그림을 버린다."""
    lib, job, _ = done
    c1 = page(lib, job, 0)
    w, _, _ = editor(lib)
    E.edit_region(lib, job.id, c1.id, 1, {"translation": "첫째 고침"})
    real = lib.translations
    armed = []

    def translations(job_id, canvas_id):
        out = real(job_id, canvas_id)
        if not armed and canvas_id == c1.id:
            armed.append(1)
            E.edit_region(lib, job.id, c1.id, 1, {"translation": "둘째 고침"})
        return out

    lib.translations = translations
    w.drain(job.id)
    lib.translations = real
    assert line(lib, job, c1, 1).result.translation == "둘째 고침" and lib.job_canvases(job.id)[0].rendered


def test_a_region_removed_while_the_page_is_drawn_stays_removed_in_the_output(done):
    lib, job, _ = done
    c1 = page(lib, job, 0)
    w, _, _ = editor(lib)
    lib.dirty(job.id, c1.id)
    real = lib.save_render
    calls = []

    def save_render(*a, **k):
        if not calls:
            E.remove_region(lib, job.id, c1.id, 1)  # 영역·붓은 dirty만 부른다
        calls.append(1)
        return real(*a, **k)

    lib.save_render = save_render
    w.drain(job.id)
    lib.save_render = real
    assert len(calls) >= 2 and lib.job_canvases(job.id)[0].rendered


def test_an_edit_landing_just_before_the_export_starts_is_exported(done):
    """내보내기로 정한 직후·읽기 직전에 고친 것: 옛 그림을 내보내고 '내보냄'으로 두지 않는다."""
    import kotonoha.pipeline as P

    lib, job, _ = done
    c1 = page(lib, job, 0)
    w, _, _ = editor(lib)
    E.edit_region(lib, job.id, c1.id, 1, {"translation": "첫째 고침"})
    real_edits, real_export = lib.edits, P.export
    calls, once = [], []

    def edits(job_id):
        if not once:  # 내보내기 단계가 처음 시작될 때 한 번
            once.append(1)
            E.edit_region(lib, job.id, c1.id, 1, {"translation": "둘째 고침"})
        return real_edits(job_id)

    def export(*a, **k):
        calls.append(lib.job_canvases(job.id)[0].rendered)  # 내보낼 때 고친 페이지를 이미 다시 그렸나
        return real_export(*a, **k)

    lib.edits = edits
    P.export = export
    try:
        w.drain(job.id)
    finally:
        lib.edits, P.export = real_edits, real_export
    assert calls and lib.job(job.id).exported and lib.job_canvases(job.id)[0].rendered
    assert line(lib, job, c1, 1).result.translation == "둘째 고침"
    assert calls == [True]  # 옛 그림은 내보내지 않고, 다시 그린 뒤 한 번만 내보냈다


def test_a_line_typed_while_its_speaker_fix_is_retranslated_is_kept(done):
    """화자를 고쳐 다시 번역하는 사이 사람이 그 대사를 직접 쓰면, AI 답으로 덮지 않는다."""
    lib, job, _ = done
    c1 = page(lib, job, 0)
    E.edit_region(lib, job.id, c1.id, 1, {"speaker": "ani", "addressee": "mayu"})

    def user_types_meanwhile():
        E.edit_region(lib, job.id, c1.id, 1, {"translation": "사람이 쓴 대사"})
        return {"items": [{"id": 1, "translation": "AI 대사", "memo": ""}]}

    w, fake, _ = editor(lib, user_types_meanwhile)
    w.drain(job.id)
    t = line(lib, job, c1, 1)
    assert (t.result.speaker, t.result.translation, t.redo) == ("ani", "사람이 쓴 대사", {})
    assert len(fake.requests) == 1


def test_a_second_speaker_fix_during_the_retranslation_is_retranslated_again(done):
    """다시 번역하는 사이 화자를 또 고치면, 옛 화자 말투의 답을 쓰고 끝내지 않고 새 화자로 한 번 더 번역한다."""
    lib, job, _ = done
    c1 = page(lib, job, 0)
    E.edit_region(lib, job.id, c1.id, 1, {"speaker": "ani", "addressee": "mayu"})

    def user_changes_speaker_again():
        E.edit_region(lib, job.id, c1.id, 1, {"speaker": "mayu", "addressee": "ani"})
        return {"items": [{"id": 1, "translation": "오빠 말투", "memo": ""}]}

    second = {"items": [{"id": 1, "translation": "마유 말투", "memo": ""}]}
    w, fake, _ = editor(lib, user_changes_speaker_again, second)
    w.drain(job.id)
    t = line(lib, job, c1, 1)
    assert (t.result.speaker, t.result.translation, t.redo) == ("mayu", "마유 말투", {})
    assert len(fake.requests) == 2 and "as if 오빠 said it" in texts(fake.requests[1])


def test_a_page_redrawn_earlier_survives_an_export_that_is_put_off(done):
    """고친 페이지를 먼저 그려 둔 뒤, 내보내기 직전에 다른 페이지를 고쳐 내보내기를 미뤄도 먼저 그린 것을 버리지 않는다."""
    lib, job, _ = done
    c1, c3 = page(lib, job, 0), page(lib, job, 2)
    before = output(lib.job(job.id))["1.png"]
    w, _, _ = editor(lib)
    E.edit_region(lib, job.id, c1.id, 1, {"translation": "첫 페이지 고침"})
    w._work(job.id, export=False)  # 편집하는 동안: 다시 그리기만
    real, once = lib.edits, []

    def edits(job_id):
        if not once:  # 내보내기로 정한 직후 다른 페이지를 고친다
            once.append(1)
            E.edit_region(lib, job.id, c3.id, 1, {"translation": "셋째 페이지 고침"})
        return real(job_id)

    lib.edits = edits
    try:
        w.drain(job.id)
    finally:
        lib.edits = real
    j = lib.job(job.id)
    assert j.exported and not np.array_equal(output(j)["1.png"], before)  # 첫 페이지 고친 것이 파일에 있다
    assert not lib.staging_dir(job.id).exists()  # 실제로 내보낸 뒤에는 그려 둔 페이지를 치운다
