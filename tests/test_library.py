"""작품 저장소: 스키마, 대기열 규칙, 상태 바꾸기, 실행기 잠금, 감지 결과 저장."""

import os
import re
import time

import numpy as np
import pytest

from kotonoha.ai import ModelChoice
from kotonoha.library import (
    CANCELLED,
    DONE,
    PAUSED,
    QUEUED,
    RUNNING,
    SCHEMA_VERSION,
    WAITING,
    JobSpec,
    Library,
    NotKept,
    RunnerBusy,
    WorkBusy,
)
from kotonoha.vision import DetectedRegion, GlyphMask

from .fakes import make_bundle


@pytest.fixture
def lib(tmp_path):
    lib = Library(tmp_path / "lib")
    yield lib
    lib.close()


def job_for(lib, tmp_path, name, work=None, volume=None, spec=None):
    root, _ = make_bundle(tmp_path / name)
    b = lib.add_bundle(root, work_title=work, volume=volume)
    return lib.create_job(b.id, spec or JobSpec(), tmp_path / f"{name} [ko]")


def test_schema_is_created_once_and_reopens(tmp_path):
    a = Library(tmp_path / "lib")
    root, _ = make_bundle(tmp_path / "vol")
    b = a.add_bundle(root)
    a.close()
    again = Library(tmp_path / "lib")
    assert again._one("PRAGMA user_version")[0] == SCHEMA_VERSION
    assert again.add_bundle(root).id == b.id  # 같은 경로 → 같은 묶음
    assert [str(c.rel_path) for c in again.canvases(b.id)] == ["1.png", "2.png", "3.png"]
    assert again.work(b.work_id).title == "vol"
    again.close()


def test_queue_runs_one_work_in_volume_order(lib, tmp_path):
    a2 = job_for(lib, tmp_path, "a2", work="A", volume=2)
    b1 = job_for(lib, tmp_path, "b1", work="B", volume=1)
    a1 = job_for(lib, tmp_path, "a1", work="A", volume=1)
    order = []
    while nxt := lib.next_job(0):
        order.append(nxt[1].id)
        lib.claim(nxt[1].id)
        lib.finish(nxt[1].id)
    assert order == [a1.id, a2.id, b1.id]  # 먼저 넣은 작품 A를 권수 순서로, 그다음 B


def test_job_waiting_for_limit_blocks_the_queue_until_reset(lib, tmp_path):
    first = job_for(lib, tmp_path, "x")
    job_for(lib, tmp_path, "y")
    lib.claim(first.id)
    lib.wait(first.id, 500.0, "limit")
    assert lib.next_job(100.0) == ("wait", lib.job(first.id))  # 같은 회사(Claude)를 쓰는 작업은 시작하지 않는다
    what, job = lib.next_job(500.0)
    assert (what, job.id) == ("run", first.id) and lib.claim(first.id)


def test_a_limit_on_one_company_does_not_hold_up_the_other(lib, tmp_path):
    """한도는 회사 계정마다다. GPT 작업이 한도를 기다리는 동안 Claude만 쓰는 작업은 하고, GPT를 쓰는 작업은 기다린다."""
    gpt = JobSpec(analysis=ModelChoice("gpt-6.2-astra", "high"), translation=ModelChoice("gpt-6.2-sol", "medium"))
    waiting = job_for(lib, tmp_path, "g", spec=gpt)
    also_gpt = job_for(lib, tmp_path, "g2", spec=gpt)
    mixed = job_for(lib, tmp_path, "m", spec=JobSpec(translation=ModelChoice("gpt-6.2-sol", "medium")))
    gpt_analysis = job_for(lib, tmp_path, "a", spec=JobSpec(analysis=ModelChoice("gpt-6.2-astra", "high")))
    claude = job_for(lib, tmp_path, "c")
    lib.claim(waiting.id)
    lib.wait(waiting.id, 500.0, "limit")
    assert lib.next_job(100.0) == ("run", lib.job(claude.id))
    lib.claim(claude.id)
    lib.finish(claude.id)
    assert lib.next_job(100.0) == ("wait", lib.job(waiting.id))  # 남은 셋은 분석이나 번역에 GPT를 쓴다
    assert lib.next_job(500.0) == ("run", lib.job(waiting.id))
    assert {also_gpt.id, mixed.id, gpt_analysis.id} == {j.id for j in lib.jobs() if j.status == "queued"}


