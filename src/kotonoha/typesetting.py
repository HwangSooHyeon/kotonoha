"""식자: 번역문을 말풍선 모양에 맞춰 써 넣는다 (v1-plan 2.6). M1은 한국어 가로쓰기.

    result = typeset(image, [Placement(...), ...], FontBook.korean())

- 끊는 단위: 한국어 어절(띄어쓰기). 단어 중간에서 줄을 바꾸지 않는다.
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

NO_LINE_START = set("、。，．・：；？！ー～…‥）」』】〕〉》,.!?~)]}…·")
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

    def has_orphan(self) -> bool:
        return len(self.lines) > 1 and any(" " not in ln and len(ln) <= ORPHAN_MAX_CHARS for ln in self.lines)


def tokens(text: str) -> list[str]:
    """어절. 줄 첫머리에 오면 안 되는 문장부호만 있는 토큰은 앞 어절에 붙인다."""
    out: list[str] = []
    for w in text.split():
        if out and (w[0] in NO_LINE_START or out[-1][-1] in NO_LINE_END) and all(c in NO_LINE_START for c in w):
            out[-1] += " " + w  # 「… 」처럼 문장부호만 있는 어절
        else:
            out.append(w)
    return out


def layout(words: list[str], chain: FontChain, size: int, ell: Ellipse) -> Layout | None:
    """어절 단위로만 끊어서 타원 안에 넣는다. 줄 수마다 DP로 줄 길이를 고르게. 안 되면 None."""
    _, cy, _, ry = ell
    space = chain.length(" ", size)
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
            lines, k = [], n_words
            for j in range(n, 0, -1):
                s = cut[j][k]
                lines.append(" ".join(words[s:k]))
                k = s
            lines.reverse()
            cost = dp[n][n_words]
            if best is None or cost < best[0]:
                best = (cost, Layout(size, lines, top, lh))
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


def at_size(text: str, chain: FontChain, ell: Ellipse, size: int) -> Layout | None:
    """이 크기로만 (사람이 정한 크기, 또는 다시 그릴 때 지난번 크기). 안 들어가면 None."""
    lines = manual_lines(text)
    return layout_lines(lines, chain, size, ell) if lines else layout(tokens(text), chain, size, ell)


def fit(text: str, chain: FontChain, ell: Ellipse, max_size: int, min_size: int) -> Layout | None:
    """들어가는 가장 큰 글자 크기를 찾는다(이분 탐색). 외톨이 줄이 있으면 최대 15%까지 줄여 본다.
    사람이 나눈 줄이면 줄은 그대로 두고 크기만 찾는다."""
    words = tokens(text)
    if not words or max_size < min_size:
        return None
    lines = manual_lines(text)

    def place(size: int) -> Layout | None:
        return layout_lines(lines, chain, size, ell) if lines else layout(words, chain, size, ell)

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
        if (alt := layout(words, chain, size, ell)) is not None and not alt.has_orphan():
            return alt
    return lay


def _greedy(words: list[str], chain: FontChain, size: int, width: float) -> list[str]:
    lines: list[str] = []
    for w in words:
        if lines and chain.length(lines[-1] + " " + w, size) <= width:
            lines[-1] += " " + w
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


def default_sizes(image_shape) -> tuple[int, int]:
    short = min(image_shape[:2])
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


def _typeset(image: np.ndarray, placements: list[Placement], fonts: FontBook, sizes: tuple[int, int],
             force: bool) -> TypesetResult:
    max_size, min_size = sizes
    fits = {}
    for p in placements:
        chain = fonts.chain(p.role)
        fits[p.region_id] = (at_size(p.text, chain, p.ellipse, p.size) if p.size
                             else fit(p.text, chain, p.ellipse, max_size, min_size))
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
            lay = fit(p.text, chain, p.ellipse, min(page_size, own.size), min_size) if own else None
        overflow = lay is None
        if overflow:
            if not force:
                res.overflow.append(p.region_id)
                continue
            size = p.size or min_size
            lines = manual_lines(p.text) or _greedy(tokens(p.text), chain, size, p.ellipse[2] * 2 * 1.15)
            lh = size * LINE_HEIGHT
            lay = Layout(size, lines, p.ellipse[1] - len(lines) * lh / 2, lh)
        stroke = p.stroke if p.stroke is not None else ((255, 255, 255) if overflow else None)
        bbox = _draw(draw, p, chain, lay, stroke)
        res.placed.append(Placed(p.region_id, lay.size, lay.lines, bbox, overflow))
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
