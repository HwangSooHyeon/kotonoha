"""번역 작업 실행기 (v1-plan 2.8).

    job, _ = enqueue(lib, Path("원고.zip"), JobSpec())
    Runner(lib, ClaudeCodeCLI()).run()                 # 대기열이 빌 때까지 (명령줄)
    lib.pause(job.id) / lib.resume(job.id) / lib.cancel(job.id)   # 어느 프로세스에서든

숨기는 것:
- 대기열 규칙 (Library.next_job): 한 번에 하나, 같은 작품은 권수 순서
- 단계별 체크포인트에서 이어서 하기 (JobPipeline)
- 일시정지·취소: 단계 사이마다 저장소의 상태를 다시 읽는다. 진행 중인 단계는 끝까지 한다
- 사용 한도: 풀리는 시각까지 기다렸다가 자동 재개(끄면 일시정지). 한도는 계정 전체라 다른 작업도 기다린다
- 일시적 오류가 재시도 뒤에도 이어지면 잠시 뒤 다시
- 로그인 필요: 작업을 멈추고 실행기도 멈춘다 (다른 작업도 같은 이유로 실패하므로)
- 작업 중 잠자기 방지

결과를 고치면(editing.py) 편집 일꾼(EditWorker)이 대기열과 따로 그 작업의 남은 일을 바로 한다. 다른 작품을
번역하는 중이어도 기다리지 않게. 작업 실행기와 편집 일꾼은 작업마다 잠금(JobLocks)으로 단계를 번갈아 한다.
"""

from __future__ import annotations

import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from .ai.provider import AuthRequired, LimitReached, Provider, Transient
from .cleaning import BubbleMask, Inpaint, lazy_lama, lazy_sam
from .export import output_path
from .i18n import describe_error, tr
from .library import CANCELLED, DONE, FAILED, PAUSED, RUNNING, WAITING, Job, JobSpec, Library
from .pipeline import JobPipeline, SourceChanged
from .power import KeepAwake
from .typesetting import FontBook

LIMIT_MARGIN = 60.0  # 한도가 풀린다는 시각에서 조금 더 기다린다
LIMIT_UNKNOWN_WAIT = 30 * 60.0  # 풀리는 시각을 모르면 이만큼 뒤에 다시 해 본다
TRANSIENT_WAIT = 5 * 60.0
TRANSIENT_ROUNDS = 6  # 일시적 오류로 이만큼 연달아 기다렸으면 멈추고 사람에게 맡긴다 (밤새 돈을 쓰며 되풀이하지 않게)
IDLE_POLL = 2.0
WAIT_CHUNK = 30.0  # 기다리는 동안에도 이 간격으로 저장소를 다시 본다 (다른 곳에서 재개·취소했을 수 있다)


@dataclass(frozen=True)
class JobEvent:
    job_id: int
    kind: str  # status | progress | note
    status: str = ""
    stage: str = ""  # progress: detect | analyze | translate | render | export
    index: int = 0
    total: int = 0
    label: str = ""
    message: str = ""  # status: 멈춘 이유나 오류 / note: 알림
    resume_at: float | None = None
    at: float = field(default_factory=time.time)


class EventBus:
    """진행 상황 알림. 명령줄은 출력하고, 화면(M3)은 SSE로 내보낸다."""

    def __init__(self) -> None:
        self._subs: list[Callable[[JobEvent], None]] = []
        self._lock = threading.Lock()

    def subscribe(self, fn: Callable[[JobEvent], None]) -> Callable[[], None]:
        with self._lock:
            self._subs.append(fn)
        return lambda: self._remove(fn)

    def _remove(self, fn) -> None:
        with self._lock:
            if fn in self._subs:
                self._subs.remove(fn)

    def publish(self, ev: JobEvent) -> None:
        with self._lock:
            subs = list(self._subs)
        for fn in subs:
            try:
                fn(ev)
            except Exception:  # noqa: BLE001 — 듣는 쪽의 오류가 작업을 멈추게 하지 않는다
                traceback.print_exc()