def test_a_later_volume_waits_for_an_earlier_one_even_on_another_company(lib, tmp_path):
    """1권이 GPT 한도를 기다리는 동안 2권을 Claude로 먼저 하면 설정집이 거꾸로 이어진다."""
    gpt = JobSpec(analysis=ModelChoice("gpt-6.2-astra", "high"), translation=ModelChoice("gpt-6.2-sol", "medium"))
    v1 = job_for(lib, tmp_path, "w1", work="W", volume=1, spec=gpt)
    job_for(lib, tmp_path, "w2", work="W", volume=2)
    other = job_for(lib, tmp_path, "o", work="O")
    lib.claim(v1.id)
    lib.wait(v1.id, 500.0, "limit")
    assert lib.next_job(100.0) == ("run", lib.job(other.id))
    lib.claim(other.id)
    lib.finish(other.id)
    assert lib.next_job(100.0) == ("wait", lib.job(v1.id))


def test_output_names_differing_only_in_case_count_as_taken(lib, tmp_path):
    j = job_for(lib, tmp_path, "Vol 1")
    assert lib.output_taken(j.output)
    assert lib.output_taken(j.output.with_name(j.output.name.lower()))


def test_status_changes_are_conditional(lib, tmp_path):
    j = job_for(lib, tmp_path, "x")
    assert lib.pause(j.id) and lib.job(j.id).status == PAUSED
    assert not lib.claim(j.id)  # 멈춘 작업은 실행기가 가져가지 않는다
    assert not lib.finish(j.id)  # 다른 곳에서 멈췄으면 "끝남"으로 덮어쓰지 않는다
    assert lib.resume(j.id) and lib.job(j.id).status == QUEUED
    assert lib.claim(j.id) and lib.job(j.id).status == RUNNING
    assert lib.cancel(j.id) and lib.job(j.id).status == CANCELLED
    assert not lib.resume(j.id)


def test_runner_lock_is_exclusive_and_recovers_jobs_left_running(lib, tmp_path):
    j = job_for(lib, tmp_path, "x")
    lib.claim(j.id)  # 실행기가 이 상태로 죽었다고 치자
    other = Library(lib.root)
    with lib.runner_lock():
        assert lib.job(j.id).status == QUEUED  # 잠금을 잡으면 "실행 중"을 되돌린다
        lib.claim(j.id)
        with pytest.raises(RunnerBusy), other.runner_lock():
            pass
        other.try_recover()  # 실행기가 살아 있으면 건드리지 않는다
        assert lib.job(j.id).status == RUNNING
    other.try_recover()
    assert other.job(j.id).status == QUEUED
    other.close()


def test_detection_round_trip_keeps_glyph_mask(lib, tmp_path):
    root, _ = make_bundle(tmp_path / "vol")
    b = lib.add_bundle(root)
    c = lib.canvases(b.id)[0]
    mask = np.zeros((20, 30), bool)
    mask[5:15, 3:27] = True
    det = DetectedRegion((10.0, 20.0, 40.0, 40.0), "bubble_text", 0.8, (0.0, 0.0, 100.0, 100.0), "あ", GlyphMask(7, 18, mask))
    lib.save_detection(c.id, "abc", (600, 800), [det, DetectedRegion((1.0, 2.0, 3.0, 4.0), "free_text", 0.6, None, "い")])
    regs = lib.regions(c.id)
    assert [r.tag for r in regs] == [1, 2]
    back = lib.detected(regs[0])
    assert back.box == det.box and back.bubble_box == det.bubble_box and back.ocr_text == "あ"
    assert (back.glyph.x, back.glyph.y) == (7, 18) and np.array_equal(back.glyph.mask, mask)
    assert lib.detected(regs[1]).glyph is None
    assert lib.canvases(b.id)[0].detected and lib.canvases(b.id)[0].size == (600, 800)


