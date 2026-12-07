"""작품 저장소: 스키마, 대기열 규칙, 상태 바꾸기, 실행기 잠금, 감지 결과 저장."""

import numpy as np
import pytest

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


def job_for(lib, tmp_path, name, work=None, volume=None):
    root, _ = make_bundle(tmp_path / name)
    b = lib.add_bundle(root, work_title=work, volume=volume)
    return lib.create_job(b.id, JobSpec(), tmp_path / f"{name} [ko]")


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
    assert lib.next_job(100.0) == ("wait", lib.job(first.id))  # 한도는 계정 전체: 다른 작업도 시작하지 않는다
    what, job = lib.next_job(500.0)
    assert (what, job.id) == ("run", first.id) and lib.claim(first.id)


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
    assert lib.hide_finished() == 1 and lib.job(b.id).hidden
    assert {j.id for j in lib.jobs()} == {a.id, b.id}  # 작품에서는 여전히 보인다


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

    assert lib.delete_work(a.work_id, keep_bible=False) is False  # 설정집까지 지우기
    assert lib.kept_bibles() == [] and lib.works(kept=True) == []
    assert lib._one("SELECT COUNT(*) FROM bible")[0] == 0
