"""번역 파이프라인: 번역 작업 하나의 단계들 (v1-plan 2.8 "단계 순서").

    감지·인식(페이지마다) → 작품 분석 → [번역 → 지우기·식자](시험 번역할 페이지마다) → (시험 번역에서 멈춤)
      → [번역 → 지우기·식자](나머지 페이지마다) → 내보내기
    설정집을 고치면: 영향받은 대사 다시 번역 → 그 페이지 다시 그리기 → 다시 내보내기

    pipe = JobPipeline(lib, job_id, provider, vision, fonts)
    while step := pipe.next_step():
        step.run()

다음 단계는 저장소에 남은 결과를 보고 고른다. 단계 하나의 결과는 한 트랜잭션에 저장되므로, 프로세스가 어디서
죽어도 다시 만들면 끝난 단계를 건너뛰고 이어서 한다. 일시정지·한도·대기열은 작업 실행기(jobs)가 맡는다.

시험 번역(ADR-0006): 작품 분석이 찾은 새 이야기마다 앞 `spec.pilot`페이지만 먼저 번역하고, 작업을 멈춘다
(pause_reason=pilot). 승인하면 나머지를 한다. 시험분은 그대로 최종 결과에 쓴다.

결과를 고치면(editing.py) 할 일이 저장소에 남는다: 사람이 그린 영역 읽기 → 화자를 고친 대사 다시 번역 →
번역이 없는 영역만 번역 → 그 페이지 다시 그리기 → 다시 내보내기. 편집 일꾼은 `next_edit_step`으로 이것만 한다.
다시 그릴 때 지울 영역과 붓이 그대로면 지난번 지운 자리 조각을 다시 쓰고, 그대로인 대사는 지난번 크기로 그린다.

TODO: 표지·판권 페이지 인식 단계. TODO(M8): 번역과 지우기를 겹쳐 돌리기.
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import math
import os
import re
import statistics
import zipfile
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path, PurePosixPath

import cv2
import numpy as np
from PIL import Image

from . import ai, assets
from . import bible as B
from .ai import (
    FLAG_PARTICLE,
    FLAG_REDO,
    FLAG_REFUSED,
    FLAG_STALE,
    FLAG_UNTRANSLATED,
    PageInput,
    RegionInput,
    RegionResult,
    ReviseItem,
    ShortenItem,
    Translator,
)
from .ai.provider import BadOutput, Provider, Refused, Transient
from .canvas import Canvas
from .cleaning import (
    BUBBLE_ERASE_V,
    GLYPH_ERASE_V,
    Brush,
    BubbleMask,
    CleanResult,
    Inpaint,
    RegionClean,
    RegionToClean,
    clean,
)
from .export import export, out_name
from .i18n import tr
from .importing import Bundle, ImportError_, read_bundle
from .korean import fix_particles, keeps_voice, particle_errors, rename
from .library import (
    CANCELLED,
    DONE,
    PILOT_PENDING,
    CanvasRec,
    Job,
    JobCanvas,
    Library,
    Patch,
    RegionRec,
    SceneRec,
    StaleLine,
    TranslationRec,
)
from .library import Brush as BrushRec
from .typesetting import (
    SOURCE_SIZE_MAX,
    Area,
    Ellipse,
    FontBook,
    Placement,
    TypesetResult,
    anchor_ellipse,
    as_area,
    bubble_area,
    default_sizes,
    source_size,
    stroke_width,
    typeset,
)
from .vision import Box, DetectedRegion, GlyphMask

# 종류별 기본 처리 방식 (product-decisions "텍스트 처리")
REPLACE_KINDS = {"dialogue", "narration", "aside"}
ANNOTATE_KINDS = {"sfx", "scene_text"}
FLAG_OVERFLOW = "overflow"  # 말풍선을 넘침
FLAG_LOCATE = "locate"  # AI가 찾았지만 감지가 놓친 글자: 위치 확인 필요
REVISE_BATCH = 40  # 다시 번역 호출 하나에 넣는 대사 수 (같은 이야기끼리)
UNIT_RATIO = 1.6  # 웹툰: 번역 호출 하나에 보내는 창의 높이 = 폭 × 이 값 (0단계 검증 5: 스트립을 통째로 보내면 글자를 못 읽는다)
SCENES_PER_CHARACTER = 2

Note = Callable[[str], None]


def work_names(raw: dict, target: str) -> dict[str, dict[str, str]]:
    """작품 분석의 work_names → {언어: {"title", "author"}} (서재 검색용). 번역 언어가 영어면 한 칸으로 합친다."""
    w = raw.get("work_names") if isinstance(raw, dict) else None
    if not isinstance(w, dict):
        return {}
    out: dict[str, dict[str, str]] = {}
    for lang, t, a in ((target, "title_target", "author_target"), ("en", "title_english", "author_english")):
        got = {k: v.strip() for k, f in (("title", t), ("author", a)) if isinstance(v := w.get(f), str) and v.strip()}
        if got:
            out[lang] = got | out.get(lang, {})  # 영어로 번역하면 번역 언어 칸이 먼저
    return out


class SourceChanged(Exception):
    """원본이 감지할 때와 다르거나 없어졌다. 원본을 되돌려 놓고 다시 시작하면 이어서 한다."""


@dataclass
class RegionReport:
    id: int  # 페이지 안 번호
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
    ink: tuple | None = None
    stroke: tuple | None = None
    text_bbox: tuple | None = None  # 그린 번역문 전체의 상자


@dataclass
class RegionStyle:
    """사람이 고친 처리 방식·배치(편집 1·2단계)와 지난번 배치. 다시 그릴 때 쓴다."""

    treatment: str = ""  # 사람이 고른 처리 방식 (replace | annotate | ignore). ''면 자동
    size: int | None = None  # 사람이 정한 글자 크기
    role: str = ""  # 사람이 고른 글꼴 역할 (dialogue | shout)
    box: Box | None = None  # 사람이 정한 글자 상자 (글자는 이 상자에 내접한 타원 안에 넣는다)
    pinned: int = 0  # 지난번에 그린 크기: 번역문과 배치가 그대로면 그 크기로 똑같이 그린다
    human_text: bool = False  # 사람이 쓴 번역문: 넘쳐도 더 짧은 번역을 받지 않는다
    reviewed: bool = False  # 사람이 확인함: 넘쳐도 검토 필요 표시를 붙이지 않는다

    @property
    def may_shorten(self) -> bool:
        return not self.pinned and not self.human_text

    @classmethod
    def of(cls, t: TranslationRec) -> RegionStyle:
        e = t.edit
        return cls(e.get("treatment", ""), e.get("size"), e.get("role", ""),
                   tuple(e["box"]) if e.get("box") else None, t.font_size, bool(e.get("text")),
                   bool(t.result.translation) and e.get("reviewed") == t.result.translation)


@dataclass
class PageOutcome:
    """페이지마다 실제로 바꾼 범위."""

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


# 같은 넓이에 들어가는 글자 수 (한글·가나 = 1). 영어 글자는 폭이 좁다
CHARS_PER_CELL = {"en": 1.9}


def capacity(ellipse, size: int, target: str = "ko") -> int:
    """타원에 이 크기로 대략 몇 글자 들어가는가 (AI에게 길이 기준으로 알려 준다)."""
    _, _, rx, ry = ellipse
    return max(2, int(math.pi * rx * ry * 0.55 / (size * size * 1.18) * CHARS_PER_CELL.get(target, 1.0)))


def line_capacity(ellipse, size: int, target: str = "ko") -> int:
    """타원의 가장 넓은 줄에 이 크기로 몇 글자 들어가는가. 식자는 어절 안에서 끊지 않으므로, 이보다 긴 어절이 있으면
    글자를 줄인다 (제품 결정 "좁은 말풍선": AI에게 알려서 짧은 낱말을 고르게 한다)."""
    l0, r0 = as_area(ellipse).hext()
    return max(1, int((r0 - l0) / size * CHARS_PER_CELL.get(target, 1.0)))


SHORTEN_WHEN = 0.8  # 원문 크기를 아는 가로쓰기 대사가 원문 크기의 이 비율보다 작게 들어가면 더 짧은 번역을 받아 본다
SHORTEN_GAIN = 1.15  # 짧게 받은 번역이 이만큼 이상 커질 때만 쓴다


SHORTEN_MIN_LINE = 3  # 한 줄에 이보다 적게 들어가는 말풍선은 줄여 달라고 하지 않는다 (「무리야……」 2자: 한국어로는 못 줄였다)


def _narrow(p: Placement, size: int | None, target: str) -> bool:
    """좁은 말풍선 때문에 원문보다 많이 작아졌고, 한 줄보다 긴 어절이 있어 짧은 말로 바꾸면 커질 수 있는 대사
    (효과음·주석·세로쓰기는 빼고)."""
    if not (size and p.target and not p.vertical and target != "ja" and p.role in ("dialogue", "shout")
            and size < p.target * SHORTEN_WHEN):
        return False
    line = line_capacity(p.area(), p.target, target)
    return line >= SHORTEN_MIN_LINE and any(len(w) > line for w in p.text.split())


def _shorten(asks: list[Placement], overflow: list[int], results: dict[int, RegionResult], image: np.ndarray,
             book: FontBook, sizes: tuple[int, int], target: str, tr: Translator, bible: dict | None,
             reports: dict[int, RegionReport]) -> bool:
    """더 짧은 번역을 한 번에 받아, 쓸 만한 것만 배치에 넣는다. 하나라도 바꿨으면 True.
    한국어는 높임·이름·조사를 지켰는지 본다 (줄이다가 말투가 바뀌면 버린다)."""
    min_size = sizes[1]
    items = []
    for p in asks:
        res = results[p.region_id]
        over = p.region_id in overflow
        line = line_capacity(p.area(), p.target, target) if p.target and not p.vertical and target != "ja" else 0
        items.append(ShortenItem(p.region_id, p.text, capacity(p.ellipse, min_size, target) if over else len(p.text),
                                 line, res.source_text, res.speaker, res.addressee))
    shorter = tr.shorten(items, B.excerpt(bible, list(results.values())) if bible else None)
    names = B.names(bible) if bible else []
    changed = False
    for p in asks:
        new = shorter.get(p.region_id)
        if not new or new == p.text or (target == "ko" and not keeps_voice(p.text, new, names)):
            continue
        if p.region_id not in overflow:  # 좁은 말풍선: 실제로 충분히 커질 때만
            trial = dataclasses.replace(p, text=new, units=None)
            before = typeset(image, [p], book, sizes).placed
            after = typeset(image, [trial], book, sizes).placed
            if not after or not before or after[0].size < before[0].size * SHORTEN_GAIN:
                continue
        p.text, p.units = new, None
        reports[p.region_id].translation = new
        changed = True
    return changed


def hint_size(image_shape) -> int:
    """글자 수 기준 크기: 최대·최소 크기의 중간(기하평균). 최대 크기 기준이면 세로로 긴 말풍선에서
    너무 적게 나와 AI가 문장을 잘라 버린다(M1 실제 원고 시험: 30자 대사에 14자 기준 → 끝이 잘림)."""
    max_size, min_size = default_sizes(image_shape)
    return round(math.sqrt(max_size * min_size))


_SCRIPT = {"ko": re.compile(r"[가-힣]"), "ja": re.compile(r"[ぁ-ゖァ-ヺ]"), "en": re.compile(r"[A-Za-z]")}
_SHARE = {"ko": 0.5, "ja": 0.3, "en": 0.8}  # 일본어는 한자가 섞여서 가나 비율이 낮다


def already_target(text: str, target: str) -> bool:
    """이미 번역 언어로 쓰인 글자는 무시한다 (product-decisions "텍스트 처리")."""
    letters = [c for c in text if c.isalpha()]
    if not letters or target not in _SCRIPT:
        return False
    return sum(bool(_SCRIPT[target].match(c)) for c in letters) / len(letters) > _SHARE[target]


@dataclass
class Step:
    stage: str  # detect | analyze | revise | translate | render | pilot | export
    index: int  # 1부터
    total: int
    label: str  # 페이지 이름 등
    run: Callable[[], None]


class JobPipeline:
    def __init__(
        self,
        lib: Library,
        job_id: int,
        provider: Provider,
        vision: Callable[[str], object],
        fonts: Callable[[str, bool], FontBook],
        inpaint: Inpaint | None = None,
        note: Note = print,
        fetch_assets: Callable[[list], None] | None = None,
        segment: BubbleMask | None = None,
    ):
        """fetch_assets: 빠진 모델·글꼴 파일을 받는 함수 (앱). None이면 받지 않는다 (시험, 명령줄은 미리 받는다).
        segment: 말풍선 모양을 잡는 모델 (cleaning.bubble_fill). None이면 규칙으로만 지운다."""
        self.lib, self.job_id = lib, job_id
        self.fetch_assets = fetch_assets
        job = lib.job(job_id)
        self.rec = lib.bundle(job.bundle_id)
        spec = job.spec
        self.tr = Translator(provider, self.rec.source_lang, spec.target, spec.display, spec.analysis, spec.translation)
        self.vision, self.fonts, self.inpaint, self.note = vision, fonts, inpaint, note
        self.segment = segment
        self._bundle: Bundle | None = None

    # ---------- 다음 단계 고르기 ----------
    def _assets_step(self, target: str) -> Step | None:
        """이 묶음의 원문·번역 언어에 필요한 모델·글꼴이 없으면 먼저 받는다 (처음 쓰는 언어)."""
        if self.fetch_assets is None:
            return None
        if not (miss := assets.missing(assets.needed(self.rec.source_lang, target))):
            return None
        a = miss[0]

        def fetch() -> None:
            try:
                self.fetch_assets([a])
            except (OSError, assets.ChecksumMismatch) as e:  # 네트워크 등: 잠시 뒤 다시
                raise Transient(tr("모델 파일을 받지 못했습니다 ({n}): {e}", "Couldn't download a model file ({n}): {e}",
                                   "モデルファイルをダウンロードできませんでした ({n}): {e}", n=a.name, e=e)) from e

        return self._step("assets", 1, len(miss), None, fetch, label=a.name)

    def next_step(self) -> Step | None:
        job = self.lib.job(self.job_id)
        if step := self._assets_step(job.spec.target):
            return step
        pages = self.lib.job_canvases(self.job_id)
        n = len(pages)
        for i, p in enumerate(pages, 1):
            if not p.canvas.detected:
                return self._step("detect", i, n, p.canvas, lambda c=p.canvas: self._detect(c))
        if step := self._recognize_step():
            return step
        if job.bible_version is None:
            if self.lib.sibling_analysis(job.id) is not None:  # 같은 묶음을 다른 언어로 이미 분석함
                return self._step("analyze", 1, 1, None, self._localize)
            return self._step("analyze", 1, 1, None, self._analyze)
        if step := self._revision(job):
            return step
        if step := self._redo(job):
            return step
        pilot = job.pilot == PILOT_PENDING
        todo = [p for p in pages if p.pilot] if pilot else pages
        need = self.lib.needs_translation(self.job_id)
        for i, p in enumerate(todo, 1):
            if not p.translated:
                return self._step("translate", i, len(todo), p.canvas, lambda p=p: self._translate(p),
                                  label=self._unit_label(p))
            if step := self._page_edit(p, i, len(todo), need):
                return step
        if step := self._retry_step():
            return step
        if pilot:  # 시험분을 다 그렸다: 확인을 기다린다
            return self._step("pilot", len(todo), len(todo), None, lambda: self.lib.pause(self.job_id, "pilot"))
        if not job.exported:
            return self._step("export", 1, 1, None, self._export)
        return None

    def next_edit_step(self) -> Step | None:
        """결과를 고친 뒤 할 일만 (편집 일꾼, jobs.EditWorker): 그려 넣은 영역 읽기, 화자를 고친 대사 다시 번역,
        번역이 없는 영역만 번역, 다시 그리기, 끝난 작업이면 다시 내보내기. 페이지 번역과 작품 분석은 하지 않는다."""
        job = self.lib.job(self.job_id)
        if job.status == CANCELLED or job.bible_version is None:
            return None
        if step := self._assets_step(job.spec.target):
            return step
        if step := self._recognize_step():
            return step
        if step := self._redo(job):
            return step
        pages = [p for p in self.lib.job_canvases(self.job_id) if p.translated]
        need = self.lib.needs_translation(self.job_id)
        for i, p in enumerate(pages, 1):
            if step := self._page_edit(p, i, len(pages), need):
                return step
        if step := self._retry_step():
            return step
        if job.status == DONE and not job.exported:
            return self._step("export", 1, 1, None, self._export)
        return None

    def _retry_step(self) -> Step | None:
        """번역에 실패한 대사를 한 번 더 보내게 표시한다 (호출은 없다: 다음 단계들이 그 대사를 번역한다)."""
        if not self.lib.has_retry(self.job_id):
            return None
        return self._step("retry", 1, 1, None, lambda: self.lib.retry_failed(self.job_id))

    def _unit_label(self, p: JobCanvas) -> str:
        """웹툰 스트립이면 몇 번째 창인지 (진행 표시)."""
        c = p.canvas
        if not c.parts:
            return ""
        regs = [r for r in self.lib.regions(c.id) if not r.pending]
        units = [u for u in self.units(c, regs) if self.in_unit(regs, u)]
        done = set(self.lib.translations(self.job_id, c.id))
        k = sum(all(r.id in done for r in self.in_unit(regs, u)) for u in units)
        name = str(c.rel_path.parent) if str(c.rel_path.parent) != "." else str(c.rel_path)
        return tr("{name} · 창 {i}/{n}", "{name} · window {i}/{n}", "{name} · ウィンドウ {i}/{n}", name=name,
                  i=min(k + 1, len(units)), n=len(units)) if units else name

    def _page_edit(self, p: JobCanvas, i: int, n: int, need: dict[int, list[int]]) -> Step | None:
        """번역한 페이지에 남은 일: 번역이 없는 영역만 번역, 다시 그리기."""
        if ids := need.get(p.canvas.id):
            return self._step("translate", i, n, p.canvas, lambda: self._translate_regions(p, ids))
        if not p.rendered:
            return self._step("render", i, n, p.canvas, lambda: self._render(p.canvas))
        return None

    def _step(self, stage: str, i: int, n: int, c: CanvasRec | None, fn: Callable[[], None], label: str = "") -> Step:
        def run() -> None:
            before = len(self.tr.calls)
            try:
                fn()
            finally:  # 결과를 버리게 되더라도(한도 등) 이미 쓴 사용량은 남긴다
                self.lib.record_calls(self.job_id, stage, c.id if c else None, self.tr.calls[before:])

        return Step(stage, i, n, label or (str(c.rel_path) if c else ""), run)

    # ---------- 원본 읽기 ----------
    @property
    def bundle(self) -> Bundle:
        if self._bundle is None:
            try:
                b = read_bundle(self.rec.source)
            except (OSError, ImportError_) as e:
                raise SourceChanged(tr("원본을 읽을 수 없습니다: {p} ({e})", "Can't read the original: {p} ({e})",
                                       "元ファイルを読めません: {p} ({e})", p=self.rec.source, e=e)) from e
            expected = [f for c in self.lib.canvases(self.rec.id) for f in c.files]
            if list(b.names) != expected and b.kind == "zip":
                with suppress(ImportError_):  # 1.0.0rc2까지 가져온 zip은 그때 방식의 이름을 기억한다
                    old = read_bundle(self.rec.source, legacy=True)
                    if list(old.names) == expected:
                        b = old
            if list(b.names) != expected:
                raise SourceChanged(tr("묶음 구성이 바뀌었습니다: {p}", "The files in this volume changed: {p}",
                                       "ファイルの構成が変わりました: {p}", p=self.rec.source))
            self._bundle = b
        return self._bundle

    def _load(self, c: CanvasRec) -> tuple[Canvas, np.ndarray, str]:
        """원본을 읽고 감지할 때와 같은지 본다. 웹툰 스트립은 조각들을 이어 붙인다 (체크섬은 조각 체크섬들의 체크섬)."""
        by_name = {s.rel_path: s for s in self.bundle.images}
        srcs = [by_name[f] for f in c.files]
        try:
            datas = [s.read_bytes() for s in srcs]
        except (OSError, KeyError) as e:
            raise SourceChanged(tr("원본 이미지를 읽을 수 없습니다: {p} ({e})", "Can't read the original image: {p} ({e})",
                                   "元画像を読めません: {p} ({e})", p=c.rel_path, e=e)) from e
        shas = [hashlib.sha256(d).hexdigest() for d in datas]
        sha = shas[0] if len(shas) == 1 else hashlib.sha256("".join(shas).encode()).hexdigest()
        if c.sha256 and sha != c.sha256:
            raise SourceChanged(tr("원본 이미지가 바뀌었습니다: {p}", "The original image changed: {p}", "元画像が変わりました: {p}",
                                   p=c.rel_path))
        canvas = Canvas(srcs, datas) if c.parts else Canvas(srcs[0], datas[0])
        return canvas, canvas.image(), sha

    # ---------- 번역 단위 (웹툰 창) ----------
    @staticmethod
    def units(c: CanvasRec, regs: list[RegionRec]) -> list[tuple[int, int]]:
        """번역 호출 단위 (y0, y1). 페이지 만화는 페이지 전체. 웹툰 스트립은 폭×1.6 안팎에서, 텍스트 영역을
        자르지 않는 자리로 나눈다 (그런 자리가 없으면 목표 높이에서 자르고 영역은 가운데가 든 창에 넣는다)."""
        if not c.size:
            return [(0, 0)]
        w, h = c.size
        if not c.parts:
            return [(0, h)]
        target = max(64, int(w * UNIT_RATIO))
        spans = [(r.box[1], r.box[3]) for r in regs]
        cuts, y = [0], 0
        while h - y > target * 1.3:
            want = y + target
            best = None
            for cand in range(y + int(target * 0.6), min(h, y + int(target * 1.3)), 8):
                if any(a - 6 < cand < b + 6 for a, b in spans):
                    continue
                if best is None or abs(cand - want) < abs(best - want):
                    best = cand
            y = best if best is not None else want
            cuts.append(y)
        cuts.append(h)
        return list(pairwise(cuts))

    @staticmethod
    def in_unit(regs: list[RegionRec], unit: tuple[int, int]) -> list[RegionRec]:
        y0, y1 = unit
        return [r for r in regs if y0 <= (r.box[1] + r.box[3]) / 2 < y1 or (y1 == y0 == 0)]

    @staticmethod
    def span(regs: list[RegionRec], unit: tuple[int, int], h: int) -> tuple[int, int]:
        """창 이미지로 자를 범위: 창 + 그 창에 든 영역 전체."""
        y0, y1 = unit
        if regs:
            y0 = min(y0, int(min(r.box[1] for r in regs)) - 8)
            y1 = max(y1, int(np.ceil(max(r.box[3] for r in regs))) + 8)
        return max(0, y0), min(h, y1)

    # ---------- 단계 ----------
    def _detect(self, c: CanvasRec) -> None:
        canvas, img, sha = self._load(c)
        regions = self.vision(self.rec.source_lang).find_text(img)
        self.lib.save_detection(c.id, sha, canvas.size, regions)

    def _recognize_step(self) -> Step | None:
        """사람이 그려 넣은 영역의 글자를 읽는다 (글자 상자, 원문, 글자 마스크)."""
        pending = self.lib.pending_regions(self.rec.id)
        if not pending:
            return None
        r = pending[0]
        c = self.lib.canvas(r.canvas_id)
        return self._step("detect", 1, len(pending), c, lambda: self._recognize(r, c))

    def _recognize(self, r: RegionRec, c: CanvasRec) -> None:
        _, img, _ = self._load(c)
        self.lib.save_recognized(r.id, self.vision(self.rec.source_lang).read_region(img, r.box))

    def _analyze(self) -> None:
        job = self.lib.job(self.job_id)
        pages = self.lib.job_canvases(self.job_id)
        # AI에게 보이는 "페이지" = 번역 단위 (웹툰은 창). 번호는 묶음 전체에서 1부터
        views: list[tuple[JobCanvas, int, int, list[RegionRec]]] = []
        for p in pages:
            regs = [r for r in self.lib.regions(p.canvas.id) if not r.pending]
            for u in self.units(p.canvas, regs):
                inside = self.in_unit(regs, u)
                views.append((p, *self.span(inside, u, p.canvas.size[1] if p.canvas.size else 0), inside))
        shown = set(ai.analysis_sample(len(views)))
        inputs = []
        self._views = []  # 번호 → (캔버스, 자른 범위 위, 줄인 비율)
        loaded: tuple[int, np.ndarray] | None = None
        for i, (p, y0, y1, inside) in enumerate(views):
            img, scale = None, 1.0
            if i in shown:
                # 견본만 읽고 곧바로 줄인다 (큰 원고 수백 장을 메모리에 들고 있지 않도록)
                if loaded is None or loaded[0] != p.canvas.id:
                    loaded = (p.canvas.id, self._load(p.canvas)[1])
                full = loaded[1][y0:y1]
                img = ai.shrink(full, ai.ANALYSIS_EDGE)
                scale = img.shape[1] / full.shape[1]
            regs = [RegionInput(r.tag, (r.box[0] * scale, (r.box[1] - y0) * scale, r.box[2] * scale,
                                        (r.box[3] - y0) * scale), r.kind_hint, r.ocr_text, 0) for r in inside]
            inputs.append(PageInput(i + 1, img, regs))
            self._views.append((p, y0, y1))
        loaded = None
        prev = self.lib.latest_bible(job.work_id, job.spec.target)
        existing = B.normalize(prev.data) if prev else None
        note, raw = "", {}
        try:
            work = self.lib.work(job.work_id)
            raw = self.tr.analyze(inputs, existing, work.title, work.author)
        except Refused:  # TODO: 구간을 나눠 다시, 빠진 구간 표시
            note = "refused"
            self.note(tr("작품 분석이 거절되어 기존 설정집으로 진행합니다.", "The work analysis was refused; continuing with the existing series bible.",
                         "作品分析が拒否されたため、既存の設定集で進めます。") if existing else
                      tr("작품 분석이 거절되어 설정집 없이 진행합니다.", "The work analysis was refused; continuing without a series bible.",
                         "作品分析が拒否されたため、設定集なしで進めます。"))
        except BadOutput:
            note = "bad_output"
            self.note(tr("작품 분석 응답 형식이 깨져서 기존 설정집으로 진행합니다.",
                         "The work analysis came back malformed; continuing with the existing series bible.",
                         "作品分析の応答形式が壊れていたため、既存の設定集で進めます。") if existing else
                      tr("작품 분석 응답 형식이 깨져서 설정집 없이 진행합니다.",
                         "The work analysis came back malformed; continuing without a series bible.",
                         "作品分析の応答形式が壊れていたため、設定集なしで進めます。"))
        analysed = B.normalize(raw)
        bible = B.merge(existing, analysed) if existing else analysed
        first = {}
        for k, (p, _, _) in enumerate(self._views, 1):
            first.setdefault(p.canvas.id, k)
        stories = self._stories(raw, bible, pages, existing, first)
        known = {s["id"] for s in existing["stories"]} if existing else set()
        new = {st for st in stories.values() if st not in known} if existing else set(stories.values())
        pilot: set[int] = set()
        # 시험 번역 분량: 페이지 만화는 앞 N쪽, 웹툰은 앞 1화(스트립 하나)
        n_pilot = job.spec.pilot if self.rec.format != "webtoon" else min(1, job.spec.pilot)
        if n_pilot > 0:
            for st in new:
                pilot |= {cid for cid in [p.canvas.id for p in pages if stories[p.canvas.id] == st][:n_pilot]}
            if len(pilot) == len(pages):  # 시험분이 묶음 전체면 멈출 까닭이 없다
                pilot = set()
        rename = B.renamed_ids(existing, analysed) if existing else {}
        scenes = self._scenes(raw, bible, pages, shown, rename)
        self.lib.save_analysis(self.job_id, bible, note, stories, pilot, scenes)
        self.lib.set_work_names(job.work_id, work_names(raw, job.spec.target))

    def _localize(self) -> None:
        """같은 묶음을 다른 번역 언어로 이미 분석했으면 작품 분석을 다시 하지 않는다 (product-decisions "언어").
        그 설정집에서 원작 정보를 옮겨 와 이 언어의 기존 설정집(앞 권)에 보태고, 비어 있는 번역 방침만 채운다.
        이야기 구간은 그 작업의 것을 그대로 쓴다. 시험 번역은 이 언어에 새 이야기마다 한다."""
        job = self.lib.job(self.job_id)
        other = self.lib.job(self.lib.sibling_analysis(job.id))
        theirs_bible = self.lib.latest_bible(other.work_id, other.spec.target)  # 사람이 고친 설명까지
        src = B.source_only(B.normalize(theirs_bible.data if theirs_bible else self.lib.bible(other)))
        prev = self.lib.latest_bible(job.work_id, job.spec.target)
        existing = B.normalize(prev.data) if prev else None
        bible = B.merge(existing, src) if existing else src
        note = ""
        if B.needs_localizing(bible):
            try:
                work = self.lib.work(job.work_id)
                loc = self.tr.localize(bible, work.title, work.author)
                bible = B.localize(bible, loc)
                # 서재 검색용 이 언어의 제목·지은이 (작품 분석을 다시 하지 않으니 여기서 받는다)
                self.lib.set_work_names(job.work_id, work_names(loc, job.spec.target))
            except (Refused, BadOutput):
                note = "localize_failed"
                self.note(tr("번역 방침을 정하지 못해 원작 정보만으로 진행합니다.",
                              "Couldn't set the localization; continuing with the canon only.",
                              "翻訳方針を決められなかったため、原作情報だけで進めます。"))
        pages = self.lib.job_canvases(self.job_id)
        theirs = {p.canvas.id: p.story for p in self.lib.job_canvases(other.id)}
        stories = {p.canvas.id: theirs.get(p.canvas.id, "") for p in pages}
        known = {s["id"] for s in existing["stories"]} if existing else set()
        pilot: set[int] = set()
        n_pilot = job.spec.pilot if self.rec.format != "webtoon" else min(1, job.spec.pilot)
        if n_pilot > 0:
            for st in {s for s in stories.values() if s not in known}:
                pilot |= {cid for cid in [p.canvas.id for p in pages if stories[p.canvas.id] == st][:n_pilot]}
            if len(pilot) == len(pages):
                pilot = set()
        self.lib.save_analysis(self.job_id, bible, note, stories, pilot, [])

    @staticmethod
    def _stories(raw: dict, bible: dict, pages: list[JobCanvas], existing: dict | None,
                 first: dict[int, int] | None = None) -> dict[int, str]:
        """페이지(캔버스 id) → 이야기 id. 분석이 준 구간을 따르고, 없으면 묶음 전체를 한 이야기로 본다.
        설정집에 없는 이야기 id가 나오면 설정집에 이야기 항목을 덧붙인다.
        first: 캔버스 → AI에게 보인 첫 번호 (웹툰은 창 번호). 없으면 페이지 번호."""
        first = first or {p.canvas.id: p.canvas.idx + 1 for p in pages}
        n = max(first.values(), default=1)
        segs = sorted(
            (max(1, min(n, int(x["start_page"]))), x["story"].strip())
            for x in raw.get("segments") or []
            if isinstance(x, dict) and isinstance(x.get("story"), str) and x["story"].strip()
            and isinstance(x.get("start_page"), int)
        )
        if not segs:
            fallback = (bible["stories"][0]["id"] if bible["stories"] and not existing
                        else existing["stories"][-1]["id"] if existing and existing["stories"]
                        else bible["stories"][0]["id"] if bible["stories"] else "")
            segs = [(1, fallback)]
        have = {s["id"] for s in bible["stories"]}
        for _, sid in segs:
            if sid and sid not in have:
                have.add(sid)
                bible["stories"].append({"id": sid, "title": "", "summary": ""})
        out = {}
        for p in pages:
            num = first.get(p.canvas.id, p.canvas.idx + 1)
            out[p.canvas.id] = next((sid for start, sid in reversed(segs) if start <= num), segs[0][1])
        return out

    def _scenes(self, raw: dict, bible: dict, pages: list[JobCanvas], shown: set[int],
                rename: dict[str, str]) -> list[SceneRec]:
        """인물이 나온 곳 → 설정집 화면의 얼굴과 근거 장면. AI가 짚은 대사 번호는 꼬리표라 믿을 만하고,
        얼굴 상자는 대략이다(넉넉히 잘라 보인다). 이미지를 보낸 페이지의 얼굴만 받는다."""
        ids = {c["id"] for c in bible["characters"]}
        by_num = {k: (k - 1, p, y0, y1) for k, (p, y0, y1) in enumerate(self._views, 1)}
        out: list[SceneRec] = []
        count: dict[str, int] = {}
        for a in raw.get("appearances") or []:
            if not isinstance(a, dict):
                continue
            cid = rename.get(str(a.get("character", "")), str(a.get("character", "")))
            hit = by_num.get(a.get("page")) if isinstance(a.get("page"), int) else None
            if cid not in ids or hit is None or count.get(cid, 0) >= SCENES_PER_CHARACTER:
                continue
            i, p, y0, y1 = hit
            tags = {r.tag for r in self.lib.regions(p.canvas.id)}
            tag = a.get("region") if a.get("region") in tags else None
            face = None
            f = a.get("face")
            if (i in shown and p.canvas.size and isinstance(f, list) and len(f) == 4
                    and all(isinstance(v, int | float) for v in f)):
                x, y, w, h = (max(0.0, min(100.0, float(v))) for v in f)
                if w >= 1 and h >= 1 and x + w <= 100.5 and y + h <= 100.5:
                    W, H = p.canvas.size[0], y1 - y0  # 창 이미지 안의 %
                    face = (x * W / 100, y0 + y * H / 100, min(W, (x + w) * W / 100), y0 + min(H, (y + h) * H / 100))
            if tag is None and face is None:
                continue
            count[cid] = count.get(cid, 0) + 1
            out.append(SceneRec(cid, p.canvas.id, tag, face))
        return out

    def _translate(self, p: JobCanvas) -> None:
        c = p.canvas
        job = self.lib.job(self.job_id)
        _, img, _ = self._load(c)
        regs = [r for r in self.lib.regions(c.id) if not r.pending]
        bible = B.normalize(self.lib.bible(job))
        if c.parts:
            return self._translate_unit(p, img, regs, bible)
        result = self.tr.translate_page(
            PageInput(c.idx + 1, img, self._inputs(regs, img, job.spec.target)), B.for_story(bible, p.story),
            self.lib.previous_lines(self.job_id, c.idx, p.story),
        )
        self._check_particles(job, bible, result.regions.values())
        by_tag = {r.tag: r.id for r in regs}
        self.lib.save_translation(self.job_id, c.id, {by_tag[t]: r for t, r in result.regions.items()},
                                  result.missing, job.bible_version)

    def _translate_unit(self, p: JobCanvas, img: np.ndarray, regs: list[RegionRec], bible: dict) -> None:
        """웹툰 스트립: 번역하지 않은 첫 창 하나를 번역한다. 창이 다 끝나면 스트립을 번역한 것으로 친다."""
        c, job = p.canvas, self.lib.job(self.job_id)
        done = set(self.lib.translations(self.job_id, c.id))
        todo = [u for u in self.units(c, regs) if any(r.id not in done for r in self.in_unit(regs, u))]
        if not todo:
            self.lib.save_unit(self.job_id, c.id, {}, [], job.bible_version, done=True)
            return
        unit = todo[0]
        inside = self.in_unit(regs, unit)
        y0, y1 = self.span(inside, unit, img.shape[0])
        previous = self.lib.lines_above(self.job_id, c.id, y0) or self.lib.previous_lines(self.job_id, c.idx, p.story)
        result = self.tr.translate_page(
            PageInput(c.idx + 1, img[y0:y1], self._inputs(inside, img, job.spec.target, y0)),
            B.for_story(bible, p.story), previous,
        )
        self._check_particles(job, bible, result.regions.values())
        by_tag = {r.tag: r.id for r in inside}
        for m in result.missing:  # 긴 스트립에서 어디쯤인지
            m.location_hint = tr("{h} (세로 {a}~{b}px)", "{h} (y {a}–{b}px)", "{h} (縦 {a}〜{b}px)", h=m.location_hint, a=y0, b=y1)
        self.lib.save_unit(self.job_id, c.id, {by_tag[t]: r for t, r in result.regions.items() if t in by_tag},
                           result.missing, job.bible_version, done=len(todo) == 1)

    @staticmethod
    def _inputs(regs: list[RegionRec], img: np.ndarray, target: str, dy: int = 0) -> list[RegionInput]:
        size = hint_size(img.shape)
        return [RegionInput(r.tag, (r.box[0], r.box[1] - dy, r.box[2], r.box[3] - dy), r.kind_hint, r.ocr_text,
                            capacity(anchor_ellipse(r.box, r.bubble_box), size, target)) for r in regs]

    @staticmethod
    def _check_particles(job: Job, bible: dict, results) -> None:
        """이름 뒤 조사: 꼴이 정해지면 받침에 맞춰 고치고, 정할 수 없는 것만 표시한다."""
        if job.spec.target == "ko":
            names = B.names(bible)
            for r in results:
                if r.translation:
                    r.translation = fix_particles(r.translation, names)
                    if particle_errors(r.translation, names):
                        r.flags.append(FLAG_PARTICLE)

    def _translate_regions(self, p: JobCanvas, region_ids: list[int]) -> None:
        """번역한 페이지에서 영역 몇 개만 번역한다 (사람이 그려 넣거나 합친 영역, 다시 번역). 같은 페이지의 다른
        대사 번역을 함께 보내 흐름을 맞추고, 결과는 그 영역에만 쓴다."""
        c = p.canvas
        job = self.lib.job(self.job_id)
        _, img, _ = self._load(c)
        regs = [r for r in self.lib.regions(c.id) if not r.pending]
        y0, y1 = 0, img.shape[0]
        if c.parts:  # 웹툰: 그 영역이 든 첫 창만 (창마다 호출 하나)
            unit = next(u for u in self.units(c, regs) if any(r.id in region_ids for r in self.in_unit(regs, u)))
            regs = self.in_unit(regs, unit)
            y0, y1 = self.span(regs, unit, img.shape[0])
        before = self.lib.line_state(self.job_id, region_ids)
        trs = self.lib.translations(self.job_id, c.id)
        only = {r.tag for r in regs if r.id in region_ids}
        context = [f"#{r.tag} {t.result.speaker or '?'}: {t.result.source_text} → {' '.join(t.result.translation.split())}"
                   for r in regs if r.tag not in only and (t := trs.get(r.id)) and t.result.translation]
        bible = B.normalize(self.lib.bible(job))
        result = self.tr.translate_page(
            PageInput(c.idx + 1, img[y0:y1], self._inputs(regs, img, job.spec.target, y0)),
            B.for_story(bible, p.story), self.lib.previous_lines(self.job_id, c.idx, p.story), only=only,
            context=context,
        )
        self._check_particles(job, bible, result.regions.values())
        by_tag = {r.tag: r.id for r in regs}
        got = {by_tag[t]: r for t, r in result.regions.items() if t in only}
        self.lib.save_region_results(self.job_id, c.id, got, job.bible_version, before)
        read = [r.ocr_text for r in regs if r.tag in only] + [r.source_text for r in got.values() if r.is_text]
        self.lib.resolve_missing(self.job_id, c.id, read)

    # ---------- 설정집을 고친 뒤 ----------
    def _revision(self, job: Job) -> Step | None:
        """옛 설정집으로 번역한 대사 가운데 바뀐 항목에 기대는 것만 다시 번역한다. 영향이 없는 대사는
        새 버전으로 번역한 것으로 친다(호출 없음). 다시 번역할 것이 있으면 그 단계를 돌려준다."""
        stale = self.lib.stale_lines(job.id, job.bible_version)
        if not stale:
            return None
        cur = B.normalize(self.lib.bible(job))
        hits, skip = B.split_lines(stale, cur, lambda v: self.lib.bible_at(job.work_id, job.spec.target, v))
        if skip:
            self.lib.bump_lines(job.id, skip, job.bible_version)
        if not hits:
            return None
        story = hits[0][0].story
        batch = [x for x in hits if x[0].story == story][:REVISE_BATCH]
        return self._step("revise", len(batch), len(hits), None,
                          lambda: self._revise(job, batch, cur, story), label=f"{len(hits)}")

    def _revise(self, job: Job, batch: list[tuple[StaleLine, list[B.Change]]], cur: dict, story: str) -> None:
        edits = list(dict.fromkeys(B.describe(ch, cur) for _, hs in batch for ch in hs))
        items = [ReviseItem(k, line.page, line.result.speaker, line.result.addressee, line.result.source_text,
                            line.result.translation) for k, (line, _) in enumerate(batch, 1)]
        before = self._sent(batch)
        got = self.tr.revise(items, B.for_story(cur, story), [e for e in edits if e])
        names = B.names(cur)
        updates = {}
        for k, (line, hs) in enumerate(batch, 1):
            r = line.result
            flags = [f for f in r.flags if f not in (FLAG_STALE, FLAG_REFUSED, FLAG_PARTICLE)]
            if k in got:
                text, memo = got[k][0], got[k][1] or r.memo
                if job.spec.target == "ko":
                    text = fix_particles(text, names)
                for ch in hs:  # 번역 메모 속 옛 이름도 (메모는 화면 언어 글이라 글자만 바꿔도 된다)
                    if ch.kind == B.NAME:
                        memo = rename(memo, ch.before, ch.after)
            else:  # 거절되거나 빠짐: 옛 번역문을 두고 표시
                text, memo = r.translation, r.memo
                flags += [FLAG_STALE, FLAG_REFUSED] if self.tr.last_refused else [FLAG_STALE]
            if job.spec.target == "ko" and particle_errors(text, names):
                flags.append(FLAG_PARTICLE)
            updates[line.region_id] = (text, memo, flags)
        changed = self.lib.save_revision(job.id, updates, job.bible_version, before=before)
        self.note(tr("설정집 반영: 대사 {n}개 가운데 {c}개가 바뀌었습니다.", "Series bible applied: {c} of {n} lines changed.",
                     "設定集を反映: セリフ{n}個のうち{c}個が変わりました。", n=len(batch), c=changed))

    # ---------- 화자를 고친 뒤 ----------
    def _redo(self, job: Job) -> Step | None:
        """사람이 화자(·상대)를 고친 대사를 다시 번역한다 (이미지 없이, 같은 이야기끼리 묶어서)."""
        lines = self.lib.redo_lines(job.id)
        if not lines:
            return None
        story = lines[0][0].story
        batch = [x for x in lines if x[0].story == story][:REVISE_BATCH]
        return self._step("revise", len(batch), len(lines), None, lambda: self._redo_lines(job, batch, story),
                          label=f"{len(lines)}")

    def _sent(self, batch) -> dict[int, tuple]:
        """AI에 보내는 대사의 지금 상태. 보낸 번역문과 다르면(그새 사람이 고쳤으면) 답으로 덮지 않게 그 대사는 뺀다."""
        state = self.lib.line_state(self.job_id, [line.region_id for line, _ in batch])
        sent = {line.region_id: line.result.translation for line, _ in batch}
        return {rid: s for rid, s in state.items() if s[0] == sent[rid]}

    def _redo_lines(self, job: Job, batch: list[tuple[StaleLine, dict]], story: str) -> None:
        cur = B.normalize(self.lib.bible(job))

        def name(cid: str) -> str:
            c = B.character(cur, cid) if cid else None
            return (c["name_target"] or c["name_source"] or cid) if c else (cid or "unknown")

        items, edits = [], []
        for k, (line, why) in enumerate(batch, 1):
            r = line.result
            items.append(ReviseItem(k, line.page, r.speaker, r.addressee, r.source_text, r.translation))
            if why.get("kind") == "bible":  # 설정집 반영에 실패해 옛 번역문이 남은 대사 (작업 끝에 한 번 더)
                edits.append(f"#{k}: this line was translated with an older version of the series bible. Bring it in "
                             "line with the current bible (names, terms, speech levels and forms of address) and "
                             "keep everything else.")
                continue
            edits.append(f"#{k}: the speaker was corrected to {name(r.speaker)} (the current translation was written as "
                         f"if {name(why.get('was', ''))} said it). Re-translate it in {name(r.speaker)}'s voice, with "
                         f"{name(r.speaker)}'s speech level and form of address toward {name(r.addressee)}.")
        before = self._sent(batch)
        got = self.tr.revise(items, B.for_story(cur, story), edits)
        names = B.names(cur)
        updates = {}
        for k, (line, why) in enumerate(batch, 1):
            r = line.result
            flags = [f for f in r.flags if f not in (FLAG_REDO, FLAG_STALE, FLAG_REFUSED, FLAG_PARTICLE)]
            if k in got:
                text, memo = got[k][0], got[k][1] or r.memo
                if job.spec.target == "ko":
                    text = fix_particles(text, names)
            else:  # 거절되거나 빠짐: 옛 번역문을 두고 표시 (다시 보내지는 않는다)
                text, memo = r.translation, r.memo
                flags.append(FLAG_STALE if why.get("kind") == "bible" else FLAG_REDO)
                if self.tr.last_refused:
                    flags.append(FLAG_REFUSED)
            if job.spec.target == "ko" and particle_errors(text, names):
                flags.append(FLAG_PARTICLE)
            updates[line.region_id] = (text, memo, flags)
        changed = self.lib.save_revision(job.id, updates, job.bible_version, clear_redo=True, before=before)
        if any(why.get("kind") == "bible" for _, why in batch):
            self.note(tr("실패한 대사 다시 번역: {n}개 가운데 {c}개가 바뀌었습니다.",
                         "Failed lines retried: {c} of {n} changed.", "失敗したセリフを再翻訳: {n}個のうち{c}個が変わりました。",
                         n=len(batch), c=changed))
            return
        self.note(tr("화자 반영: 대사 {n}개 가운데 {c}개가 바뀌었습니다.", "Speakers applied: {c} of {n} lines changed.",
                     "話者を反映: セリフ{n}個のうち{c}個が変わりました。", n=len(batch), c=changed))

    # ---------- 그리기 ----------
    def _render(self, c: CanvasRec) -> None:
        edit_v = self.lib.edit_version(self.job_id, c.id)  # 읽기 전에: 그리는 사이에 고치면 이 결과는 버린다
        job = self.lib.job(self.job_id)
        canvas, img, _ = self._load(c)
        trs = self.lib.translations(self.job_id, c.id)
        every = self.lib.regions(c.id)
        regs = [r for r in every if r.id in trs]
        page = PageInput(c.idx + 1, img, [RegionInput(r.tag, r.box, r.kind_hint, r.ocr_text, 0) for r in regs])
        results = {r.tag: trs[r.id].result for r in regs}
        # 다시 그릴 때(설정집이나 결과를 고친 뒤) 그대로인 대사는 지난번 크기로 그리고 더 짧은 번역을 다시 받지
        # 않는다: 고친 대사만 바뀌게
        styles = {r.tag: RegionStyle.of(trs[r.id]) for r in regs}
        b = self.lib.brush(c.id)
        brush = Brush(b.x, b.y, self.lib.brush_mask(b)) if b else None
        dets = {r.tag: self.lib.detected(r) for r in regs}
        replaced = [r for r in regs if treatment_of(results[r.tag], job.spec.target, styles[r.tag].treatment,
                                                    in_bubble(r.box, r.bubble_box)) == "replace"]
        whole = {r.tag: bb for r in replaced if (bb := _bubble_of(dets[r.tag], results[r.tag])) is not None}
        done = {r.id for r in replaced}
        kept = [r for r in every if r.id not in done]
        key = clean_key(replaced, b, whole, kept)
        jc = self.lib.job_canvas(self.job_id, c.id)
        reuse = self._reuse(jc, img, [trs[r.id] for r in replaced]) if jc.clean_key == key else None
        vertical = self.vertical(job.spec.target)
        bible = B.for_story(B.normalize(self.lib.bible(job)), jc.story)
        outcome, reports = render_page(
            canvas, img, [dets[r.tag] for r in regs], page, results, job.spec.target,
            lambda: self.fonts(job.spec.target, vertical), self.tr, self.inpaint, styles, brush, reuse, vertical,
            self.segment, bible, [dets[r.tag] if r.tag in dets else self.lib.detected(r) for r in kept if r.id not in trs],
        )
        staged = []
        if outcome.cleaned is not None:
            d = self.lib.staging_dir(self.job_id)
            for o in canvas.write_back(outcome.final, job.spec.export):
                dest = d.joinpath(*o.rel_path.parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_name(f".{dest.name}.part")
                tmp.write_bytes(o.data)
                os.replace(tmp, dest)
                staged.append(str(o.rel_path))
        by_tag = {r.tag: r.id for r in regs}
        updates = {
            by_tag[rep.id]: {
                "treatment": rep.treatment, "text": rep.translation, "flags": rep.flags,
                "clean_method": rep.clean_method, "ink": rep.ink, "stroke": rep.stroke,
                "font_size": rep.font_size, "text_bbox": rep.text_bbox,
            }
            for rep in reports
        }
        self.lib.save_render(self.job_id, c.id, staged, self._patch(outcome), updates, key, edit_v)

    def vertical(self, target: str) -> bool:
        """일본어로 옮기는 페이지 만화는 세로쓰기, 웹툰은 가로쓰기 (product-decisions "식자")."""
        return target == "ja" and self.rec.format != "webtoon"

    def _reuse(self, jc: JobCanvas, img: np.ndarray, rows: list[TranslationRec]) -> CleanResult | None:
        """지울 영역과 붓이 지난번과 같으면 지난번 지운 결과(조각)를 다시 쓴다 — 지우기(LaMa)를 다시 하지 않고
        식자만 다시. 영역마다 잉크·테두리색은 번역 기록에 있다."""
        if any(not t.clean_method for t in rows):
            return None
        image = img.copy()
        extra = []
        if jc.patch:
            rgba = np.array(Image.open(io.BytesIO(self.lib.read_file(jc.patch.file))).convert("RGBA"))
            h, w = rgba.shape[:2]
            a = rgba[..., 3] > 0
            image[jc.patch.y : jc.patch.y + h, jc.patch.x : jc.patch.x + w][a] = rgba[..., :3][a]
            extra.append(GlyphMask(jc.patch.x, jc.patch.y, a))
        empty = GlyphMask(0, 0, np.zeros((0, 0), bool))
        return CleanResult(image, [RegionClean(empty, t.clean_method, t.ink or (0, 0, 0), t.stroke) for t in rows],
                           extra)

    def _patch(self, outcome: PageOutcome) -> Patch | None:
        """지운 자리 조각을 번역 기록으로 남긴다 (나중에 지우기를 다시 하지 않고 식자만 고칠 수 있게)."""
        if outcome.cleaned is None:
            return None
        m = outcome.cleaned.changed_mask()
        if not m.any():
            return None
        ys, xs = np.nonzero(m)
        x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
        alpha = (m[y0:y1, x0:x1] * 255).astype(np.uint8)
        rgba = np.dstack([outcome.cleaned.image[y0:y1, x0:x1], alpha])
        rgba[alpha == 0] = 0  # 마스크 밖은 원본에 있으니 비운다 (실제 원고: 페이지당 약 4MB → 0.3MB)
        buf = io.BytesIO()
        Image.fromarray(rgba, "RGBA").save(buf, "PNG", optimize=True)
        return Patch(self.lib.put_file(buf.getvalue(), ".png"), x0, y0)

    def _export(self) -> None:
        """다 그려 둔 페이지 + 원본으로 내보낸다. 설정집을 고쳐 일부 페이지만 다시 그렸으면, 나머지 페이지는
        지난번 출력에서 가져온다(끝난 작업은 다 그린 페이지 파일을 지워 두므로). 그것도 없으면 다시 그린다."""
        edits = self.lib.edits(self.job_id)  # 읽기 전에: 내보내는 사이 고치면 '내보냄'으로 두지 않는다
        if any(p.translated and not p.rendered for p in self.lib.job_canvases(self.job_id)):
            return  # 내보내기로 정한 뒤 고쳤다: 먼저 다시 그린다 (다음 단계)
        job = self.lib.job(self.job_id)
        d = self.lib.staging_dir(self.job_id)
        changed: dict[PurePosixPath, object] = {}
        lost: list[JobCanvas] = []
        for p in self.lib.job_canvases(self.job_id):
            for rel in map(PurePosixPath, p.staged):
                path = d.joinpath(*rel.parts)
                name = out_name(rel, job.spec.export)
                if not path.exists() and not any(_restore(o, name, path) for o in (job.output, job.prev_output) if o):
                    lost.append(p)
                    break
                changed[rel] = path
        if lost:
            for p in lost:
                self.lib.unrender(self.job_id, p.canvas.id)
            self.note(tr("다 그려 둔 페이지 {n}쪽을 찾을 수 없어 다시 그립니다.", "{n} finished pages are missing; redrawing them.",
                         "描き終えたページが{n}ページ見つからないため、描き直します。", n=len(lost)))
            return
        export(self.bundle, changed, job.output, job.spec.export, lang=job.spec.target,
               title=self.lib.work(job.work_id).title)
        self.lib.mark_exported(self.job_id, edits)


def _restore(out: Path, rel: PurePosixPath, dest: Path) -> bool:
    """지난번 출력(폴더나 zip)에서 페이지 하나를 다시 꺼내 둔다. PDF에서는 꺼내지 않는다."""
    if out.suffix.lower() == ".pdf":
        return False
    try:
        if out.is_dir():
            data = out.joinpath(*rel.parts).read_bytes()
        else:
            with zipfile.ZipFile(out) as z:
                data = z.read(str(rel))
    except (OSError, KeyError, zipfile.BadZipFile):
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.part")
    tmp.write_bytes(data)
    os.replace(tmp, dest)
    return True


def _treatment(r: RegionResult, target: str, bubble: bool = False) -> str:
    if not r.is_text or already_target(r.source_text, target):
        return "ignore"
    if FLAG_UNTRANSLATED in r.flags or not r.translation:
        return "keep"
    if r.kind == "sfx" and bubble:  # 말풍선 안 효과음(전화벨, 외침)은 대사처럼 지우고 바꿔 쓴다
        return "replace"
    return "replace" if r.kind in REPLACE_KINDS else "annotate" if r.kind in ANNOTATE_KINDS else "replace"


IN_BUBBLE = 0.9  # 글자 상자의 이 비율 이상이 말풍선 상자 안이면 말풍선 안 글자로 본다


def in_bubble(box: Box, bubble_box: Box | None) -> bool:
    if bubble_box is None:
        return False
    ix = max(0.0, min(box[2], bubble_box[2]) - max(box[0], bubble_box[0]))
    iy = max(0.0, min(box[3], bubble_box[3]) - max(box[1], bubble_box[1]))
    area = max(1.0, (box[2] - box[0]) * (box[3] - box[1]))
    return ix * iy / area >= IN_BUBBLE


def _bubble_of(det: DetectedRegion, r: RegionResult) -> Box | None:
    """말풍선 안을 통째로 지울 효과음이면 그 말풍선 상자 (cleaning.bubble_erase)."""
    return det.bubble_box if r.kind == "sfx" and in_bubble(det.box, det.bubble_box) else None


def treatment_of(r: RegionResult, target: str, chosen: str = "", bubble: bool = False) -> str:
    """처리 방식: 사람이 고른 것(chosen)이 먼저다. 번역문이 없으면 교체·주석을 골랐어도 원문을 둔다.
    bubble: 글자가 말풍선 안에 있는가 (in_bubble)."""
    if chosen == "ignore":
        return "ignore"
    if chosen in ("replace", "annotate"):
        return chosen if r.translation else "keep"
    return _treatment(r, target, bubble)


def clean_key(replaced: list[RegionRec], brush: BrushRec | None, whole: dict[int, Box] | None = None,
              kept: list[RegionRec] | None = None) -> str:
    """지우기의 입력: 지울 영역(꼬리표, 글자 마스크, 상자)과 붓. 같으면 지운 결과도 같다.
    kept: 바꾸지 않는 영역 (지우기가 건드리지 않게 지키는 글자). 이것이 바뀌어도 다시 지운다.
    whole: 말풍선을 통째로 지울 영역(꼬리표 → 말풍선 상자). 그 방식의 판과 말풍선 모델이 있는지도 넣는다
    (말풍선 모델을 나중에 받으면 다시 지운다). 나머지는 글자 마스크로 지우는 방식의 판을 넣는다 (바뀌면 다시 지운다)."""
    whole = whole or {}
    sam = not assets.missing(assets.SAM) if whole else None
    data = [[r.tag, r.glyph_file, list(r.box)]
            + ([list(whole[r.tag]), BUBBLE_ERASE_V, sam] if r.tag in whole else [GLYPH_ERASE_V])
            for r in replaced] + [[brush.file, brush.x, brush.y] if brush else None] \
        + [[r.tag, r.glyph_file, list(r.box)] for r in kept or []]
    return hashlib.sha1(json.dumps(data).encode()).hexdigest()


NOTE_SIZE = 0.75  # 배경 글자 주석의 최대 크기 = 페이지 기본 최대 크기 × 이 값 (QA 2026-12-14: 최소 × 1.6은 간판 번역이 안 보였다)
SFX_STROKE = 0.16  # 효과음 덧쓰기의 흰 테두리 두께 (글자 크기 비)
SFX_BUBBLE_PAD = 0.03  # 말풍선 안 효과음의 여백 (대사의 절반: 효과음은 말풍선을 거의 채운다)


def _glyph_in_box(det: DetectedRegion) -> np.ndarray | None:
    """글자 픽셀 마스크 가운데 이 영역 상자 안쪽 (이웃 글자를 빼고)."""
    g = det.glyph
    if g is None:
        return None
    x0, y0, x1, y1 = (round(v) for v in det.box)
    h, w = g.mask.shape
    cx0, cy0 = max(0, x0 - g.x), max(0, y0 - g.y)
    cx1, cy1 = min(w, x1 - g.x), min(h, y1 - g.y)
    if cx1 <= cx0 or cy1 <= cy0:
        return None
    return g.mask[cy0:cy1, cx0:cx1]


def _upright(box: Box) -> bool:
    return (box[3] - box[1]) >= (box[2] - box[0])


MARKS = set("!?！？‼⁇⁈⁉")
MARK_HEIGHT = 0.78  # 본명조·본고딕에서 「!」 「?」의 높이 ÷ 글자 크기


def marks_size(glyph: np.ndarray | None, text: str, upright: bool) -> float | None:
    """느낌표·물음표만 있는 말(「!!」 「？」)의 원문 글자 크기: 기호의 높이로 잰다. 획 굵기로 재면 세로획이 가늘어서
    원문보다 훨씬 작게 나온다 (ブラよろ 44쪽 「！！」: 9.5 → 46). 세로쓰기에서 위아래로 쌓였으면 하나의 높이로."""
    marks = [c for c in text if not c.isspace()]
    if not marks or any(c not in MARKS for c in marks) or glyph is None or not glyph.any():
        return None
    ys, xs = np.nonzero(glyph)
    h, w = np.ptp(ys) + 1, np.ptp(xs) + 1
    if upright and len(marks) > 1 and w < h / len(marks):
        h /= len(marks)
    return float(h / MARK_HEIGHT)


def source_target(det: DetectedRegion, image_shape, min_size: int) -> int | None:
    """원문 글자 크기를 따른 번역문 최대 크기 (원문 방향은 상자 모양으로 본다: 세로로 길면 세로쓰기)."""
    g, upright = _glyph_in_box(det), _upright(det.box)
    s = marks_size(g, det.ocr_text, upright) or source_size(g, upright, det.ocr_text)
    if s is None:
        return None
    top = round(min(image_shape[:2]) * SOURCE_SIZE_MAX)
    return max(min_size, min(top, round(s)))


REF_STROKE = 0.085  # 보통 대사의 원문 획 두께 ÷ 글자 크기 (ブラよろ 5쪽에서 잰 값: 대사 0.07~0.10, 내레이션 0.05, 굵은 외침 0.12)
LOUD_SIZE = 1.4  # 원문 글자가 페이지 가운데 크기의 이만큼 이상이면 크게 외치는 글자로 본다
WEIGHT_RANGE = (0.5, 2.0)  # 획 굵기 비의 범위 (잘못 잰 값이 너무 가늘거나 굵은 글꼴을 고르지 않게)


def source_weights(img: np.ndarray, dets: list[DetectedRegion]) -> dict[int, float]:
    """영역마다 원문 획 굵기(획 두께 ÷ 글자 크기)를 재서 보통 대사(REF_STROKE)에 대한 비로 돌려준다. 키는 id(det).
    글자 크기는 페이지 가운데값의 85%보다 작게 보지 않는다 ("!!"처럼 짧은 원문은 크기가 작게 재진다)."""
    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) if img.ndim == 3 else img
    raw: dict[int, tuple[float, float]] = {}
    for det in dets:
        g = _glyph_in_box(det)
        size = source_size(g, _upright(det.box))
        if g is None or not size:
            continue
        x0, y0 = round(det.box[0]), round(det.box[1])
        roi = gray[y0 : y0 + g.shape[0], x0 : x0 + g.shape[1]]
        if roi.shape != g.shape:
            continue
        if (~g).any() and float(np.median(roi[~g])) < 128:
            roi = 255 - roi  # 어두운 바탕의 흰 글자
        if (sw := stroke_width(roi, g)) is not None:
            raw[id(det)] = (sw, size)
    if not raw:
        return {}
    floor = statistics.median([s for _, s in raw.values()]) * 0.85
    lo, hi = WEIGHT_RANGE
    mid = floor / 0.85
    out = {}
    for k, (sw, size) in raw.items():
        w = sw / max(size, floor) / REF_STROKE
        if size >= mid * LOUD_SIZE:  # 크게 쓴 글자는 획이 크기에 비해 가늘어도 눈에는 굵게 보인다: 기본보다 가늘게 하지 않는다
            w = max(w, 1.0)
        out[k] = min(hi, max(lo, w))
    return out


def sfx_placement(rid: int, res: RegionResult, det: DetectedRegion, st: RegionStyle, target: str, image_shape,
                  min_size: int, bubble: np.ndarray | None = None) -> Placement:
    """효과음 덧쓰기: 원문 상자 한가운데에, 원문이 세로로 길면 세로로, 원문 글자 크기까지.
    bubble: 말풍선 안 효과음이면 지운 뒤의 이미지. 말풍선 안쪽에 넣는다 (원문 글자 상자는 붓글씨 외침처럼 말풍선 밖으로
    나가 있기도 하다). 들어가지 않으면 원문 크기에서 줄인다."""
    x0, y0, x1, y1 = det.box
    ell = ((x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2)
    shape = None
    if bubble is not None and det.bubble_box is not None:
        bx0, by0, bx1, by1 = det.bubble_box  # 안쪽을 못 찾으면 말풍선 상자에 내접하는 타원 (조금 안쪽)
        ell = ((bx0 + bx1) / 2, (by0 + by1) / 2, (bx1 - bx0) / 2 * 0.85, (by1 - by0) / 2 * 0.85)
        shape = bubble_area(bubble, det.box, det.bubble_box, pad=SFX_BUBBLE_PAD)
    return Placement(rid, res.translation, ell, (0, 0, 0), (255, 255, 255), st.role or "sfx",
                     st.size or st.pinned or None, page_size=False, refit=not st.size, lang=target,
                     vertical=_upright_sfx(det.box),
                     shape=shape, target=sfx_target(det, image_shape, min_size), stroke_ratio=SFX_STROKE,
                     role_chosen=bool(st.role))


def _upright_sfx(box: Box) -> bool:
    return (box[3] - box[1]) > (box[2] - box[0]) * 1.2


def sfx_target(det: DetectedRegion, image_shape, min_size: int) -> int:
    """효과음 크기. 효과음은 한 줄(한 열)이 많고 글자 모양이 제각각이라 마스크로 잰 크기가 작게 나오기 쉽다:
    상자 짧은 변의 70%까지는 키운다."""
    x0, y0, x1, y1 = det.box
    return max(source_target(det, image_shape, min_size) or 0, round(min(x1 - x0, y1 - y0) * 0.7), min_size)


def note_size(image_shape) -> int:
    """배경 글자 주석의 최대 크기."""
    max_size, min_size = default_sizes(image_shape)
    return max(min_size, round(max_size * NOTE_SIZE))


def note_ellipse(box: Box, image_shape, image: np.ndarray | None = None, avoid: list[Box] = ()) -> Ellipse:
    """주석 자리 (product-decisions "식자": 원문 옆 빈 쪽에 작은 글씨와 흰 테두리로).
    원문 아래·위·오른쪽·왼쪽 가운데, 페이지 안에 들어가고 다른 글자와 겹치지 않으며 바탕이 가장 고른 쪽.
    이미지를 주지 않으면 아래."""
    min_size = note_size(image_shape)
    x0, y0, x1, y1 = box
    rx, ry = max(x1 - x0, min_size * 6) / 2, min_size * 1.6
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    cands = [(cx, y1 + min_size), (cx, y0 - min_size), (x1 + rx + min_size * 0.5, cy), (x0 - rx - min_size * 0.5, cy)]
    if image is None:
        return (*cands[0], rx, ry)
    h, w = image.shape[:2]
    best = None
    for k, (ex, ey) in enumerate(cands):
        b = (ex - rx, ey - ry, ex + rx, ey + ry)
        if b[0] < 0 or b[1] < 0 or b[2] > w or b[3] > h:
            continue
        hit = sum(_overlap(b, a) for a in avoid)
        patch = image[int(b[1]) : int(b[3]), int(b[0]) : int(b[2])]
        busy = float(patch.std()) if patch.size else 255.0
        score = hit * 1000 + busy + k * 2  # 비슷하면 아래 → 위 → 오른쪽 → 왼쪽
        if best is None or score < best[0]:
            best = (score, ex, ey)
    return (best[1], best[2], rx, ry) if best else (*cands[0], rx, ry)


FREE_WIDTH = 0.75  # 말풍선 밖 세로쓰기 원문을 가로로 눕힐 때 쓸 폭 = 원문 높이 × 이 값 (원문 폭보다 좁게는 잡지 않는다)
FREE_STROKE = 0.12  # 말풍선 밖 글자의 테두리 두께 (원문에 테두리가 없을 때: 그림 위에서도 읽히게)
BORDER_DARK = 70  # 칸 테두리(검은 선)나 검은 칸 사이로 보는 밝기
BORDER_SHARE = 0.9  # 한 줄(열)에서 이만큼이 어두우면 칸 경계로 본다


def contrast(ink) -> tuple[int, int, int]:
    """글자 색과 대비되는 테두리 색: 어두운 글자면 흰색, 밝은 글자면 검은색."""
    r, g, b = (ink or (0, 0, 0))[:3]
    return (0, 0, 0) if 0.299 * r + 0.587 * g + 0.114 * b > 140 else (255, 255, 255)


def scene_bounds(image: np.ndarray, box: Box) -> tuple[int, int, int, int]:
    """원문 글자가 든 칸(장면)의 경계: 글자 상자에서 바깥쪽으로 가며 처음 만나는 칸 테두리(가로·세로로 거의 다 어두운 선).
    테두리 없이 페이지 끝까지 그린 칸이면 페이지 끝이다."""
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY) if image.ndim == 3 else image
    h, w = gray.shape
    x0, y0, x1, y1 = (min(max(round(v), 0), lim) for v, lim in zip(box, (w, h, w, h), strict=True))
    dark = gray < BORDER_DARK
    rows = dark[:, x0:x1].mean(axis=1) if x1 > x0 else np.zeros(h)
    cols = dark[y0:y1, :].mean(axis=0) if y1 > y0 else np.zeros(w)
    top = next((y + 1 for y in range(y0 - 1, -1, -1) if rows[y] >= BORDER_SHARE), 0)
    bottom = next((y for y in range(y1, h) if rows[y] >= BORDER_SHARE), h)
    left = next((x + 1 for x in range(x0 - 1, -1, -1) if cols[x] >= BORDER_SHARE), 0)
    right = next((x for x in range(x1, w) if cols[x] >= BORDER_SHARE), w)
    return left, top, right, bottom


def free_area(box: Box, image: np.ndarray, avoid: list[Box] = (), margin: float = 0) -> Area:
    """말풍선 밖 글자(배경 위 내레이션·독백)를 넣을 직사각형 (QA 2026-12-14: 원문 상자로 만든 타원이 페이지·칸 밖으로 나갔다).

    세로쓰기 원문(세로로 긴 상자)은 가로로 눕혀 원문 높이의 FREE_WIDTH만큼 폭을 쓰고, 원문 첫 글자 높이(위)에서 시작한다.
    그 직사각형을 원문이 든 칸 안(여백 margin)으로 옮기고, 넘치는 쪽은 자른다. 옆의 다른 글자·말풍선(avoid)과는
    겹치지 않게 그쪽 변을 당긴다."""
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    sx0, sy0, sx1, sy1 = scene_bounds(image, box)
    sx0, sy0, sx1, sy1 = sx0 + margin, sy0 + margin, sx1 - margin, sy1 - margin
    cx = (x0 + x1) / 2
    if bh > bw:  # 세로쓰기: 위에서 시작
        width, top, height = max(bw, bh * FREE_WIDTH), y0, bh
    else:
        width, height = bw, max(bh, bw * 0.4)
        top = (y0 + y1) / 2 - height / 2
    left = cx - width / 2
    left = min(max(left, sx0), sx1 - width)  # 칸 안으로 옮긴다
    top = min(max(top, sy0), sy1 - height)
    right, bottom = min(left + width, sx1), min(top + height, sy1)
    left, top = max(left, sx0), max(top, sy0)
    for a in avoid:  # 옆 글자·말풍선 쪽 변을 당긴다 (원문 상자와 겹치는 것은 원문 자신이나 그 안의 것)
        if a[3] <= top or a[1] >= bottom or _overlap(a, box) > 0:
            continue
        if a[2] <= x0 + bw * 0.5 and a[2] > left:
            left = min(a[2] + margin, x0)
        elif a[0] >= x1 - bw * 0.5 and a[0] < right:
            right = max(a[0] - margin, x1)
    left, top, right, bottom = (round(v) for v in (left, top, right, bottom))
    mask = np.ones((max(1, bottom - top), max(1, right - left)), bool)
    return Area(left, top, mask, (left + right) / 2, (top + bottom) / 2)


def _overlap(a: Box, b: Box) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    area = max(1.0, (a[2] - a[0]) * (a[3] - a[1]))
    return ix * iy / area


def placement(treatment: str, box: Box, bubble_box: Box | None, chosen: Box | None, image_shape) -> Ellipse | None:
    """번역문을 넣을 타원. 사람이 정한 상자가 있으면 거기에 내접한 타원."""
    if chosen:
        x0, y0, x1, y1 = chosen
        return ((x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2)
    if treatment == "replace":
        return anchor_ellipse(box, bubble_box)
    if treatment == "annotate":
        return note_ellipse(box, image_shape)
    return None


def ellipse_box(e: Ellipse) -> list[float]:
    cx, cy, rx, ry = e
    return [round(cx - rx, 1), round(cy - ry, 1), round(cx + rx, 1), round(cy + ry, 1)]


def render_page(
    c: Canvas,
    img: np.ndarray,
    regions: list[DetectedRegion],
    page: PageInput,
    results: dict[int, RegionResult],
    target: str,
    fonts: Callable[[], FontBook],
    tr: Translator,
    inpaint: Inpaint | None = None,
    styles: dict[int, RegionStyle] | None = None,
    brush: Brush | None = None,
    reuse: CleanResult | None = None,
    vertical: bool = False,
    segment: BubbleMask | None = None,
    bible: dict | None = None,
    others: list[DetectedRegion] | None = None,
) -> tuple[PageOutcome, list[RegionReport]]:
    """지우기 → 식자(넘치면 짧게 다시) → 주석. img는 바꾸지 않는다.

    styles: 영역 번호 → 사람이 고친 처리 방식·배치와 지난번 크기. brush: 마스크 붓.
    reuse: 지난번 지운 결과 (지울 영역과 붓이 그대로일 때. 영역 순서는 교체할 영역의 페이지 순서).
    others: 이 페이지에서 번역하지 않은 영역 (지우기가 그 글자를 건드리지 않게).
    bible: 그 이야기의 설정집 (대사를 줄일 때 말투·이름을 지키게)."""
    styles = styles or {}
    plain = RegionStyle()
    reports: dict[int, RegionReport] = {}
    replace: list[tuple[RegionInput, DetectedRegion, RegionResult]] = []
    kept: list[DetectedRegion] = list(others or [])
    annotate: list[tuple[RegionInput, DetectedRegion, RegionResult]] = []
    for ri, det in zip(page.regions, regions, strict=True):
        res = results[ri.id]
        t = treatment_of(res, target, styles.get(ri.id, plain).treatment, in_bubble(det.box, det.bubble_box))
        reports[ri.id] = RegionReport(
            ri.id, c.name, list(ri.box), ri.ocr_text, t, res.source_text, res.translation, res.kind, res.tone,
            res.speaker, res.addressee, res.memo, flags=[f for f in res.flags if f != FLAG_OVERFLOW],
        )
        if t == "replace":
            replace.append((ri, det, res))
        else:
            kept.append(det)
            if t == "annotate":
                annotate.append((ri, det, res))
    if not replace and not annotate and brush is None:
        return PageOutcome(c.name, img, img, None, []), list(reports.values())

    cleaned = reuse or clean(img, [RegionToClean(det.box, det.glyph, _bubble_of(det, res)) for _, det, res in replace],
                             inpaint, brush, segment, [RegionToClean(d.box, d.glyph) for d in kept])
    image = cleaned.image
    typesets: list[TypesetResult] = []
    max_size, min_size = default_sizes(img.shape)
    if replace:
        book = fonts()
        placements = []
        weights = source_weights(img, [det for _, det, _ in replace])
        for (ri, det, res), rc in zip(replace, cleaned.regions, strict=True):
            st = styles.get(ri.id, plain)
            rep = reports[ri.id]
            rep.clean_method, rep.ink, rep.stroke = rc.method, rc.ink, rc.stroke
            if res.kind == "sfx" and not st.box:
                # 말풍선 안 효과음: 지운 말풍선 안에 효과음처럼 쓴다 (원문 방향, 원문 크기까지, 흰 테두리:
                # 붓글씨가 그림 위로 나갔던 자리에서도 읽히게)
                placements.append(sfx_placement(ri.id, res, det, st, target, img.shape, min_size, bubble=image))
                continue
            role = st.role or ("shout" if res.tone == "shout" else "dialogue")
            free = not st.box and not in_bubble(det.box, det.bubble_box)
            if st.box:
                shape = None
            elif free:  # 말풍선 밖: 칸 안의 직사각형에 (테두리 없는 원문이면 흰 테두리를 두른다)
                shape = free_area(det.box, img, [d.box for d in regions if d is not det]
                                  + [d.bubble_box for d in regions if d is not det and d.bubble_box], min_size)
            else:
                shape = bubble_area(image, det.box, det.bubble_box)
            stroke = rc.stroke if rc.stroke is not None or not free else contrast(rc.ink)
            placements.append(Placement(ri.id, res.translation, placement("replace", det.box, det.bubble_box, st.box,
                                                                          img.shape),
                                        rc.ink, stroke, role, st.size or st.pinned or None, page_size=not st.size, refit=not st.size,
                                        lang=target, units=res.segments or None, vertical=vertical, shape=shape,
                                        target=None if st.box else source_target(det, img.shape, min_size),
                                        weight=None if st.role else weights.get(id(det)),
                                        role_chosen=bool(st.role),
                                        **({"stroke_ratio": FREE_STROKE} if free and rc.stroke is None else {})))
        first = typeset(image, placements, book, (max_size, min_size))
        # 넘치거나, 좁은 말풍선에서 원문 크기보다 많이 작아진 대사: 더 짧은 번역을 한 번에 받는다 (제품 결정 "좁은 말풍선").
        # 말투·이름을 지켰고 (좁은 말풍선은) 충분히 커질 때만 쓴다. 지난번 크기로 다시 그릴 때는 다시 묻지 않는다.
        drawn = {pl.region_id: pl.size for pl in first.placed}
        # 사람이 크기를 정한 대사는 좁아도 묻지 않는다: 짧은 말도 그 크기로 그리니 커지지 않아 늘 버린다
        asks = [p for p in placements if styles.get(p.region_id, plain).may_shorten
                and (p.region_id in first.overflow
                     or (not styles.get(p.region_id, plain).size and _narrow(p, drawn.get(p.region_id), target)))]
        if asks and _shorten(asks, first.overflow, {ri.id: res for ri, _, res in replace}, image, book,
                             (max_size, min_size), target, tr, bible, reports):
            first = typeset(image, placements, book, (max_size, min_size))
        typesets.append(first)
        image = first.image
        if first.overflow:
            # 그래도 넘치면 테두리를 둘러 넘치게 그리고 검토 필요 표시
            over = [p for p in placements if p.region_id in first.overflow]
            again = typeset(image, over, book, (max_size, min_size), force=True)
            typesets.append(again)
            image = again.image
            for pl in again.placed:
                if pl.overflow and not styles.get(pl.region_id, plain).reviewed:
                    reports[pl.region_id].flags.append(FLAG_OVERFLOW)

    if annotate:
        # 효과음: 원문은 두고, 그 한가운데에 원문 방향(세로·가로)과 크기에 맞춰 굵은 흰 테두리로 덧쓴다.
        # 배경 글자 주석: 원문은 두고, 옆 빈 쪽에 흰 테두리로.
        book = fonts()
        overlays, notes = [], []
        avoid = [d.box for d in regions] + [p.bbox for t in typesets for p in t.placed]
        for ri, det, res in annotate:
            st = styles.get(ri.id, plain)
            if res.kind == "sfx" and not st.box:
                overlays.append(sfx_placement(ri.id, res, det, st, target, img.shape, min_size))
                continue
            ell = placement("annotate", det.box, None, st.box, img.shape) if st.box else note_ellipse(
                det.box, img.shape, image, [b for b in avoid if b != det.box])
            notes.append(Placement(ri.id, res.translation, ell,
                                   (0, 0, 0), (255, 255, 255), st.role or "annotation", st.size or st.pinned or None,
                                   page_size=not st.size, refit=not st.size, lang=target, units=res.segments or None,
                                   role_chosen=bool(st.role)))
        for group, sizes in ((overlays, (max_size, min_size)), (notes, (note_size(img.shape), min_size))):
            if group:
                ann = typeset(image, group, book, sizes, force=True)
                typesets.append(ann)
                image = ann.image
    for t in typesets:
        for pl in t.placed:
            reports[pl.region_id].font_size = pl.size
            reports[pl.region_id].text_bbox = pl.bbox

    return PageOutcome(c.name, img, image, cleaned, typesets), list(reports.values())