def enqueue(
    lib: Library,
    source: Path,
    spec: JobSpec,
    *,
    out: Path | None = None,
    work_title: str | None = None,
    work_id: int | None = None,
    volume: float | None = None,
    source_lang: str = "ja",
    format: str = "paged",
) -> tuple[Job, bool]:
    """묶음을 저장소에 넣고 번역 작업을 대기열에 넣는다.

    같은 묶음·번역 언어의 끝나지 않은 작업이 있으면 그것을 이어서 한다(멈춘 작업이면 다시 대기열로).
    반환: (작업, 새로 만들었는가)
    """
    b = lib.add_bundle(source, work_title, volume, source_lang, work_id, format)
    spec = replace(spec, export=lib.work_export(b.work_id))  # 내보내기 설정은 작품마다 기억한다
    if job := lib.unfinished_job(b.id, spec.target):
        if job.status in (PAUSED, FAILED):
            lib.resume(job.id)
        return lib.job(job.id), False
    if out is not None:
        out = Path(out).resolve()
        if out.exists() or lib.output_taken(out):
            raise ValueError(tr("출력 위치가 이미 있습니다: {p}", "The output already exists: {p}", "出力先がすでにあります: {p}", p=out))
    else:
        out = unique_output(lib, output_path(b, spec.target, spec.export), spec.export, b.kind)
    return lib.create_job(b.id, spec, out), True


def unique_output(lib: Library, path: Path, opts, kind: str, mine: Path | None = None) -> Path:
    """원본 옆 `<이름> [ko]`가 이미 있으면 `<이름> [ko] (2)` (이전 결과나 사용자 파일을 덮어쓰지 않는다).
    mine: 그 작업의 지금 출력 (같은 자리에 다시 쓰는 것은 괜찮다)."""
    is_file = (opts.form != "same" and opts.form != "folder") or (opts.form == "same" and kind != "folder")
    stem, suffix = (path.stem, path.suffix) if is_file else (path.name, "")
    n = 1
    cand = path
    while cand != mine and (cand.exists() or lib.output_taken(cand)):
        n += 1
        cand = path.with_name(f"{stem} ({n}){suffix}")
    return cand


class JobLocks:
    """작업마다 잠금 하나: 작업 실행기와 편집 일꾼이 같은 작업의 단계를 동시에 하지 않게."""

    def __init__(self) -> None:
        self._locks: dict[int, threading.Lock] = {}
        self._guard = threading.Lock()

    def __call__(self, job_id: int) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(job_id, threading.Lock())


