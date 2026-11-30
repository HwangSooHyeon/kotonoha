"""식자: 번역문을 말풍선 모양에 맞춰 써 넣는다 (v1-plan 2.6).

    result = typeset(image, [Placement(...), ...], FontBook.for_target("ko"))

- 번역 언어: 한국어·영어는 가로쓰기. 일본어는 페이지 만화면 세로쓰기, 웹툰이면 가로쓰기 (Placement.vertical).
- 끊는 단위: 한국어 어절, 영어 단어(하이픈 없음), 일본어 문절(번역할 때 AI가 준 경계, 없으면 글자 단위 + 금칙).
  단어 중간에서 줄을 바꾸지 않는다.
- 줄 배분: 줄 수마다 DP로 줄 길이를 고르게 나누고, 말풍선 타원의 그 높이 폭을 넘지 않게 한다.
- 글자 크기: 페이지 단위로 맞춘다(영역별 최대 크기의 중앙값). 작은 말풍선만 더 작게.
- 짧은 어절 외톨이 줄(0단계 4-2): 글자를 조금(최대 15%) 줄여서라도 피한다.
- 글꼴 대체: 기본 글꼴에 없는 글자는 대체 글꼴로 그린다(0단계 4-1: 「─」가 Pretendard에 없음).
- 넘침: 최소 크기로도 안 들어가면 overflow로 알린다. 호출하는 쪽이 더 짧은 번역을 받아 다시 시도하고,
  그래도 넘치면 force=True로 말풍선 밖으로 약간 넘치게 테두리를 둘러 그린 뒤 검토 필요 표시를 붙인다.
- 사람이 고친 배치(편집 2단계): 번역문 속 줄바꿈("\n")은 그대로 줄을 나눈다. 크기를 정한 배치(Placement.size)는
  그 크기로만 그린다 — 사람이 정한 크기이거나, 다시 그릴 때 그대로인 대사의 지난번 크기다.
"""

from __future__ import annotations

import statistics
import sys
import threading
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
from fontTools.ttLib import TTCollection, TTFont
from PIL import Image, ImageDraw, ImageFont

from . import assets

Color = tuple[int, int, int]
Ellipse = tuple[float, float, float, float]  # cx, cy, rx, ry

JA_SMALL = set("ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ")
NO_LINE_START = set("、。，．・：；？！ー～…‥）」』】〕〉》,.!?~)]}…·") | JA_SMALL
NO_LINE_END = set("（「『【〔〈《([{")
LINE_HEIGHT = 1.18
ORPHAN_MAX_CHARS = 2  # 이 길이 이하의 어절이 혼자 한 줄이면 외톨이
ORPHAN_SHRINK = 0.85  # 외톨이를 피하려고 이만큼까지 줄여 본다
MAX_SIZE_RATIO = 0.03  # 기본 최대 글자 크기 = 페이지 짧은 변 × 이 값 (2400px → 72px, 0단계 시험은 64px)
MIN_SIZE_RATIO = 0.009  # (2400px → 22px)
# TODO(M8): 원문 글자 크기를 추정해서 목표 크기로 쓴다 (0단계 4-b 다듬을 점)


# ---------- 글꼴 ----------
@lru_cache(maxsize=64)
def _cmap(path: str, index: int) -> frozenset[int]:
    if path.lower().endswith((".ttc", ".otc")):
        font = TTCollection(path, lazy=True).fonts[index]
    else:
        font = TTFont(path, lazy=True, fontNumber=index)
    return frozenset(font.getBestCmap() or {})


@dataclass(frozen=True)
class FontFace:
    path: Path
    index: int = 0

    def covers(self, ch: str) -> bool:
        return ord(ch) in _cmap(str(self.path), self.index) or ch.isspace()

    def at(self, size: int) -> ImageFont.FreeTypeFont:
        return _pil_font(str(self.path), self.index, size)


@lru_cache(maxsize=256)
def _pil_font(path: str, index: int, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size, index=index)


