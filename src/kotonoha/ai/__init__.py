"""AI: 작품 분석과 번역 (v1-plan 2.4). 의미를 맡는다 — 설정집, 화자 판단, 원문 교정, 번역, 종류·어조 (ADR-0005).

    tr = Translator(ClaudeCodeCLI(), "ja", "ko", display="ko")
    raw = tr.analyze(pages, existing_bible)          # 설정집 + 이야기 구간 + 인물이 나온 곳
    result = tr.translate_page(page, bible, previous)
    result = tr.translate_page(page, bible, previous, only={7}, context=lines)   # 그려 넣은 영역만
    revised = tr.revise(lines, bible, edits)         # 설정집을 고친 뒤 영향받은 대사만, 화자를 고친 대사

숨기는 것: 프롬프트와 스키마, 영역 번호 꼬리표(Set-of-Mark), 빠진 번호 재요청, 일시적 오류 재시도,
거절된 페이지의 "이미지 없이 대사만" 1회 재요청, 검토 필요 표시.
"""

from __future__ import annotations

import base64
import io
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .. import punct
from . import prompts
from .provider import BadOutput, Block, Completion, Provider, Refused, Transient

Box = tuple[float, float, float, float]

ANALYSIS_MAX_IMAGES = 20  # 작품 분석에 보내는 페이지 이미지 수 (인식 결과 글자는 전부 보낸다)
ANALYSIS_EDGE = 1024
TRANSLATE_EDGE = 1568
RETRY_SLEEPS = (2.0, 8.0)  # 일시적 오류 재시도 간격

# 검토 필요 표시 (화면에서 화면 언어로 풀어 보여 준다)
FLAG_SPEAKER = "speaker_check"  # 화자 확인
FLAG_TEXT_ONLY = "text_only"  # 이미지 없이 대사만 번역됨: 화자와 호칭을 확인하고 직접 고치세요
FLAG_UNTRANSLATED = "untranslated"  # 번역되지 않음 (거절 또는 응답 누락)
FLAG_STALE = "bible_stale"  # 설정집을 고친 것이 반영되지 않음 (다시 번역 호출이 거절되거나 응답이 빠짐)
FLAG_PARTICLE = "particle"  # 이름 뒤 조사가 받침에 맞지 않아 보임
FLAG_REFUSED = "refused"  # 내용 때문에 거절됨: 원문(또는 옛 번역문)을 두고, 다시 보내지 않는다 (우회 재시도 안 함)
FLAG_REDO = "redo_failed"  # 화자를 고쳤지만 다시 번역하지 못함 (거절 또는 응답 누락): 번역문을 직접 확인


@dataclass
class ModelChoice:
    model: str
    effort: str

    @classmethod
    def parse(cls, spec: str) -> ModelChoice:
        model, _, effort = spec.partition(":")
        return cls(model, effort or "medium")


def is_gpt(model: str) -> bool:
    """모델 이름으로 회사를 가른다: gpt-… 는 OpenAI, 나머지(opus, sonnet, haiku)는 Claude."""
    return model.startswith("gpt-")


# 프리셋 (product-decisions "모델 조합"). 균형: 분석은 Opus, 번역은 Sonnet (0단계 2+3: 설정집이 있으면 Sonnet도 화자 오류 0)
PRESETS = {
    "quality": (ModelChoice("opus", "high"), ModelChoice("opus", "medium")),
    "balanced": (ModelChoice("opus", "high"), ModelChoice("sonnet", "medium")),
    "economy": (ModelChoice("sonnet", "high"), ModelChoice("haiku", "medium")),  # 조합 비교로 품질을 먼저 확인
    # GPT: 같은 짜임 (2026-12-08 같은 3쪽 비교. 절약은 Luna가 쪽 번호를 빠뜨려서 Terra)
    "gpt-quality": (ModelChoice("gpt-6.2-astra", "high"), ModelChoice("gpt-6.2-astra", "medium")),
    "gpt-balanced": (ModelChoice("gpt-6.2-astra", "high"), ModelChoice("gpt-6.2-sol", "medium")),
    "gpt-economy": (ModelChoice("gpt-6.2-sol", "high"), ModelChoice("gpt-6.1-terra", "medium")),
}
MODEL_NAMES = ("opus", "sonnet", "haiku")
EFFORTS = ("low", "medium", "high")


