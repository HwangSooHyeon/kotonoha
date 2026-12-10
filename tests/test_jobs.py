"""작업 실행기 (M2 완료 기준): 프로세스를 죽였다가 다시 켜면 이어서 끝남. 한도 오류를 흉내 내면 일시정지됨.

가짜 감지와 가짜 AI로 결정적으로 돌린다. 지우기(단색 채우기)와 식자(본명조·본고딕)는 실제 코드다.
시험 묶음은 3쪽: 1쪽 대사 하나, 2쪽 글자 없음, 3쪽 오검출 하나 (tests/fakes.py).
"""

import io
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from kotonoha.ai import FLAG_SPEAKER
from kotonoha.ai.provider import AuthRequired, LimitReached
from kotonoha.jobs import LIMIT_MARGIN, LIMIT_UNKNOWN_WAIT, Runner, enqueue
from kotonoha.library import CANCELLED, DONE, FAILED, PAUSED, RUNNING, WAITING, JobSpec, Library, RunnerBusy
from kotonoha.typesetting import FontBook

from .child_job import KILLED
from .fakes import BIBLE, PAGE1, PAGE3, FakeProvider, FakeVision, make_bundle, no_inpaint, texts

pytestmark = pytest.mark.fonts
REPO = Path(__file__).resolve().parents[1]
FLOW = "오늘은 일찍 들어가고 싶은데"  # 1쪽 번역문: 3쪽 번역 호출에 흐름으로 들어간다