class Runner:
    def __init__(
        self,
        lib: Library,
        provider: Provider,
        *,
        vision: Callable[[str], object] | None = None,
        fonts: Callable[[str, bool], FontBook] | None = None,
        inpaint: Inpaint | None = None,
        segment: BubbleMask | None = None,
        events: EventBus | None = None,
        auto_resume: bool = True,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] | None = None,
        locks: JobLocks | None = None,
        fetch_assets: Callable[[list], None] | None = None,
    ):
        self.lib, self.provider = lib, provider
        self.fetch_assets = fetch_assets  # 빠진 모델·글꼴을 받는 함수 (앱). 없으면 받지 않는다
        self.locks = locks or JobLocks()
        self.events = events or EventBus()
        self.auto_resume = auto_resume
        self.clock = clock
        self._vision_factory = vision or _default_vision
        self._fonts_factory = fonts or FontBook.for_target
        self._visions: dict[str, object] = {}
        self._fonts: dict[tuple[str, bool], FontBook] = {}
        self.inpaint = inpaint or lazy_lama()
        self.segment = segment or lazy_sam()  # 말풍선 안 효과음을 지울 때 말풍선 모양
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._transient: dict[int, int] = {}  # 작업마다 연달아 일시적 오류로 기다린 횟수
        self._sleep = sleep or self._wait
        self.awake = KeepAwake()
        self._announced: tuple[int, float | None] | None = None
        self._models = threading.Lock()

    # ---------- 바깥에서 ----------
    def stop(self) -> None:
        """지금 단계가 끝나면 멈춘다. 돌던 작업은 대기열로 돌아간다."""
        self._stop.set()
        self._wake.set()

    def wake(self) -> None:
        """기다리는 중이면 바로 저장소를 다시 본다 (화면에서 재개·취소했을 때)."""
        self._wake.set()

    def run(self, until_idle: bool = True, wait_for_limit: bool = True) -> str:
        """대기열을 처리한다. 반환: idle(할 일 없음) | stopped | auth(로그인 필요) | limit(기다리지 않기로 함)

        until_idle=False면 새 작업을 기다리며 계속 돈다(앱). 다른 실행기가 돌고 있으면 RunnerBusy.
        """
        with self.lib.runner_lock():
            try:
                return self._loop(until_idle, wait_for_limit)
            finally:
                self.awake.release()

    # ---------- 안에서 ----------
    def _wait(self, seconds: float) -> None:
        self._wake.wait(max(0.0, seconds))
        self._wake.clear()

    def _emit(self, ev: JobEvent) -> None:
        self.events.publish(ev)

    def _emit_status(self, job_id: int) -> None:
        j = self.lib.job(job_id)
        self._emit(JobEvent(job_id, "status", j.status, message=j.error or j.pause_reason, resume_at=j.resume_at))

    def _loop(self, until_idle: bool, wait_for_limit: bool) -> str:
        while not self._stop.is_set():
            nxt = self.lib.next_job(self.clock())
            if nxt is None:
                self.awake.release()
                if until_idle:
                    return "idle"
                self._sleep(IDLE_POLL)
                continue
            what, job = nxt
            self.awake.hold()
            if what == "wait":
                if self._announced != (job.id, job.resume_at):
                    self._announced = (job.id, job.resume_at)
                    self._emit_status(job.id)
                if not wait_for_limit:
                    return "limit"
                self._sleep(min(WAIT_CHUNK, job.resume_at - self.clock()))
                continue
            if not self.lib.claim(job.id):
                continue
            self._emit_status(job.id)
            if self._run_job(job.id) == "auth":
                return "auth"
        return "stopped"

    def _vision(self, lang: str):
        with self._models:  # 편집 일꾼과 같이 쓴다 (모델은 한 번만 올린다)
            if lang not in self._visions:
                self._visions[lang] = self._vision_factory(lang)
            return self._visions[lang]

    def _fonts_book(self, target: str = "ko", vertical: bool = False) -> FontBook:
        with self._models:
            key = (target, vertical)
            if key not in self._fonts:
                self._fonts[key] = self._fonts_factory(target, vertical)
            return self._fonts[key]

    def pipeline(self, job_id: int, note: Callable[[str], None]) -> JobPipeline:
        return JobPipeline(self.lib, job_id, self.provider, self._vision, self._fonts_book, self.inpaint, note,
                           self.fetch_assets, self.segment)

    def _run_job(self, job_id: int) -> str | None:
        def note(msg: str) -> None:
            self._emit(JobEvent(job_id, "note", message=msg))

        result = None
        try:
            pipe = self.pipeline(job_id, note)
            while True:
                with self.locks(job_id):  # 단계마다 (그 사이에 편집 일꾼이 고친 페이지를 다시 그릴 수 있다)
                    try:
                        if self.lib.job(job_id).status != RUNNING:  # 다른 곳에서 일시정지·취소
                            break
                    except KeyError:  # 멈춘 사이 작품을 지웠다
                        break
                    if self._stop.is_set():
                        self.lib.requeue(job_id)
                        break
                    step = pipe.next_step()
                    if step is None:
                        self.lib.finish(job_id)
                        break
                    self._emit(JobEvent(job_id, "progress", RUNNING, step.stage, step.index, step.total, step.label))
                    step.run()
                    self._transient.pop(job_id, None)
        except LimitReached as e:
            until = self._limit_until(e.reset_at)
            if self.auto_resume:
                self.lib.wait(job_id, until, "limit")
            else:
                self.lib.pause(job_id, "limit")
        except AuthRequired as e:
            self.lib.pause(job_id, "auth")
            note(tr("AI 연결을 확인해 주세요: {e}", "Check the AI connection: {e}", "AI の接続を確認してください: {e}", e=e))
            result = "auth"
        except Transient as e:
            rounds = self._transient.get(job_id, 0) + 1
            if rounds >= TRANSIENT_ROUNDS:
                self._transient.pop(job_id, None)
                self.lib.pause(job_id, "transient")
                note(tr("같은 단계에서 오류가 계속 나서 멈췄습니다. 잠시 뒤 '이어서 하기'를 눌러 주세요: {e}",
                        "Stopped after the same step kept failing. Press Resume later to try again: {e}",
                        "同じ段階でエラーが続いたので止めました。しばらくしてから「再開」を押してください: {e}", e=e))
            else:
                self._transient[job_id] = rounds
                self.lib.wait(job_id, self.clock() + TRANSIENT_WAIT, "transient")
                note(tr("일시적 오류가 이어집니다: {e}", "Temporary errors keep happening: {e}", "一時的なエラーが続いています: {e}",
                        e=e))
        except SourceChanged as e:
            self.lib.fail(job_id, str(e))
        except Exception as e:  # noqa: BLE001 — 버그도 작업 하나만 실패로 두고 실행기는 계속 돈다
            self.lib.fail(job_id, describe_error(e))
            traceback.print_exc()  # 원래 오류 전체는 오류 기록(PC에만)에
            note(traceback.format_exc())
        finally:
            self.lib.settle_stopped(job_id)  # 고치기를 그만둔 끝난 작업: 멈추면 완료로 (결과는 그대로)
            try:
                j = self.lib.job(job_id)
            except KeyError:  # 마지막 단계와 이 사이에 작품을 지웠다
                j = None
            if j is not None:
                if j.status == CANCELLED:
                    self.lib.clear_staging(job_id)
                self._announced = (job_id, j.resume_at) if j.status == WAITING else None
                self._emit_status(job_id)
        return result

    def _limit_until(self, reset_at: float | None) -> float:
        now = self.clock()
        if reset_at is None:
            return now + LIMIT_UNKNOWN_WAIT
        if reset_at > 1e12:  # 밀리초로 온 경우
            reset_at /= 1000
        return max(reset_at, now) + LIMIT_MARGIN