def test_files_are_content_addressed(lib):
    k1 = lib.put_file(b"hello", ".bin")
    assert lib.put_file(b"hello", ".bin") == k1 and lib.read_file(k1) == b"hello"
    assert lib.put_file(b"other", ".bin") != k1


def test_unknown_job_is_a_key_error(lib):
    with pytest.raises(KeyError):
        lib.job(999)


def test_done_is_terminal(lib, tmp_path):
    j = job_for(lib, tmp_path, "x")
    lib.claim(j.id)
    assert lib.finish(j.id) and lib.job(j.id).status == DONE
    assert not lib.pause(j.id) and not lib.cancel(j.id) and not lib.resume(j.id)
    assert lib.unfinished_job(j.bundle_id, "ko") is None
    assert WAITING not in {x.status for x in lib.jobs()}


def test_v1_library_is_upgraded_in_place(tmp_path):
    """M3까지 만든 저장소(스키마 1)를 열면 그대로 올린다. 옛 작업에는 시험 번역이 없다."""
    import json
    import sqlite3

    from kotonoha.library import _SCHEMA, _statements

    root = tmp_path / "lib"
    root.mkdir()
    db = sqlite3.connect(root / "library.sqlite3")
    for stmt in _statements(_SCHEMA):
        db.execute(stmt)
    db.execute("INSERT INTO work(id, title, created_at) VALUES (1, 'w', 0)")
    db.execute("INSERT INTO bundle(id, work_id, source_path, kind, source_lang, created_at) VALUES (1, 1, '/x', 'zip', 'ja', 0)")
    spec = json.dumps({"target": "ko", "display": "ko", "analysis": "opus:high", "translation": "sonnet:medium"})
    db.execute("INSERT INTO job(id, bundle_id, target_lang, spec, status, output_path, created_at, updated_at) "
               "VALUES (1, 1, 'ko', ?, 'done', '/x [ko]', 0, 0)", (spec,))
    db.execute("INSERT INTO canvas(id, bundle_id, idx, rel_path, detected_at) VALUES (1, 1, 0, '1.png', 0)")
    db.execute("INSERT INTO region(canvas_id, tag, box, kind_hint, score, ocr_text) VALUES (1, 1, '[0,0,9,9]', "
               "'bubble_text', 0.9, 'あ')")
    db.execute("INSERT INTO job_canvas(job_id, canvas_id, translated_at, rendered_at) VALUES (1, 1, 0, 0)")
    db.execute("PRAGMA user_version=1")
    db.commit()
    db.close()

    lib = Library(root)
    assert lib._one("PRAGMA user_version")[0] == SCHEMA_VERSION
    job = lib.job(1)
    assert job.pilot == "" and job.spec.pilot == 0 and job.status == DONE
    assert not job.hidden  # 스키마 7: 작업 목록에서 지운 표시
    assert lib.work_names(1) == {}  # 스키마 8: 다른 언어 제목·지은이
    assert lib.scenes(1) == [] and lib.latest_bible(1, "ko") is None
    # 스키마 3 (M5): 그린 영역·붓·사람이 고친 것. 이미 그린 페이지는 그린 적 있음(version 1)
    (r,) = lib.regions(1)
    assert (r.origin, r.pending) == ("detect", False) and lib.brush(1) is None
    (jc,) = lib.job_canvases(1)
    assert jc.version == 1 and jc.clean_key is None
    lib.close()