@dataclass
class RegionInput:
    id: int
    box: Box
    kind_hint: str
    ocr_text: str
    capacity: int  # 번역 언어로 대략 몇 글자 들어가는가


@dataclass
class PageInput:
    number: int  # 묶음 안의 페이지 번호 (1부터)
    image: np.ndarray | None  # 작품 분석에서는 견본으로 보낼 페이지만 있다 (analysis_sample)
    regions: list[RegionInput]


@dataclass
class RegionResult:
    id: int
    is_text: bool
    reading_order: int
    kind: str
    tone: str
    speaker: str
    speaker_confidence: str
    addressee: str
    source_text: str
    translation: str
    memo: str
    flags: list[str] = field(default_factory=list)
    mentions: list[str] = field(default_factory=list)  # 이름이 나온 설정집 인물 id
    terms: list[str] = field(default_factory=list)  # 쓴 설정집 용어 원문
    segments: list[str] = field(default_factory=list)  # 일본어 번역문의 문절 (줄·열을 바꿔도 되는 자리)


@dataclass
class ReviseItem:
    """설정집을 고친 뒤 다시 번역할 대사 하나 (이미지 없이: 원문, 지금 번역문, 화자를 보낸다)."""

    id: int
    page: int
    speaker: str
    addressee: str
    source_text: str
    translation: str


@dataclass
class ShortenItem:
    """더 짧게 받을 대사 하나 (이미지 없이). line: 한 줄에 들어가는 글자 수 (좁은 말풍선, 0 = 없음)."""

    id: int
    translation: str
    limit: int  # 전체 글자 수 상한
    line: int = 0
    source_text: str = ""
    speaker: str = ""
    addressee: str = ""


@dataclass
class MissingRegion:
    """AI가 찾았지만 감지가 놓친 글자. AI가 말하는 위치는 믿을 수 없다 → 위치 확인 필요."""

    page: int
    location_hint: str
    kind: str
    source_text: str
    translation: str


@dataclass
class PageTranslation:
    regions: dict[int, RegionResult]
    missing: list[MissingRegion] = field(default_factory=list)
    calls: list[Completion] = field(default_factory=list)


def shrink(img: np.ndarray, max_edge: int) -> np.ndarray:
    im = Image.fromarray(img)
    s = min(1.0, max_edge / max(im.size))
    if s < 1:
        im = im.resize((round(im.size[0] * s), round(im.size[1] * s)), Image.LANCZOS)
    return np.array(im)


def encode_image(img: np.ndarray, max_edge: int) -> Block:
    im = Image.fromarray(shrink(img, max_edge))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    data = base64.b64encode(buf.getvalue()).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


