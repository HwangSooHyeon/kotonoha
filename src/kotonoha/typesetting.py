"""식자: 번역문을 말풍선 모양에 맞춰 써 넣는다 (v1-plan 2.6).

    result = typeset(image, [Placement(...), ...], FontBook.for_target("ko"))

- 번역 언어: 한국어·영어는 가로쓰기. 일본어는 페이지 만화면 세로쓰기, 웹툰이면 가로쓰기 (Placement.vertical).
- 끊는 단위: 한국어 어절, 영어 단어(하이픈 없음), 일본어 문절(번역할 때 AI가 준 경계, 없으면 글자 단위 + 금칙).
  단어 중간에서 줄을 바꾸지 않는다.
- 줄 배분: 줄 수마다 DP로 줄 길이를 고르게 나누고, 말풍선 타원의 그 높이 폭을 넘지 않게 한다.
- 글자 크기: 페이지 단위로 맞춘다(영역별 최대 크기의 중앙값). 작은 말풍선만 더 작게.
- 짧은 어절 외톨이 줄(0단계 4-2): 글자를 조금(최대 15%) 줄여서라도 피한다.
- 글꼴 대체: 기본 글꼴에 없는 글자는 대체 글꼴로 그린다(0단계 4-1: 「─」가 그때 쓰던 Pretendard에 없었다).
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

import cv2
import numpy as np
from fontTools.ttLib import TTCollection, TTFont
from PIL import Image, ImageChops, ImageDraw, ImageFont

from . import assets

Color = tuple[int, int, int]
Ellipse = tuple[float, float, float, float]  # cx, cy, rx, ry

JA_SMALL = set("ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ")
NO_LINE_START = set("、。，．・：；？！ー～…‥⋯）」』】〕〉》,.!?~)]}…·") | JA_SMALL
NO_LINE_END = set("（「『【〔〈《([{")
LINE_HEIGHT = 1.28  # 줄 간격 = 글자 크기 × 이 값 (1.18은 촘촘해 읽기 어려웠다, 2026-12-07)
ORPHAN_MAX_CHARS = 2  # 이 길이 이하의 어절이 혼자 한 줄이면 외톨이
ORPHAN_SHRINK = 0.85  # 외톨이를 피하려고 이만큼까지 줄여 본다
SQUEEZE = 0.9  # 한국어 장평: 원문 크기에 못 미칠 때 글자 폭을 이만큼까지 좁혀 본다 (정발 식자에서 흔한 90%)
SQUEEZE_GAIN = 1.05  # 장평을 줄여서 글자가 이만큼 이상 커질 때만 그렇게 한다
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


# Linux의 Noto CJK (index 1 = KR). 배포판마다 경로가 다르다: Debian·Ubuntu, Fedora, Arch, openSUSE
LINUX_CJK = [("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 1),
             ("/usr/share/fonts/google-noto-sans-cjk-vf-fonts/NotoSansCJK-VF.ttc", 1),
             ("/usr/share/fonts/google-noto-sans-cjk-fonts/NotoSansCJK-Bold.ttc", 1),
             ("/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc", 1),
             ("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc", 1)]


def system_fallbacks() -> list[FontFace]:
    """사용자 PC에 있는 한국어·일본어 글꼴(대체용). 앱에 넣지 않는다."""
    cands = {
        "darwin": [("/System/Library/Fonts/AppleSDGothicNeo.ttc", 0), ("/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc", 0),
                   ("/System/Library/Fonts/Apple Symbols.ttf", 0)],
        "win32": [("C:/Windows/Fonts/malgunbd.ttf", 0), ("C:/Windows/Fonts/malgun.ttf", 0), ("C:/Windows/Fonts/YuGothB.ttc", 0),
                  ("C:/Windows/Fonts/seguisym.ttf", 0)],
    }.get(sys.platform, LINUX_CJK)
    return [FontFace(Path(p), i) for p, i in cands if Path(p).exists()]


@dataclass
class FontChain:
    """기본 글꼴 + 대체 글꼴. 글자마다 처음으로 그 글자를 가진 글꼴을 쓴다."""

    faces: list[FontFace]
    squeeze: float = 1.0  # 장평 (글자 폭 배율). 길이만 이만큼 줄여 재고, 그릴 때 _draw가 가로로 줄인다

    def squeezed(self, k: float) -> FontChain:
        return FontChain(self.faces, k)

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
        return self.squeeze * sum(f.at(size).getlength(s) for f, s in self.runs(text))


KOREAN_CONTRAST = 2.0  # 한국어 굵기 대비 (비교 그림 1·2·3 가운데 3번, 2026-12-07)


@dataclass
class FontBook:
    """역할(종류·어조) → 글꼴 체인."""

    roles: dict[str, FontChain]
    # 역할 → 같은 글꼴의 여러 굵기 (원문 획 굵기를 따를 때 고른다). 없으면 roles의 한 굵기만 쓴다.
    weights: dict[str, list[FontChain]] = field(default_factory=dict)
    contrast: float = 1.0  # 굵기 대비: 원문 굵기 비를 이만큼 제곱한다 (1이면 원문 그대로, 크면 가는 것은 더 가늘게 굵은 것은 더 굵게)

    def chain(self, role: str, weight: float | None = None, chosen: bool = False) -> FontChain:
        """weight: 원문 획 굵기 ÷ 보통 대사의 획 굵기. 기본 굵기의 획에 이 값을 곱한 굵기에
        가장 가까운 것을 고른다 (원문이 가늘면 가늘게, 굵으면 굵게).
        chosen: 사람이 편집에서 보통·굵게를 골랐다. 보통은 기본 굵기, 굵게는 그보다 한 단계 굵은 것
        (한국어: 본명조 Bold → 본고딕 Bold). 두 역할이 같은 글꼴이면 골라도 바뀌지 않았다 (Windows QA 2026-12-14)."""
        base = self.roles.get(role) or self.roles["dialogue"]
        family = self.weights.get("dialogue") if role in ("dialogue", "shout") else None
        if chosen and family and role == "shout":
            normal = face_stroke(self.roles["dialogue"].faces[0])
            heavier = [c for c in family if face_stroke(c.faces[0]) > normal * 1.05]
            return min(heavier, key=lambda c: face_stroke(c.faces[0])) if heavier else base
        if chosen:
            return base
        if weight is None or not family:
            return base
        # 원문 굵기를 잴 수 있으면 어조(외침)가 아니라 잰 굵기를 따른다: AI는 "!!"만 있어도 외침으로 본다
        want = face_stroke(self.roles["dialogue"].faces[0]) * weight**self.contrast
        return min(family, key=lambda c: abs(face_stroke(c.faces[0]) - want))

    @classmethod
    def korean(cls) -> FontBook:
        """본명조 다섯 굵기를 기본으로, 원문 획이 아주 굵으면 본고딕 Bold·Black (2026-12-07 결정, 제품 결정 "한국어 글꼴").
        원문 굵기 비를 제곱해서(대비 2) 가는 대사는 더 가늘게, 굵은 외침은 더 굵게 고른다. 원문 굵기를 못 재면 본명조 Bold.
        효과음·주석은 검은고딕."""
        fb = system_fallbacks()

        def ch(a: assets.Asset) -> FontChain:
            return FontChain([FontFace(assets.path(a)), *fb])

        serif = [ch(a) for a in (assets.NOTO_SERIF_KR_LIGHT, assets.NOTO_SERIF_KR_REGULAR, assets.NOTO_SERIF_KR_MEDIUM,
                                 assets.NOTO_SERIF_KR_SEMIBOLD, assets.NOTO_SERIF_KR_BOLD)]
        sans = [ch(assets.NOTO_SANS_KR_BOLD), ch(assets.NOTO_SANS_KR_BLACK)]
        body, black = serif[-1], ch(assets.BLACK_HAN_SANS)
        return cls({"dialogue": body, "shout": body, "annotation": black, "sfx": black},
                   {"dialogue": serif + sans}, contrast=KOREAN_CONTRAST)

    @classmethod
    def for_target(cls, target: str = "ko", vertical: bool = False) -> FontBook:
        """번역 언어의 기본 글꼴 (research/2026-11-28-typesetting-fonts.md). 일본어는 세로쓰기면 가나 고정폭(N),
        가로쓰기(웹툰)면 비례폭(P). 영어는 Comic Neue Bold (Wild Words와 같은 무료 글꼴은 없다)."""
        if target == "ko":
            return cls.korean()
        fb = system_fallbacks()
        if target == "ja":
            body = FontChain([FontFace(assets.path(assets.GENEI_ANTIQUE_N if vertical else assets.GENEI_ANTIQUE_P)), *fb])
            return cls({"dialogue": body, "shout": body, "annotation": body, "sfx": body})
        if target == "en":
            bold = FontChain([FontFace(assets.path(assets.COMIC_NEUE_BOLD)), *fb])
            return cls({"dialogue": bold, "shout": bold, "annotation": bold, "sfx": bold})
        raise ValueError(f"no fonts for target {target}")


# ---------- 획 굵기 ----------
STROKE_SAMPLE = "말풍선안의대사를읽는다"


def _skeleton(m: np.ndarray) -> np.ndarray:
    """형태학적 뼈대 (선의 길이를 재려고)."""
    m = m.astype(np.uint8)
    out = np.zeros_like(m)
    k = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    while m.any():
        e = cv2.erode(m, k)
        out |= m - cv2.dilate(e, k)
        m = e
    return out.astype(bool)


def stroke_width(gray: np.ndarray, mask: np.ndarray, dark: int = 110) -> float | None:
    """획 두께: 잉크 양(옅은 가장자리는 옅은 만큼) ÷ 뼈대 길이. gray는 흰 바탕 검은 글자 기준 (0~255)."""
    ink = (gray < dark) & mask
    if ink.sum() < 20:
        return None
    amount = float(((255 - gray.astype(np.float32)) / 255 * mask).sum())
    return amount / max(1, int(_skeleton(ink).sum()))


@lru_cache(maxsize=64)
def _face_stroke(path: str, index: int) -> float:
    size = 120
    f = _pil_font(path, index, size)
    im = Image.new("L", (size * (len(STROKE_SAMPLE) + 2), size * 2), 255)
    ImageDraw.Draw(im).text((size // 2, size // 2), STROKE_SAMPLE, font=f, fill=0)
    g = np.array(im)
    return (stroke_width(g, g < 250) or 0.0) / size


def face_stroke(face: FontFace) -> float:
    """글꼴의 획 두께 ÷ 글자 크기."""
    return _face_stroke(str(face.path), face.index)


# ---------- 글자를 넣을 자리 ----------
class Area:
    """글자를 넣을 수 있는 자리: (x, y)에서 시작하는 bool 마스크와 기준점(cx, cy).

    말풍선이면 실제 안쪽 모양에서 여백을 뺀 곳이고(bubble_area), 아니면 타원을 그대로 칠한 것이다(as_area).
    줄·열은 기준점을 지나는 가로·세로 구간 안에만 놓는다. 그래서 말풍선 꼬리나 옆으로 튀어나온 곳으로 새지 않는다."""

    def __init__(self, x: int, y: int, mask: np.ndarray, cx: float, cy: float):
        self.x, self.y, self.mask = int(x), int(y), mask.astype(bool)
        h, w = self.mask.shape
        self.cx, self.cy = float(cx), float(cy)
        ax = min(max(int(cx - x), 0), w - 1)
        ay = min(max(int(cy - y), 0), h - 1)
        self._l, self._r = _runs(self.mask, ax)
        self._l, self._r = self._l + x, self._r + x
        t, b = _runs(self.mask.T, ay)
        self._t, self._b = t + y, b + y

    def hspan(self, y0: float, y1: float) -> tuple[float, float] | None:
        """가로 띠 [y0, y1)의 모든 행이 기준 열을 지나며 안쪽인 구간 (왼쪽, 오른쪽)."""
        r0, r1 = int(np.floor(y0)) - self.y, int(np.ceil(y1)) - self.y
        if r0 < 0 or r1 > len(self._l) or r1 <= r0:
            return None
        lo, hi = float(self._l[r0:r1].max()), float(self._r[r0:r1].min())
        return (lo, hi) if hi > lo else None

    def vspan(self, x0: float, x1: float) -> tuple[float, float] | None:
        """세로 띠 [x0, x1)의 모든 열이 기준 행을 지나며 안쪽인 구간 (위, 아래)."""
        c0, c1 = int(np.floor(x0)) - self.x, int(np.ceil(x1)) - self.x
        if c0 < 0 or c1 > len(self._t) or c1 <= c0:
            return None
        lo, hi = float(self._t[c0:c1].max()), float(self._b[c0:c1].min())
        return (lo, hi) if hi > lo else None

    def vext(self) -> tuple[float, float]:
        """기준점을 지나는 세로 범위."""
        return self.vspan(self.cx - 0.5, self.cx + 0.5) or (self.cy, self.cy)

    def hext(self) -> tuple[float, float]:
        """기준점을 지나는 가로 범위."""
        return self.hspan(self.cy - 0.5, self.cy + 0.5) or (self.cx, self.cx)


def _runs(mask: np.ndarray, col: int) -> tuple[np.ndarray, np.ndarray]:
    """행마다 col 열을 포함하는 True 구간의 [왼쪽, 오른쪽) 경계. col이 False인 행은 빈 구간(+큰 값, -큰 값)."""
    left = mask[:, : col + 1][:, ::-1]
    nl = np.where(left.all(axis=1), left.shape[1], np.argmin(left, axis=1))
    right = mask[:, col:]
    nr = np.where(right.all(axis=1), right.shape[1], np.argmin(right, axis=1))
    lo = (col - nl + 1).astype(float)
    hi = (col + nr).astype(float)
    out = ~mask[:, col]
    lo[out], hi[out] = 1e9, -1e9
    return lo, hi


@lru_cache(maxsize=512)
def _ellipse_area(cx: float, cy: float, rx: float, ry: float) -> Area:
    x0, y0 = int(np.floor(cx - rx)), int(np.floor(cy - ry))
    x1, y1 = int(np.ceil(cx + rx)), int(np.ceil(cy + ry))
    xs = np.arange(x0, max(x1, x0 + 1)) + 0.5
    ys = np.arange(y0, max(y1, y0 + 1)) + 0.5
    m = ((xs[None, :] - cx) / max(rx, 1e-6)) ** 2 + ((ys[:, None] - cy) / max(ry, 1e-6)) ** 2 <= 1
    return Area(x0, y0, m, cx, cy)


def as_area(shape: Area | Ellipse) -> Area:
    if isinstance(shape, Area):
        return shape
    cx, cy, rx, ry = (float(v) for v in shape)
    return _ellipse_area(cx, cy, rx, ry)


BUBBLE_PAD = 0.06  # 말풍선 안쪽 여백 = 안쪽 모양의 짧은 쪽 × 이 값
BUBBLE_PAD_MIN = 4
NEAR_FILL = 40  # 말풍선 안쪽 색과 이만큼(채널 최대 차이)까지는 같은 바탕으로 본다


def bubble_area(image: np.ndarray, text_box, bubble_box, pad: float = BUBBLE_PAD) -> Area | None:
    """지운 뒤의 이미지에서 말풍선 안쪽을 찾는다: 원문 글자 자리와 같은 바탕색으로 이어진 영역.
    외곽선이 끊겨 바깥으로 새거나(상자 테두리에 많이 닿음), 바탕이 고르지 않으면 None (타원으로 대신한다).
    여백을 빼고, 기준점은 그 무게중심이다 (원문 글자 자리가 한쪽에 치우쳐 있어도 말풍선 가운데에 맞춘다)."""
    h, w = image.shape[:2]
    bx0, by0 = max(0, int(bubble_box[0]) - 4), max(0, int(bubble_box[1]) - 4)
    bx1, by1 = min(w, int(np.ceil(bubble_box[2])) + 4), min(h, int(np.ceil(bubble_box[3])) + 4)
    if bx1 - bx0 < 8 or by1 - by0 < 8:
        return None
    crop = image[by0:by1, bx0:bx1].astype(np.int16)
    tx0, ty0 = max(0, int(text_box[0]) - bx0), max(0, int(text_box[1]) - by0)
    tx1, ty1 = min(bx1 - bx0, int(np.ceil(text_box[2])) - bx0), min(by1 - by0, int(np.ceil(text_box[3])) - by0)
    if tx1 <= tx0 or ty1 <= ty0:
        return None
    bg = np.median(crop[ty0:ty1, tx0:tx1].reshape(-1, crop.shape[2]), axis=0)
    same = (np.abs(crop - bg).max(axis=2) <= NEAR_FILL).astype(np.uint8)
    n, labels = cv2.connectedComponents(same, connectivity=4)
    if n < 2:
        return None
    hits = np.bincount(labels[ty0:ty1, tx0:tx1].ravel(), minlength=n)
    hits[0] = 0
    lab = int(hits.argmax())
    inside = labels == lab
    border = np.concatenate([inside[0], inside[-1], inside[:, 0], inside[:, -1]])
    if border.mean() > 0.25:
        return None  # 외곽선이 없거나 끊겨서 바깥으로 샌다
    if inside[ty0:ty1, tx0:tx1].mean() < 0.5:
        return None  # 지운 자리가 고르지 않다 (스크린톤 위 글자 등)
    filled = _fill_holes(inside)
    ys, xs = np.nonzero(filled)
    short = min(ys.max() - ys.min() + 1, xs.max() - xs.min() + 1)
    p = max(BUBBLE_PAD_MIN, round(short * pad))
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * p + 1, 2 * p + 1))
    core = cv2.erode(filled.astype(np.uint8), k) > 0
    n2, lab2, stats, cents = cv2.connectedComponentsWithStats(core.astype(np.uint8), connectivity=4)
    if n2 < 2:
        return None
    big = 1 + int(stats[1:, cv2.CC_STAT_AREA].argmax())
    core = lab2 == big  # 꼬리 끝 같은 작은 조각은 버린다
    cx, cy = cents[big]
    if not core[int(cy), int(cx)]:
        dist = cv2.distanceTransform(core.astype(np.uint8), cv2.DIST_L2, 3)
        cy, cx = np.unravel_index(int(dist.argmax()), dist.shape)
    return Area(bx0, by0, core, bx0 + float(cx) + 0.5, by0 + float(cy) + 0.5)


def _fill_holes(m: np.ndarray) -> np.ndarray:
    """안쪽의 구멍(지우다 남은 점 등)을 메운다: 바깥에서 닿지 않는 False를 True로."""
    pad = np.pad(~m, 1, constant_values=True).astype(np.uint8)
    ff = pad.copy()
    cv2.floodFill(ff, None, (0, 0), 2)
    return m | (ff[1:-1, 1:-1] == 1)


TARGET_FLOOR = 0.85  # 원문 크기를 따를 때 최소 = 페이지 대사 원문 크기 가운데값 × 이 값
SINGLE_LINE_CELL = 1.3  # 잉크 폭이 한 글자 칸의 이 배 안이면 한 열(줄)
SINGLE_LINE_SPLIT = 0.5  # 한 열인데 잰 크기가 잉크 폭의 이 비율보다 작으면 획 사이를 띠 사이로 본 것
SOURCE_SIZE_MAX = 0.12  # 원문을 따라 키울 때 최대 = 페이지 짧은 변 × 이 값 (크게 외치는 대사, 효과음)


def source_size(glyph: np.ndarray | None, vertical: bool, text: str = "") -> float | None:
    """원문 글자 크기 추정: 글자 픽셀 마스크를 세로쓰기면 열, 가로쓰기면 행으로 투영해서 생기는 띠의 두께.
    마스크가 글자보다 두껍게 칠해져 이웃 열 사이가 얕게 이어지므로, 가장 짙은 곳의 30%보다 옅은 곳을 띠 사이로 본다.
    가장 두꺼운 띠의 절반보다 얇은 띠(후리가나, 문장부호)는 뺀 가운데값.
    text(인식한 원문)를 주면 한 열(줄)짜리 짧은 원문을 바로잡는다: 글자 몇 개뿐이면 열 안의 획 사이(「い」의 두 획)가
    띠 사이로 보여 크기를 반쯤으로 잰다. 잉크 폭이 한 글자 칸(열 길이 ÷ 글자 수)의 1.3배 안이라 한 열이 분명하고,
    잰 값이 그 폭의 절반보다 작을 때만 잉크 폭을 크기로 본다 (ブラよろ 16쪽 「はい!!」: 18 → 45)."""
    if glyph is None or not glyph.any():
        return None
    dens = glyph.mean(axis=0 if vertical else 1)
    prof = dens > dens.max() * 0.3
    edges = np.flatnonzero(np.diff(np.concatenate([[0], prof.astype(np.int8), [0]])))
    widths = edges[1::2] - edges[::2]
    if not len(widths):
        return None
    main = widths[widths >= widths.max() * 0.5]
    size = float(np.median(main))
    n = sum(not c.isspace() for c in text)
    if n:
        ys, xs = np.nonzero(glyph)
        across, along = (np.ptp(xs) + 1, np.ptp(ys) + 1) if vertical else (np.ptp(ys) + 1, np.ptp(xs) + 1)
        if across <= SINGLE_LINE_CELL * along / n and size < across * SINGLE_LINE_SPLIT:
            return float(across)
    return size


# ---------- 줄 배분 ----------
@dataclass
class Layout:
    size: int
    lines: list[str]
    top: float
    line_height: float
    counts: list[int] | None = None  # 줄마다 끊는 단위 수 (띄어쓰기 없는 언어)
    xs: list[float] | None = None  # 줄마다 가운데 x (없으면 자리의 기준점)
    squeeze: float = 1.0  # 장평 (글자 폭 배율)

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


def _band_top(area: Area, total: float) -> float | None:
    """높이 total인 덩어리의 위쪽: 기준점에 가운데를 맞추되, 기준점을 지나는 세로 범위 안으로. 안 되면 None."""
    t0, b0 = area.vext()
    if total > b0 - t0:
        return None
    return min(max(area.cy - total / 2, t0), b0 - total)


def _spans(area: Area, top: float, lh: float, n: int) -> list[tuple[float, float] | None]:
    return [area.hspan(top + i * lh, top + (i + 1) * lh) for i in range(n)]


def _axis(area: Area, spans: list[tuple[float, float] | None], widths: list[float]) -> list[float]:
    """줄들이 같이 쓰는 가운데 x. 줄마다 그 높이의 가로 구간 가운데에 두면 말풍선 테두리가 들쭉날쭉할 때
    줄끼리 어긋나 보인다(ブラよろ 63쪽 「이대로 / 시골에」). 모든 줄이 제 구간 안에 드는 범위에서 기준점에 가장
    가까운 x 하나를 쓰고, 그런 x가 없을 때만 줄마다 제 구간 가운데에 둔다."""
    mids = [(s[0] + s[1]) / 2 if s else area.cx for s in spans]
    lo = max((s[0] + w / 2 for s, w in zip(spans, widths, strict=True) if s), default=area.cx)
    hi = min((s[1] - w / 2 for s, w in zip(spans, widths, strict=True) if s), default=area.cx)
    if lo > hi:
        return mids
    return [min(max(area.cx, lo), hi)] * len(spans)


def layout(words: list[str], chain: FontChain, size: int, ell: Area | Ellipse, join: str = " ") -> Layout | None:
    """어절 단위로만 끊어서 자리(말풍선 안쪽 또는 타원) 안에 넣는다. 줄 수마다 DP로 줄 길이를 고르게. 안 되면 None.
    줄들은 한 가운데 축에 맞춘다 (_axis: 모든 줄이 들어가는 축이 없을 때만 줄마다 제 구간의 가운데).
    join: 단위 사이 ("" = 띄어쓰기 없는 언어). 한국어도 어절 안에서는 끊지 않는다: 좁은 말풍선이면 장평을 줄이고,
    그래도 원문 크기의 80% 밑이면 짧은 번역을 받고, 그래도 안 되면 글자를 줄인다 (제품 결정 "좁은 말풍선")."""
    area = as_area(ell)
    space = chain.length(join, size) if join else 0.0
    pre = [0.0]
    for w in words:
        pre.append(pre[-1] + chain.length(w, size))
    lh = size * LINE_HEIGHT
    n_words = len(words)
    # 줄 길이는 줄 전체를 그대로 잰다. 어절 폭의 합 + 띄어쓰기는 어림일 뿐이다: HarfBuzz(raqm)가 켜진 Pillow
    # (시스템에 libfribidi가 있는 Linux, 예: CI)는 줄을 한 번에 조판해서 합보다 몇 px 넓을 수 있고, 그대로 그리면 말풍선을 넘친다.
    exact: dict[tuple[int, int], float] = {}

    def line_len(s: int, k: int) -> float:
        if (s, k) not in exact:
            exact[s, k] = chain.length(join.join(words[s:k]), size)
        return exact[s, k]

    best: tuple[float, Layout] | None = None
    for n in range(1, n_words + 1):
        top = _band_top(area, n * lh)
        if top is None:
            break
        spans = _spans(area, top, lh, n)
        avail = [(s[1] - s[0]) if s else 0.0 for s in spans]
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
                    rough = pre[k] - pre[s] + space * (k - s - 1)
                    if rough > avail[j - 1] * 1.1 + size:  # 어림으로도 한참 넘치면 재지 않는다
                        continue
                    width = line_len(s, k)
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
                xs = _axis(area, spans, [chain.length(ln, size) for ln in lines])
                best = (cost, Layout(size, lines, top, lh, None if join else counts, xs))
    return None if best is None else best[1]


def manual_lines(text: str) -> list[str] | None:
    """사람이 나눈 줄 (번역문 속 줄바꿈). 줄바꿈이 없으면 None — 식자가 어절 단위로 나눈다."""
    if "\n" not in text:
        return None
    return [ln for ln in (" ".join(x.split()) for x in text.split("\n")) if ln] or None


def layout_lines(lines: list[str], chain: FontChain, size: int, ell: Area | Ellipse) -> Layout | None:
    """정해진 줄을 이 크기로 자리 안에 넣는다. 안 들어가면 None."""
    area = as_area(ell)
    lh = size * LINE_HEIGHT
    top = _band_top(area, len(lines) * lh)
    if top is None:
        return None
    spans = _spans(area, top, lh, len(lines))
    for line, s in zip(lines, spans, strict=True):
        if s is None or chain.length(line, size) > s[1] - s[0]:
            return None
    return Layout(size, lines, top, lh, xs=_axis(area, spans, [chain.length(ln, size) for ln in lines]))


def at_size(text: str, chain: FontChain, ell: Ellipse, size: int, lang: str = "ko",
            units: list[str] | None = None, squeeze: bool = False) -> Layout | None:
    """이 크기로만 (사람이 정한 크기, 또는 다시 그릴 때 지난번 크기). 안 들어가면 None.
    squeeze: 그대로 안 들어가면 장평을 줄여 본다 (fit과 같은 조건으로 그렸던 크기를 다시 쓸 때)."""
    lines = manual_lines(text)
    if lines:
        return layout_lines(lines, chain, size, ell)
    words = tokens(text, lang, units)
    lay = layout(words, chain, size, ell, joiner(lang))
    if lay is None and squeeze and lang == "ko":
        lay = _squeezed(layout(words, chain.squeezed(SQUEEZE), size, ell, joiner(lang)))
    return lay


def _squeezed(lay: Layout | None) -> Layout | None:
    if lay is not None:
        lay.squeeze = SQUEEZE
    return lay


def fit(text: str, chain: FontChain, ell: Ellipse, max_size: int, min_size: int, lang: str = "ko",
        units: list[str] | None = None, squeeze: bool = False) -> Layout | None:
    """들어가는 가장 큰 글자 크기를 찾는다(이분 탐색). 외톨이 줄이 있으면 최대 15%까지 줄여 본다.
    사람이 나눈 줄이면 줄은 그대로 두고 크기만 찾는다.
    squeeze: max_size가 원문 글자 크기일 때. 한국어가 원문 크기로 안 들어가면 장평을 90%로 줄여 보고,
    글자가 5% 이상 커질 때만 그렇게 한다 (좁고 긴 말풍선: 원문은 세로쓰기라 꽉 찬다)."""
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
    if squeeze and not lines and lang == "ko" and lay.size < max_size:
        alt = fit(text, chain.squeezed(SQUEEZE), ell, max_size, lay.size + 1, lang, units)
        if alt is not None and alt.size >= lay.size * SQUEEZE_GAIN:
            return _squeezed(alt)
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
    refit: bool = False  # size가 지난번에 그린 크기일 뿐이면, 그 크기로 안 들어갈 때 넘치게 두지 않고 크기를 다시 찾는다
    # (글꼴이나 말풍선 모양 찾기가 바뀌면 지난번 크기가 안 들어갈 수 있다)
    lang: str = "ko"  # 번역 언어 (끊는 단위)
    units: list[str] | None = None  # 일본어 문절 (번역할 때 AI가 준 경계)
    vertical: bool = False  # 세로쓰기 (일본어 페이지 만화, 세로로 쓴 효과음)
    shape: Area | None = None  # 말풍선 안쪽 모양 (없으면 ellipse)
    target: int | None = None  # 원문 글자 크기를 따른 최대 크기 (없으면 페이지 기본 최대)
    stroke_ratio: float = 0.09  # 테두리 두께 = 글자 크기 × 이 값
    weight: float | None = None  # 원문 획 굵기 ÷ 보통 대사의 획 굵기 (FontBook.chain)
    role_chosen: bool = False  # 사람이 편집에서 보통·굵게를 골랐다 (FontBook.chain)

    def area(self) -> Area:
        return self.shape if self.shape is not None else as_area(self.ellipse)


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
        return vfit(p.text, chain, p.area(), max_size, min_size, p.units)
    return fit(p.text, chain, p.area(), max_size, min_size, p.lang, p.units, squeeze=bool(p.target))


def _at(p: Placement, chain: FontChain, size: int):
    if p.vertical:
        return vat_size(p.text, p.area(), size, p.units)
    return at_size(p.text, chain, p.area(), size, p.lang, p.units, squeeze=bool(p.target))


def _forced(p: Placement, chain: FontChain, min_size: int):
    """넘칠 때: 정한 크기(없으면 최소 크기)로 말풍선 밖으로 조금 넘치게."""
    size = p.size or min_size
    area = p.area()
    if p.vertical:
        return vforced(p.text, area, size, p.units)
    join = joiner(p.lang)
    l0, r0 = area.hext()
    lines = manual_lines(p.text) or _greedy(tokens(p.text, p.lang, p.units), chain, size, (r0 - l0) * 1.15, join)
    lh = size * LINE_HEIGHT
    return Layout(size, lines, area.cy - len(lines) * lh / 2, lh)


def _typeset(image: np.ndarray, placements: list[Placement], fonts: FontBook, sizes: tuple[int, int],
             force: bool) -> TypesetResult:
    max_size, min_size = sizes
    ts = [p.target for p in placements if p.target and p.page_size]
    floor = round(statistics.median(ts) * TARGET_FLOOR) if ts else min_size

    def cap(p: Placement) -> int:
        """원문 크기. 단, 페이지 대사 가운데값의 일정 비율보다 작게 잡지 않는다 ("!!"처럼 짧은 원문은 가늘게 재진다)."""
        return max(min_size, p.target, floor if p.page_size else min_size) if p.target else max_size

    fits = {}
    for p in placements:
        chain = fonts.chain(p.role, p.weight, p.role_chosen)
        fits[p.region_id] = _at(p, chain, p.size) if p.size else _fit(p, chain, cap(p), min_size)
        if fits[p.region_id] is None and p.size and p.refit:
            fits[p.region_id] = _fit(p, chain, cap(p), min_size)
    # 원문 크기를 아는 대사는 그 크기(들어가지 않으면 들어가는 만큼)로 그린다: 원작이 이미 크기를 맞춰 두었다.
    # 모르는 대사만 페이지 가운데값에 맞춘다.
    maxes = [f.size for p in placements if (f := fits[p.region_id]) and p.page_size and not p.target]
    page_size = int(statistics.median(maxes)) if maxes else max_size

    out = image.copy()
    res = TypesetResult(np.empty(0))
    for p in placements:
        chain = fonts.chain(p.role, p.weight, p.role_chosen)
        own = fits[p.region_id]
        if p.size or p.target or not p.page_size:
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
        mask = Image.new("L", (out.shape[1], out.shape[0]), 0)
        draw = ImageDraw.Draw(mask)
        if isinstance(lay, VLayout):
            box = _vdraw(mask, draw, chain, lay)
            lines = ["".join(c) for c in lay.cols]
        else:
            box = _draw(mask, draw, p, chain, lay)
            lines = lay.lines
        sw = max(2, round(lay.size * p.stroke_ratio)) if stroke else 0
        bbox = _composite(out, np.asarray(mask), box, p.ink, stroke, sw)
        res.placed.append(Placed(p.region_id, lay.size, lines, bbox, overflow))
    res.image = out
    return res


def _composite(out: np.ndarray, mask: np.ndarray, box, ink: Color, stroke: Color | None, sw: int):
    """글자 모양(mask, 0~255)을 out에 칠한다: 테두리가 있으면 먼저 글자 모양을 sw만큼 둥글게 넓혀 테두리색으로,
    그 위에 잉크색. 테두리를 글꼴 렌더러에 맡기지 않는다 (Pillow 테두리는 일부 글꼴(Black Han Sans)에서 한쪽으로
    밀려 글자에 가려진다). 반환: 칠한 상자 (테두리 포함)."""
    h, w = mask.shape
    x0, y0 = max(0, int(np.floor(box[0])) - sw - 1), max(0, int(np.floor(box[1])) - sw - 1)
    x1, y1 = min(w, int(np.ceil(box[2])) + sw + 1), min(h, int(np.ceil(box[3])) + sw + 1)
    if x1 <= x0 or y1 <= y0:
        return (x0, y0, x0, y0)
    a = mask[y0:y1, x0:x1].astype(np.float32) / 255
    region = out[y0:y1, x0:x1].astype(np.float32)
    if stroke is not None and sw > 0:
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * sw + 1, 2 * sw + 1))
        sa = cv2.dilate(a, k)[..., None]
        region = region * (1 - sa) + np.array(stroke, np.float32) * sa
    else:
        sa = a[..., None]
    region = region * (1 - a[..., None]) + np.array(ink, np.float32) * a[..., None]
    out[y0:y1, x0:x1] = np.clip(region + 0.5, 0, 255).astype(np.uint8)
    ys, xs = np.nonzero(sa[..., 0] > 0)
    if not len(ys):
        return (x0, y0, x0, y0)
    return (x0 + int(xs.min()), y0 + int(ys.min()), x0 + int(xs.max()) + 1, y0 + int(ys.max()) + 1)


def ink_center(face: FontFace) -> float:
    """기준선에서 글자 모양의 세로 가운데까지 높이 ÷ 글자 크기 (한글 「가」, 없으면 한자 「国」, 그것도 없으면 「H」).
    글꼴마다 실제로 그려서 잰다: 서체를 바꾸거나 대체 글꼴로 그려도 따로 맞출 것이 없다.
    줄의 위쪽 선에 맞춰 그리면 글꼴마다 위아래 여백이 달라 글자가 치우친다 (본명조·본고딕은 크기의 28% 아래로,
    검은고딕은 9% 위로). 글자 모양 가운데를 줄 가운데에 맞춘다."""
    ref = next((c for c in "가国" if face.covers(c)), "H")
    return _ink_center(str(face.path), face.index, ref)


@lru_cache(maxsize=64)
def _ink_center(path: str, index: int, ref: str) -> float:
    size = 200
    im = Image.new("L", (size * 2, size * 2), 0)
    ImageDraw.Draw(im).text((size // 2, size * 3 // 2), ref, font=_pil_font(path, index, size), fill=255, anchor="ls")
    b = im.getbbox()
    return (size * 3 // 2 - (b[1] + b[3]) / 2) / size if b else 0.35


def _cell(ch: str) -> bool:
    """네모 칸 글자: 한글 음절·자모, 한자, 가나. 글꼴이 칸 안에서 균형을 잡아 두었다."""
    o = ord(ch)
    return 0xAC00 <= o <= 0xD7A3 or 0x1100 <= o <= 0x11FF or 0x3130 <= o <= 0x318F or 0x3040 <= o <= 0x30FF \
        or 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF


def line_frame(chain: FontChain, line: str, size: int) -> tuple[float, float]:
    """줄을 가운데 맞출 때 쓰는 폭: 줄 첫 글자의 펜 위치에서 왼쪽·오른쪽 끝까지 (장평 1 기준).

    네모 칸 글자는 칸을 그대로 쓴다. 그래서 음절 수가 같은 줄끼리는 칸이 정확히 포개진다(「이대로 / 시골에」의 'ㅣ'까지).
    잉크 끝으로 맞추면 「이」는 ㅇ에서, 「시」는 ㅅ에서 잉크가 시작해 줄마다 칸이 2~3px 어긋났다(2026-12-07).
    줄 앞뒤의 문장부호·기호·라틴 글자는 칸 안이 비어 있어서(「⋯.」 「!!」 「」」) 실제 잉크 끝까지 잘라 낸다."""
    if not line:
        return (0.0, 0.0)
    adv = sum(f.at(size).getlength(run) for f, run in chain.runs(line))
    ink_l, ink_r = _ink_span(chain, line, size)
    return (0.0 if _cell(line[0]) else ink_l, adv if _cell(line[-1]) else ink_r)


def _ink_span(chain: FontChain, line: str, size: int) -> tuple[float, float]:
    """줄 첫 글자의 펜 위치에서 잉크 왼쪽·오른쪽 끝까지 (장평 1 기준)."""
    x, left, right = 0.0, None, None
    for face, run in chain.runs(line):
        span = _run_ink(str(face.path), face.index, size, run)
        if span:
            left = x + span[0] if left is None else min(left, x + span[0])
            right = x + span[1] if right is None else max(right, x + span[1])
        x += face.at(size).getlength(run)
    return (x / 2, x / 2) if left is None else (left, right)


@lru_cache(maxsize=4096)
def _run_ink(path: str, index: int, size: int, run: str) -> tuple[int, int] | None:
    """펜 위치에서 잉크 왼쪽·오른쪽 끝까지. Pillow의 getbbox는 가로로는 글자 칸(advance)을 돌려줘서 직접 그려 잰다."""
    f = _pil_font(path, index, size)
    im = Image.new("L", (int(f.getlength(run)) + 4 * size, 3 * size), 0)
    ImageDraw.Draw(im).text((2 * size, 2 * size), run, font=f, fill=255, anchor="ls")
    bb = im.getbbox()
    return None if bb is None else (bb[0] - 2 * size, bb[2] - 2 * size)


def _draw(mask: Image.Image, draw: ImageDraw.ImageDraw, p: Placement, chain: FontChain, lay: Layout):
    """글자 모양만 mask에 그린다 (색과 테두리는 _composite). 장평을 줄인 배치는 줄마다 따로 그려 가로로 줄인다.
    반환: 글자 상자."""
    size, k = lay.size, lay.squeeze
    x0 = y0 = 10**9
    x1 = y1 = -(10**9)
    rise = ink_center(chain.faces[0]) * size  # 기준선에서 글자 모양 가운데까지
    for i, line in enumerate(lay.lines):
        y = lay.top + (i + 0.5) * lay.line_height + rise  # 기준선: 글자 모양 가운데가 줄 가운데에 오게
        width = chain.length(line, size)
        left, right = line_frame(chain, line, size)
        x = (lay.xs[i] if lay.xs else p.area().cx) - (left + right) / 2 * k
        if k == 1:
            for face, run in chain.runs(line):
                f = face.at(size)
                draw.text((x, y), run, font=f, fill=255, anchor="ls")
                bx = draw.textbbox((x, y), run, font=f, anchor="ls")
                x0, y0, x1, y1 = min(x0, bx[0]), min(y0, bx[1]), max(x1, bx[2]), max(y1, bx[3])
                x += f.getlength(run)
            continue
        pad = size  # 글자가 기준 상자 밖으로 조금 나가는 몫
        tile = Image.new("L", (int(np.ceil(width)) + 2 * pad, size * 2 + 2 * pad), 0)
        td = ImageDraw.Draw(tile)
        tx = float(pad)
        for face, run in chain.runs(line):
            f = face.at(size)
            td.text((tx, pad + size), run, font=f, fill=255, anchor="ls")
            tx += f.getlength(run)
        tile = tile.resize((max(1, round(tile.width * k)), tile.height), Image.Resampling.LANCZOS)
        ox, oy = round(x - pad * k), round(y - size - pad)
        under = mask.crop((ox, oy, ox + tile.width, oy + tile.height))
        mask.paste(ImageChops.lighter(under, tile), (ox, oy))
        bb = tile.getbbox()
        if bb:
            x0, y0 = min(x0, ox + bb[0]), min(y0, oy + bb[1])
            x1, y1 = max(x1, ox + bb[2]), max(y1, oy + bb[3])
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


@dataclass
class VLayout:
    size: int
    cols: list[list[str]]  # 오른쪽 열부터
    xs: list[float]  # 열 가운데 x
    top: float
    tops: list[float] | None = None  # 열마다 위쪽 (없으면 top)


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


def _col_xs(n: int, size: int, area: Area, bound: bool = True) -> list[float] | None:
    """n열의 가운데 x (오른쪽 열부터). 열 덩어리를 기준점에 가운데 맞추되 기준점을 지나는 가로 범위 안으로.
    bound=False면 넘쳐도 기준점에 가운데 맞춘다."""
    pitch = size * COL_PITCH
    width = n * pitch - (COL_PITCH - 1) * size
    l0, r0 = area.hext()
    if bound and width > r0 - l0:
        return None
    right = area.cx + width / 2
    if bound:
        right = min(max(right, l0 + width), r0)
    return [right - size / 2 - i * pitch for i in range(n)]


def _columns(n: int, size: int, area: Area) -> tuple[list[float], list[tuple[float, float] | None]] | None:
    xs = _col_xs(n, size, area)
    if xs is None:
        return None
    return xs, [area.vspan(x - size / 2, x + size / 2) for x in xs]


def _col_tops(cols: list[list[str]], spans, size: int, area: Area) -> list[float] | None:
    """열마다 위쪽: 가장 긴 열을 기준점에 세로 가운데 맞춘 높이에서 시작하되 그 열의 세로 구간 안으로."""
    common = area.cy - max(len(c) for c in cols) * size / 2
    tops = []
    for c, sp in zip(cols, spans, strict=True):
        if sp is None:
            return None
        t = min(max(common, sp[0]), sp[1] - len(c) * size)
        if t < sp[0] - 0.5:
            return None
        tops.append(t)
    return tops


def vlayout(phrases: list[list[str]], size: int, ell: Area | Ellipse, split: bool = False,
            max_fill: float = 1.0) -> VLayout | None:
    """열 수를 모두 시험해서 가장 꽉 찬 열의 채움이 가장 낮은 배치를 고른다 (열이 늘면 작은 벌점)."""
    area = as_area(ell)
    best: tuple[float, VLayout] | None = None
    for n in range(1, 40):
        got = _columns(n, size, area)
        if got is None:
            break
        xs, spans = got
        if any(sp is None for sp in spans):
            continue
        heights = [sp[1] - sp[0] for sp in spans]
        caps = [int(h // size) for h in heights]
        if min(caps) < 1:
            continue
        cols = _pack_split(phrases, caps) if split else _pack_balanced(phrases, caps)
        if not cols or len(cols) != n:
            continue
        fill = max(len(c) * size / h for c, h in zip(cols, heights, strict=True))
        if fill > max_fill:
            continue
        tops = _col_tops(cols, spans, size, area)
        if tops is None:
            continue
        cost = fill + 0.08 * n
        if best is None or cost < best[0]:
            best = (cost, VLayout(size, cols, xs, min(tops), tops))
    return None if best is None else best[1]


def _manual_cols(lines: list[str], size: int, ell: Area | Ellipse) -> VLayout | None:
    area = as_area(ell)
    cols = [cells_of(ln) for ln in lines]
    got = _columns(len(cols), size, area)
    if got is None:
        return None
    xs, spans = got
    if any(sp is None or len(c) * size > sp[1] - sp[0] for c, sp in zip(cols, spans, strict=True)):
        return None
    tops = _col_tops(cols, spans, size, area)
    return None if tops is None else VLayout(size, cols, xs, min(tops), tops)


def vat_size(text: str, ell: Area | Ellipse, size: int, units: list[str] | None = None) -> VLayout | None:
    if lines := manual_lines(text):
        return _manual_cols(lines, size, ell)
    phrases = phrases_of(text, units)
    if not phrases:
        return None
    return vlayout(phrases, size, ell) or vlayout(phrases, size, ell, split=True)


def vfit(text: str, chain: FontChain, ell: Area | Ellipse, max_size: int, min_size: int,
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


def vforced(text: str, ell: Area | Ellipse, size: int, units: list[str] | None = None) -> VLayout:
    """넘칠 때: 열 길이를 기준점의 세로 범위로 두고 필요한 만큼 열을 늘린다 (자리 밖으로 조금 넘친다)."""
    area = as_area(ell)
    cells = [c for ph in phrases_of(text, units) for c in ph] or [" "]
    t0, b0 = area.vext()
    cap = max(1, int((b0 - t0) // size))
    cols = _pack_split([[c] for c in cells], [cap] * len(cells)) or [cells]
    xs = _col_xs(len(cols), size, area, bound=False)
    return VLayout(size, cols, xs, area.cy - max(len(c) for c in cols) * size / 2)


def _vdraw(img: Image.Image, draw: ImageDraw.ImageDraw, chain: FontChain, lay: VLayout):
    """세로쓰기 글자 모양만 mask(L)에 그린다. 반환: 글자 상자."""
    size = lay.size
    x0 = y0 = 10**9
    x1 = y1 = -(10**9)
    tops = lay.tops or [lay.top] * len(lay.cols)
    for x, col, top in zip(lay.xs, lay.cols, tops, strict=True):
        for k, cell in enumerate(col):
            cy = top + k * size + size / 2
            box = _vcell(img, draw, cell, x, cy, size, chain)
            x0, y0, x1, y1 = min(x0, box[0]), min(y0, box[1]), max(x1, box[2]), max(y1, box[3])
    return (int(x0), int(y0), int(np.ceil(x1)), int(np.ceil(y1)))


def _vcell(img: Image.Image, draw, cell: str, x: float, y: float, size: int, chain: FontChain
           ) -> tuple[float, float, float, float]:
    """칸 하나의 글자 모양을 (x, y) 가운데에 그린다. 반환: 그린 상자."""
    if _tcy(cell):  # 縦中横
        face = chain.face_for(cell[0])
        s = max(6, int(size * (0.7 if len(cell) == 2 else 0.9)))
        f, base = face.at(s), y + ink_center(face) * s
        draw.text((x, base), cell, font=f, fill=255, anchor="ms")
        return draw.textbbox((x, base), cell, font=f, anchor="ms")
    if cell in ROTATE:
        f = chain.face_for(cell).at(size)
        tile = Image.new("L", (size * 2, size * 2), 0)
        ImageDraw.Draw(tile).text((size, size), cell, font=f, fill=255, anchor="mm")
        tile = tile.rotate(-90)
        img.paste(255, (int(x - size), int(y - size)), tile)
        return (x - size / 2, y - size / 2, x + size / 2, y + size / 2)
    ch = VERT_FORMS.get(cell, cell)
    face = chain.face_for(ch)
    f = face.at(size)
    dx, dy = (size * 0.1, -size * 0.1) if cell in JA_SMALL else (0.0, 0.0)
    # 칸 가운데에 글꼴의 보통 글자 모양 가운데가 오게 (글꼴 높이의 한가운데에 맞추면 본명조는 7%, 겐에이는 4% 아래로,
    # 검은고딕은 8% 위로 치우쳤다).
    # 세로용 문장부호(︒ ︑)는 칸 안 제자리(오른쪽 위)를 지킨다
    base = y + dy + ink_center(face) * size
    draw.text((x + dx, base), ch, font=f, fill=255, anchor="ms")
    return draw.textbbox((x + dx, base), ch, font=f, anchor="ms")