def test_jobs_leave_the_job_list_only_when_finished(lib, tmp_path):
    a = job_for(lib, tmp_path, "a")
    b = job_for(lib, tmp_path, "b")
    assert not lib.hide_job(a.id)  # 기다리는 작업은 목록에서 지우지 않는다
    lib.claim(a.id)
    assert not lib.hide_job(a.id)
    lib.finish(a.id)
    assert lib.hide_job(a.id) and lib.job(a.id).hidden
    assert not lib.hide_job(a.id)  # 이미 지웠다
    assert lib.job(a.id).status == DONE  # 결과는 그대로
    lib.cancel(b.id)
    c = job_for(lib, tmp_path, "c")  # 기다리는 작업
    d = job_for(lib, tmp_path, "d")
    lib.claim(d.id)  # 도는 작업
    assert lib.hide_finished() == 1 and lib.job(b.id).hidden
    assert not lib.job(c.id).hidden and not lib.job(d.id).hidden  # 끝나지 않은 작업은 그대로
    lib.cancel(c.id)
    lib.cancel(d.id)
    lib.hide_finished()
    assert {j.id for j in lib.jobs()} == {a.id, b.id, c.id, d.id}  # 작품에서는 여전히 보인다


def age_files(lib, seconds=3600):
    """조각 파일을 오래전에 쓴 것으로 (지우기는 막 쓰인 파일을 남긴다: FILE_GRACE)."""
    t = time.time() - seconds
    for p in lib.files_dir.glob("*/*"):
        os.utime(p, (t, t))


def test_deleting_a_work_removes_its_records_and_unshared_pieces(lib, tmp_path):
    a = job_for(lib, tmp_path, "a", work="A")
    b = job_for(lib, tmp_path, "b", work="B")
    ca, cb = lib.canvases(a.bundle_id)[0], lib.canvases(b.bundle_id)[0]
    shared = np.full((4, 4), 255, np.uint8)
    own = np.full((5, 5), 128, np.uint8)
    lib.set_brush(ca.id, 0, 0, shared)
    lib.set_brush(cb.id, 0, 0, shared)  # 같은 내용 → 같은 파일 (B가 같이 쓴다)
    lib.set_brush(lib.canvases(a.bundle_id)[1].id, 0, 0, own)
    shared_file = lib.files_dir / lib.brush(cb.id).file[:2] / lib.brush(cb.id).file
    own_key = lib.brush(lib.canvases(a.bundle_id)[1].id).file
    lib.staging_dir(a.id).mkdir(parents=True)
    source = lib.bundle(a.bundle_id).source

    lib.claim(a.id)
    with pytest.raises(WorkBusy):  # 돌고 있는 작품은 지우지 않는다
        lib.delete_work(a.work_id)
    lib.requeue(a.id)
    age_files(lib)
    lib.delete_work(a.work_id)

    assert [w.title for w in lib.works()] == ["B"]
    assert [j.id for j in lib.jobs()] == [b.id]
    with pytest.raises(KeyError):
        lib.job(a.id)
    assert shared_file.exists() and lib.brush_mask(lib.brush(cb.id)).shape == (4, 4)
    assert not (lib.files_dir / own_key[:2] / own_key).exists()
    assert not lib.staging_dir(a.id).exists()
    assert source.exists()  # 원본은 사용자의 파일
    with pytest.raises(KeyError):
        lib.delete_work(a.work_id)