class Clock:
    """가짜 시계: 기다리면 그만큼 시간이 흐른다."""

    def __init__(self, t: float = 1_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += max(s, 0.001)


@pytest.fixture
def env(tmp_path):
    root, dets = make_bundle(tmp_path / "vol")
    lib = Library(tmp_path / "lib")
    yield root, dets, lib
    lib.close()


def runner(lib, provider, dets, clock=None, events=None, **kw) -> Runner:
    clock = clock or Clock()
    r = Runner(lib, provider, vision=lambda _: FakeVision(dets), fonts=FontBook.for_target, inpaint=no_inpaint,
               clock=clock, sleep=clock.sleep, **kw)
    if events is not None:
        r.events.subscribe(events.append)
    return r


def changed_outside_record(lib, job, root) -> int:
    """출력과 원본을 비교해, 번역 기록(지운 자리 조각 ∪ 그린 글자 상자) 밖에서 바뀐 픽셀 수."""
    total = 0
    for p in lib.job_canvases(job.id):
        name = str(p.canvas.rel_path)
        before = np.array(Image.open(root / name).convert("RGB"))
        after = np.array(Image.open(job.output / name).convert("RGB"))
        allowed = np.zeros(before.shape[:2], bool)
        if p.patch:
            alpha = np.array(Image.open(io.BytesIO(lib.read_file(p.patch.file))))[..., 3] > 0
            allowed[p.patch.y : p.patch.y + alpha.shape[0], p.patch.x : p.patch.x + alpha.shape[1]] = alpha
        for t in lib.translations(job.id, p.canvas.id).values():
            if t.text_bbox:
                x0, y0, x1, y1 = t.text_bbox
                allowed[max(0, y0) : y1, max(0, x0) : x1] = True
        total += int(((after != before).any(axis=2) & ~allowed).sum())
    return total


def test_bundle_to_translated_folder(env):
    root, dets, lib = env
    job, new = enqueue(lib, root, JobSpec())
    fake = FakeProvider(BIBLE, PAGE1, PAGE3)
    assert new and runner(lib, fake, dets).run() == "idle"

    job = lib.job(job.id)
    out = job.output
    assert job.status == DONE and out == (root.parent / "vol [ko]").resolve()
    assert sorted(p.name for p in out.iterdir()) == ["1.png", "2.png", "3.png"]
    # 바뀌지 않은 페이지는 바이트 그대로, 바뀐 페이지는 번역 기록 밖의 픽셀이 그대로
    assert (out / "2.png").read_bytes() == (root / "2.png").read_bytes()
    assert (out / "3.png").read_bytes() == (root / "3.png").read_bytes()
    assert (out / "1.png").read_bytes() != (root / "1.png").read_bytes()
    assert changed_outside_record(lib, job, root) == 0

    r1, r3 = lib.report(job.id)["regions"]
    assert (r1["page"], r1["treatment"], r1["clean_method"]) == ("1.png", "replace", "fill")
    assert FLAG_SPEAKER in r1["flags"] and r1["font_size"] > 0
    assert (r3["page"], r3["treatment"]) == ("3.png", "ignore")
    assert lib.usage(job.id)["calls"] == 3
    # 번역 호출에 설정집과 영역 번호가, 3쪽 호출에는 1쪽 번역문이 흐름으로 (빈 2쪽은 건너뜀)
    assert '"mayu"' in fake.requests[1]["system"] and "#1 [bubble_text]" in texts(fake.requests[1])
    assert FLOW in texts(fake.requests[2])
    assert not lib.staging_dir(job.id).exists()


def test_killed_process_resumes_where_it_stopped(tmp_path):
    """M2 완료 기준 1: 다른 프로세스에서 3쪽 번역 호출 도중 정리 없이 죽인 뒤, 다시 켜서 끝낸다."""
    lib_dir, bundle = tmp_path / "lib", tmp_path / "vol"
    child = subprocess.run([sys.executable, "-m", "tests.child_job", str(lib_dir), str(bundle)],
                           check=False, cwd=REPO, capture_output=True, text=True, timeout=180)
    assert child.returncode == KILLED, child.stderr

    lib = Library(lib_dir)
    (job,) = lib.jobs()
    assert job.status == RUNNING  # 죽은 실행기가 남긴 상태
    assert lib.progress(job.id) == {"total": 3, "detected": 3, "translated": 2, "rendered": 2, "pilot": 0,
                                     "pilot_rendered": 0}

    fake = FakeProvider(PAGE3)  # 남은 AI 호출은 3쪽 번역 하나뿐
    assert runner(lib, fake, dets=[]).run() == "idle"  # 감지도 다시 하지 않는다 (가짜 감지가 비어 있음)
    job = lib.job(job.id)
    assert job.status == DONE
    assert len(fake.requests) == 1 and FLOW in texts(fake.requests[0])  # 흐름은 저장소에서 다시 읽음
    assert (job.output / "1.png").read_bytes() != (bundle / "1.png").read_bytes()  # 죽기 전에 그려 둔 1쪽
    assert changed_outside_record(lib, job, bundle) == 0
    assert lib.usage(job.id)["calls"] == 3  # 죽기 전 2회 + 이어서 1회
    lib.close()


def test_usage_limit_pauses_then_resumes_at_reset(env):
    """M2 완료 기준 2: 한도 오류 → 기다림(풀리는 시각 기록) → 풀리면 걸렸던 호출부터 이어서."""
    root, dets, lib = env
    job, _ = enqueue(lib, root, JobSpec())
    clock, events = Clock(), []
    reset = clock.t + 3600
    fake = FakeProvider(BIBLE, PAGE1, LimitReached("limit", reset), PAGE3)
    r = runner(lib, fake, dets, clock=clock, events=events)

    assert r.run(wait_for_limit=False) == "limit"
    j = lib.job(job.id)
    assert (j.status, j.pause_reason, j.resume_at) == (WAITING, "limit", reset + LIMIT_MARGIN)
    waits = [e for e in events if e.kind == "status" and e.status == WAITING]
    assert len(waits) == 1 and waits[0].resume_at == reset + LIMIT_MARGIN

    assert r.run() == "idle"  # 이번에는 기다린다
    assert lib.job(job.id).status == DONE and clock.t >= reset + LIMIT_MARGIN
    assert len(fake.requests) == 4 and texts(fake.requests[3]) == texts(fake.requests[2])  # 걸린 3쪽만 다시
    assert not r.awake.held


def test_limit_without_a_reset_time_tries_again_later_not_at_once(env):
    """크레디트 소진처럼 풀리는 시각이 없는 한도: 바로 다시 부르지 않고 LIMIT_UNKNOWN_WAIT 뒤에 다시 해 본다."""
    root, dets, lib = env
    job, _ = enqueue(lib, root, JobSpec())
    clock = Clock()
    r = runner(lib, FakeProvider(BIBLE, LimitReached("out of credits")), dets, clock=clock)
    assert r.run(wait_for_limit=False) == "limit"
    j = lib.job(job.id)
    assert (j.status, j.resume_at) == (WAITING, clock.t + LIMIT_UNKNOWN_WAIT)
    assert LIMIT_UNKNOWN_WAIT == 30 * 60


def test_limit_without_auto_resume_pauses_until_resumed(env):
    root, dets, lib = env
    job, _ = enqueue(lib, root, JobSpec())
    fake = FakeProvider(BIBLE, LimitReached("limit"), PAGE1, PAGE3)
    r = runner(lib, fake, dets, auto_resume=False)
    assert r.run() == "idle"  # 멈춘 작업뿐이라 할 일이 없다
    j = lib.job(job.id)
    assert (j.status, j.pause_reason) == (PAUSED, "limit")
    assert lib.resume(job.id) and r.run() == "idle"
    assert lib.job(job.id).status == DONE and len(fake.requests) == 4  # 작품 분석은 한 번만


def test_pause_from_elsewhere_takes_effect_after_the_current_step(env):
    root, dets, lib = env
    job, _ = enqueue(lib, root, JobSpec())
    other = Library(lib.root)  # 다른 프로세스(명령줄, 앱)처럼 다른 연결에서 멈춘다

    def pause_then_answer():
        assert other.pause(job.id)
        return PAGE1

    fake = FakeProvider(BIBLE, pause_then_answer, PAGE3)
    r = runner(lib, fake, dets)
    assert r.run() == "idle"
    assert lib.job(job.id).status == PAUSED and lib.progress(job.id)["translated"] == 1  # 하던 단계는 저장
    assert other.resume(job.id) and r.run() == "idle"
    assert lib.job(job.id).status == DONE and len(fake.requests) == 3
    other.close()


def test_cancel_stops_the_job_and_removes_staged_pages(env):
    root, dets, lib = env
    job, _ = enqueue(lib, root, JobSpec())

    def cancel_then_answer():
        assert lib.cancel(job.id)
        return PAGE3

    r = runner(lib, FakeProvider(BIBLE, PAGE1, cancel_then_answer), dets)
    assert r.run() == "idle"
    assert lib.job(job.id).status == CANCELLED
    assert not lib.staging_dir(job.id).exists() and not job.output.exists()


def test_login_needed_pauses_job_and_stops_runner(env):
    root, dets, lib = env
    job, _ = enqueue(lib, root, JobSpec())
    assert runner(lib, FakeProvider(AuthRequired("not logged in")), dets).run() == "auth"
    j = lib.job(job.id)
    assert (j.status, j.pause_reason) == (PAUSED, "auth")


def test_changed_source_fails_job_and_resumes_after_restore(env):
    root, dets, lib = env
    job, _ = enqueue(lib, root, JobSpec())
    original = (root / "3.png").read_bytes()

    def tamper_then_answer():
        (root / "3.png").write_bytes((root / "1.png").read_bytes())
        return PAGE1

    r = runner(lib, FakeProvider(BIBLE, tamper_then_answer, PAGE3), dets)
    assert r.run() == "idle"
    j = lib.job(job.id)
    assert j.status == FAILED and "3.png" in j.error
    (root / "3.png").write_bytes(original)
    assert lib.resume(job.id) and r.run() == "idle" and lib.job(job.id).status == DONE


def test_translate_again_resumes_unfinished_then_makes_a_new_job(env):
    root, dets, lib = env
    job, new = enqueue(lib, root, JobSpec())
    again, new2 = enqueue(lib, root, JobSpec())
    assert new and not new2 and again.id == job.id
    runner(lib, FakeProvider(BIBLE, PAGE1, PAGE3), dets).run()

    third, new3 = enqueue(lib, root, JobSpec())
    assert new3 and third.output == (root.parent / "vol [ko] (2)").resolve()  # 이전 결과를 덮어쓰지 않는다
    runner(lib, FakeProvider(BIBLE, PAGE1, PAGE3), dets=[]).run()  # 감지 결과는 묶음에 남아 있다
    assert lib.job(third.id).status == DONE and (root.parent / "vol [ko]").exists()


def test_second_runner_on_the_same_library_is_refused(env):
    _, dets, lib = env
    other = Library(lib.root)
    with lib.runner_lock(), pytest.raises(RunnerBusy):
        runner(other, FakeProvider(), dets).run()
    other.close()


def test_keeps_the_computer_awake_only_while_working(env):
    root, dets, lib = env
    enqueue(lib, root, JobSpec())
    seen = []
    r = runner(lib, FakeProvider(BIBLE, lambda: seen.append(r.awake.held) or PAGE1, PAGE3), dets)
    r.run()
    assert seen == [True] and not r.awake.held


def test_a_step_that_keeps_failing_stops_instead_of_retrying_all_night(env, monkeypatch):
    """일시적 오류가 같은 단계에서 계속되면 몇 번 기다려 본 뒤 멈추고 사람에게 맡긴다 (부를 때마다 돈이 든다)."""
    from kotonoha.ai.provider import Transient
    from kotonoha.jobs import TRANSIENT_ROUNDS

    root, dets, lib = env
    job, _ = enqueue(lib, root, JobSpec())

    class Flaky:
        calls = 0

        def complete(self, *a, **k):
            Flaky.calls += 1
            assert Flaky.calls < 200, "끝없이 되풀이"
            raise Transient("timeout")

    monkeypatch.setattr("kotonoha.ai.RETRY_SLEEPS", (0.0, 0.0))
    r = runner(lib, Flaky(), dets)
    r.run()
    j = lib.job(job.id)
    assert (j.status, j.pause_reason) == (PAUSED, "transient")
    assert TRANSIENT_ROUNDS <= 6 and Flaky.calls <= 18  # 밤새 되풀이하지 않는다: 많아야 이만큼

    from kotonoha.ai.provider import Transient as T

    lib.resume(job.id)  # 잠시 뒤 '이어서 하기': 다시 처음부터 센다 (한 번 실패로 바로 멈추지 않는다)
    r2 = runner(lib, FakeProvider(T("a"), T("b"), T("c"), BIBLE, PAGE1, PAGE3), dets)  # 한 차례(세 번) 실패
    r2._transient = r._transient
    r2.run()
    assert lib.job(job.id).status == DONE


def test_temporary_errors_spread_over_a_volume_do_not_add_up_to_a_stop(env, monkeypatch):
    """단계마다 한 번씩 일시적 오류가 나도, 그 사이에 단계가 끝나면 다시 센다: 멈추는 것은 같은 단계가 계속 실패할 때만."""
    from kotonoha.ai.provider import Transient

    root, dets, lib = env
    job, _ = enqueue(lib, root, JobSpec())
    monkeypatch.setattr("kotonoha.ai.RETRY_SLEEPS", ())  # 한 번 실패하면 바로 기다리기로
    monkeypatch.setattr("kotonoha.jobs.TRANSIENT_ROUNDS", 2)
    t = Transient("blip")
    r = runner(lib, FakeProvider(t, BIBLE, t, PAGE1, t, PAGE3), dets)
    r.run()
    assert lib.job(job.id).status == DONE
