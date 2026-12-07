"""지우기: 원문 글자 픽셀만 지운다 (v1-plan 2.5, product-decisions "텍스트 처리").

    result = clean(image, [RegionToClean(box, glyph), ...])

- 마스크: 글자 분할 모델의 글자 픽셀 + (원문에 테두리가 있으면) 그 주변의 테두리색 픽셀, 안티에일리어싱만큼 넓힘
- 메우기: 마스크 둘레가 고른 바탕이면 단색 채우기, 아니면 LaMa(manga). 생성형 다시 그리기는 쓰지 않는다.
- 영역마다 원문의 잉크색과 테두리색을 추정해서 돌려준다(식자가 같은 스타일로 그린다).
- 마스크 붓(편집 3단계): 사람이 "남길 곳"으로 칠한 픽셀은 지우지 않고, "지울 곳"으로 칠한 픽셀은 영역 밖이어도 지운다.

불변 조건: 마스크 바깥 픽셀은 바뀌지 않는다 (tests/test_cleaning.py).
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import pairwise

import cv2
import numpy as np

from .vision import Box, GlyphMask

Color = tuple[int, int, int]
Inpaint = Callable[[np.ndarray, np.ndarray], np.ndarray]  # (RGB crop, bool mask) → RGB crop
# (RGB crop, crop 좌표 상자들, 물체 안의 점) → 상자마다 bool 마스크. 모델 파일이 없으면 None
BubbleMask = Callable[[np.ndarray, list[Box], tuple[float, float]], list[np.ndarray] | None]

FLAT_RATIO = 0.9  # 마스크 둘레 픽셀 중 바탕색에 가까운 비율이 이 이상이면 단색으로 채운다 (0단계 5-b)
NEAR_BG = 24  # 채널 최대 차이


@dataclass
class RegionToClean:
    box: Box
    glyph: GlyphMask | None = None
    bubble: Box | None = None  # 주면 말풍선 안을 통째로 지운다 (말풍선 안 효과음, bubble_erase)


@dataclass
class RegionClean:
    mask: GlyphMask  # 실제로 바꾼 픽셀
    method: str  # "fill" | "lama" | "none"
    ink: Color
    stroke: Color | None


@dataclass
class CleanResult:
    image: np.ndarray
    regions: list[RegionClean] = field(default_factory=list)
    extra: list[GlyphMask] = field(default_factory=list)  # 영역 밖에서 바꾼 픽셀 (붓으로 칠한 곳, 지난번 조각)

    def changed_mask(self) -> np.ndarray:
        out = np.zeros(self.image.shape[:2], bool)
        for m in [r.mask for r in self.regions] + self.extra:
            out |= m.full(out.shape)
        return out


ERASE, KEEP = 255, 128  # 붓 자국 값


@dataclass
class Brush:
    """마스크 붓 자국: crop(uint8)과 위치. 255 지울 곳, 128 남길 곳."""

    x: int
    y: int
    mask: np.ndarray

    def full(self, shape: tuple[int, int], value: int) -> np.ndarray:
        return GlyphMask(self.x, self.y, self.mask == value).full(shape)


def paint(brush: Brush | None, strokes: list[dict], size: tuple[int, int]) -> Brush | None:
    """붓질을 더한다. stroke: {"mode": erase|keep|clear, "r": 반지름, "points": [[x, y], ...]} (캔버스 픽셀).
    clear는 칠한 것을 지우는 지우개다. 반환: 칠한 곳이 남지 않으면 None."""
    w, h = size
    boxes = [(brush.x, brush.y, brush.x + brush.mask.shape[1], brush.y + brush.mask.shape[0])] if brush else []
    for st in strokes:
        pts = np.asarray(st["points"], float).reshape(-1, 2)
        r = float(st["r"])
        boxes.append((pts[:, 0].min() - r - 1, pts[:, 1].min() - r - 1, pts[:, 0].max() + r + 2, pts[:, 1].max() + r + 2))
    x0, y0 = max(0, int(min(b[0] for b in boxes))), max(0, int(min(b[1] for b in boxes)))
    x1, y1 = min(w, int(np.ceil(max(b[2] for b in boxes)))), min(h, int(np.ceil(max(b[3] for b in boxes))))
    if x1 <= x0 or y1 <= y0:
        return brush
    arr = np.zeros((y1 - y0, x1 - x0), np.uint8)
    if brush:
        bh, bw = brush.mask.shape
        arr[brush.y - y0 : brush.y - y0 + bh, brush.x - x0 : brush.x - x0 + bw] = brush.mask
    for st in strokes:
        val = {"erase": ERASE, "keep": KEEP, "clear": 0}[st["mode"]]
        pts = np.round(np.asarray(st["points"], float).reshape(-1, 2) - (x0, y0)).astype(np.int32)
        r = max(1, round(float(st["r"])))
        for a, b in pairwise(pts):
            cv2.line(arr, (int(a[0]), int(a[1])), (int(b[0]), int(b[1])), val, 2 * r)
        for a in pts:
            cv2.circle(arr, (int(a[0]), int(a[1])), r, val, -1)
    ys, xs = np.nonzero(arr)
    if not len(ys):
        return None
    bx0, by0, bx1, by1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
    return Brush(x0 + int(bx0), y0 + int(by0), arr[by0:by1, bx0:bx1].copy())


def text_style(roi: np.ndarray, bg: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
    """원문 글자의 (잉크색, 테두리색) 추정 (0단계 검증 4 추가 수정).

    바탕과 크게 다른 픽셀을 밝기로 두 무리로 나누고, 바탕에서 더 멀리 떨어진 무리를 잉크로 본다
    (빨간 말풍선의 검은 글자 + 흰 테두리 → 검정이 빨강에서 더 멀다). 잉크 바로 바깥 고리의 색이
    바탕과 뚜렷이 다르면 테두리로 본다.
    """
    roi = roi.astype(np.int16)
    dist = np.abs(roi - bg).max(axis=2)
    far = dist > 120
    if far.sum() < 30:
        return np.array([0, 0, 0]), None
    px = roi[far]
    lum = (px @ np.array([0.299, 0.587, 0.114])).astype(np.uint8)
    thr, _ = cv2.threshold(lum.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    groups = [np.zeros(dist.shape, bool), np.zeros(dist.shape, bool)]
    groups[0][far] = lum <= thr
    groups[1][far] = lum > thr
    groups = [g for g in groups if g.sum() >= 0.12 * far.sum()] or [far]
    ink_m = max(groups, key=lambda g: dist[g].mean())
    ink = np.median(roi[ink_m], axis=0)
    im = ink_m.astype(np.uint8)
    ring = (cv2.dilate(im, np.ones((9, 9), np.uint8)) - cv2.dilate(im, np.ones((3, 3), np.uint8))) > 0
    stroke = None
    if ring.any():
        rc = np.median(roi[ring], axis=0)
        if np.abs(rc - bg).max() > 35 and np.abs(rc - ink).max() > 80:
            stroke = rc
    return ink, stroke


def _box_ring(roi: np.ndarray) -> np.ndarray:
    return np.concatenate([roi[0], roi[-1], roi[:, 0], roi[:, -1]]).astype(np.int16)


def _heuristic_glyphs(roi: np.ndarray, ink: np.ndarray) -> np.ndarray:
    """분할 모델 결과가 없을 때: 잉크색에 가까운 픽셀."""
    return np.abs(roi.astype(np.int16) - ink).max(axis=2) < 90


def _flat_ring(roi: np.ndarray, bg: np.ndarray) -> bool:
    """글자 상자 둘레가 고른 바탕인가 (그림 위 글자가 아닌가)."""
    return float((np.abs(_box_ring(roi) - bg).max(axis=1) <= NEAR_BG).mean()) >= FLAT_RATIO


def _inklike(roi: np.ndarray, ink: np.ndarray, bg: np.ndarray) -> np.ndarray:
    """바탕에서 뚜렷이 떨어지고 잉크색에 가까운 픽셀 (가는 획은 안티에일리어싱으로 옅어지므로 바탕과의 거리로도 본다)."""
    px = roi.astype(np.int16)
    far_bg = np.abs(px - bg).max(axis=2) > 60
    near_ink = np.abs(px - ink).max(axis=2) < np.abs(px - bg).max(axis=2)
    return (far_bg & near_ink).astype(np.uint8)


def build_mask(img: np.ndarray, r: RegionToClean, pad: int = 4) -> tuple[GlyphMask, Color, Color | None, np.ndarray]:
    """지울 마스크(crop)와 원문 잉크·테두리색, 바탕색을 구한다."""
    h, w = img.shape[:2]
    bx0, by0, bx1, by1 = (round(v) for v in r.box)
    bx0, by0, bx1, by1 = max(0, bx0 - pad), max(0, by0 - pad), min(w, bx1 + pad), min(h, by1 + pad)
    roi = img[by0:by1, bx0:bx1]
    bg = np.median(_box_ring(roi), axis=0)
    ink, stroke = text_style(roi, bg)

    # 마스크 작업 영역: 분할 crop과 글자 상자를 모두 덮는 사각형
    if r.glyph is not None:
        gh, gw = r.glyph.mask.shape
        x0, y0 = min(bx0, r.glyph.x), min(by0, r.glyph.y)
        x1, y1 = max(bx1, r.glyph.x + gw), max(by1, r.glyph.y + gh)
    else:
        x0, y0, x1, y1 = bx0, by0, bx1, by1
    area = img[y0:y1, x0:x1].astype(np.int16)
    glyph = np.zeros(area.shape[:2], np.uint8)
    if r.glyph is not None and r.glyph.mask.any():
        gx, gy = r.glyph.x - x0, r.glyph.y - y0
        glyph[gy : gy + r.glyph.mask.shape[0], gx : gx + r.glyph.mask.shape[1]] = r.glyph.mask
        inner = (bx0 - x0, by0 - y0, bx1 - x0, by1 - y0)
        glyph = _inside_box(glyph, inner)
        # 분할이 놓친 가는 획(――, ……): 상자 안 잉크 덩어리 (상자 밖까지 보고, 상자 밖으로 이어지는 외곽선은 뺀다).
        # 고른 바탕(말풍선, 설명 칸)이면 모두 지우고, 상자가 그림에 걸쳤으면 글자 곁의 바탕 위 덩어리만 지운다
        extra = _inside_box(_inklike(area, ink, bg), inner, INK_INSIDE_SHARE)
        glyph |= extra if _flat_ring(roi, bg) else _strays_on_plain(extra, glyph, area, bg)
    else:
        glyph[by0 - y0 : by1 - y0, bx0 - x0 : bx1 - x0] = _heuristic_glyphs(roi, ink)
    if stroke is not None:  # 글자 주변 15px 안의 테두리색 픽셀까지
        near = cv2.dilate(glyph, np.ones((15, 15), np.uint8)) > 0
        glyph |= ((np.abs(area - stroke).max(axis=2) < 45) & near).astype(np.uint8)
    mask = cv2.dilate(glyph, np.ones((5, 5), np.uint8)) > 0  # 안티에일리어싱 가장자리까지
    ink_c = tuple(int(v) for v in ink)
    stroke_c = tuple(int(v) for v in stroke) if stroke is not None else None
    return GlyphMask(x0, y0, mask), ink_c, stroke_c, bg


STRAY_REACH = 10  # 글자에서 이 픽셀 안에 있는 잉크 덩어리만 (놓친 점이 이어지면 차례로 따라간다)
STRAY_RING = 4  # 덩어리 둘레를 보는 두께
STRAY_PLAIN = 0.75  # 둘레(글자 획은 빼고)의 이 비율 이상이 바탕색이어야 바탕 위 덩어리


def _strays_on_plain(extra: np.ndarray, glyph: np.ndarray, area: np.ndarray, bg: np.ndarray) -> np.ndarray:
    """분할이 놓친 덩어리 가운데 글자 곁에 있고 둘레가 바탕인 것 (말풍선 밖 그림에 걸친 상자의 줄임표 끝 점:
    ブラよろ 44쪽). 그림 속 선이나 스크린톤은 둘레가 바탕이 아니라 남는다."""
    n, labels, stats, _ = cv2.connectedComponentsWithStats(extra.astype(np.uint8), connectivity=8)
    if n <= 1:
        return np.zeros_like(glyph)
    h, w = labels.shape
    plain = np.abs(area - bg).max(axis=2) <= NEAR_BG
    ink = (extra > 0) | (glyph > 0)
    out = glyph > 0
    ring_k = np.ones((2 * STRAY_RING + 1, 2 * STRAY_RING + 1), np.uint8)
    reach_k = np.ones((2 * STRAY_REACH + 1, 2 * STRAY_REACH + 1), np.uint8)
    on_plain = {}
    for i in range(1, n):  # 둘레가 바탕인가는 덩어리마다 한 번: 둘레를 포함하는 작은 사각형에서
        x, y, cw, ch = (int(v) for v in stats[i, :4])
        x0, y0, x1, y1 = max(0, x - STRAY_RING), max(0, y - STRAY_RING), min(w, x + cw + STRAY_RING), min(h, y + ch + STRAY_RING)
        c = labels[y0:y1, x0:x1] == i
        ring = (cv2.dilate(c.astype(np.uint8), ring_k) > 0) & ~ink[y0:y1, x0:x1]
        if ring.any() and plain[y0:y1, x0:x1][ring].mean() >= STRAY_PLAIN:
            on_plain[i] = (y0, y1, x0, x1)
    while on_plain:
        near = cv2.dilate(out.astype(np.uint8), reach_k) > 0
        took = [i for i, (y0, y1, x0, x1) in on_plain.items() if (near[y0:y1, x0:x1] & (labels[y0:y1, x0:x1] == i)).any()]
        if not took:
            break
        for i in took:
            y0, y1, x0, x1 = on_plain.pop(i)
            out[y0:y1, x0:x1] |= labels[y0:y1, x0:x1] == i
    return (out & ~(glyph > 0)).astype(np.uint8)


INSIDE_SHARE = 0.5  # 글자 픽셀 덩어리 가운데 글자 상자 안쪽이 이 비율보다 적으면 글자로 보지 않는다
INK_INSIDE_SHARE = 0.9  # 분할이 놓친 잉크 덩어리는 거의 다 상자 안에 있어야 지운다 (외곽선이 상자를 스치는 경우)


def _inside_box(glyph: np.ndarray, box: tuple[int, int, int, int], share: float = INSIDE_SHARE) -> np.ndarray:
    """분할 모델이 글자 상자 밖에서 잡은 덩어리(말풍선 외곽선 조각, 그림의 선)를 뺀다.
    분할은 상자보다 넓게 잘라서 돌리므로 외곽선 일부를 글자로 잡을 때가 있고, 그대로 지우면 외곽선이 끊긴다."""
    n, labels, stats, _ = cv2.connectedComponentsWithStats(glyph.astype(np.uint8), connectivity=8)
    if n <= 1:
        return glyph
    x0, y0, x1, y1 = box
    inside = np.bincount(labels[y0:y1, x0:x1].ravel(), minlength=n)
    keep = inside >= stats[:, cv2.CC_STAT_AREA] * share
    keep[0] = False
    return keep[labels].astype(np.uint8)


def flat_background(img: np.ndarray, m: GlyphMask, ink: Color | None) -> tuple[bool, np.ndarray]:
    """마스크 바로 바깥 고리가 고른 바탕인가. 반환: (고른가, 바탕색)

    0단계 5-b: 말풍선 외곽선처럼 잉크에 가까운 픽셀은 판정에서 뺀다. 그래서 흰 말풍선이 외곽선에 닿아도 단색으로 채운다.
    ink=None이면 빼지 않는다 (붓으로 칠한 곳: 그림 경계에 걸치면 단색이 아니라 LaMa로 메우게).
    """
    pad = 6
    h, w = img.shape[:2]
    mh, mw = m.mask.shape
    x0, y0, x1, y1 = max(0, m.x - pad), max(0, m.y - pad), min(w, m.x + mw + pad), min(h, m.y + mh + pad)
    local = np.zeros((y1 - y0, x1 - x0), np.uint8)
    local[m.y - y0 : m.y - y0 + mh, m.x - x0 : m.x - x0 + mw] = m.mask
    ring = (cv2.dilate(local, np.ones((2 * pad + 1, 2 * pad + 1), np.uint8)) > 0) & (local == 0)
    px = img[y0:y1, x0:x1][ring].astype(np.int16)
    if len(px) < 20:
        return False, np.zeros(3)
    bg = np.median(px, axis=0)
    d_bg = np.abs(px - bg).max(axis=1)
    if ink is None:
        return float((d_bg <= NEAR_BG).mean()) >= FLAT_RATIO, bg
    d_ink = np.abs(px - np.array(ink)).max(axis=1)
    judged = d_ink > d_bg  # 잉크(외곽선 포함)에 더 가까운 픽셀은 빼고 본다
    if judged.sum() < 20:
        return False, bg
    return float((d_bg[judged] <= NEAR_BG).mean()) >= FLAT_RATIO, bg


def clean(img: np.ndarray, regions: list[RegionToClean], inpaint: Inpaint | None = None,
          brush: Brush | None = None, segment: BubbleMask | None = None,
          protect: list[RegionToClean] | None = None) -> CleanResult:
    """img는 바꾸지 않고 사본을 고친다. inpaint를 주지 않으면 LaMa를 쓴다.
    brush: 남길 곳은 영역 마스크에서 빼고, 지울 곳 가운데 영역 마스크 밖은 덩어리마다 따로 지운다.
    segment: 말풍선 모양을 잡는 모델 (bubble_fill). 없거나 잡지 못하면 규칙으로 지운다 (bubble_erase).
    protect: 바꾸지 않는 영역 (원문을 두는 줄, 번역하지 못한 줄, 이미 도착 언어인 글자). 지운 곳 곁의 남은 원문을
    따라가거나 말풍선을 통째로 지울 때 이 글자는 건드리지 않는다. 지울 영역 제 글자와 겹치는 곳은 그래도 지운다."""
    work = img.copy()
    out = CleanResult(work)
    holder: list[Inpaint] = [inpaint] if inpaint else []

    def lama() -> Inpaint:
        if not holder:
            holder.append(Lama())
        return holder[0]

    keep = brush.full(img.shape[:2], KEEP) if brush else None
    guard = _protected(img.shape[:2], protect or [])
    for r in regions:
        spare = keep
        if guard is not None:  # 남길 곳: 붓으로 남기라고 한 곳 + 바꾸지 않는 영역 (이 영역 제 글자는 빼고)
            own = r.glyph.full(img.shape[:2]) if r.glyph is not None else np.zeros(img.shape[:2], bool)
            spare = (guard & ~own) | (keep if keep is not None else False)
        whole = None
        if r.bubble is not None:
            whole = (bubble_fill(work, r.box, r.bubble, segment) if segment else None) \
                or bubble_erase(work, r.box, r.bubble, r.glyph)
        if whole is not None:
            out.regions.append(_wipe_residue(work, r.box, _erase_bubble(work, whole, spare, lama), spare))
            continue
        m, ink, stroke, _ = build_mask(work, r)
        if keep is not None:
            mh, mw = m.mask.shape
            m.mask &= ~keep[m.y : m.y + mh, m.x : m.x + mw]
        if not m.mask.any():
            out.regions.append(RegionClean(m, "none", ink, stroke))
            continue
        done = RegionClean(m, _fill(work, m, ink, lama), ink, stroke)
        out.regions.append(_wipe_residue(work, r.box, done, spare))
    if brush is not None:
        rest = brush.full(img.shape[:2], ERASE) & ~out.changed_mask()
        n, labels, stats, _ = cv2.connectedComponentsWithStats(rest.astype(np.uint8), connectivity=8)
        for i in range(1, n):
            x, y, w, h = (int(v) for v in stats[i, :4])
            m = GlyphMask(x, y, labels[y : y + h, x : x + w] == i)
            _fill(work, m, None, lama)
            out.extra.append(m)
    return out


# ---------- 말풍선 안 효과음: 말풍선 안의 글자를 모두 ----------
# 전화벨(プルルル) 같은 속 빈 테두리 글자는 분할 모델이 거의 잡지 못하고, 붓글씨 외침은 획이 외곽선을 넘어 그림 위로
# 삐져나온다. 그래서 분할 결과에 더해, 글자 상자 안에 대부분 들어 있는 어두운 덩어리는 모두 지운다. 외곽선·그림과
# 이어진 덩어리는 글자 상자 안의 굵은 획만 지운다 (외곽선 같은 가는 선은 남긴다).
LETTER_MIN = 150  # 말풍선 안쪽에 닿지 않는 이보다 작은 어두운 덩어리는 스크린톤 점으로 본다
LETTER_SHARE = 0.6  # 어두운 덩어리의 이 비율 이상이 글자 상자(조금 넓혀서) 안이면 글자로 보고 통째로 지운다
BOX_GROW = 6  # 그때 글자 상자를 넓히는 픽셀 (글자가 상자를 살짝 넘는 경우)
THICK = 3  # 외곽선과 이어진 덩어리에서는 이 반지름의 원이 들어가는 굵은 획만 지운다
THICK_REACH = 30  # 굵은 덩어리가 말풍선 안에 이만큼(픽셀) 들어와 있어야 글자 획으로 본다
DARK = 60  # 바탕색과 이만큼(채널 최대 차이) 넘게 다르면 어두운 픽셀(글자·선·그림)
MARGIN = 80  # 말풍선 밖으로 삐져나온 획을 보는 여유
SAME_BG = 24  # 말풍선 바탕색과 이만큼까지는 바탕 (흐린 외곽선도 벽이 되게 좁게)
BRIDGE = 6  # 바탕 조각을 이을 때 메우는 틈 (외곽선에 붙은 가는 글자 획보다 굵게)
OUTLINE = 4  # 말풍선 바깥에서 이만큼 안의 가는 선은 외곽선으로 보고 남긴다
PIECE_MAX = 0.3  # 글자에 갈린 바탕 조각은 몸통의 이 비율까지
EDGE_GROW = 4  # 믿을 만한 말풍선이면 지운 곳에서 바탕이 아닌 곳을 따라 이만큼 더 지운다
GAP = 5  # 이 반지름보다 좁은 틈으로 이어진 바탕은 말풍선 밖으로 본다 (열린 외곽선)
WITHIN_LEAK = 0.03  # 잡은 말풍선 안쪽의 이 비율 넘게 말풍선 상자 밖이면 안쪽을 믿지 않는다 (샘플: 말풍선 ≤0.022, 붓글씨 외침 ≥0.044)
FAR_FROM_ART = 6  # 그림에서 이만큼(픽셀) 넘게 떨어진 곳만 바탕색으로 칠한다


@dataclass
class BubbleErase:
    fill: GlyphMask  # 바탕색으로 칠할 곳 (말풍선 바탕에 둘러싸인 글자)
    spill: GlyphMask | None  # LaMa로 메울 곳 (외곽선에 닿거나 그림 위로 나간 획)
    bg: Color
    ink: Color  # 원문 글자색 (번역문 색)


def _fill_holes(m: np.ndarray) -> np.ndarray:
    pad = np.pad(~m, 1, constant_values=True).astype(np.uint8)
    cv2.floodFill(pad, None, (0, 0), 2)
    return m | (pad[1:-1, 1:-1] == 1)


def bubble_erase(img: np.ndarray, text_box: Box, bubble_box: Box, glyph: GlyphMask | None = None
                 ) -> BubbleErase | None:
    """말풍선 안 효과음의 글자를 모두 지울 곳. 지울 것이 없으면 None (보통 방법으로)."""
    h, w = img.shape[:2]
    x0, y0 = max(0, int(bubble_box[0]) - MARGIN), max(0, int(bubble_box[1]) - MARGIN)
    x1, y1 = min(w, int(np.ceil(bubble_box[2])) + MARGIN), min(h, int(np.ceil(bubble_box[3])) + MARGIN)
    crop = img[y0:y1, x0:x1].astype(np.int16)

    def rect(b: Box, grow: int = 0) -> np.ndarray:
        m = np.zeros(crop.shape[:2], bool)
        m[max(0, int(b[1]) - grow - y0) : max(0, int(np.ceil(b[3])) + grow - y0),
          max(0, int(b[0]) - grow - x0) : max(0, int(np.ceil(b[2])) + grow - x0)] = True
        return m

    tb, tb_wide = rect(text_box), rect(text_box, BOX_GROW)
    if not tb.any():
        return None
    # 말풍선 바탕색: 글자 상자에서 밝은 쪽 (글자가 빽빽해도 가운데값이 잉크가 되지 않게)
    px = crop[tb]
    lum = px.mean(axis=1)
    bg = np.median(px[lum >= np.percentile(lum, 70)], axis=0)
    dark = (np.abs(crop - bg).max(axis=2) > DARK).astype(np.uint8)
    n, lab = cv2.connectedComponents(dark, connectivity=8)
    tot = np.bincount(lab.ravel(), minlength=n)
    inn = np.bincount(lab[tb_wide], minlength=n)
    letter = inn >= tot * LETTER_SHARE
    letter[0] = False
    erase = letter[lab]
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * THICK + 1, 2 * THICK + 1))
    thick = cv2.morphologyEx(dark, cv2.MORPH_OPEN, k) > 0
    # 외곽선에 붙은 가는 획(プ의 윗획): 말풍선 바탕에 둘러싸인 자리면 지운다. 바탕 조각을 가는 틈만큼 이어 붙여
    # 구멍을 채운 곳이 말풍선 안이다 (외곽선은 바깥쪽이 바탕이 아니라 이어지지 않는다)
    white = (np.abs(crop - bg).max(axis=2) <= SAME_BG).astype(np.uint8)
    # 외곽선이 열려 바깥 바탕과 이어졌으면 좁은 틈을 끊는다: 열림 연산으로 몸통만 남기고, 바탕을 따라 조금만 되살린다
    ok_ = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * GAP + 1, 2 * GAP + 1))
    on_, ol_ = cv2.connectedComponents(cv2.morphologyEx(white, cv2.MORPH_OPEN, ok_), connectivity=4)
    ohits = np.bincount(ol_[tb], minlength=on_)
    ohits[0] = 0
    core = (ol_ == int(ohits.argmax())) if ohits.max() > 0 else np.zeros_like(tb)
    for _ in range(GAP + 2):
        core = (cv2.dilate(core.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & (white > 0)
    # 글자 획에 갈린 작은 바탕 조각도 안쪽 (글자 상자에 걸치고 가장자리에 닿지 않는 것)
    rest = (white > 0) & ~core
    wn, wl = cv2.connectedComponents(rest.astype(np.uint8), connectivity=4)
    whits = np.bincount(wl[tb], minlength=wn)
    edge = np.zeros(wn, bool)
    edge[np.concatenate([wl[0], wl[-1], wl[:, 0], wl[:, -1]])] = True
    wsize = np.bincount(wl.ravel(), minlength=wn)
    small = (whits > 0) & ~edge & (wsize <= max(1, int(core.sum())) * PIECE_MAX)
    small[0] = False
    bubble = core | small[wl]
    ck = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * BRIDGE + 1, 2 * BRIDGE + 1))
    within = _fill_holes(cv2.morphologyEx(bubble.astype(np.uint8), cv2.MORPH_CLOSE, ck) > 0)
    within = cv2.erode(within.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=2) > 0
    # 말풍선 안쪽을 믿을 수 있나: 말풍선 상자 밖으로 새지 않아야 한다. 붓글씨 외침처럼 획이 바탕을 조각조각 가르면
    # 안쪽을 잘못 잡아 그림(옆의 흰 천 등)까지 넣으므로, 그때는 글자 덩어리와 굵은 획만 지운다
    # 스크린톤 점은 작은 덩어리라 글자 상자 안에 쏙 들어간다: 작고 말풍선 안쪽에 닿지 않는 것은 글자가 아니다
    near = cv2.dilate(within.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
    speck = (tot < LETTER_MIN) & (np.bincount(lab[near], minlength=n) == 0)
    erase &= ~speck[lab]
    clean_bubble = (within & ~rect(bubble_box)).sum() <= within.sum() * WITHIN_LEAK
    if clean_bubble:
        # 바탕이 아닌 것은 모두 (스크린톤 글자 테두리처럼 옅은 잔털도 남지 않게)
        erase |= (white == 0) & tb_wide & within
        # 외곽선과 이어진 굵은 획: 말풍선 안까지 들어온 굵은 덩어리만 (외곽선 밖 머리카락은 열림 연산 뒤 따로 떨어진다)
        tn, tl = cv2.connectedComponents(thick.astype(np.uint8), connectivity=8)
        reach = np.bincount(tl[within], minlength=tn) >= THICK_REACH
        reach[0] = False
        erase |= reach[tl] & tb
    else:
        erase |= thick & tb
    seed = erase.copy()  # 분할 모델 마스크는 머리카락 등으로 번지기도 하니 더 지우기의 씨앗에서 뺀다
    if glyph is not None and glyph.mask.any():  # 분할 모델이 잡은 글자
        g = np.zeros_like(erase)
        gx, gy = glyph.x - x0, glyph.y - y0
        sy0, sx0, gy0, gx0 = max(0, -gy), max(0, -gx), max(0, gy), max(0, gx)
        hh = min(glyph.mask.shape[0] - sy0, g.shape[0] - gy0)
        ww = min(glyph.mask.shape[1] - sx0, g.shape[1] - gx0)
        if hh > 0 and ww > 0:
            g[gy0 : gy0 + hh, gx0 : gx0 + ww] = glyph.mask[sy0 : sy0 + hh, sx0 : sx0 + ww]
        erase |= g & tb_wide
    # 외곽선은 남긴다: 말풍선 바깥(잘라 낸 가장자리까지 이어진 바탕·그림)에 닿은 가는 선
    # 바깥: 말풍선 바탕이 아니고 어둡지 않은 곳 가운데 잘라 낸 가장자리까지 이어진 것 (속 빈 글자의 속 같은 칸은 뺀다)
    # 외곽선·글자의 안티에일리어싱 가장자리(바탕도 어둠도 아닌 1~2픽셀 띠)로 이어진 것은 끊는다
    out = cv2.morphologyEx((~bubble & (dark == 0)).astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    on, ol = cv2.connectedComponents(out, connectivity=4)
    oedge = np.zeros(on, bool)
    oedge[np.concatenate([ol[0], ol[-1], ol[:, 0], ol[:, -1]])] = True
    oedge[0] = False
    outside = oedge[ol]
    ok = np.ones((2 * OUTLINE + 1, 2 * OUTLINE + 1), np.uint8)
    protect = (dark > 0) & (cv2.dilate(outside.astype(np.uint8), ok) > 0) & ~thick
    erase &= ~protect
    if clean_bubble and erase.any():  # 지운 획에 붙어 남은 테두리·잔털: 바탕이 아닌 곳을 따라 조금 더
        grow = (white == 0) & tb_wide & ~protect
        seed &= ~protect
        for _ in range(EDGE_GROW):
            seed |= (cv2.dilate(seed.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & grow
        erase |= seed
    if not erase.any():
        return None
    erase = _fill_holes(erase) & ~protect  # 속 빈 글자의 속(스크린톤)까지
    erase = cv2.dilate(erase.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0  # 안티에일리어싱 가장자리까지
    erase &= ~protect
    # 바탕색으로 칠할 곳: 그림(바탕도 지울 것도 아닌 픽셀)에서 떨어진 곳. 그림 가까이는 LaMa로 메운다
    art = ~erase & (np.abs(crop - bg).max(axis=2) > NEAR_BG)
    if clean_bubble:
        art &= ~within
    far = cv2.distanceTransform((~art).astype(np.uint8), cv2.DIST_L2, 3) > FAR_FROM_ART
    fill = erase & far
    if clean_bubble:  # 말풍선 안은 외곽선 바로 옆까지 바탕색 (LaMa는 옆 외곽선을 보고 지운 획을 다시 그린다)
        fill |= erase & (cv2.dilate(within.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0)
    spill = erase & ~fill
    ys, xs = np.nonzero(tb)
    ink, _ = text_style(crop[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1].astype(np.uint8), bg)
    return BubbleErase(GlyphMask(x0, y0, fill), GlyphMask(x0, y0, spill) if spill.any() else None,
                       tuple(int(v) for v in bg), tuple(int(v) for v in ink))


# ---------- 말풍선 안 효과음: 모델로 말풍선 모양을 잡아 안을 통째로 칠한다 ----------
# 감지 모델은 말풍선 상자만 준다. SAM에 그 상자와 글자 가운데 점을 주면 말풍선 안쪽 모양이 나온다. 그 안을 외곽선만
# 남기고 바탕색으로 칠한다. 말풍선 밖으로 삐져나온 획은 건드리지 않는다 (번역문을 흰 테두리로 그 위에 쓴다).
SAM_CONTEXT = 0.5  # 말풍선 상자를 가로세로 이 비율만큼 넓혀 잘라 모델에 준다 (둘레를 보고 경계를 잡게)
SAM_GROW = 0.12  # 감지 상자가 말풍선 끝을 자르는 일이 있어 이만큼 넓힌 상자로도 잡아 본다
SAM_ADD_MIN = 50  # 넓힌 상자로 더 잡힌 덩어리는 속(5×5 깎은 곳)이 이만큼(픽셀) 이상이고
SAM_ADD_SAME = 0.9  # 그 속의 이 비율 넘게 말풍선 바탕색일 때만 더한다 (그림이 딸려 오지 않게)
SAM_TEXT_COVER = 0.6  # 잡은 모양이 글자 상자의 이 비율은 덮어야 말풍선으로 믿는다
SAM_LEAK = 0.15  # 잡은 모양의 이 비율 넘게 (조금 넓힌) 말풍선 상자 밖이면 믿지 않는다
OUTLINE_MAX = 8  # 외곽선 두께는 이 픽셀까지 본다
OUTLINE_SEEN = 0.3  # 가장자리 첫 겹의 어두운 비율이 이보다 낮으면 잡은 모양이 외곽선 안쪽에서 멈춘 것이다
GLYPH_ERASE_V = 2  # 글자 마스크로 지우기(build_mask)의 판. 2: 그림에 걸친 상자에서도 놓친 점을 지우고, 지운 뒤 남은 원문을 지운다
BUBBLE_ERASE_V = 3  # 말풍선 안 효과음 지우기 방식의 판 (바뀌면 지난번 지운 결과를 다시 쓰지 않는다, pipeline.clean_key) 3: 지운 뒤 남은 원문


def _largest(m: np.ndarray) -> np.ndarray:
    """가장 큰 덩어리 하나 (4방향 이웃)에 구멍을 메운 것."""
    if not m.any():
        return m
    _, lab, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=4)
    return _fill_holes(lab == 1 + int(st[1:, cv2.CC_STAT_AREA].argmax()))


def bubble_fill(img: np.ndarray, text_box: Box, bubble_box: Box, segment: BubbleMask) -> BubbleErase | None:
    """말풍선 안 효과음: 모델이 잡은 말풍선 안쪽을 외곽선만 남기고 바탕색으로 칠할 곳.
    모델이 없거나, 잡은 모양이 글자를 덮지 않거나 말풍선 상자 밖으로 새면 None (규칙으로 지운다)."""
    h, w = img.shape[:2]
    bw, bh = bubble_box[2] - bubble_box[0], bubble_box[3] - bubble_box[1]
    if bw < 4 or bh < 4:
        return None
    x0, y0 = max(0, int(bubble_box[0] - bw * SAM_CONTEXT)), max(0, int(bubble_box[1] - bh * SAM_CONTEXT))
    x1, y1 = min(w, int(bubble_box[2] + bw * SAM_CONTEXT)), min(h, int(bubble_box[3] + bh * SAM_CONTEXT))
    crop = img[y0:y1, x0:x1]
    b = (bubble_box[0] - x0, bubble_box[1] - y0, bubble_box[2] - x0, bubble_box[3] - y0)
    big = (b[0] - bw * SAM_GROW, b[1] - bh * SAM_GROW, b[2] + bw * SAM_GROW, b[3] + bh * SAM_GROW)
    point = ((text_box[0] + text_box[2]) / 2 - x0, (text_box[1] + text_box[3]) / 2 - y0)
    masks = segment(crop, [b, big], point)
    if not masks:
        return None
    m, wide = _largest(masks[0]), _largest(masks[1])
    tx0, ty0 = max(0, int(text_box[0]) - x0), max(0, int(text_box[1]) - y0)
    tx1, ty1 = min(crop.shape[1], int(np.ceil(text_box[2])) - x0), min(crop.shape[0], int(np.ceil(text_box[3])) - y0)
    if tx1 <= tx0 or ty1 <= ty0 or not m.any():
        return None
    px = crop[ty0:ty1, tx0:tx1].reshape(-1, 3).astype(np.int16)
    lum = px.mean(axis=1)
    bg = np.median(px[lum >= np.percentile(lum, 70)], axis=0)  # 글자 상자의 밝은 쪽 (bubble_erase와 같게)
    diff = np.abs(crop.astype(np.int16) - bg).max(axis=2)
    # 감지 상자가 잘라 먹은 말풍선 끝: 넓힌 상자로 더 잡힌 덩어리 가운데 속이 말풍선 바탕색인 것
    extra = (wide & ~m).astype(np.uint8)
    n, lab = cv2.connectedComponents(extra, connectivity=4)
    core = cv2.erode(extra, np.ones((5, 5), np.uint8)) > 0
    for i in range(1, n):
        c = (lab == i) & core
        if c.sum() >= SAM_ADD_MIN and (diff[c] <= SAME_BG).mean() >= SAM_ADD_SAME:
            m |= lab == i
    m = _largest(m)
    if m[ty0:ty1, tx0:tx1].mean() < SAM_TEXT_COVER:
        return None
    lx0, ly0 = max(0, int(b[0] - bw * SAM_GROW)), max(0, int(b[1] - bh * SAM_GROW))
    lx1, ly1 = int(np.ceil(b[2] + bw * SAM_GROW)), int(np.ceil(b[3] + bh * SAM_GROW))
    if m[ly0:ly1, lx0:lx1].sum() < m.sum() * (1 - SAM_LEAK):
        return None
    # 외곽선 두께: 가장자리에서 안쪽으로 한 겹씩 보며, 어두운 픽셀 비율이 첫 겹의 절반 밑으로 떨어지는 깊이
    dist = cv2.distanceTransform(np.pad(m, 1).astype(np.uint8), cv2.DIST_L2, 3)[1:-1, 1:-1]
    dark = (diff > DARK) & m
    ratio = []
    for k in range(1, OUTLINE_MAX + 1):
        ring = (dist > k - 1) & (dist <= k)
        ratio.append((ring & dark).sum() / max(1, ring.sum()))
    if ratio[0] < OUTLINE_SEEN:  # 외곽선이 모양 밖이다: 가장자리의 안티에일리어싱만 남긴다 (글자 획까지 남지 않게)
        t = 0
    else:
        t = 1
        while t < OUTLINE_MAX and ratio[t] >= ratio[0] * 0.5:
            t += 1
    keep = (dist <= t + 1) & (diff > SAME_BG)  # 외곽선과 그 안티에일리어싱
    fill = m & ~keep
    if not fill.any():
        return None
    ink, _ = text_style(crop[ty0:ty1, tx0:tx1], bg)
    return BubbleErase(GlyphMask(x0, y0, fill), None, tuple(int(v) for v in bg), tuple(int(v) for v in ink))


def lazy_sam() -> BubbleMask:
    """처음 쓸 때 한 번만 SAM을 띄운다. 모델 파일이 아직 없으면 None을 돌려준다 (규칙으로 지운다).
    없다는 것은 기억하지 않는다: 나중에 받으면 그때부터 쓴다."""
    holder: list = []
    lock = threading.Lock()

    def segment(crop: np.ndarray, boxes: list[Box], point: tuple[float, float]) -> list[np.ndarray] | None:
        with lock:
            if not holder:
                from . import assets
                from .vision.models import BubbleSegmenter

                if assets.missing(assets.SAM):
                    return None
                holder.append(BubbleSegmenter())
        return holder[0](crop, boxes, point)

    return segment


# ---------- 지운 뒤 남은 원문 ----------
# 지운 다음 영역 둘레를 다시 본다. 지운 곳 곁에 남은 잉크 덩어리 가운데 둘레가 바탕이고, 굵고 덩어리진 것(놓친 점,
# 획 조각)은 원문이 남은 것으로 보고 지운다. 말풍선 외곽선이나 칸 테두리 조각은 가늘거나, 휘었거나(제 상자 넓이의
# 40%를 못 채운다), 길쭉해서 남긴다. 샘플 25쪽에서 선 조각을 잘못 지운 것은 0개였다.
RESIDUE_PAD = 30  # 글자 상자 밖으로 이만큼까지 본다 (감지 상자가 글자 끝을 조금 잘라 먹은 경우)
RESIDUE_SOLID = 0.4  # 덩어리가 제 상자 넓이의 이 비율 이상을 채워야 (가늘게 휜 외곽선 조각은 못 채운다)
RESIDUE_LONG = 4  # 긴 변이 짧은 변의 이 배수를 넘으면 선 조각 (앞서 지우며 끊긴 칸 테두리: ブラよろ 40쪽 41×6)
RESIDUE_THICK = 1.5  # 획 가운데에서 가장자리까지 이 픽셀 이상 (굵기 3px 이상: 1~2px 선과 JPEG 잡티는 남긴다)


def residue(work: np.ndarray, box: Box, erased: GlyphMask, ink: Color) -> np.ndarray | None:
    """지운 뒤 남은 원문 픽셀 (work 크기 bool, 가장자리 안티에일리어싱 포함). 없으면 None.
    지운 곳에서 STRAY_REACH 안에 있는 것부터 차례로 따라간다 (줄임표 점이 이어지면 끝까지)."""
    h, w = work.shape[:2]
    bx0, by0, bx1, by1 = (round(v) for v in box)
    x0, y0 = max(0, bx0 - RESIDUE_PAD), max(0, by0 - RESIDUE_PAD)
    x1, y1 = min(w, bx1 + RESIDUE_PAD), min(h, by1 + RESIDUE_PAD)
    if x1 <= x0 or y1 <= y0:
        return None
    er = erased.full((h, w))[y0:y1, x0:x1]
    if not er.any():
        return None
    area = work[y0:y1, x0:x1].astype(np.int16)
    bg = np.median(area[er], axis=0)
    dark = _inklike(area, np.array(ink), bg)
    n, lab, st, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)
    if n <= 1:
        return None
    plain = np.abs(area - bg).max(axis=2) <= NEAR_BG
    ring_k = np.ones((2 * STRAY_RING + 1,) * 2, np.uint8)
    cands = {}
    for i in range(1, n):
        cx, cy, cw, ch, a = (int(v) for v in st[i])
        if a < cw * ch * RESIDUE_SOLID or max(cw, ch) > RESIDUE_LONG * min(cw, ch):
            continue
        if cx == 0 or cy == 0 or cx + cw == dark.shape[1] or cy + ch == dark.shape[0]:
            continue  # 보는 창 밖으로 이어진다 (긴 외곽선, 칸 테두리)
        c = lab[cy : cy + ch, cx : cx + cw] == i
        if cv2.distanceTransform(np.pad(c, 1).astype(np.uint8), cv2.DIST_L2, 3).max() < RESIDUE_THICK:
            continue
        sx0, sy0 = max(0, cx - STRAY_RING), max(0, cy - STRAY_RING)
        sx1, sy1 = min(dark.shape[1], cx + cw + STRAY_RING), min(dark.shape[0], cy + ch + STRAY_RING)
        comp = lab[sy0:sy1, sx0:sx1] == i
        ring = (cv2.dilate(comp.astype(np.uint8), ring_k) > 0) & (dark[sy0:sy1, sx0:sx1] == 0)
        if ring.any() and plain[sy0:sy1, sx0:sx1][ring].mean() >= STRAY_PLAIN:
            cands[i] = (sy0, sy1, sx0, sx1)
    reach_k = np.ones((2 * STRAY_REACH + 1,) * 2, np.uint8)
    found = np.zeros(dark.shape, bool)
    while cands:
        near = cv2.dilate((er | found).astype(np.uint8), reach_k) > 0
        took = [i for i, (sy0, sy1, sx0, sx1) in cands.items()
                if (near[sy0:sy1, sx0:sx1] & (lab[sy0:sy1, sx0:sx1] == i)).any()]
        if not took:
            break
        for i in took:
            sy0, sy1, sx0, sx1 = cands.pop(i)
            found[sy0:sy1, sx0:sx1] |= lab[sy0:sy1, sx0:sx1] == i
    if not found.any():
        return None
    full = np.zeros((h, w), bool)
    full[y0:y1, x0:x1] = (cv2.dilate(found.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & (plain | found | (dark == 0))
    return full


PROTECT_PAD = 2  # 바꾸지 않는 영역의 글자 마스크를 이만큼 넓혀 지키는 곳으로 (가장자리 안티에일리어싱)


def _protected(shape: tuple[int, int], protect: list[RegionToClean]) -> np.ndarray | None:
    """바꾸지 않는 영역의 글자 (마스크가 없으면 상자). 없으면 None."""
    if not protect:
        return None
    h, w = shape
    out = np.zeros(shape, bool)
    k = np.ones((2 * PROTECT_PAD + 1,) * 2, np.uint8)
    for r in protect:
        if r.glyph is not None and r.glyph.mask.any():
            g = cv2.dilate(np.pad(r.glyph.mask, PROTECT_PAD).astype(np.uint8), k) > 0
            gx, gy = r.glyph.x - PROTECT_PAD, r.glyph.y - PROTECT_PAD
            x0, y0 = max(0, gx), max(0, gy)
            x1, y1 = min(w, gx + g.shape[1]), min(h, gy + g.shape[0])
            if x1 > x0 and y1 > y0:
                out[y0:y1, x0:x1] |= g[y0 - gy : y1 - gy, x0 - gx : x1 - gx]
        else:
            bx0, by0, bx1, by1 = (round(v) for v in r.box)
            out[max(0, by0) : max(0, by1), max(0, bx0) : max(0, bx1)] = True
    return out if out.any() else None


def _wipe_residue(work: np.ndarray, box: Box, done: RegionClean, keep: np.ndarray | None) -> RegionClean:
    """지운 영역 곁에 남은 원문을 바탕색으로 칠하고, 바꾼 픽셀에 더한다."""
    left = residue(work, box, done.mask, done.ink)
    if left is None:
        return done
    if keep is not None and (left & keep).any():
        # 남길 곳에 닿은 덩어리는 통째로 둔다 (지키는 영역의 상자가 글자 끝을 조금 잘라 먹어도 그 끝까지)
        ys, xs = np.nonzero(left)
        y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        part = left[y0:y1, x0:x1]
        _, lab = cv2.connectedComponents(part.astype(np.uint8), connectivity=8)
        hit = np.unique(lab[part & keep[y0:y1, x0:x1]])
        left[y0:y1, x0:x1] &= ~np.isin(lab, hit[hit > 0])
    ys, xs = np.nonzero(left)
    if not len(ys):
        return done
    erased = done.mask.full(work.shape[:2])
    bg = np.median(work[erased & ~left], axis=0) if (erased & ~left).any() else np.array([255, 255, 255])
    work[left] = bg.astype(np.uint8)
    both = erased | left
    ys, xs = np.nonzero(both)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    return RegionClean(GlyphMask(int(x0), int(y0), both[y0:y1, x0:x1]), done.method, done.ink, done.stroke)


def _erase_bubble(work: np.ndarray, e: BubbleErase, keep: np.ndarray | None, lama: Callable[[], Inpaint]
                  ) -> RegionClean:
    x0, y0 = e.fill.x, e.fill.y
    fill = e.fill.mask.copy()
    spill = e.spill.mask.copy() if e.spill is not None else np.zeros_like(fill)
    h, w = fill.shape
    if keep is not None:  # 마스크 붓으로 남기라고 한 곳
        k = keep[y0 : y0 + h, x0 : x0 + w]
        fill &= ~k
        spill &= ~k
    work[y0 : y0 + h, x0 : x0 + w][fill] = e.bg
    method = "fill"
    if spill.any():
        _inpaint_masked(work, GlyphMask(x0, y0, spill), lama())
        method = "lama"
    return RegionClean(GlyphMask(x0, y0, fill | spill), method, e.ink, None)


def _fill(work: np.ndarray, m: GlyphMask, ink: Color | None, lama: Callable[[], Inpaint]) -> str:
    """마스크 픽셀을 메운다: 둘레가 고른 바탕이면 단색, 아니면 LaMa. 반환: 쓴 방법."""
    flat, bg = flat_background(work, m, ink)
    if flat:
        mh, mw = m.mask.shape
        work[m.y : m.y + mh, m.x : m.x + mw][m.mask] = bg.astype(np.uint8)
        return "fill"
    _inpaint_masked(work, m, lama())
    return "lama"


def _inpaint_masked(img: np.ndarray, m: GlyphMask, inpaint: Inpaint, ctx: int = 160) -> None:
    """마스크 주변 맥락 창을 잘라 메우고, 마스크 픽셀만 붙여 넣는다."""
    h, w = img.shape[:2]
    mh, mw = m.mask.shape
    x0, y0 = max(0, m.x - ctx), max(0, m.y - ctx)
    x1, y1 = min(w, m.x + mw + ctx), min(h, m.y + mh + ctx)
    full = np.zeros((y1 - y0, x1 - x0), bool)
    full[m.y - y0 : m.y - y0 + mh, m.x - x0 : m.x - x0 + mw] = m.mask
    crop = img[y0:y1, x0:x1]
    filled = inpaint(crop.copy(), full)
    crop[full] = filled[full]


class Lama:
    """LaMa (manga, ONNX, Apache-2.0). 입력·출력은 0~1, 크기 가변(8의 배수)."""

    def __init__(self):
        from . import assets
        from .vision.models import _session

        self.s = _session(assets.LAMA)

    def __call__(self, crop: np.ndarray, mask: np.ndarray) -> np.ndarray:
        h, w = mask.shape
        ph, pw = (-h) % 8, (-w) % 8  # 8의 배수로 맞추고(가장자리 복제) 결과에서 잘라 낸다
        x = np.pad(crop, ((0, ph), (0, pw), (0, 0)), mode="edge").astype(np.float32) / 255
        mk = np.pad(mask, ((0, ph), (0, pw))).astype(np.float32)
        out = self.s.run(None, {"image": x.transpose(2, 0, 1)[None], "mask": mk[None, None]})[0][0]
        out = np.clip(out.transpose(1, 2, 0) * 255 + 0.5, 0, 255).astype(np.uint8)
        return out[:h, :w]


def lazy_lama() -> Inpaint:
    """처음 쓸 때 한 번만 LaMa를 띄운다 (모델을 읽는 데 시간이 걸리고, 단색 채우기만 하는 페이지도 많다)."""
    holder: list[Lama] = []

    def inpaint(crop: np.ndarray, mask: np.ndarray) -> np.ndarray:
        if not holder:
            holder.append(Lama())
        return holder[0](crop, mask)

    return inpaint