def test_deleting_a_work_keeps_its_bible_until_the_same_comic_comes_back(lib, tmp_path):
    a = job_for(lib, tmp_path, "a", work="A")
    lib.save_bible(a.id, {"summary": "s", "characters": [{"id": "mayu", "name_target": "마유"}]})
    v = lib.save_bible_edit(a.work_id, "ko", {"characters": [{"id": "mayu", "name_target": "마유코"}]}, 1, set(), {})
    plain = job_for(lib, tmp_path, "p", work="P")  # 설정집이 없는 작품

    assert lib.delete_work(a.work_id) is True  # 기본: 설정집은 남긴다
    assert lib.delete_work(plain.work_id) is False  # 남길 설정집이 없으면 작품까지 지운다
    with pytest.raises(KeyError):
        lib.work(plain.work_id)
    assert lib.works() == []  # 권이 없는 작품은 서재에 없다
    assert [w.id for w in lib.works(kept=True)] == [a.work_id]
    (kept,) = lib.kept_bibles()
    assert (kept.work_id, kept.title, kept.targets) == (a.work_id, "A", ["ko"])
    rec = lib.latest_bible(a.work_id, "ko")
    assert rec.version == v and rec.data["characters"][0]["name_target"] == "마유코"  # 사람이 고친 판 그대로
    assert lib._one("SELECT COUNT(*) FROM bible WHERE job_id IS NOT NULL")[0] == 0  # 지운 작업을 가리키지 않는다

    root, _ = make_bundle(tmp_path / "again")
    b = lib.add_bundle(root, work_id=a.work_id)  # 같은 만화를 다시 가져와 그 작품에 넣는다
    assert [w.id for w in lib.works()] == [b.work_id] == [a.work_id]
    assert lib.kept_bibles() == []
    assert lib.latest_bibles(a.work_id)["ko"]["characters"][0]["name_target"] == "마유코"

    with pytest.raises(NotKept):  # 보관한 설정집만 지우기: 그사이 권이 생겼으면 아무것도 지우지 않는다
        lib.delete_work(a.work_id, keep_bible=False, only_kept=True)
    assert [w.id for w in lib.works()] == [a.work_id] and lib.latest_bible(a.work_id, "ko")
    assert lib.delete_work(a.work_id, keep_bible=False) is False  # 설정집까지 지우기
    assert lib.kept_bibles() == [] and lib.works(kept=True) == []
    assert lib._one("SELECT COUNT(*) FROM bible")[0] == 0


@pytest.mark.fonts
def test_deleting_a_translated_work_keeps_every_piece_another_work_uses(lib, tmp_path):
    """두 작품을 같은 원고로 끝까지 번역하면 글자 마스크·지운 자리 조각이 같은 파일이 된다 (내용 주소)."""
    from kotonoha.jobs import Runner
    from kotonoha.typesetting import FontBook

    from .fakes import BIBLE, PAGE1, PAGE3, FakeProvider, FakeVision, no_inpaint

    a = job_for(lib, tmp_path, "a", work="A")
    b = job_for(lib, tmp_path, "b", work="B")
    _, dets = make_bundle(tmp_path / "dets")
    vision = FakeVision(dets * 2)  # 실행기는 비전을 한 번 만들어 두 작업에 쓴다
    Runner(lib, FakeProvider(BIBLE, PAGE1, PAGE3, BIBLE, PAGE1, PAGE3), vision=lambda _: vision,
           fonts=FontBook.for_target, inpaint=no_inpaint).run()
    assert lib.job(a.id).status == lib.job(b.id).status == DONE

    def used(job):
        glyphs = lib._all("SELECT glyph_file f FROM region r JOIN canvas c ON c.id=r.canvas_id "
                          "WHERE c.bundle_id=? AND glyph_file IS NOT NULL", (job.bundle_id,))
        patches = lib._all("SELECT patch_file f FROM job_canvas WHERE job_id=? AND patch_file IS NOT NULL", (job.id,))
        return {r["f"] for r in glyphs}, {r["f"] for r in patches}

    a_glyphs, a_patches = used(a)
    b_glyphs, b_patches = used(b)
    assert a_glyphs and a_patches and a_glyphs == b_glyphs and a_patches == b_patches  # B가 같이 쓴다
    own = np.full((5, 5), 77, np.uint8)
    lib.set_brush(lib.canvases(a.bundle_id)[0].id, 0, 0, own)  # A만 쓰는 조각
    own_key = lib.brush(lib.canvases(a.bundle_id)[0].id).file
    rows = {t: lib._one(f"SELECT COUNT(*) FROM {t} WHERE job_id=?", (a.id,))[0]
            for t in ("translation", "call", "job_canvas")}
    assert all(rows.values()), rows  # 번역까지 끝난 작품: 번역·호출 기록이 있다
    with lib._tx() as db:  # 설정집 화면의 얼굴과 빠뜨린 말풍선 보고 (가짜 실행은 둘 다 만들지 않는다)
        db.execute("INSERT INTO scene(work_id, character, canvas_id, tag, face, job_id, created_at) VALUES (?,?,?,?,?,?,?)",
                   (a.work_id, "mayu", lib.canvases(a.bundle_id)[0].id, 1, None, a.id, 0))
        db.execute("INSERT INTO missing_region(job_id, canvas_id, location_hint, kind, source_text, translation)"
                   " VALUES (?,?,?,?,?,?)", (a.id, lib.canvases(a.bundle_id)[0].id, "top", "sfx", "ドン", "쾅"))

    age_files(lib)
    lib.delete_work(a.work_id, keep_bible=False)
    for t in ("translation", "call", "missing_region", "job_canvas"):
        assert lib._one(f"SELECT COUNT(*) FROM {t} WHERE job_id=?", (a.id,))[0] == 0, t
    assert lib._one("SELECT COUNT(*) FROM scene WHERE work_id=?", (a.work_id,))[0] == 0
    for key in b_glyphs | b_patches:  # 지우지 않은 작품 B의 조각은 모두 남는다
        assert (lib.files_dir / key[:2] / key).exists(), key
    assert not (lib.files_dir / own_key[:2] / own_key).exists()


