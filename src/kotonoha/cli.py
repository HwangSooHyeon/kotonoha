"""명령줄 (M1). 화면 없이 묶음 하나를 번역한다.

    kotonoha-cli assets fetch [--fonts-only] [--from DIR]   # 모델·글꼴 받기 (체크섬 확인)
    kotonoha-cli assets status
    kotonoha-cli translate 원고.zip [--out 출력] [--preset balanced|quality]
                           [--analysis opus:high] [--translation sonnet:medium] [--source ja] [--target ko]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import assets
from .ai import PRESETS, ModelChoice
from .ai.provider import AuthRequired, LimitReached


def _progress(a: assets.Asset, done: int, total: int) -> None:
    pct = 100 * done // max(total, 1)
    print(f"\r  {a.name}: {pct:3d}% ({done / 1e6:.0f}/{total / 1e6:.0f} MB)", end="", flush=True)
    if done >= total:
        print()


def cmd_assets(a: argparse.Namespace) -> int:
    wanted = assets.FOR_KO_TYPESETTING if a.fonts_only else assets.ALL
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


def cmd_translate(a: argparse.Namespace) -> int:
    from .ai.claude_cli import ClaudeCodeCLI
    from .pipeline import Options, run

    need = assets.FOR_JA + assets.FOR_KO_TYPESETTING
    if miss := assets.missing(need):
        print(f"모델·글꼴 파일이 없습니다 ({len(miss)}개). 먼저 `kotonoha-cli assets fetch`를 실행하세요.", file=sys.stderr)
        return 2
    analysis, translation = PRESETS[a.preset]
    opts = Options(
        a.source, a.target, a.display,
        ModelChoice.parse(a.analysis) if a.analysis else analysis,
        ModelChoice.parse(a.translation) if a.translation else translation,
    )
    try:
        report = run(a.input, opts, ClaudeCodeCLI(), out=a.out)
    except AuthRequired as e:
        print(f"Claude Code 로그인이 필요합니다: {e}", file=sys.stderr)
        return 3
    except LimitReached as e:
        print(f"사용 한도에 걸렸습니다. 한도가 풀린 뒤 다시 실행하세요. ({e})", file=sys.stderr)  # TODO(M2): 자동 재개
        return 4
    report_path = report.output.with_name(report.output.name + ".report.json")
    report.save(report_path)
    flagged = [r for r in report.regions if r.flags]
    print(f"보고서: {report_path}")
    if flagged or report.missing:
        print(f"검토 필요: 영역 {len(flagged)}개, 위치 확인 필요 {len(report.missing)}개")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="kotonoha-cli")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("assets", help="모델·글꼴 파일")
    s.add_argument("action", choices=["fetch", "status"])
    s.add_argument("--fonts-only", action="store_true")
    s.add_argument("--from", dest="source_dir", type=Path, help="같은 구조로 받아 둔 파일이 있는 폴더에서 복사")
    s.set_defaults(func=cmd_assets)

    t = sub.add_parser("translate", help="묶음(zip/CBZ/폴더) 하나를 번역")
    t.add_argument("input", type=Path)
    t.add_argument("--out", type=Path)
    t.add_argument("--source", default="ja", choices=["ja"])  # 한국어 원문은 M6
    t.add_argument("--target", default="ko", choices=["ko"])  # 일본어·영어 식자는 M6
    t.add_argument("--display", default="ko", choices=["ko", "en", "ja"])
    t.add_argument("--preset", default="balanced", choices=sorted(PRESETS))
    t.add_argument("--analysis", help="작품 분석 모델:노력치 (예: opus:high)")
    t.add_argument("--translation", help="번역 모델:노력치 (예: sonnet:medium)")
    t.set_defaults(func=cmd_translate)

    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
