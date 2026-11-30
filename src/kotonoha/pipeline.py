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

TODO: 표지·판권 페이지 인식 단계. TODO(M8): 번역과 지우기를 겹쳐 돌리기.
"""

from __future__ import annotations

import hashlib
import io
import math
import os
import re
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import numpy as np
from PIL import Image

from . import ai
from . import bible as B
from .ai import (
    FLAG_PARTICLE,
    FLAG_STALE,
    FLAG_UNTRANSLATED,
    PageInput,
    RegionInput,
    RegionResult,
    ReviseItem,
    Translator,
)
from .ai.provider import BadOutput, Provider, Refused
from .canvas import Canvas
from .cleaning import CleanResult, Inpaint, RegionToClean, clean
from .export import export
from .importing import Bundle, ImportError_, read_bundle
from .korean import particle_errors, rename
from .library import PILOT_PENDING, CanvasRec, Job, JobCanvas, Library, Patch, SceneRec, StaleLine
from .typesetting import FontBook, Placement, TypesetResult, anchor_ellipse, default_sizes, typeset
from .vision import DetectedRegion

# 종류별 기본 처리 방식 (product-decisions "텍스트 처리")
REPLACE_KINDS = {"dialogue", "narration", "aside"}
ANNOTATE_KINDS = {"sfx", "scene_text"}
FLAG_OVERFLOW = "overflow"  # 말풍선을 넘침
FLAG_LOCATE = "locate"  # AI가 찾았지만 감지가 놓친 글자: 위치 확인 필요
REVISE_BATCH = 40  # 다시 번역 호출 하나에 넣는 대사 수 (같은 이야기끼리)
SCENES_PER_CHARACTER = 2

Note = Callable[[str], None]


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


def capacity(ellipse, size: int) -> int:
    """타원에 이 크기로 대략 몇 글자 들어가는가 (AI에게 길이 기준으로 알려 준다)."""
    _, _, rx, ry = ellipse
    return max(2, int(math.pi * rx * ry * 0.55 / (size * size * 1.18)))


def hint_size(image_shape) -> int:
    """글자 수 기준 크기: 최대·최소 크기의 중간(기하평균). 최대 크기 기준이면 세로로 긴 말풍선에서
    너무 적게 나와 AI가 문장을 잘라 버린다(M1 실제 원고 시험: 30자 대사에 14자 기준 → 끝이 잘림)."""
    max_size, min_size = default_sizes(image_shape)
    return round(math.sqrt(max_size * min_size))


_HANGUL = re.compile(r"[가-힣]")


def already_target(text: str, target: str) -> bool:
    """이미 번역 언어로 쓰인 글자는 무시한다 (product-decisions "텍스트 처리"). 지금은 한국어만 판별."""
    letters = [c for c in text if c.isalpha()]
    return target == "ko" and bool(letters) and sum(bool(_HANGUL.match(c)) for c in letters) / len(letters) > 0.5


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
        fonts: Callable[[], FontBook],
        inpaint: Inpaint | None = None,
        note: Note = print,
    ):
        self.lib, self.job_id = lib, job_id
        job = lib.job(job_id)
        self.rec = lib.bundle(job.bundle_id)
        spec = job.spec
        self.tr = Translator(provider, self.rec.source_lang, spec.target, spec.display, spec.analysis, spec.translation)
        self.vision, self.fonts, self.inpaint, self.note = vision, fonts, inpaint, note
        self._bundle: Bundle | None = None

    # ---------- 다음 단계 고르기 ----------
    def next_step(self) -> Step | None:
        job = self.lib.job(self.job_id)
        pages = self.lib.job_canvases(self.job_id)
        n = len(pages)
        for i, p in enumerate(pages, 1):
            if not p.canvas.detected:
                return self._step("detect", i, n, p.canvas, lambda c=p.canvas: self._detect(c))
        if job.bible_version is None:
            return self._step("analyze", 1, 1, None, self._analyze)
        if step := self._revision(job):
            return step
        pilot = job.pilot == PILOT_PENDING
        todo = [p for p in pages if p.pilot] if pilot else pages
        for i, p in enumerate(todo, 1):
            if not p.translated:
                return self._step("translate", i, len(todo), p.canvas, lambda p=p: self._translate(p))
            if not p.rendered:
                return self._step("render", i, len(todo), p.canvas, lambda c=p.canvas: self._render(c))
        if pilot:  # 시험분을 다 그렸다: 확인을 기다린다
            return self._step("pilot", len(todo), len(todo), None, lambda: self.lib.pause(self.job_id, "pilot"))
        if not job.exported:
            return self._step("export", 1, 1, None, self._export)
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
                raise SourceChanged(f"원본을 읽을 수 없습니다: {self.rec.source} ({e})") from e
            expected = [c.rel_path for c in self.lib.canvases(self.rec.id)]
            if list(b.names) != expected:
                raise SourceChanged(f"묶음 구성이 바뀌었습니다: {self.rec.source}")
            self._bundle = b
        return self._bundle

    def _load(self, c: CanvasRec) -> tuple[Canvas, np.ndarray, str]:
        src = self.bundle.images[c.idx]
        try:
            data = src.read_bytes()
        except (OSError, KeyError) as e:
            raise SourceChanged(f"원본 이미지를 읽을 수 없습니다: {c.rel_path} ({e})") from e
        sha = hashlib.sha256(data).hexdigest()
        if c.sha256 and sha != c.sha256:
            raise SourceChanged(f"원본 이미지가 바뀌었습니다: {c.rel_path}")
        canvas = Canvas(src, data)
        return canvas, canvas.image(), sha

    # ---------- 단계 ----------
    def _detect(self, c: CanvasRec) -> None:
        canvas, img, sha = self._load(c)
        regions = self.vision(self.rec.source_lang).find_text(img)
        self.lib.save_detection(c.id, sha, canvas.size, regions)

    def _analyze(self) -> None:
        job = self.lib.job(self.job_id)
        pages = self.lib.job_canvases(self.job_id)
        shown = set(ai.analysis_sample(len(pages)))
        inputs = []
        for i, p in enumerate(pages):
            img, scale = None, 1.0
            if i in shown:
                # 견본 페이지만 읽고 곧바로 줄인다 (큰 원고 수백 장을 메모리에 들고 있지 않도록)
                full = self._load(p.canvas)[1]
                img = ai.shrink(full, ai.ANALYSIS_EDGE)
                scale = img.shape[1] / full.shape[1]
            regs = [RegionInput(r.tag, tuple(v * scale for v in r.box), r.kind_hint, r.ocr_text, 0)
                    for r in self.lib.regions(p.canvas.id)]
            inputs.append(PageInput(p.canvas.idx + 1, img, regs))
        prev = self.lib.latest_bible(job.work_id, job.spec.target)
        existing = B.normalize(prev.data) if prev else None
        note, raw = "", {}
        try:
            raw = self.tr.analyze(inputs, existing)
        except Refused:  # TODO: 구간을 나눠 다시, 빠진 구간 표시
            note = "refused"
            self.note("작품 분석이 거절되어 " + ("기존 설정집으로" if existing else "설정집 없이") + " 진행합니다.")
        except BadOutput:
            note = "bad_output"
            self.note("작품 분석 응답 형식이 깨져서 " + ("기존 설정집으로" if existing else "설정집 없이") + " 진행합니다.")
        analysed = B.normalize(raw)
        bible = B.merge(existing, analysed) if existing else analysed
        stories = self._stories(raw, bible, pages, existing)
        known = {s["id"] for s in existing["stories"]} if existing else set()
        new = {st for st in stories.values() if st not in known} if existing else set(stories.values())
        pilot: set[int] = set()
        if job.spec.pilot > 0:
            for st in new:
                pilot |= {cid for cid in [p.canvas.id for p in pages if stories[p.canvas.id] == st][: job.spec.pilot]}
            if len(pilot) == len(pages):  # 시험분이 묶음 전체면 멈출 까닭이 없다
                pilot = set()
        rename = B.renamed_ids(existing, analysed) if existing else {}
        scenes = self._scenes(raw, bible, pages, shown, rename)
        self.lib.save_analysis(self.job_id, bible, note, stories, pilot, scenes)

    @staticmethod
    def _stories(raw: dict, bible: dict, pages: list[JobCanvas], existing: dict | None) -> dict[int, str]:
        """페이지(캔버스 id) → 이야기 id. 분석이 준 구간을 따르고, 없으면 묶음 전체를 한 이야기로 본다.
        설정집에 없는 이야기 id가 나오면 설정집에 이야기 항목을 덧붙인다."""
        n = len(pages)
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
            num = p.canvas.idx + 1
            out[p.canvas.id] = next((sid for start, sid in reversed(segs) if start <= num), segs[0][1])
        return out

    def _scenes(self, raw: dict, bible: dict, pages: list[JobCanvas], shown: set[int],
                rename: dict[str, str]) -> list[SceneRec]:
        """인물이 나온 곳 → 설정집 화면의 얼굴과 근거 장면. AI가 짚은 대사 번호는 꼬리표라 믿을 만하고,
        얼굴 상자는 대략이다(넉넉히 잘라 보인다). 이미지를 보낸 페이지의 얼굴만 받는다."""
        ids = {c["id"] for c in bible["characters"]}
        by_num = {p.canvas.idx + 1: (i, p) for i, p in enumerate(pages)}
        out: list[SceneRec] = []
        count: dict[str, int] = {}
        for a in raw.get("appearances") or []:
            if not isinstance(a, dict):
                continue
            cid = rename.get(str(a.get("character", "")), str(a.get("character", "")))
            hit = by_num.get(a.get("page")) if isinstance(a.get("page"), int) else None
            if cid not in ids or hit is None or count.get(cid, 0) >= SCENES_PER_CHARACTER:
                continue
            i, p = hit
            tags = {r.tag for r in self.lib.regions(p.canvas.id)}
            tag = a.get("region") if a.get("region") in tags else None
            face = None
            f = a.get("face")
            if (i in shown and p.canvas.size and isinstance(f, list) and len(f) == 4
                    and all(isinstance(v, int | float) for v in f)):
                x, y, w, h = (max(0.0, min(100.0, float(v))) for v in f)
                if w >= 1 and h >= 1 and x + w <= 100.5 and y + h <= 100.5:
                    W, H = p.canvas.size
                    face = (x * W / 100, y * H / 100, min(W, (x + w) * W / 100), min(H, (y + h) * H / 100))
            if tag is None and face is None:
                continue
            count[cid] = count.get(cid, 0) + 1
            out.append(SceneRec(cid, p.canvas.id, tag, face))
        return out

    def _translate(self, p: JobCanvas) -> None:
        c = p.canvas
        job = self.lib.job(self.job_id)
        _, img, _ = self._load(c)
        regs = self.lib.regions(c.id)
        size = hint_size(img.shape)
        ris = [RegionInput(r.tag, r.box, r.kind_hint, r.ocr_text, capacity(anchor_ellipse(r.box, r.bubble_box), size))
               for r in regs]
        bible = B.normalize(self.lib.bible(job))
        result = self.tr.translate_page(
            PageInput(c.idx + 1, img, ris), B.for_story(bible, p.story),
            self.lib.previous_lines(self.job_id, c.idx, p.story),
        )
        if job.spec.target == "ko":
            names = B.names(bible)
            for r in result.regions.values():
                if r.translation and particle_errors(r.translation, names):
                    r.flags.append(FLAG_PARTICLE)
        by_tag = {r.tag: r.id for r in regs}
        self.lib.save_translation(self.job_id, c.id, {by_tag[t]: r for t, r in result.regions.items()},
                                  result.missing, job.bible_version)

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
        got = self.tr.revise(items, B.for_story(cur, story), [e for e in edits if e])
        names = B.names(cur)
        updates = {}
        for k, (line, hs) in enumerate(batch, 1):
            r = line.result
            flags = [f for f in r.flags if f not in (FLAG_STALE, FLAG_PARTICLE)]
            if k in got:
                text, memo = got[k][0], got[k][1] or r.memo
                for ch in hs:  # 번역 메모 속 옛 이름도 (메모는 화면 언어 글이라 글자만 바꿔도 된다)
                    if ch.kind == B.NAME:
                        memo = rename(memo, ch.before, ch.after)
            else:  # 거절되거나 빠짐: 옛 번역문을 두고 표시
                text, memo = r.translation, r.memo
                flags.append(FLAG_STALE)
            if job.spec.target == "ko" and particle_errors(text, names):
                flags.append(FLAG_PARTICLE)
            updates[line.region_id] = (text, memo, flags)
        changed = self.lib.save_revision(job.id, updates, job.bible_version)
        self.note(f"설정집 반영: 대사 {len(batch)}개 가운데 {changed}개가 바뀌었습니다.")

    def _render(self, c: CanvasRec) -> None:
        job = self.lib.job(self.job_id)
        canvas, img, _ = self._load(c)
        trs = self.lib.translations(self.job_id, c.id)
        regs = [r for r in self.lib.regions(c.id) if r.id in trs]
        page = PageInput(c.idx + 1, img, [RegionInput(r.tag, r.box, r.kind_hint, r.ocr_text, 0) for r in regs])
        # 다시 그릴 때(설정집을 고친 뒤) 그대로인 대사는 더 짧은 번역을 다시 받지 않는다: 해당 대사만 바뀌게
        laid_out = {r.tag for r in regs if trs[r.id].font_size > 0}
        outcome, reports = render_page(
            canvas, img, [self.lib.detected(r) for r in regs], page, {r.tag: trs[r.id].result for r in regs},
            job.spec.target, self.fonts, self.tr, self.inpaint, may_shorten=lambda tag: tag not in laid_out,
        )
        staged = []
        if outcome.cleaned is not None:
            d = self.lib.staging_dir(self.job_id)
            for o in canvas.write_back(outcome.final):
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
        self.lib.save_render(self.job_id, c.id, staged, self._patch(outcome), updates)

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
        job = self.lib.job(self.job_id)
        d = self.lib.staging_dir(self.job_id)
        changed: dict[PurePosixPath, object] = {}
        lost: list[JobCanvas] = []
        for p in self.lib.job_canvases(self.job_id):
            for rel in map(PurePosixPath, p.staged):
                path = d.joinpath(*rel.parts)
                if not path.exists() and not _restore(job.output, rel, path):
                    lost.append(p)
                    break
                changed[rel] = path
        if lost:
            for p in lost:
                self.lib.unrender(self.job_id, p.canvas.id)
            self.note(f"다 그려 둔 페이지 {len(lost)}쪽을 찾을 수 없어 다시 그립니다.")
            return
        export(self.bundle, changed, job.output)
        self.lib.mark_exported(self.job_id)


def _restore(out: Path, rel: PurePosixPath, dest: Path) -> bool:
    """지난번 출력(폴더나 zip)에서 페이지 하나를 다시 꺼내 둔다."""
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
    target: str,
    fonts: Callable[[], FontBook],
    tr: Translator,
    inpaint: Inpaint | None = None,
    may_shorten: Callable[[int], bool] = lambda _: True,
) -> tuple[PageOutcome, list[RegionReport]]:
    """지우기 → 식자(넘치면 짧게 다시) → 주석. img는 바꾸지 않는다.
    may_shorten(영역 번호): 넘칠 때 AI에게 더 짧은 번역을 받아도 되는가 (아니면 바로 넘치게 그리고 표시)."""
    reports: dict[int, RegionReport] = {}
    replace: list[tuple[RegionInput, DetectedRegion, RegionResult]] = []
    annotate: list[tuple[RegionInput, DetectedRegion, RegionResult]] = []
    for ri, det in zip(page.regions, regions, strict=True):
        res = results[ri.id]
        t = _treatment(res, target)
        reports[ri.id] = RegionReport(
            ri.id, c.name, list(ri.box), ri.ocr_text, t, res.source_text, res.translation, res.kind, res.tone,
            res.speaker, res.addressee, res.memo, flags=[f for f in res.flags if f != FLAG_OVERFLOW],
        )
        if t == "replace":
            replace.append((ri, det, res))
        elif t == "annotate":
            annotate.append((ri, det, res))
    if not replace and not annotate:
        return PageOutcome(c.name, img, img, None, []), list(reports.values())

    book = fonts()
    cleaned = clean(img, [RegionToClean(det.box, det.glyph) for _, det, _ in replace], inpaint)
    max_size, min_size = default_sizes(img.shape)
    placements = []
    for (ri, det, res), rc in zip(replace, cleaned.regions, strict=True):
        rep = reports[ri.id]
        rep.clean_method, rep.ink, rep.stroke = rc.method, rc.ink, rc.stroke
        role = "shout" if res.tone == "shout" else "dialogue"
        placements.append(Placement(ri.id, res.translation, anchor_ellipse(det.box, det.bubble_box), rc.ink, rc.stroke, role))

    typesets: list[TypesetResult] = []
    first = typeset(cleaned.image, placements, book, (max_size, min_size))
    typesets.append(first)
    image = first.image
    if first.overflow:
        # 넘치면: 더 짧은 번역을 받아 다시 → 그래도 넘치면 테두리를 둘러 넘치게 그리고 검토 필요 표시
        over = [p for p in placements if p.region_id in first.overflow]
        shorter = tr.shorten([(p.region_id, p.text, capacity(p.ellipse, min_size)) for p in over
                              if may_shorten(p.region_id)])
        for p in over:
            if p.region_id in shorter:
                p.text = shorter[p.region_id]
                reports[p.region_id].translation = p.text
        again = typeset(image, over, book, (max_size, min_size), force=True)
        typesets.append(again)
        image = again.image
        for pl in again.placed:
            if pl.overflow:
                reports[pl.region_id].flags.append(FLAG_OVERFLOW)

    if annotate:
        # 효과음·배경 글자 주석: 원문은 두고, 옆에 작은 글씨와 흰 테두리로 (TODO(M6): 빈 쪽 고르기)
        notes = []
        for ri, det, res in annotate:
            x0, _, x1, y1 = det.box
            w = max(x1 - x0, min_size * 6)
            notes.append(Placement(ri.id, res.translation, ((x0 + x1) / 2, y1 + min_size, w / 2, min_size * 1.6),
                                   (0, 0, 0), (255, 255, 255), "annotation"))
        ann = typeset(image, notes, book, (round(min_size * 1.2), min_size), force=True)
        typesets.append(ann)
        image = ann.image
    for t in typesets:
        for pl in t.placed:
            reports[pl.region_id].font_size = pl.size
            reports[pl.region_id].text_bbox = pl.bbox

    return PageOutcome(c.name, img, image, cleaned, typesets), list(reports.values())