def test_a_piece_written_while_deleting_is_not_lost(lib, tmp_path):
    """다른 작품이 같은 내용의 조각을 막 저장하고(put_file) 아직 행을 적기 전에 지우기가 끝나도 파일은 남는다."""
    a = job_for(lib, tmp_path, "a", work="A")
    b = job_for(lib, tmp_path, "b", work="B")
    mask = np.full((4, 4), 255, np.uint8)
    lib.set_brush(lib.canvases(a.bundle_id)[0].id, 0, 0, mask)
    key = lib.brush(lib.canvases(a.bundle_id)[0].id).file
    path = lib.files_dir / key[:2] / key
    age_files(lib)
    assert lib.put_file(path.read_bytes(), ".png") == key  # B가 같은 조각을 쓰려는 참 (행은 아직)
    lib.delete_work(a.work_id, keep_bible=False)
    assert path.exists()
    with lib._tx() as db:  # 이제 B가 행을 적는다
        db.execute("UPDATE canvas SET brush_file=?, brush_x=0, brush_y=0 WHERE id=?",
                   (key, lib.canvases(b.bundle_id)[0].id))
    assert lib.brush_mask(lib.brush(lib.canvases(b.bundle_id)[0].id)).shape == (4, 4)


def test_old_unused_pieces_are_swept_and_fresh_ones_wait(lib, tmp_path):
    a = job_for(lib, tmp_path, "a", work="A")
    lib.set_brush(lib.canvases(a.bundle_id)[0].id, 0, 0, np.full((4, 4), 9, np.uint8))
    key = lib.brush(lib.canvases(a.bundle_id)[0].id).file
    path = lib.files_dir / key[:2] / key
    lib.delete_work(a.work_id, keep_bible=False)
    assert path.exists()  # 막 쓰인 조각은 지우기가 남긴다
    assert lib.sweep_files() == 0  # 아직 새것
    age_files(lib)
    used = lib.put_file(b"in use", ".bin")
    b = job_for(lib, tmp_path, "b", work="B")
    lib.set_brush(lib.canvases(b.bundle_id)[0].id, 0, 0, np.full((3, 3), 1, np.uint8))
    age_files(lib)
    assert lib.sweep_files() == 2  # 아무도 안 쓰는 오래된 것: A의 붓, 행 없는 used
    assert not path.exists() and not (lib.files_dir / used[:2] / used).exists()
    kept = lib.brush(lib.canvases(b.bundle_id)[0].id).file
    assert (lib.files_dir / kept[:2] / kept).exists()


