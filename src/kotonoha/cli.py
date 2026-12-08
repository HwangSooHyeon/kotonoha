"""명령줄. 화면(M3) 전까지 번역 작업을 넣고 돌리고 멈추는 창구다.

    kotonoha-cli assets fetch [--fonts-only] [--from DIR]   # 모델·글꼴 받기 (체크섬 확인)
    kotonoha-cli assets status
    kotonoha-cli translate 원고.zip [--out 출력] [--work 작품] [--volume 2] [--preset balanced|quality|economy]
                           [--analysis opus:high] [--translation sonnet:medium] [--pilot 10] [--no-wait]
    kotonoha-cli run [--no-wait]          # 대기열 처리 (꺼졌던 작업, 한도로 멈춘 작업 이어서)
    kotonoha-cli jobs                     # 작업 목록
    kotonoha-cli pause|resume|cancel|approve 번호   # approve: 시험 번역을 승인하고 나머지를 대기열로
    kotonoha-cli bible 작품번호            # 설정집 (JSON). 고치기는 앱의 설정집 화면에서

같은 원고로 translate를 다시 실행하면 끝나지 않은 작업을 이어서 한다. 저장소 위치는 --library로 바꾼다.
Claude 연결은 앱에서 고른 것을 따른다 (Claude Code 로그인, 또는 키체인에 저장한 API 키).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import assets
from .ai import PRESETS, ModelChoice
from .library import CANCELLED, DONE, FAILED, PAUSED, PILOT_PAGES, RUNNING, WAITING, JobSpec, Library, RunnerBusy

EXIT_FAILED, EXIT_ASSETS, EXIT_AUTH, EXIT_LIMIT = 1, 2, 3, 4

STATUS_KO = {
    "queued": "대기", RUNNING: "진행 중", WAITING: "한도 대기", PAUSED: "일시정지", DONE: "완료",
    FAILED: "실패", CANCELLED: "취소됨",
}
STAGE_KO = {"detect": "감지·인식", "analyze": "작품 분석", "translate": "번역", "render": "지우기·식자", "export": "내보내기",
            "revise": "설정집 반영", "pilot": "시험 번역 확인"}


def _progress(a: assets.Asset, done: int, total: int) -> None:
    pct = 100 * done // max(total, 1)
    print(f"\r  {a.name}: {pct:3d}% ({done / 1e6:.0f}/{total / 1e6:.0f} MB)", end="", flush=True)
    if done >= total:
        print()


def _clock(t: float | None) -> str:
    return time.strftime("%m-%d %H:%M", time.localtime(t)) if t else "?"


def cmd_assets(a: argparse.Namespace) -> int:
    fonts = list(dict.fromkeys(f for fs in assets.TYPESETTING.values() for f in fs))
    wanted = fonts if a.fonts_only else assets.ALL
    if a.action == "status":
        miss = assets.missing(wanted)
        print(f"데이터 폴더: {assets.data_dir()}")
        for x in wanted:
            print(f"  {'없음' if x in miss else '있음'}  {x.name}  ({x.size / 1e6:.0f} MB, {x.license})")
        return 1 if miss else 0
    miss = assets.missing(wanted)
    if not miss:
        print("모두 받아 두었습니다.")
        return 0
    print(f"받을 파일 {len(miss)}개, {sum(x.size for x in miss) / 1e6:.0f} MB → {assets.data_dir()}")
    assets.fetch(miss, progress=_progress, source_dir=a.source_dir)
    return 0


def _need_assets(source: str = "ja", target: str = "ko") -> bool:
    if miss := assets.missing(assets.needed(source, target)):
        print(f"모델·글꼴 파일이 없습니다 ({len(miss)}개). 먼저 `kotonoha-cli assets fetch`를 실행하세요.", file=sys.stderr)
        return True
    return False


def cmd_translate(a: argparse.Namespace) -> int:
    from .importing import ImportError_
    from .jobs import enqueue

    if _need_assets(a.source, a.target):
        return EXIT_ASSETS
    analysis, translation = PRESETS[a.preset]
    spec = JobSpec(
        a.target, a.display,
        ModelChoice.parse(a.analysis) if a.analysis else analysis,
        ModelChoice.parse(a.translation) if a.translation else translation,
        max(0, a.pilot),
    )
    lib = Library.open(a.library)
    fmt = a.format
    if fmt == "auto":
        from .importing import read_bundle
        from .importplan import estimate_format

        try:
            fmt = estimate_format(read_bundle(a.input))
        except ImportError_ as e:
            print(e, file=sys.stderr)
            return EXIT_FAILED
    try:
        job, new = enqueue(lib, a.input, spec, out=a.out, work_title=a.work, volume=a.volume, source_lang=a.source,
                           format=fmt)
    except (ImportError_, ValueError) as e:
        print(e, file=sys.stderr)
        return EXIT_FAILED
    if new:
        print(f"작업 #{job.id}을 대기열에 넣었습니다: {a.input} → {job.output}")
    else:
        p = lib.progress(job.id)
        print(f"작업 #{job.id}을 이어서 합니다 (번역 {p['translated']}/{p['total']}쪽 끝남): → {job.output}")
    return _run(lib, a.no_wait)


def cmd_run(a: argparse.Namespace) -> int:
    if _need_assets():
        return EXIT_ASSETS
    return _run(Library.open(a.library), a.no_wait)


class _Printer:
    """작업 실행기 알림 → 터미널 출력. 작업이 끝나면 출력 옆에 보고서를 쓴다."""

    def __init__(self, lib: Library):
        self.lib = lib
        self.started = 0
        self.failed: list[int] = []

    def __call__(self, ev) -> None:
        if ev.kind == "note":
            print(f"  {ev.message}")
        elif ev.kind == "progress":
            job = self.lib.job(ev.job_id)
            if ev.stage == "analyze":
                m = job.spec.analysis
                print(f"작품 분석 ({m.model}:{m.effort})…")
            elif ev.stage == "export":
                print(f"내보내기 → {job.output}")
            elif ev.stage == "revise":
                print(f"설정집 반영: 다시 번역할 대사 {ev.total}개 가운데 {ev.index}개 ({job.spec.translation.model})")
            elif ev.stage == "pilot":
                pass
            else:
                indent = "" if ev.stage == "translate" else "  "
                extra = f" ({job.spec.translation.model}:{job.spec.translation.effort})" if ev.stage == "translate" else ""
                print(f"{indent}{STAGE_KO[ev.stage]} [{ev.index}/{ev.total}] {ev.label}{extra}")
        elif ev.kind == "status":
            self._status(ev)

    def _status(self, ev) -> None:
        job = self.lib.job(ev.job_id)
        if ev.status == RUNNING:
            self.started += 1
            print(f"작업 #{job.id} 시작: {self.lib.bundle(job.bundle_id).source.name}")
        elif ev.status == WAITING and ev.message == "limit":
            print(f"사용 한도에 걸렸습니다. {_clock(ev.resume_at)}에 자동으로 이어서 합니다. "
                  "(Ctrl+C로 멈춰도 나중에 `kotonoha-cli run`으로 이어집니다)")
        elif ev.status == WAITING:
            print(f"일시적 오류가 이어져 {_clock(ev.resume_at)}에 다시 시도합니다.")
        elif ev.status == PAUSED and ev.message == "pilot":
            p = self.lib.progress(job.id)
            print(f"작업 #{job.id} 시험 번역 {p['pilot']}쪽이 끝났습니다. 앱의 결과 보기와 설정집 화면에서 확인한 뒤,\n"
                  f"  `kotonoha-cli approve {job.id}`로 승인하면 나머지를 번역합니다.")
        elif ev.status == PAUSED:
            why = {"auth": "AI 연결(로그인·API 키)이 필요합니다", "limit": "사용 한도(자동 재개 꺼짐)",
                   "user": "사용자가 멈춤"}.get(ev.message, ev.message)
            print(f"작업 #{job.id} 일시정지: {why}. `kotonoha-cli resume {job.id}`로 다시 시작합니다.")
        elif ev.status == FAILED:
            self.failed.append(job.id)
            print(f"작업 #{job.id} 실패: {job.error}\n  고친 뒤 `kotonoha-cli resume {job.id}`로 이어서 할 수 있습니다.",
                  file=sys.stderr)
        elif ev.status == CANCELLED:
            print(f"작업 #{job.id} 취소됨")
        elif ev.status == DONE:
            report = self.lib.report(job.id)
            path = job.output.with_name(job.output.name + ".report.json")
            path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            u = report["usage"]
            print(f"완료: {job.output} (호출 {u['calls']}회, API 환산 ${u['cost_usd_equivalent']})")
            print(f"보고서: {path}")
            flagged = [r for r in report["regions"] if r["flags"]]
            if flagged or report["missing_regions"]:
                print(f"검토 필요: 영역 {len(flagged)}개, 위치 확인 필요 {len(report['missing_regions'])}개")


def _run(lib: Library, no_wait: bool) -> int:
    from .chatgpt import ChatGPTAuth, ChatGPTStore
    from .connect import OPENAI_KEYRING_USER, KeyStore, Settings, make_provider
    from .jobs import Runner

    make = make_provider(Settings.load, KeyStore(), KeyStore(OPENAI_KEYRING_USER), ChatGPTAuth(ChatGPTStore()))
    runner = Runner(lib, make())
    printer = _Printer(lib)
    runner.events.subscribe(printer)
    try:
        result = runner.run(until_idle=True, wait_for_limit=not no_wait)
    except RunnerBusy:
        print("다른 곳(앱이나 다른 터미널)에서 작업 실행기가 돌고 있습니다. 대기열은 거기서 이어서 처리됩니다.")
        return 0
    except KeyboardInterrupt:
        print("\n멈췄습니다. `kotonoha-cli run`으로 이어서 할 수 있습니다.", file=sys.stderr)
        return 130
    if result == "auth":
        return EXIT_AUTH
    if result == "limit":
        print("사용 한도로 기다리는 작업이 있습니다. 한도가 풀린 뒤 `kotonoha-cli run`을 실행하세요.")
        return EXIT_LIMIT
    if not printer.started:
        print("대기열에 할 일이 없습니다. (`kotonoha-cli jobs`로 작업 목록을 봅니다)")
    return EXIT_FAILED if printer.failed else 0


def cmd_jobs(a: argparse.Namespace) -> int:
    lib = Library.open(a.library)
    lib.try_recover()
    jobs = lib.jobs()
    if not jobs:
        print("작업이 없습니다.")
    for j in jobs:
        p = lib.progress(j.id)
        b = lib.bundle(j.bundle_id)
        status = STATUS_KO.get(j.status, j.status)
        if j.status == WAITING:
            status += f" ({_clock(j.resume_at)}에 재개)"
        elif j.status == PAUSED and j.pause_reason:
            status += f" ({j.pause_reason})"
        print(f"#{j.id:<4} {status:<10} {b.source.name} → {j.spec.target}  "
              f"번역 {p['translated']}/{p['total']} · 식자 {p['rendered']}/{p['total']}  {j.output}")
        if j.error:
            print(f"      오류: {j.error}")
    return 0


def cmd_control(a: argparse.Namespace) -> int:
    lib = Library.open(a.library)
    lib.try_recover()
    try:
        was = lib.job(a.job_id).status
    except KeyError:
        print(f"작업 #{a.job_id}이 없습니다.", file=sys.stderr)
        return EXIT_FAILED
    ok = {"pause": lib.pause, "resume": lib.resume, "cancel": lib.cancel, "approve": lib.approve_pilot}[a.cmd](a.job_id)
    if not ok:
        print(f"작업 #{a.job_id}은 지금 {STATUS_KO.get(was, was)} 상태라 {a.cmd}할 수 없습니다.", file=sys.stderr)
        return EXIT_FAILED
    if was == RUNNING and a.cmd in ("pause", "cancel"):
        print("지금 하던 단계가 끝나면 멈춥니다.")
    elif a.cmd in ("resume", "approve"):
        print(f"작업 #{a.job_id}을 대기열에 넣었습니다. `kotonoha-cli run`으로 처리합니다.")
    return 0


def cmd_bible(a: argparse.Namespace) -> int:
    lib = Library.open(a.library)
    rec = lib.latest_bible(a.work_id, a.target)
    if rec is None:
        print(f"작품 #{a.work_id}에는 아직 설정집이 없습니다 (작품 분석이 끝나면 생깁니다).", file=sys.stderr)
        return EXIT_FAILED
    print(json.dumps({"version": rec.version, "origin": rec.origin, "data": rec.data}, ensure_ascii=False, indent=2))
    return 0


def _utf8_output() -> None:
    """윈도우에서 출력을 파일이나 파이프로 돌리면 지역 코드 페이지(cp1252 등)로 써서 한국어에서 죽는다."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def main(argv: list[str] | None = None) -> int:
    _utf8_output()
    ap = argparse.ArgumentParser(prog="kotonoha-cli")
    ap.add_argument("--library", type=Path, help="작품 저장소 폴더 (기본: 앱 데이터 폴더의 library)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("assets", help="모델·글꼴 파일")
    s.add_argument("action", choices=["fetch", "status"])
    s.add_argument("--fonts-only", action="store_true")
    s.add_argument("--from", dest="source_dir", type=Path, help="같은 구조로 받아 둔 파일이 있는 폴더에서 복사")
    s.set_defaults(func=cmd_assets)

    t = sub.add_parser("translate", help="묶음(zip/CBZ/폴더) 하나를 번역 (끝나지 않은 작업이 있으면 이어서)")
    t.add_argument("input", type=Path)
    t.add_argument("--out", type=Path)
    t.add_argument("--work", help="작품 제목 (같은 제목의 작품에 묶음을 더한다. 기본: 원고 이름)")
    t.add_argument("--volume", type=float, help="권수 (같은 작품은 이 순서로 번역)")
    t.add_argument("--source", default="ja", choices=["ja", "ko"])
    t.add_argument("--target", default="ko", choices=["ko", "ja", "en"])
    t.add_argument("--format", default="auto", choices=["auto", "paged", "webtoon"],
                   help="페이지 만화 | 웹툰 (조각을 화마다 이어 붙인다). auto: 이미지 크기로 추정")
    t.add_argument("--display", default="ko", choices=["ko", "en", "ja"])
    t.add_argument("--preset", default="balanced", choices=sorted(PRESETS))
    t.add_argument("--analysis", help="작품 분석 모델:노력치 (예: opus:high)")
    t.add_argument("--translation", help="번역 모델:노력치 (예: sonnet:medium)")
    t.add_argument("--pilot", type=int, default=PILOT_PAGES,
                   help=f"새 이야기마다 먼저 번역하고 멈출 페이지 수 (기본 {PILOT_PAGES}, 0이면 멈추지 않음)")
    t.add_argument("--no-wait", action="store_true", help="사용 한도에 걸리면 기다리지 않고 끝낸다 (나중에 run)")
    t.set_defaults(func=cmd_translate)

    r = sub.add_parser("run", help="대기열 처리 (꺼졌던 작업, 한도로 멈춘 작업을 이어서)")
    r.add_argument("--no-wait", action="store_true")
    r.set_defaults(func=cmd_run)

    sub.add_parser("jobs", help="작업 목록").set_defaults(func=cmd_jobs)
    for name in ("pause", "resume", "cancel", "approve"):
        c = sub.add_parser(name)
        c.add_argument("job_id", type=int)
        c.set_defaults(func=cmd_control)

    bb = sub.add_parser("bible", help="작품의 설정집 (JSON)")
    bb.add_argument("work_id", type=int)
    bb.add_argument("--target", default="ko")
    bb.set_defaults(func=cmd_bible)

    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
