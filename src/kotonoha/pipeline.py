"""번역 파이프라인 (M1: 명령줄, 페이지 만화, 화면 없음).

    가져오기 → 감지·인식 → 작품 분석 → 페이지별 번역 → 지우기 → 식자(넘치면 짧게 다시) → 내보내기

체크포인트, 일시정지와 재개, 대기열은 M2(작업 실행기)에서 붙인다. 지금은 한 번에 끝까지 돈다.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath

import numpy as np

from . import ai
from .ai import FLAG_UNTRANSLATED, ModelChoice, PageInput, RegionInput, RegionResult, Translator
from .ai.provider import Provider, Refused
from .canvas import Canvas, canvases
from .cleaning import CleanResult, RegionToClean, clean
from .export import default_output, export
from .importing import read_bundle
from .typesetting import FontBook, Placement, TypesetResult, anchor_ellipse, default_sizes, typeset
from .vision import DetectedRegion

# 종류별 기본 처리 방식 (product-decisions "텍스트 처리")
REPLACE_KINDS = {"dialogue", "narration", "aside"}
ANNOTATE_KINDS = {"sfx", "scene_text"}
FLAG_OVERFLOW = "overflow"  # 말풍선을 넘침
FLAG_LOCATE = "locate"  # AI가 찾았지만 감지가 놓친 글자: 위치 확인 필요

Log = Callable[[str], None]


@dataclass
class Options:
    source: str = "ja"
    target: str = "ko"
    display: str = "ko"
    analysis: ModelChoice = field(default_factory=lambda: ai.PRESETS["balanced"][0])
    translation: ModelChoice = field(default_factory=lambda: ai.PRESETS["balanced"][1])


@dataclass
class RegionReport:
    id: int
    page: str
    box: list[float]
    ocr_text: str
    treatment: str  # replace | annotate | ignore | keep
    source_text: str = ""
    translation: str = ""
    kind: str = ""
    tone: str = ""
    speaker: str = ""
    addressee: str = ""
    memo: str = ""
    clean_method: str = ""
    font_size: int = 0
    flags: list[str] = field(default_factory=list)


@dataclass
class PageOutcome:
    """테스트와 점검용: 페이지마다 실제로 바꾼 범위."""

    name: str
    original: np.ndarray
    final: np.ndarray
    cleaned: CleanResult | None
    typeset: list[TypesetResult]

    def allowed(self) -> np.ndarray:
        """바뀌어도 되는 픽셀: 지운 마스크 ∪ 그린 글자 상자."""
        m = self.cleaned.changed_mask() if self.cleaned else np.zeros(self.original.shape[:2], bool)
        for t in self.typeset:
            for p in t.placed:
                x0, y0, x1, y1 = p.bbox
                m[max(0, y0) : y1, max(0, x0) : x1] = True
        return m


@dataclass
class Report:
    output: Path
    bible: dict
    regions: list[RegionReport]
    missing: list[dict]
    usage: dict
    pages: list[PageOutcome] = field(default_factory=list, repr=False)

    def save(self, path: Path) -> None:
        data = {
            "output": str(self.output),
            "bible": self.bible,
            "regions": [asdict(r) for r in self.regions],
            "missing_regions": self.missing,
            "usage": self.usage,
        }
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def capacity(ellipse, size: int) -> int:
    """타원에 이 크기로 대략 몇 글자 들어가는가 (AI에게 길이 기준으로 알려 준다)."""
    _, _, rx, ry = ellipse
    return max(2, int(math.pi * rx * ry * 0.55 / (size * size * 1.18)))


_HANGUL = re.compile(r"[가-힣]")


def already_target(text: str, target: str) -> bool:
    """이미 번역 언어로 쓰인 글자는 무시한다 (product-decisions "텍스트 처리"). M1: 한국어만 판별."""
    letters = [c for c in text if c.isalpha()]
    return target == "ko" and bool(letters) and sum(bool(_HANGUL.match(c)) for c in letters) / len(letters) > 0.5


def run(
    input_path: Path,
    opts: Options,
    provider: Provider,
    vision=None,
    fonts: FontBook | None = None,
    out: Path | None = None,
    log: Log = print,
) -> Report:
    bundle = read_bundle(input_path)
    pages = canvases(bundle)
    log(f"묶음: {bundle.source.name} — 이미지 {len(pages)}장")
    if vision is None:
        from .vision import Vision

        vision = Vision(opts.source)
    fonts = fonts or FontBook.korean()
    tr = Translator(provider, opts.source, opts.target, opts.display, opts.analysis, opts.translation)

    # 1) 감지와 인식
    found: list[tuple[Canvas, np.ndarray, list[DetectedRegion]]] = []
    inputs: list[PageInput] = []
    next_id = 1
    for n, c in enumerate(pages, 1):
        img = c.image()
        regions = vision.find_text(img)
        # 글자 수 기준은 최대·최소 크기의 중간(기하평균)으로 잡는다. 최대 크기 기준이면 세로로 긴 말풍선에서
        # 너무 적게 나와 AI가 문장을 잘라 버린다(실제 원고 시험: 30자 대사에 14자 기준 → 끝이 잘림).
        max_size, min_size = default_sizes(img.shape)
        hint_size = round(math.sqrt(max_size * min_size))
        ris = []
        for r in regions:
            ell = anchor_ellipse(r.box, r.bubble_box)
            ris.append(RegionInput(next_id, r.box, r.kind_hint, r.ocr_text, capacity(ell, hint_size)))
            next_id += 1
        found.append((c, img, regions))
        inputs.append(PageInput(n, img, ris))
        log(f"  [{n}/{len(pages)}] {c.name}: 텍스트 영역 {len(regions)}개")

    # 2) 작품 분석
    log(f"작품 분석 ({opts.analysis.model}:{opts.analysis.effort})…")
    try:
        bible = tr.analyze(inputs)
    except Refused:
        log("  작품 분석이 거절되어 설정집 없이 진행합니다.")  # TODO(M2): 구간을 나눠 다시
        bible = {}
    log(f"  인물 {len(bible.get('characters', []))}명")

    # 3) 번역 → 4) 지우기·식자
    reports: list[RegionReport] = []
    missing: list[dict] = []
    changed: dict[PurePosixPath, bytes] = {}
    outcomes: list[PageOutcome] = []
    previous: list[str] = []
    for (c, img, regions), page in zip(found, inputs, strict=True):
        log(f"번역 [{page.number}/{len(inputs)}] {c.name} ({opts.translation.model}:{opts.translation.effort})…")
        result = tr.translate_page(page, bible, previous)
        missing += [asdict(m) | {"flags": [FLAG_LOCATE]} for m in result.missing]
        ordered = sorted((result.regions[r.id] for r in page.regions), key=lambda x: x.reading_order)
        lines = [f"{x.speaker or '?'}: {x.source_text} → {x.translation}" for x in ordered if x.is_text and x.translation]
        previous = lines or previous  # 글자 없는 페이지는 흐름을 끊지 않는다
        outcome, page_reports = render_page(c, img, regions, page, result.regions, opts, fonts, tr)
        reports += page_reports
        outcomes.append(outcome)
        if outcome.cleaned is not None:
            for o in c.write_back(outcome.final):
                changed[o.rel_path] = o.data

    # 5) 내보내기
    out = export(bundle, changed, out or default_output(bundle, opts.target))
    usage = {
        "calls": len(tr.calls),
        "wall_s": round(sum(x.wall_s for x in tr.calls), 1),
        "cost_usd_equivalent": round(sum(x.cost_usd or 0 for x in tr.calls), 4),
    }
    log(f"완료: {out} (호출 {usage['calls']}회, API 환산 ${usage['cost_usd_equivalent']})")
    return Report(out, bible, reports, missing, usage, outcomes)


def _treatment(r: RegionResult, target: str) -> str:
    if not r.is_text or already_target(r.source_text, target):
        return "ignore"
    if FLAG_UNTRANSLATED in r.flags or not r.translation:
        return "keep"
    return "replace" if r.kind in REPLACE_KINDS else "annotate" if r.kind in ANNOTATE_KINDS else "replace"


def render_page(
    c: Canvas,
    img: np.ndarray,
    regions: list[DetectedRegion],
    page: PageInput,
    results: dict[int, RegionResult],
    opts: Options,
    fonts: FontBook,
    tr: Translator,
) -> tuple[PageOutcome, list[RegionReport]]:
    reports: dict[int, RegionReport] = {}
    replace: list[tuple[RegionInput, DetectedRegion, RegionResult]] = []
    annotate: list[tuple[RegionInput, DetectedRegion, RegionResult]] = []
    for ri, det in zip(page.regions, regions, strict=True):
        res = results[ri.id]
        t = _treatment(res, opts.target)
        reports[ri.id] = RegionReport(
            ri.id, c.name, list(ri.box), ri.ocr_text, t, res.source_text, res.translation, res.kind, res.tone,
            res.speaker, res.addressee, res.memo, flags=list(res.flags),
        )
        if t == "replace":
            replace.append((ri, det, res))
        elif t == "annotate":
            annotate.append((ri, det, res))
    if not replace and not annotate:
        return PageOutcome(c.name, img, img, None, []), list(reports.values())

    cleaned = clean(img, [RegionToClean(det.box, det.glyph) for _, det, _ in replace])
    max_size, min_size = default_sizes(img.shape)
    placements = []
    for (ri, det, res), rc in zip(replace, cleaned.regions, strict=True):
        reports[ri.id].clean_method = rc.method
        role = "shout" if res.tone == "shout" else "dialogue"
        placements.append(Placement(ri.id, res.translation, anchor_ellipse(det.box, det.bubble_box), rc.ink, rc.stroke, role))

    typesets: list[TypesetResult] = []
    first = typeset(cleaned.image, placements, fonts, (max_size, min_size))
    typesets.append(first)
    image = first.image
    if first.overflow:
        # 넘치면: 더 짧은 번역을 받아 다시 → 그래도 넘치면 테두리를 둘러 넘치게 그리고 검토 필요 표시
        over = [p for p in placements if p.region_id in first.overflow]
        shorter = tr.shorten([(p.region_id, p.text, capacity(p.ellipse, min_size)) for p in over])
        for p in over:
            if p.region_id in shorter:
                p.text = shorter[p.region_id]
                reports[p.region_id].translation = p.text
        again = typeset(image, over, fonts, (max_size, min_size), force=True)
        typesets.append(again)
        image = again.image
        for pl in again.placed:
            if pl.overflow:
                reports[pl.region_id].flags.append(FLAG_OVERFLOW)
    for t in typesets:
        for pl in t.placed:
            reports[pl.region_id].font_size = pl.size

    if annotate:
        # 효과음·배경 글자 주석: 원문은 두고, 옆에 작은 글씨와 흰 테두리로 (TODO(M6): 빈 쪽 고르기)
        notes = []
        for ri, det, res in annotate:
            x0, _, x1, y1 = det.box
            w = max(x1 - x0, min_size * 6)
            notes.append(Placement(ri.id, res.translation, ((x0 + x1) / 2, y1 + min_size, w / 2, min_size * 1.6),
                                   (0, 0, 0), (255, 255, 255), "annotation"))
        ann = typeset(image, notes, fonts, (round(min_size * 1.2), min_size), force=True)
        typesets.append(ann)
        image = ann.image
        for pl in ann.placed:
            reports[pl.region_id].font_size = pl.size

    return PageOutcome(c.name, img, image, cleaned, typesets), list(reports.values())