def system_fallbacks() -> list[FontFace]:
    """사용자 PC에 있는 한국어·일본어 글꼴(대체용). 앱에 넣지 않는다."""
    cands = {
        "darwin": [("/System/Library/Fonts/AppleSDGothicNeo.ttc", 0), ("/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc", 0),
                   ("/System/Library/Fonts/Apple Symbols.ttf", 0)],
        "win32": [("C:/Windows/Fonts/malgunbd.ttf", 0), ("C:/Windows/Fonts/malgun.ttf", 0), ("C:/Windows/Fonts/YuGothB.ttc", 0),
                  ("C:/Windows/Fonts/seguisym.ttf", 0)],
    }.get(sys.platform, [("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 1)])
    return [FontFace(Path(p), i) for p, i in cands if Path(p).exists()]


@dataclass
class FontChain:
    """기본 글꼴 + 대체 글꼴. 글자마다 처음으로 그 글자를 가진 글꼴을 쓴다."""

    faces: list[FontFace]

    def face_for(self, ch: str) -> FontFace:
        return next((f for f in self.faces if f.covers(ch)), self.faces[0])

    def runs(self, text: str) -> list[tuple[FontFace, str]]:
        out: list[tuple[FontFace, str]] = []
        for ch in text:
            f = self.face_for(ch)
            if out and out[-1][0] == f:
                out[-1] = (f, out[-1][1] + ch)
            else:
                out.append((f, ch))
        return out

    def length(self, text: str, size: int) -> float:
        return sum(f.at(size).getlength(s) for f, s in self.runs(text))


@dataclass
class FontBook:
    """역할(종류·어조) → 글꼴 체인."""

    roles: dict[str, FontChain]

    def chain(self, role: str) -> FontChain:
        return self.roles.get(role) or self.roles["dialogue"]

    @classmethod
    def korean(cls) -> FontBook:
        fb = system_fallbacks()
        body = FontChain([FontFace(assets.path(assets.PRETENDARD_SEMIBOLD)), *fb])
        shout = FontChain([FontFace(assets.path(assets.PRETENDARD_EXTRABOLD)), *fb])
        # TODO(M8): 역할별 글꼴 전체 (research/2026-11-28-typesetting-fonts.md): 생각, 속삭임, 기계음, 내레이션, 효과음
        return cls({"dialogue": body, "shout": shout, "annotation": shout})

    @classmethod
    def for_target(cls, target: str = "ko", vertical: bool = False) -> FontBook:
        """번역 언어의 기본 글꼴 (research/2026-11-28-typesetting-fonts.md). 일본어는 세로쓰기면 가나 고정폭(N),
        가로쓰기(웹툰)면 비례폭(P). 영어는 Comic Neue Bold (Wild Words와 같은 무료 글꼴은 없다)."""
        if target == "ko":
            return cls.korean()
        fb = system_fallbacks()
        if target == "ja":
            body = FontChain([FontFace(assets.path(assets.GENEI_ANTIQUE_N if vertical else assets.GENEI_ANTIQUE_P)), *fb])
            return cls({"dialogue": body, "shout": body, "annotation": body})
        if target == "en":
            bold = FontChain([FontFace(assets.path(assets.COMIC_NEUE_BOLD)), *fb])
            return cls({"dialogue": bold, "shout": bold, "annotation": bold})
        raise ValueError(f"no fonts for target {target}")


# ---------- 줄 배분 ----------
def _half_width(ell: Ellipse, y: float) -> float:
    _, cy, rx, ry = ell
    t = 1 - ((y - cy) / ry) ** 2
    return rx * float(np.sqrt(t)) if t > 0 else 0.0


@dataclass
class Layout:
    size: int
    lines: list[str]
    top: float
    line_height: float
    counts: list[int] | None = None  # 줄마다 끊는 단위 수 (띄어쓰기 없는 언어)

    def has_orphan(self) -> bool:
        if len(self.lines) < 2:
            return False
        if self.counts is not None:
            return any(n == 1 and len(ln) <= ORPHAN_MAX_CHARS for n, ln in zip(self.counts, self.lines, strict=True))
        return any(" " not in ln and len(ln) <= ORPHAN_MAX_CHARS for ln in self.lines)


def joiner(lang: str) -> str:
    return "" if lang == "ja" else " "


def tokens(text: str, lang: str = "ko", units: list[str] | None = None) -> list[str]:
    """끊는 단위. 한국어·영어는 어절·단어 (문장부호만 있는 토큰은 앞에 붙인다). 일본어는 AI가 준 문절
    (이어 붙이면 번역문과 같을 때만), 없으면 글자 단위로 나누되 금칙 글자는 앞뒤에 붙인다."""
    if lang == "ja":
        return _ja_units(text, units)
    out: list[str] = []
    for w in text.split():
        if out and (w[0] in NO_LINE_START or out[-1][-1] in NO_LINE_END) and all(c in NO_LINE_START for c in w):
            out[-1] += " " + w  # 「… 」처럼 문장부호만 있는 어절
        else:
            out.append(w)
    return out


def _ja_units(text: str, units: list[str] | None) -> list[str]:
    flat = "".join(text.split())
    if units and "".join("".join(u.split()) for u in units) == flat:
        base = ["".join(u.split()) for u in units if u.strip()]
    else:
        base = ja_chunks(flat)
    out: list[str] = []
    for u in base:
        if out and (all(c in NO_LINE_START for c in u) or out[-1][-1] in NO_LINE_END):
            out[-1] += u
        else:
            out.append(u)
    return out


def _jclass(ch: str) -> str:
    if "ぁ" <= ch <= "ゖ":
        return "hira"
    if "ァ" <= ch <= "ヺ" or ch == "ヽ" or ch == "ヾ":
        return "kata"
    if "一" <= ch <= "鿿" or ch in "々〆ヵヶ":
        return "kanji"
    if ch.isascii() and ch.isalnum():
        return "latin"
    if ch in NO_LINE_END:
        return "open"
    return "punct"


def ja_chunks(text: str) -> list[str]:
    """문절 경계를 받지 못했을 때의 일본어 끊는 단위. 히라가나 다음에 한자·가타카나·영문이 오거나, 문장부호
    다음이면 끊는다 (今日は / 早く / 帰りたいんだけど). 장음·물결은 앞 글자를 따른다."""
    out: list[str] = []
    prev = ""
    for ch in text:
        cls = prev if ch in "ー〜～" and prev else _jclass(ch)
        cut = out and ((prev == "hira" and cls in ("kanji", "kata", "latin", "open"))
                       or (prev == "punct" and cls != "punct") or (prev == "latin" and cls != "latin")
                       or (prev in ("kanji", "kata") and cls in ("latin", "open")))
        if cut or not out:
            out.append(ch)
        else:
            out[-1] += ch
        prev = cls
    return out


def layout(words: list[str], chain: FontChain, size: int, ell: Ellipse, join: str = " ") -> Layout | None:
    """어절 단위로만 끊어서 타원 안에 넣는다. 줄 수마다 DP로 줄 길이를 고르게. 안 되면 None.
    join: 단위 사이 ("" = 띄어쓰기 없는 언어)."""
    _, cy, _, ry = ell
    space = chain.length(join, size) if join else 0.0
    pre = [0.0]
    for w in words:
        pre.append(pre[-1] + chain.length(w, size))
    lh = size * LINE_HEIGHT
    n_words = len(words)
    best: tuple[float, Layout] | None = None
    for n in range(1, n_words + 1):
        total = n * lh
        if total > 2 * ry:
            break
        top = cy - total / 2
        avail = [2 * min(_half_width(ell, top + i * lh), _half_width(ell, top + (i + 1) * lh)) for i in range(n)]
        inf = float("inf")
        dp = [[inf] * (n_words + 1) for _ in range(n + 1)]
        cut = [[-1] * (n_words + 1) for _ in range(n + 1)]
        dp[0][0] = 0.0
        for j in range(1, n + 1):
            for k in range(j, n_words + 1):
                for s in range(j - 1, k):
                    if dp[j - 1][s] == inf:
                        continue
                    if s > 0 and (words[s][0] in NO_LINE_START or words[s - 1][-1] in NO_LINE_END):
                        continue  # 금칙: 줄 첫머리 닫는 문장부호 / 줄 끝 여는 괄호
                    width = pre[k] - pre[s] + space * (k - s - 1)
                    if width > avail[j - 1]:
                        continue
                    c = dp[j - 1][s] + ((avail[j - 1] - width) / max(avail[j - 1], 1)) ** 2
                    if n > 1 and k - s == 1 and len(words[s]) <= ORPHAN_MAX_CHARS:
                        c += 0.6
                    if c < dp[j][k]:
                        dp[j][k], cut[j][k] = c, s
        if dp[n][n_words] < inf:
            lines, counts, k = [], [], n_words
            for j in range(n, 0, -1):
                s = cut[j][k]
                lines.append(join.join(words[s:k]))
                counts.append(k - s)
                k = s
            lines.reverse()
            counts.reverse()
            cost = dp[n][n_words]
            if best is None or cost < best[0]:
                best = (cost, Layout(size, lines, top, lh, None if join else counts))
    return None if best is None else best[1]


def manual_lines(text: str) -> list[str] | None:
    """사람이 나눈 줄 (번역문 속 줄바꿈). 줄바꿈이 없으면 None — 식자가 어절 단위로 나눈다."""
    if "\n" not in text:
        return None
    return [ln for ln in (" ".join(x.split()) for x in text.split("\n")) if ln] or None


def layout_lines(lines: list[str], chain: FontChain, size: int, ell: Ellipse) -> Layout | None:
    """정해진 줄을 이 크기로 타원 안에 넣는다. 안 들어가면 None."""
    _, cy, _, ry = ell
    lh = size * LINE_HEIGHT
    if len(lines) * lh > 2 * ry:
        return None
    top = cy - len(lines) * lh / 2
    for i, line in enumerate(lines):
        if chain.length(line, size) > 2 * min(_half_width(ell, top + i * lh), _half_width(ell, top + (i + 1) * lh)):
            return None
    return Layout(size, lines, top, lh)


def at_size(text: str, chain: FontChain, ell: Ellipse, size: int, lang: str = "ko",
            units: list[str] | None = None) -> Layout | None:
    """이 크기로만 (사람이 정한 크기, 또는 다시 그릴 때 지난번 크기). 안 들어가면 None."""
    lines = manual_lines(text)
    if lines:
        return layout_lines(lines, chain, size, ell)
    return layout(tokens(text, lang, units), chain, size, ell, joiner(lang))


def fit(text: str, chain: FontChain, ell: Ellipse, max_size: int, min_size: int, lang: str = "ko",
        units: list[str] | None = None) -> Layout | None:
    """들어가는 가장 큰 글자 크기를 찾는다(이분 탐색). 외톨이 줄이 있으면 최대 15%까지 줄여 본다.
    사람이 나눈 줄이면 줄은 그대로 두고 크기만 찾는다."""
    words = tokens(text, lang, units)
    if not words or max_size < min_size:
        return None
    lines = manual_lines(text)
    join = joiner(lang)

    def place(size: int) -> Layout | None:
        return layout_lines(lines, chain, size, ell) if lines else layout(words, chain, size, ell, join)

    if (lay := place(max_size)) is None:
        lo, hi = min_size, max_size - 1  # 들어가는 가장 큰 크기 ∈ [lo, hi]
        if (lay := place(lo)) is None:
            return None
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if (m := place(mid)) is not None:
                lo, lay = mid, m
            else:
                hi = mid - 1
    if lines or not lay.has_orphan():
        return lay
    for size in range(lay.size - 1, max(min_size, int(lay.size * ORPHAN_SHRINK)) - 1, -1):
        if (alt := layout(words, chain, size, ell, join)) is not None and not alt.has_orphan():
            return alt
    return lay


def _greedy(words: list[str], chain: FontChain, size: int, width: float, join: str = " ") -> list[str]:
    lines: list[str] = []
    for w in words:
        if lines and chain.length(lines[-1] + join + w, size) <= width:
            lines[-1] += join + w
        else:
            lines.append(w)
    return lines


# ---------- 배치와 그리기 ----------
@dataclass
class Placement:
    region_id: int
    text: str  # 번역문. 줄바꿈("\n")이 있으면 사람이 나눈 줄
    ellipse: Ellipse
    ink: Color = (0, 0, 0)
    stroke: Color | None = None
    role: str = "dialogue"
    size: int | None = None  # 이 크기로만 그린다
    page_size: bool = True  # 페이지 글자 크기 맞추기에 넣는가 (사람이 정한 크기는 넣지 않는다)
    lang: str = "ko"  # 번역 언어 (끊는 단위)
    units: list[str] | None = None  # 일본어 문절 (번역할 때 AI가 준 경계)
    vertical: bool = False  # 세로쓰기 (일본어 페이지 만화)


@dataclass
class Placed:
    region_id: int
    size: int
    lines: list[str]
    bbox: tuple[int, int, int, int]  # 그린 글자 전체의 상자
    overflow: bool


@dataclass
class TypesetResult:
    image: np.ndarray
    placed: list[Placed] = field(default_factory=list)
    overflow: list[int] = field(default_factory=list)  # force=False일 때 넣지 못한 영역


def anchor_ellipse(text_box, bubble_box, kx: float = 0.86, ky: float = 0.84) -> Ellipse:
    """글자를 넣을 타원. 중심은 원문 글자 덩어리의 중심(식자가가 이미 가운데에 맞춘 위치),
    크기는 말풍선 상자에서 가져오되 중심에서 말풍선 경계까지의 가까운 쪽 거리를 넘지 않게(최소 반지름의 70%).
    말풍선이 없으면(배경 위 글자) 원문 상자를 가로로 넉넉히 쓴다."""
    tx, ty = (text_box[0] + text_box[2]) / 2, (text_box[1] + text_box[3]) / 2
    if bubble_box is None:
        w, h = text_box[2] - text_box[0], text_box[3] - text_box[1]
        return (tx, ty, max(w, h * 0.8) * 0.75, max(h, w * 0.6) * 0.6)
    bx0, by0, bx1, by1 = bubble_box
    brx, bry = (bx1 - bx0) / 2, (by1 - by0) / 2
    rx = max(min(tx - bx0, bx1 - tx), 0.7 * brx) * kx
    ry = max(min(ty - by0, by1 - ty), 0.7 * bry) * ky
    return (tx, ty, rx, ry)


STRIP_MAX_RATIO = 0.05  # 웹툰 스트립: 폭 기준 (휴대폰 폭으로 읽으므로 페이지 만화보다 글자가 크다. 1080px → 54px)
STRIP_MIN_RATIO = 0.022  # (1080px → 24px)


def default_sizes(image_shape) -> tuple[int, int]:
    h, w = image_shape[:2]
    if h > w * 2:  # 웹툰 스트립
        return max(10, round(w * STRIP_MAX_RATIO)), max(9, round(w * STRIP_MIN_RATIO))
    short = min(h, w)
    return max(10, round(short * MAX_SIZE_RATIO)), max(9, round(short * MIN_SIZE_RATIO))


def typeset(
    image: np.ndarray,
    placements: list[Placement],
    fonts: FontBook,
    sizes: tuple[int, int] | None = None,
    force: bool = False,
) -> TypesetResult:
    """image는 바꾸지 않고 사본에 그린다. force=False면 넘치는 영역은 그리지 않고 overflow에 담는다."""
    with _LOCK:  # 글꼴 객체를 스레드끼리 같이 쓴다 (작업 실행기와 편집 일꾼)
        return _typeset(image, placements, fonts, sizes or default_sizes(image.shape), force)


_LOCK = threading.Lock()


def _fit(p: Placement, chain: FontChain, max_size: int, min_size: int):
    if p.vertical:
        return vfit(p.text, chain, p.ellipse, max_size, min_size, p.units)
    return fit(p.text, chain, p.ellipse, max_size, min_size, p.lang, p.units)


def _at(p: Placement, chain: FontChain, size: int):
    if p.vertical:
        return vat_size(p.text, p.ellipse, size, p.units)
    return at_size(p.text, chain, p.ellipse, size, p.lang, p.units)


def _forced(p: Placement, chain: FontChain, min_size: int):
    """넘칠 때: 정한 크기(없으면 최소 크기)로 말풍선 밖으로 조금 넘치게."""
    size = p.size or min_size
    if p.vertical:
        return vforced(p.text, p.ellipse, size, p.units)
    join = joiner(p.lang)
    lines = manual_lines(p.text) or _greedy(tokens(p.text, p.lang, p.units), chain, size, p.ellipse[2] * 2 * 1.15, join)
    lh = size * LINE_HEIGHT
    return Layout(size, lines, p.ellipse[1] - len(lines) * lh / 2, lh)


def _typeset(image: np.ndarray, placements: list[Placement], fonts: FontBook, sizes: tuple[int, int],
             force: bool) -> TypesetResult:
    max_size, min_size = sizes
    fits = {}
    for p in placements:
        chain = fonts.chain(p.role)
        fits[p.region_id] = _at(p, chain, p.size) if p.size else _fit(p, chain, max_size, min_size)
    maxes = [f.size for p in placements if (f := fits[p.region_id]) and p.page_size]
    page_size = int(statistics.median(maxes)) if maxes else max_size

    out = Image.fromarray(image.copy())
    draw = ImageDraw.Draw(out)
    res = TypesetResult(np.empty(0))
    for p in placements:
        chain = fonts.chain(p.role)
        own = fits[p.region_id]
        if p.size:
            lay = own
        else:
            lay = _fit(p, chain, min(page_size, own.size), min_size) if own else None
        overflow = lay is None
        if overflow:
            if not force:
                res.overflow.append(p.region_id)
                continue
            lay = _forced(p, chain, min_size)
        stroke = p.stroke if p.stroke is not None else ((255, 255, 255) if overflow else None)
        if isinstance(lay, VLayout):
            bbox = _vdraw(out, draw, p, chain, lay, stroke)
            lines = ["".join(c) for c in lay.cols]
        else:
            bbox = _draw(draw, p, chain, lay, stroke)
            lines = lay.lines
        res.placed.append(Placed(p.region_id, lay.size, lines, bbox, overflow))
    res.image = np.array(out)
    return res


def _draw(draw: ImageDraw.ImageDraw, p: Placement, chain: FontChain, lay: Layout, stroke: Color | None):
    size = lay.size
    sw = max(2, round(size * 0.09)) if stroke else 0
    x0 = y0 = 10**9
    x1 = y1 = -(10**9)
    for i, line in enumerate(lay.lines):
        y = lay.top + i * lay.line_height + (lay.line_height - size) / 2
        x = p.ellipse[0] - chain.length(line, size) / 2
        for face, run in chain.runs(line):
            f = face.at(size)
            draw.text((x, y), run, font=f, fill=p.ink, stroke_width=sw, stroke_fill=stroke or p.ink)
            bx = draw.textbbox((x, y), run, font=f, stroke_width=sw)
            x0, y0, x1, y1 = min(x0, bx[0]), min(y0, bx[1]), max(x1, bx[2]), max(y1, bx[3])
            x += f.getlength(run)
    return (int(x0), int(y0), int(np.ceil(x1)), int(np.ceil(y1)))


# ---------- 세로쓰기 (일본어 페이지 만화, 0단계 검증 4-b) ----------
# Pillow에 raqm이 없어 OpenType vert를 쓰지 못한다. 세로용 문장부호는 Unicode 세로 표현형으로 바꾸고,
# 장음·물결은 90° 돌려 그린다. 縦中横: 두 자리 이하 숫자와 「!?」 쌍은 한 칸에 가로로.
VERT_FORMS = {"、": "︑", "。": "︒", "「": "﹁", "」": "﹂", "『": "﹃", "』": "﹄", "（": "︵", "）": "︶",
              "…": "︙", "‥": "︰", "，": "︐", "：": "︓", "；": "︔", "【": "︻", "】": "︼", "〈": "︿", "〉": "﹀",
              "《": "︽", "》": "︾", "〔": "︹", "〕": "︺"}
ROTATE = set("ー～〜—─―-~=＝－")
NO_COL_START = set("、。，．」』）】〕〉》！？!?…‥ー〜～・：；") | JA_SMALL
NO_COL_END = set("「『（【〔〈《")
COL_PITCH = 1.25  # 열 간격 = 글자 크기 × 이 값
VMAX_FILL = 0.88  # 먼저 열 길이를 타원 높이의 이 비율까지만 채워 본다 (위아래 여백)
_FULLWIDTH = {c: chr(ord(c) + 0xFEE0) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789!?&%#@+"}


def cells_of(text: str) -> list[str]:
    """세로쓰기 칸. 두 자리 이하 숫자와 !? 쌍은 縦中横 한 칸, 나머지 영문·숫자는 전각으로 한 칸씩."""
    t = "".join(text.split()).translate(str.maketrans("０１２３４５６７８９！？", "0123456789!?"))
    out, i = [], 0
    while i < len(t):
        if t[i].isascii() and t[i].isdigit():
            j = i
            while j < len(t) and t[j].isascii() and t[j].isdigit():
                j += 1
            run = t[i:j]
            out += [run] if len(run) <= 2 else [_FULLWIDTH[c] for c in run]
            i = j
        elif t[i] in "!?" and i + 1 < len(t) and t[i + 1] in "!?":
            out.append(t[i : i + 2])
            i += 2
        else:
            out.append(_FULLWIDTH.get(t[i], t[i]))
            i += 1
    return out


def _tcy(cell: str) -> bool:
    return len(cell) == 2 or (len(cell) == 1 and cell.isascii() and cell.isdigit())


def phrases_of(text: str, units: list[str] | None) -> list[list[str]]:
    """세로쓰기의 끊는 단위(문절)를 칸으로. 금칙 글자로 시작하는 단위는 앞에, 여는 괄호로 끝나면 뒤에 붙인다."""
    out: list[list[str]] = []
    for u in _ja_units(text, units):
        cs = cells_of(u)
        if not cs:
            continue
        if out and (all(c in NO_COL_START for c in cs) or out[-1][-1] in NO_COL_END):
            out[-1] += cs
        else:
            out.append(cs)
    return out


def _half_height(ell: Ellipse, x: float) -> float:
    cx, _, rx, ry = ell
    t = 1 - ((x - cx) / rx) ** 2
    return ry * float(np.sqrt(t)) if t > 0 else 0.0


@dataclass
class VLayout:
    size: int
    cols: list[list[str]]  # 오른쪽 열부터
    xs: list[float]  # 열 가운데 x
    top: float


def _pack_balanced(phrases: list[list[str]], caps: list[int]) -> list[list[str]] | None:
    """문절을 정확히 len(caps)열로, 열마다 칸 수 ≤ cap. 가장 꽉 찬 열의 채움 비율이 가장 낮게 (DP)."""
    lens = [len(p) for p in phrases]
    n_ph, n = len(phrases), len(caps)
    if n_ph < n:
        return None
    inf = float("inf")
    dp = [[inf] * (n_ph + 1) for _ in range(n + 1)]
    cut = [[-1] * (n_ph + 1) for _ in range(n + 1)]
    dp[0][0] = 0.0
    for j in range(1, n + 1):
        for k in range(j, n_ph + 1):
            length = 0
            for st in range(k - 1, j - 2, -1):
                length += lens[st]
                if length > caps[j - 1]:
                    break
                if dp[j - 1][st] == inf:
                    continue
                v = max(dp[j - 1][st], length / caps[j - 1])
                if v < dp[j][k]:
                    dp[j][k], cut[j][k] = v, st
    if dp[n][n_ph] == inf:
        return None
    cols, k = [], n_ph
    for j in range(n, 0, -1):
        st = cut[j][k]
        cols.append([c for ph in phrases[st:k] for c in ph])
        k = st
    return cols[::-1]


def _pack_split(phrases: list[list[str]], caps: list[int]) -> list[list[str]] | None:
    """문절이 한 열보다 길면 칸 단위로 쪼개 앞에서부터 채운다 (다음 열이 금칙 글자로 시작하지 않게)."""
    cells = [c for ph in phrases for c in ph]
    cols, i = [], 0
    for cap in caps:
        if i >= len(cells):
            break
        k = min(cap, len(cells) - i)
        while k > 1 and i + k < len(cells) and cells[i + k] in NO_COL_START:
            k -= 1
        cols.append(cells[i : i + k])
        i += k
    return cols if i >= len(cells) else None


def _columns(n: int, size: int, ell: Ellipse) -> tuple[list[float], list[float]]:
    cx = ell[0]
    pitch = size * COL_PITCH
    xs = [cx + (n - 1) / 2 * pitch - i * pitch for i in range(n)]
    heights = [2 * min(_half_height(ell, x - size / 2), _half_height(ell, x + size / 2)) for x in xs]
    return xs, heights


def vlayout(phrases: list[list[str]], size: int, ell: Ellipse, split: bool = False,
            max_fill: float = 1.0) -> VLayout | None:
    """열 수를 모두 시험해서 가장 꽉 찬 열의 채움이 가장 낮은 배치를 고른다 (열이 늘면 작은 벌점)."""
    cy, rx = ell[1], ell[2]
    best: tuple[float, VLayout] | None = None
    for n in range(1, 40):
        if n * size * COL_PITCH - (COL_PITCH - 1) * size > 2 * rx:
            break
        xs, heights = _columns(n, size, ell)
        caps = [int(h // size) for h in heights]
        if min(caps) < 1:
            continue
        cols = _pack_split(phrases, caps) if split else _pack_balanced(phrases, caps)
        if not cols or len(cols) != n:
            continue
        fill = max(len(c) * size / h for c, h in zip(cols, heights, strict=True))
        if fill > max_fill:
            continue
        cost = fill + 0.08 * n
        if best is None or cost < best[0]:
            best = (cost, VLayout(size, cols, xs, cy - max(len(c) for c in cols) * size / 2))
    return None if best is None else best[1]


def _manual_cols(lines: list[str], size: int, ell: Ellipse) -> VLayout | None:
    cols = [cells_of(ln) for ln in lines]
    xs, heights = _columns(len(cols), size, ell)
    if len(cols) * size * COL_PITCH - (COL_PITCH - 1) * size > 2 * ell[2]:
        return None
    if any(len(c) * size > h for c, h in zip(cols, heights, strict=True)):
        return None
    return VLayout(size, cols, xs, ell[1] - max(len(c) for c in cols) * size / 2)


def vat_size(text: str, ell: Ellipse, size: int, units: list[str] | None = None) -> VLayout | None:
    if lines := manual_lines(text):
        return _manual_cols(lines, size, ell)
    phrases = phrases_of(text, units)
    if not phrases:
        return None
    return vlayout(phrases, size, ell) or vlayout(phrases, size, ell, split=True)


def vfit(text: str, chain: FontChain, ell: Ellipse, max_size: int, min_size: int,
         units: list[str] | None = None) -> VLayout | None:
    """들어가는 가장 큰 크기. 먼저 문절을 끊지 않고 위아래 여백을 두는 배치 → 여백 완화 → 문절을 쪼갬 순서로 찾는다."""
    if max_size < min_size:
        return None
    lines = manual_lines(text)
    phrases = phrases_of(text, units)
    if not phrases:
        return None
    passes = [lambda s: _manual_cols(lines, s, ell)] if lines else [
        lambda s: vlayout(phrases, s, ell, False, VMAX_FILL),
        lambda s: vlayout(phrases, s, ell, False, 1.0),
        lambda s: vlayout(phrases, s, ell, True, 1.0),
    ]
    for place in passes:
        if (lay := place(min_size)) is None:
            continue
        lo, hi = min_size, max_size  # 들어가는 가장 큰 크기 ∈ [lo, hi]
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if (m := place(mid)) is not None:
                lo, lay = mid, m
            else:
                hi = mid - 1
        return lay
    return None


def vforced(text: str, ell: Ellipse, size: int, units: list[str] | None = None) -> VLayout:
    """넘칠 때: 열 길이를 타원 높이로 두고 필요한 만큼 열을 늘린다 (타원 밖으로 조금 넘친다)."""
    cells = [c for ph in phrases_of(text, units) for c in ph] or [" "]
    cap = max(1, int(2 * ell[3] // size))
    cols = _pack_split([[c] for c in cells], [cap] * len(cells)) or [cells]
    xs, _ = _columns(len(cols), size, ell)
    return VLayout(size, cols, xs, ell[1] - max(len(c) for c in cols) * size / 2)


def _vdraw(img: Image.Image, draw: ImageDraw.ImageDraw, p: Placement, chain: FontChain, lay: VLayout,
           stroke: Color | None):
    size = lay.size
    sw = max(2, round(size * 0.09)) if stroke else 0
    x0 = y0 = 10**9
    x1 = y1 = -(10**9)
    for x, col in zip(lay.xs, lay.cols, strict=True):
        for k, cell in enumerate(col):
            cy = lay.top + k * size + size / 2
            box = _vcell(img, draw, cell, x, cy, size, chain, p.ink, stroke, sw)
            x0, y0, x1, y1 = min(x0, box[0]), min(y0, box[1]), max(x1, box[2]), max(y1, box[3])
    return (int(x0), int(y0), int(np.ceil(x1)), int(np.ceil(y1)))


def _vcell(img, draw, cell: str, x: float, y: float, size: int, chain: FontChain, ink: Color, stroke: Color | None,
           sw: int) -> tuple[float, float, float, float]:
    """칸 하나를 (x, y) 가운데에 그린다. 반환: 그린 상자."""
    fill, sf = ink, stroke or ink
    if _tcy(cell):  # 縦中横
        f = chain.face_for(cell[0]).at(max(6, int(size * (0.7 if len(cell) == 2 else 0.9))))
        draw.text((x, y), cell, font=f, fill=fill, anchor="mm", stroke_width=sw, stroke_fill=sf)
        return draw.textbbox((x, y), cell, font=f, anchor="mm", stroke_width=sw)
    if cell in ROTATE:
        f = chain.face_for(cell).at(size)
        tile = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
        ImageDraw.Draw(tile).text((size, size), cell, font=f, fill=(*fill, 255), anchor="mm", stroke_width=sw,
                                  stroke_fill=(*sf, 255))
        tile = tile.rotate(-90)
        img.paste(tile, (int(x - size), int(y - size)), tile)
        return (x - size / 2 - sw, y - size / 2 - sw, x + size / 2 + sw, y + size / 2 + sw)
    ch = VERT_FORMS.get(cell, cell)
    f = chain.face_for(ch).at(size)
    dx, dy = (size * 0.1, -size * 0.1) if cell in JA_SMALL else (0.0, 0.0)
    draw.text((x + dx, y + dy), ch, font=f, fill=fill, anchor="mm", stroke_width=sw, stroke_fill=sf)
    return draw.textbbox((x + dx, y + dy), ch, font=f, anchor="mm", stroke_width=sw)