def mark_regions(img: np.ndarray, regions: list[RegionInput]) -> np.ndarray:
    """Set-of-Mark: 영역마다 번호 꼬리표를 그린 사본 (AI에게만 보낸다)."""
    im = Image.fromarray(img)
    d = ImageDraw.Draw(im)
    f = ImageFont.load_default(max(20, im.size[0] // 45))
    line = max(2, im.size[0] // 800)
    for r in regions:
        x0, y0, x1, y1 = r.box
        d.rectangle([x0, y0, x1, y1], outline=(255, 0, 255), width=line)
        tag = str(r.id)
        tw, th = d.textbbox((0, 0), tag, font=f)[2:]
        tx, ty = x0, max(0, y0 - th - 10)
        d.rectangle([tx, ty, tx + tw + 12, ty + th + 10], fill=(255, 0, 255))
        d.text((tx + 6, ty + 2), tag, font=f, fill="white")
    return np.array(im)


def ocr_lines(page: PageInput) -> str:
    return "\n".join(f"#{r.id} {r.ocr_text}" for r in page.regions) or "(no text)"


def region_lines(page: PageInput) -> str:
    h, w = page.image.shape[:2]
    out = []
    for r in page.regions:
        x0, y0, x1, y1 = r.box
        out.append(
            f"#{r.id} [{r.kind_hint}] box(x,y,w,h %)=({100 * x0 / w:.0f},{100 * y0 / h:.0f},"
            f"{100 * (x1 - x0) / w:.0f},{100 * (y1 - y0) / h:.0f}) fits≈{r.capacity} chars "
            f"ocr={json.dumps(r.ocr_text, ensure_ascii=False)}"
        )
    return "\n".join(out)


def analysis_sample(n_pages: int, n: int = ANALYSIS_MAX_IMAGES) -> list[int]:
    """작품 분석에 이미지를 보낼 페이지(0부터). 묶음 전체에 고르게 퍼뜨린다."""
    if n_pages <= n:
        return list(range(n_pages))
    return sorted({round(i * (n_pages - 1) / (n - 1)) for i in range(n)})


def _sample(pages: list[PageInput], n: int) -> list[PageInput]:
    return [pages[i] for i in analysis_sample(len(pages), n)]


class Translator:
    def __init__(
        self,
        provider: Provider,
        source: str,
        target: str,
        display: str = "ko",
        analysis: ModelChoice | None = None,
        translation: ModelChoice | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.provider = provider
        self.source, self.target, self.display = source, target, display
        self.analysis = analysis or PRESETS["balanced"][0]
        self.translation = translation or PRESETS["balanced"][1]
        self.sleep = sleep
        self.calls: list[Completion] = []
        self.last_refused = False  # 마지막 revise가 내용 때문에 거절되었다 (부른 쪽이 "거절됨"으로 표시)

    # ---------- 호출 ----------
    def _call(self, system: str, content: list[Block], schema: dict, choice: ModelChoice) -> Completion:
        """일시적 오류는 간격을 두고 재시도, 형식 깨짐은 한 번 더. 거절·한도·로그인은 그대로 올린다."""
        bad_output_retried = False
        attempt = 0
        while True:
            try:
                c = self.provider.complete(system, content, schema, choice.model, choice.effort)
                self.calls.append(c)
                return c
            except Transient:
                if attempt >= len(RETRY_SLEEPS):
                    raise
                self.sleep(RETRY_SLEEPS[attempt])
                attempt += 1
            except BadOutput:
                if bad_output_retried:
                    raise
                bad_output_retried = True

    # ---------- 작품 분석 ----------
    def analyze(self, pages: list[PageInput], existing: dict | None = None, title: str = "", author: str = "") -> dict:
        """이미지가 있는 페이지 가운데 견본만 (영역 번호를 그려서) 이미지로 보내고, 인식 결과 글자는 전부 보낸다.
        existing: 같은 작품의 기존 설정집 (다음 묶음이면 이어 쓴다). title·author: 서재의 제목·지은이(파일 이름에서
        온 것이라 틀릴 수 있다. 다른 언어 제목을 찾는 실마리). 반환: ANALYSIS_SCHEMA 모양."""
        content: list[Block] = [
            {"type": "text", "text": "Pages in order. Images are a sample; OCR text covers every page."}
        ]
        shown = {p.number for p in _sample([p for p in pages if p.image is not None], ANALYSIS_MAX_IMAGES)}
        for p in pages:
            content.append({"type": "text", "text": f"Page {p.number}:"})
            if p.number in shown:
                content.append(encode_image(mark_regions(p.image, p.regions), ANALYSIS_EDGE))
            content.append({"type": "text", "text": "OCR:\n" + ocr_lines(p)})
        system = prompts.analysis_system(self.source, self.target, self.display, existing, title, author)
        return self._call(system, content, prompts.ANALYSIS_SCHEMA, self.analysis).output

    def localize(self, bible: dict, title: str = "", author: str = "") -> dict:
        """다른 번역 언어로 만든 설정집(원작 정보만, 번역 방침은 빈칸)에 이 번역 언어의 방침을 채운다.
        반환: LOCALIZE_SCHEMA 모양. 이미지 없이 글만 보낸다."""
        content: list[Block] = [{"type": "text", "text": "Series bible (empty values to fill):\n"
                                 + json.dumps(bible, ensure_ascii=False)}]
        system = prompts.localize_system(self.source, self.target, self.display, title, author)
        return self._call(system, content, prompts.LOCALIZE_SCHEMA, self.analysis).output

    # ---------- 번역 ----------
    def translate_page(self, page: PageInput, bible: dict, previous: list[str] | None = None,
                       only: set[int] | None = None, context: list[str] | None = None) -> PageTranslation:
        """페이지 하나를 번역한다. 응답에 빠진 영역 번호는 한 번 더 요청한다.

        only: 이 영역들만 번역한다(사람이 그려 넣거나 합친 영역, 다시 번역). 이미지에는 페이지의 영역 번호를 모두
        그리고, context로 같은 페이지의 다른 대사 번역을 함께 보내 흐름을 맞춘다."""
        targets = [r for r in page.regions if only is None or r.id in only]
        known = {r.id for r in targets}
        result = PageTranslation({})
        if not known:
            return result
        system = prompts.translation_system(self.source, self.target, self.display, bible)
        first = "" if only is None else f"Answer only for these region ids: {sorted(known)}."
        try:
            out = self._call(
                system, self._page_content(page, targets, previous, first, context), prompts.TRANSLATE_SCHEMA,
                self.translation,
            )
        except Refused:
            return self._text_only(page, bible, targets)
        except BadOutput:  # 다시 받아도 형식이 깨짐 → 원문 유지, 번역되지 않음 표시 (product-decisions "오류와 한도")
            return PageTranslation({r.id: _untranslated(r) for r in targets})
        result.calls.append(out)
        self._merge(result, out.output, page, known, with_missing=only is None)
        refused = False
        if missing := [r for r in targets if r.id not in result.regions]:
            note = f"Answer only for these region ids: {[r.id for r in missing]}."
            try:
                out = self._call(
                    system,
                    self._page_content(page, missing, previous, note, context),
                    prompts.TRANSLATE_SCHEMA,
                    self.translation,
                )
                result.calls.append(out)
                self._merge(result, out.output, page, {r.id for r in missing}, with_missing=False)
            except Refused:
                refused = True
            except BadOutput:
                pass
        for r in targets:
            if r.id not in result.regions:
                result.regions[r.id] = _untranslated(r, refused)
        return result

    def _page_content(
        self, page: PageInput, regions: list[RegionInput], previous: list[str] | None, note: str = "",
        context: list[str] | None = None,
    ) -> list[Block]:
        content: list[Block] = []
        if previous:
            content.append(
                {
                    "type": "text",
                    "text": "Previous page, for flow (speaker: source → translation):\n" + "\n".join(previous),
                }
            )
        if context:
            content.append(
                {
                    "type": "text",
                    "text": "Other regions on this page, already translated (keep consistent; do not answer for them):\n"
                    + "\n".join(context),
                }
            )
        sub = PageInput(page.number, page.image, regions)
        content += [
            {"type": "text", "text": f"Page {page.number}:"},
            encode_image(mark_regions(page.image, page.regions), TRANSLATE_EDGE),
            {"type": "text", "text": "Regions:\n" + region_lines(sub) + (f"\n\n{note}" if note else "")},
        ]
        return content

    def _merge(self, result: PageTranslation, output: dict, page: PageInput, ids: set[int], with_missing=True):
        for raw in output.get("regions", []):
            try:
                r = RegionResult(**{k: raw[k] for k in prompts._REGION_PROPS if k not in _REFS})
            except (KeyError, TypeError):
                continue
            r.mentions, r.terms, r.segments = (_strs(raw.get(k)) for k in _REFS)
            if r.id not in ids or r.id in result.regions:
                continue
            r.translation = self._tidy(r.translation)  # 줄바꿈은 식자가 정한다
            r.segments = [punct.ellipses(s, self.target) for s in r.segments]
            if r.is_text and r.speaker_confidence == "low" and r.kind in ("dialogue", "aside"):
                r.flags.append(FLAG_SPEAKER)
            result.regions[r.id] = r
        if with_missing:
            for m in output.get("missing_regions", []):
                result.missing.append(
                    MissingRegion(
                        page.number,
                        m.get("location_hint", ""),
                        m.get("kind", ""),
                        m.get("source_text", ""),
                        m.get("translation", ""),
                    )
                )

    def _text_only(self, page: PageInput, bible: dict, targets: list[RegionInput]) -> PageTranslation:
        """페이지가 거절되면 대사만 한 번 더 (원문 그대로, 같은 모델). 다시 거절되면 번역되지 않음으로 둔다."""
        result = PageTranslation({})
        refused = False
        system = prompts.text_only_system(self.source, self.target, self.display, bible)
        lines = "\n".join(f"#{r.id} [{r.kind_hint}] {json.dumps(r.ocr_text, ensure_ascii=False)}" for r in targets)
        content: list[Block] = [{"type": "text", "text": f"Page {page.number} dialogue (OCR):\n{lines}"}]
        try:
            out = self._call(system, content, prompts.TRANSLATE_SCHEMA, self.translation)
            result.calls.append(out)
            self._merge(result, out.output, page, {r.id for r in targets}, with_missing=False)
            for r in result.regions.values():
                r.flags.append(FLAG_TEXT_ONLY)
        except Refused:
            refused = True
        except BadOutput:
            pass
        for r in targets:
            if r.id not in result.regions:
                result.regions[r.id] = _untranslated(r, refused)
        return result

    # ---------- 설정집을 고친 뒤 ----------
    def revise(self, items: list[ReviseItem], bible: dict, edits: list[str]) -> dict[int, tuple[str, str]]:
        """영향받은 대사를 고친 설정집으로 다시 번역한다. 반환: id → (번역문, 메모). 빠진 id는 한 번 더 묻고,
        그래도 빠지거나 거절되면 결과에 넣지 않는다(부른 쪽이 "설정집 반영 안 됨"으로 표시)."""
        if not items:
            return {}
        system = prompts.revise_system(self.source, self.target, self.display, bible)
        out: dict[int, tuple[str, str]] = {}
        todo = list(items)
        self.last_refused = False
        for _ in range(2):
            lines = "\n".join(
                f"#{i.id} (page {i.page}) {i.speaker or '?'} → {i.addressee or '?'}\n"
                f"  source: {json.dumps(i.source_text, ensure_ascii=False)}\n"
                f"  current: {json.dumps(i.translation, ensure_ascii=False)}"
                for i in todo
            )
            text = "Edits:\n" + "\n".join(f"- {e}" for e in edits) + "\n\nLines:\n" + lines
            try:
                c = self._call(system, [{"type": "text", "text": text}], prompts.REVISE_SCHEMA, self.translation)
            except Refused:
                self.last_refused = True
                break
            except BadOutput:
                break
            wanted = {i.id for i in todo}
            for x in c.output.get("items", []):
                if x.get("id") in wanted and isinstance(x.get("translation"), str) and x["translation"].strip():
                    out[x["id"]] = (self._tidy(x["translation"]), x.get("memo") or "")
            todo = [i for i in todo if i.id not in out]
            if not todo:
                break
        return out

    def _tidy(self, text: str) -> str:
        """한 줄로, 말줄임표는 번역 언어의 표기로 (제품 결정 "문장 부호")."""
        return punct.ellipses(" ".join(text.split()), self.target)

    # ---------- 넘칠 때 ----------
    def shorten(self, items: list[ShortenItem], bible: dict | None = None) -> dict[int, str]:
        """넘치거나 좁은 말풍선에서 많이 작아진 대사 → 더 짧은 번역문. 실패하면 빈 dict.
        bible: 그 대사들의 인물·호칭 관계·용어 (말투와 이름을 지키게). 받은 쪽이 말투를 한 번 더 검사한다."""
        if not items:
            return {}
        lines = "\n".join(
            f"#{i.id} {i.speaker or '?'} → {i.addressee or '?'} (max {i.limit} chars"
            + (f", ≤{i.line} per line" if i.line else "") + ")\n"
            + (f"  source: {json.dumps(i.source_text, ensure_ascii=False)}\n" if i.source_text else "")
            + f"  current: {json.dumps(i.translation, ensure_ascii=False)}"
            for i in items
        )
        try:
            out = self._call(
                prompts.shorten_system(self.target, bible),
                [{"type": "text", "text": lines}],
                prompts.SHORTEN_SCHEMA,
                self.translation,
            )
        except (Refused, BadOutput, Transient):
            return {}
        wanted = {i.id for i in items}
        return {
            x["id"]: self._tidy(x["translation"]) for x in out.output.get("items", []) if x.get("id") in wanted
        }


_REFS = ("mentions", "terms", "segments")


def _strs(v) -> list[str]:
    return [x for x in v if isinstance(x, str) and x] if isinstance(v, list) else []


def _untranslated(r: RegionInput, refused: bool = False) -> RegionResult:
    flags = [FLAG_UNTRANSLATED, FLAG_REFUSED] if refused else [FLAG_UNTRANSLATED]
    return RegionResult(r.id, True, 0, "dialogue", "normal", "", "low", "", r.ocr_text, "", "", flags)
