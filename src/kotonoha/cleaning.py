"""지우기: 원문 글자 픽셀만 지운다 (v1-plan 2.5, product-decisions "텍스트 처리").

    result = clean(image, [RegionToClean(box, glyph), ...])

- 마스크: 글자 분할 모델의 글자 픽셀 + (원문에 테두리가 있으면) 그 주변의 테두리색 픽셀, 안티에일리어싱만큼 넓힘
- 메우기: 마스크 둘레가 고른 바탕이면 단색 채우기, 아니면 LaMa(manga). 생성형 다시 그리기는 쓰지 않는다.
- 영역마다 원문의 잉크색과 테두리색을 추정해서 돌려준다(식자가 같은 스타일로 그린다).

불변 조건: 마스크 바깥 픽셀은 바뀌지 않는다 (tests/test_cleaning.py).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import cv2
import numpy as np

from .vision import Box, GlyphMask

Color = tuple[int, int, int]
Inpaint = Callable[[np.ndarray, np.ndarray], np.ndarray]  # (RGB crop, bool mask) → RGB crop

FLAT_RATIO = 0.9  # 마스크 둘레 픽셀 중 바탕색에 가까운 비율이 이 이상이면 단색으로 채운다 (0단계 5-b)
NEAR_BG = 24  # 채널 최대 차이


@dataclass
class RegionToClean:
    box: Box
    glyph: GlyphMask | None = None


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

    def changed_mask(self) -> np.ndarray:
        out = np.zeros(self.image.shape[:2], bool)
        for r in self.regions:
            out |= r.mask.full(out.shape)
        return out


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
    else:
        glyph[by0 - y0 : by1 - y0, bx0 - x0 : bx1 - x0] = _heuristic_glyphs(roi, ink)
    if stroke is not None:  # 글자 주변 15px 안의 테두리색 픽셀까지
        near = cv2.dilate(glyph, np.ones((15, 15), np.uint8)) > 0
        glyph |= ((np.abs(area - stroke).max(axis=2) < 45) & near).astype(np.uint8)
    mask = cv2.dilate(glyph, np.ones((5, 5), np.uint8)) > 0  # 안티에일리어싱 가장자리까지
    ink_c = tuple(int(v) for v in ink)
    stroke_c = tuple(int(v) for v in stroke) if stroke is not None else None
    return GlyphMask(x0, y0, mask), ink_c, stroke_c, bg


def flat_background(img: np.ndarray, m: GlyphMask, ink: Color) -> tuple[bool, np.ndarray]:
    """마스크 바로 바깥 고리가 고른 바탕인가. 반환: (고른가, 바탕색)

    0단계 5-b: 말풍선 외곽선처럼 잉크에 가까운 픽셀은 판정에서 뺀다. 그래서 흰 말풍선이 외곽선에 닿아도 단색으로 채운다.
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
    d_ink = np.abs(px - np.array(ink)).max(axis=1)
    judged = d_ink > d_bg  # 잉크(외곽선 포함)에 더 가까운 픽셀은 빼고 본다
    if judged.sum() < 20:
        return False, bg
    return float((d_bg[judged] <= NEAR_BG).mean()) >= FLAT_RATIO, bg


def clean(img: np.ndarray, regions: list[RegionToClean], inpaint: Inpaint | None = None) -> CleanResult:
    """img는 바꾸지 않고 사본을 고친다. inpaint를 주지 않으면 LaMa를 쓴다."""
    work = img.copy()
    out = CleanResult(work)
    lama: Inpaint | None = inpaint
    for r in regions:
        m, ink, stroke, _ = build_mask(work, r)
        if not m.mask.any():
            out.regions.append(RegionClean(m, "none", ink, stroke))
            continue
        flat, bg = flat_background(work, m, ink)
        mh, mw = m.mask.shape
        view = work[m.y : m.y + mh, m.x : m.x + mw]
        if flat:
            view[m.mask] = bg.astype(np.uint8)
            method = "fill"
        else:
            if lama is None:
                lama = Lama()
            _inpaint_masked(work, m, lama)
            method = "lama"
        out.regions.append(RegionClean(m, method, ink, stroke))
    return out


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