EXPORT_DELAY = 2.0  # 끝난 작업을 고친 뒤 이만큼 조용하면 다시 내보낸다 (잇단 수정마다 내보내지 않게)


class EditWorker:
    """결과를 고치면 그 작업의 남은 일(그려 넣은 영역 읽기·번역, 화자를 고친 대사, 다시 그리기)을 대기열과 따로
    바로 한다. 다른 작품을 번역하는 중이어도 기다리지 않게. 끝난 작업은 잠깐 조용하면 다시 내보낸다.

    이 앱의 작업 실행기가 저장소 실행기 잠금을 가졌을 때만 한다(can_run). 아니면(명령줄 실행기가 돎) 끝난 작업을
    대기열로 돌려 그쪽 실행기가 하게 한다. 한도·로그인·일시적 오류로 못 하면 마찬가지로 대기열로 넘긴다.
    """

    def __init__(self, runner: Runner, can_run: Callable[[], bool] = lambda: True, delay: float = EXPORT_DELAY,
                 on_requeue: Callable[[], None] = lambda: None):
        self.runner, self.lib = runner, runner.lib
        self.can_run, self.delay, self.on_requeue = can_run, delay, on_requeue
        self._cv = threading.Condition()
        self._todo: dict[int, float] = {}  # 작업 → 마지막으로 고친 때
        self._export_only: set[int] = set()  # 밀린 내보내기만 맡은 작업: 한도·로그인으로 못 하면 대기열로 돌리지 않는다
        self._stopping = False
        self._thread = threading.Thread(target=self._loop, name="kotonoha-editor", daemon=True)
        runner.events.subscribe(self._on_runner_event)

    def _on_runner_event(self, ev: JobEvent) -> None:
        """실행기가 끝난 작업을 '완료'로 돌렸는데 고친 것을 아직 내보내지 않았으면(고치기를 그만둔 작업) 마저 내보낸다."""
        if ev.kind == "status" and ev.status == DONE and self._thread.is_alive() and not self.lib.job(ev.job_id).exported:
            self.poke(ev.job_id, requeue=False)

    def start(self) -> None:
        self._thread.start()
        # 지난번에 고친 뒤 내보내기 전에 꺼졌거나(조용히 기다리는 2초 안), 고치기를 그만둔 끝난 작업: 지금 마저 내보낸다
        for job_id in self.lib.unexported_done():
            self.poke(job_id, requeue=False)

    def stop(self, timeout: float = 3.0) -> None:
        with self._cv:
            self._stopping = True
            self._cv.notify()
        if self._thread.is_alive():
            self._thread.join(timeout)

    def poke(self, job_id: int, requeue: bool = True) -> None:
        """requeue=False: 여기서 지금 할 수 없으면 대기열로 넘기지 않고 그냥 둔다 (밀린 내보내기만 — 다음에 켤 때 다시 본다).
        고치기를 그만둔 작업이 대기열로 돌아가 그만둔 일을 다시 하지 않게."""
        if not self.can_run():
            if requeue and self.lib.reopen(job_id):
                self.on_requeue()
            return
        with self._cv:
            if requeue:
                self._export_only.discard(job_id)
            elif job_id not in self._todo:
                self._export_only.add(job_id)
            self._todo[job_id] = time.monotonic()
            self._cv.notify()

    def drain(self, job_id: int) -> None:
        """그 작업의 남은 일을 지금 이 스레드에서 끝까지 (테스트). 한도 등이 아닌 오류는 그대로 올린다."""
        self._work(job_id, export=True, strict=True)

    def _loop(self) -> None:
        while True:
            with self._cv:
                while not self._todo and not self._stopping:
                    self._cv.wait()
                if self._stopping:
                    return
                now = time.monotonic()
                ready = {j: t for j, t in self._todo.items() if now - t >= self.delay}
                busy = {j for j in self._todo if j not in ready}
            for job_id in busy:  # 고친 지 얼마 안 됨: 다시 그리기까지만 하고 내보내기는 미룬다
                self._safe(job_id, export=False, requeue=job_id not in self._export_only)
            for job_id, t in ready.items():
                with self._cv:
                    if self._todo.get(job_id) != t:  # 그새 또 고침
                        continue
                    del self._todo[job_id]
                    requeue = job_id not in self._export_only
                    self._export_only.discard(job_id)
                self._safe(job_id, export=True, requeue=requeue)
            with self._cv:
                if self._todo and not self._stopping:
                    wait = min(self.delay - (time.monotonic() - t) for t in self._todo.values())
                    self._cv.wait(max(0.05, wait))

    def _safe(self, job_id: int, export: bool, requeue: bool) -> None:
        """한 작업의 오류로 편집 일꾼 스레드가 죽지 않게 (죽으면 이번 실행 내내 고친 것이 그려지지 않는다)."""
        try:
            self._work(job_id, export=export, requeue=requeue)
        except Exception:  # noqa: BLE001
            traceback.print_exc()

    def _emit(self, ev: JobEvent) -> None:
        self.runner.events.publish(ev)

    def _work(self, job_id: int, export: bool, strict: bool = False, requeue: bool = True) -> None:
        def note(msg: str) -> None:
            self._emit(JobEvent(job_id, "note", message=msg))

        try:
            pipe = self.runner.pipeline(job_id, note)
        except KeyError:  # 그새 작품을 지웠다: 할 일이 없다
            return
        try:
            while True:
                with self.runner.locks(job_id):
                    step = pipe.next_edit_step()
                    if step is None or (step.stage == "export" and not export):
                        break
                    j = self.lib.job(job_id)
                    self._emit(JobEvent(job_id, "progress", j.status, step.stage, step.index, step.total, step.label))
                    step.run()
                    done = self.lib.job(job_id)
                    if step.stage == "export" and done.status == DONE and done.exported:
                        # 실제로 내보냈을 때만 (내보내기를 미뤘으면 먼저 그려 둔 페이지가 아직 여기에만 있다)
                        self.lib.release_staging(job_id)
                self._emit(JobEvent(job_id, "edited", self.lib.job(job_id).status, step.stage))  # 화면이 새로 그린다
        except (LimitReached, AuthRequired, Transient) as e:
            if not requeue:  # 고치기를 그만둔 작업 등: 남은 일은 다음에 켤 때 (그만둔 일을 대기열에서 다시 하지 않게)
                note(tr("지금은 고친 것을 마저 하지 못했습니다. 다음에 앱을 켤 때 이어서 합니다: {e}",
                        "Couldn't finish applying the edits now; they'll continue the next time the app starts: {e}",
                        "今は編集を反映しきれませんでした。次にアプリを起動したときに続けます: {e}", e=type(e).__name__))
                return
            if self.lib.reopen(job_id):
                self.on_requeue()
            note(tr("지금은 고친 것을 마저 하지 못해 대기열에서 이어서 합니다: {e}",
                    "Can't finish applying the edits now; the queue will continue them: {e}",
                    "今は編集を反映しきれないため、キューで続けます: {e}", e=type(e).__name__))
        except SourceChanged as e:
            note(str(e))
        except Exception as e:  # 편집 일꾼의 오류로 앱이 멈추지 않게 (고친 것은 저장소에 남는다)
            if strict:
                raise
            note(tr("고친 것을 반영하다 오류가 났습니다: {e}", "Error while applying the edits: {e}", "編集の反映中にエラーが発生しました: {e}",
                    e=f"{type(e).__name__}: {e}"))
            traceback.print_exc()