def test_the_app_sweeps_old_pieces_in_the_background_at_start():
    from pathlib import Path

    desktop = (Path(__file__).resolve().parents[1] / "src" / "kotonoha" / "desktop.py").read_text(encoding="utf-8")
    assert "threading.Thread(target=_sweep, args=(lib,)" in desktop and "lib.sweep_files()" in desktop
    assert re.search(r"    if not self_test:\n(?:        [^\n]*\n)*?        threading\.Thread\(target=_sweep", desktop)


def test_work_names_merge_per_language_and_blanks_keep_what_was_there(tmp_path):
    """작품 분석이 정한 다른 언어 제목·지은이 (서재 검색용). 다음 권의 분석이 모른다고 해도 지우지 않는다."""
    lib = Library(tmp_path / "lib")
    w = lib.create_work("ブラックジャックによろしく", "佐藤秀峰")
    lib.set_work_names(w, {"ko": {"title": " 블랙잭에게 안부를 ", "author": "사토 슈호"}, "en": {"title": "", "author": ""}})
    assert lib.work_names(w) == {"ko": {"title": "블랙잭에게 안부를", "author": "사토 슈호"}}
    lib.set_work_names(w, {"ko": {"title": "", "author": "사토 슈호2"}, "en": {"title": "Give My Regards to Black Jack"}})
    assert lib.work_names(w) == {"ko": {"title": "블랙잭에게 안부를", "author": "사토 슈호2"},
                                 "en": {"title": "Give My Regards to Black Jack"}}
    lib.set_work_names(w, {})  # 분석이 거절되거나 형식이 깨짐: 있던 이름을 지우지 않는다
    assert lib.work_names(w)["ko"]["title"] == "블랙잭에게 안부를"
    lib.set_work_names(w + 99, {"ko": {"title": "x"}})  # 없는 작품: 아무 일 없음
    lib.close()


def test_work_names_stay_with_a_kept_bible_and_go_with_the_work(lib, tmp_path):
    a = job_for(lib, tmp_path, "a", work="A")
    lib.save_bible(a.id, {"summary": "s"})
    lib.set_work_names(a.work_id, {"ko": {"title": "에이"}})
    assert lib.delete_work(a.work_id) is True  # 설정집을 남기면 이름도 남는다 (다시 가져오면 이어진다)
    assert lib.work_names(a.work_id) == {"ko": {"title": "에이"}}
    assert lib.delete_work(a.work_id, keep_bible=False) is False and lib.work_names(a.work_id) == {}


def test_cancelling_a_finished_job_that_came_back_to_fix_keeps_its_results(lib, tmp_path):
    """설정집을 고치면 끝난 권이 다시 대기열에 든다. 그때 X(취소)를 눌러도 결과·고친 번역을 버리지 않는다."""
    j = job_for(lib, tmp_path, "v")
    assert lib.claim(j.id) and lib.finish(j.id)
    assert lib.job(j.id).finished
    lib.reopen(j.id)
    assert lib.cancel(j.id) and lib.job(j.id).status == DONE
    lib.reopen(j.id)
    lib.claim(j.id)
    assert lib.cancel(j.id) and lib.job(j.id).status == PAUSED  # 고치는 중이면 멈춘다 (실행기가 치우지 않게)
    other = job_for(lib, tmp_path, "o")
    lib.claim(other.id)
    lib.finish(other.id)
    lib.reopen(other.id)
    lib.claim(other.id)
    lib.pause(other.id, "limit")  # 고치러 돌아와 한도로 멈춘 끝난 작업: 그만둔 것이 아니다
    assert not lib.settle_stopped(other.id) and lib.job(other.id).status == PAUSED
    assert lib.settle_stopped(j.id)
    k = lib.job(j.id)
    assert (k.status, k.pause_reason) == (DONE, "")  # 실행기가 멈추면 완료로
    assert lib.job(other.id).status == PAUSED

    lib.reopen(j.id)
    lib.claim(j.id)
    lib.cancel(j.id)  # 그만두라고 멈춘 채 앱이 꺼졌다
    lib.recover_interrupted()
    assert lib.job(j.id).status == DONE and lib.job(other.id).status == PAUSED
    assert lib.cancel(other.id) and lib.job(other.id).status == DONE  # 한도로 멈춘 다시 번역도 그만둘 수 있다
    fresh = job_for(lib, tmp_path, "w")
    assert lib.cancel(fresh.id) and lib.job(fresh.id).status == CANCELLED  # 끝난 적 없는 작업은 그대로 취소

    for leave in ("wait", "fail"):  # 고치러 돌아와 한도를 기다리거나 실패한 끝난 작업도 완료로 (남은 오류·시각은 지운다)
        lib.reopen(j.id)
        lib.claim(j.id)
        lib.wait(j.id, 9e9, "limit") if leave == "wait" else lib.fail(j.id, "boom")
        assert lib.cancel(j.id)
        k = lib.job(j.id)
        assert (k.status, k.error, k.resume_at, k.pause_reason) == (DONE, "", None, "")