def _default_vision(lang: str):
    from .vision import Vision

    return Vision(lang)


class BackgroundRunner:
    """앱 안에서 작업 실행기를 계속 돌린다 (새 작업을 기다리며).

    상태: running | busy(다른 곳에서 실행기가 돎, 잠시 뒤 다시 잡아 본다) | auth(로그인 필요, 재개를 기다림)
    | error | stopped. 바뀔 때마다 on_state로 알린다.
    """

    BUSY_RETRY = 10.0

    def __init__(self, runner: Runner, on_state: Callable[[str], None] = lambda _: None):
        self.runner = runner
        self.on_state = on_state
        self.state = "stopped"
        self._poke = threading.Event()
        self._stopping = False
        self._thread = threading.Thread(target=self._loop, name="kotonoha-runner", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def poke(self) -> None:
        """작업을 넣거나 재개했을 때: 기다리던 실행기를 바로 깨운다."""
        self._poke.set()
        self.runner.wake()

    def stop(self, timeout: float = 3.0) -> None:
        """앱을 닫을 때. 진행 중인 단계가 길면 기다리지 않는다(다음에 켜면 그 단계부터 다시)."""
        self._stopping = True
        self.runner.stop()
        self._poke.set()
        self._thread.join(timeout)

    def _set(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self.on_state(state)

    def _loop(self) -> None:
        from .library import RunnerBusy

        while not self._stopping:
            try:
                self._set("running")
                result = self.runner.run(until_idle=False)
            except RunnerBusy:
                self._set("busy")
                self._poke.wait(self.BUSY_RETRY)
                self._poke.clear()
                continue
            except Exception:  # noqa: BLE001 — 실행기 자체의 오류로 앱이 멈추지 않게
                traceback.print_exc()
                self._set("error")
                self._poke.wait(self.BUSY_RETRY)
                self._poke.clear()
                continue
            if result == "auth":
                self._set("auth")
                self._poke.wait()
                self._poke.clear()
            elif result == "stopped":
                break
        self._set("stopped")