def test_a_hidden_finished_job_requeued_by_a_bible_edit_shows_again(lib, tmp_path):
    a = job_for(lib, tmp_path, "a", work="A")
    lib.save_bible(a.id, {"summary": "s", "characters": [{"id": "mayu", "name_target": "마유"}]})
    lib.claim(a.id)
    lib.finish(a.id)
    assert lib.hide_job(a.id)
    lib.save_bible_edit(a.work_id, "ko", {"characters": [{"id": "mayu", "name_target": "마유코"}]}, 1, {a.id}, {})
    k = lib.job(a.id)
    assert k.status == QUEUED and not k.hidden


def test_a_job_that_runs_again_shows_in_the_list_again(lib, tmp_path):
    j = job_for(lib, tmp_path, "v")
    lib.claim(j.id)
    lib.fail(j.id, "x")
    assert lib.hide_job(j.id) and lib.job(j.id).hidden
    lib.resume(j.id)
    assert not lib.job(j.id).hidden


def test_a_hidden_failed_pilot_does_not_hold_later_volumes(lib, tmp_path):
    """시험 번역 중에 실패한 1권을 목록에서 지우면, 2권이 까닭 없이(보이지 않는 작업 때문에) 멈춰 있지 않는다."""
    v1 = job_for(lib, tmp_path, "v1", work="W", volume=1)
    v2 = job_for(lib, tmp_path, "v2", work="W", volume=2)
    lib.claim(v1.id)
    lib._update("UPDATE job SET pilot='pending' WHERE id=?", (v1.id,))
    lib.fail(v1.id, "원본이 없습니다")
    assert lib.next_job(0) is None and lib.held_for_pilot(v2.id)  # 보이는 동안은 1권을 기다린다
    lib.hide_job(v1.id)
    assert lib.next_job(0) == ("run", lib.job(v2.id)) and not lib.held_for_pilot(v2.id)


def test_old_libraries_mark_done_jobs_as_finished(tmp_path):
    """스키마 8(1.0.0rc2) 서재를 열면, 이미 끝난 작업은 '한 번 끝남'으로 표시된다."""
    lib = Library(tmp_path / "lib")
    j = job_for(lib, tmp_path, "v")
    lib.claim(j.id)
    lib.finish(j.id)
    db = lib._db
    db.execute("UPDATE job SET finished=0")
    db.execute("PRAGMA user_version=8")
    db.commit()
    lib.close()
    import sqlite3

    raw = sqlite3.connect(tmp_path / "lib" / "library.sqlite3")
    raw.execute("ALTER TABLE job DROP COLUMN finished")
    raw.execute("ALTER TABLE job_canvas DROP COLUMN edit_v")  # 스키마 9에서 더한 것
    raw.commit()
    raw.close()
    lib = Library(tmp_path / "lib")
    assert lib.job(j.id).finished and SCHEMA_VERSION == 10
    assert lib.edit_version(j.id, lib.job_canvases(j.id)[0].canvas.id) == 0  # 9→10: 편집 횟수 칸
    lib.close()
