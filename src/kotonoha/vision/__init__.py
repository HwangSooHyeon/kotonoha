"""시각 처리: 캔버스에서 텍스트 영역을 찾고, 원문을 1차로 읽고, 글자 픽셀 마스크를 만든다 (v1-plan 2.3).

    vision = Vision("ja")
    regions = vision.find_text(canvas.image())

로컬 모델은 위치와 픽셀만 맡는다(ADR-0005). 오검출 거르기, 인식 교정, 놓친 글자 찾기는 AI 단계에서 한다.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

Box = tuple[float, float, float, float]

# 0단계 검증 3: text_free는 잡음이 많아 기준을 높인다
MIN_SCORE = {"bubble_text": 0.35, "free_text": 0.5}
# 확실한 말풍선 안의 글자는 기준을 낮춘다: 모델이 같은 상자를 두 클래스로 반씩 나눠 보는 경우가 있다
# (예: 작은 「ん〜」이 text_bubble 0.33 + text_free 0.33). 오검출은 AI가 "글자 아님"으로 거른다.
MIN_SCORE_IN_BUBBLE = 0.25
MIN_BUBBLE_SCORE = 0.4
DETECTOR_FLOOR = min(MIN_SCORE_IN_BUBBLE, *MIN_SCORE.values())
DUPLICATE_OVERLAP = 0.7  # 작은 상자의 70% 이상이 겹치면 같은 영역으로 본다


@dataclass
class GlyphMask:
    """글자 픽셀 마스크. 큰 페이지 전체 크기로 들고 다니지 않도록 crop과 그 위치만 둔다."""

    x: int
    y: int
    mask: np.ndarray  # bool (h, w)

    def full(self, shape: tuple[int, int]) -> np.ndarray:
        out = np.zeros(shape, bool)
        h, w = self.mask.shape
        out[self.y : self.y + h, self.x : self.x + w] = self.mask
        return out


@dataclass
class DetectedRegion:
    box: Box  # 글자 상자 (x0, y0, x1, y1), 캔버스 좌표
    kind_hint: str  # "bubble_text" | "free_text"
    score: float
    bubble_box: Box | None  # 이 글자를 담은 말풍선 상자
    ocr_text: str = ""
    glyph: GlyphMask | None = None


def _area(b: Box) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def overlap_of_smaller(a: Box, b: Box) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    small = min(_area(a), _area(b))
    return ix * iy / small if small > 0 else 0.0


def _center(b: Box) -> tuple[float, float]:
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def reading_order(regions: list[DetectedRegion], height: int, rtl: bool, width: int | None = None) -> list[DetectedRegion]:
    """대략적인 읽는 순서: 위→아래 띠, 띠 안에서는 오른쪽→왼쪽(일본 만화) 또는 왼쪽→오른쪽.

    칸 구조를 모르므로 틀릴 수 있다. 최종 순서는 AI가 정한다(reading_order). 여기서는 번호를 안정적으로 매기는 용도다.
    """
    band = max(1.0, height / 6 if width is None or height <= width * TALL else width * 0.5)  # 스트립은 폭 기준 띠

    def key(r: DetectedRegion):
        cx, cy = _center(r.box)
        return (int(cy // band), -cx if rtl else cx)

    return sorted(regions, key=key)


def select_text_regions(dets: list[tuple[int, float, Box]], height: int, rtl: bool,
                        width: int | None = None) -> list[DetectedRegion]:
    """감지 결과 → 텍스트 영역: 점수 기준, 중복 제거, 담은 말풍선 연결, 읽는 순서."""
    from .models import Detector

    bubbles = [b for lab, s, b in dets if lab == Detector.BUBBLE and s >= MIN_BUBBLE_SCORE]

    def in_bubble(b: Box) -> bool:
        cx, cy = _center(b)
        return any(x0 <= cx <= x1 and y0 <= cy <= y1 for x0, y0, x1, y1 in bubbles)

    cands = []
    for lab, s, b in dets:
        kind = {Detector.TEXT_BUBBLE: "bubble_text", Detector.TEXT_FREE: "free_text"}.get(lab)
        if kind and s >= (MIN_SCORE_IN_BUBBLE if in_bubble(b) else MIN_SCORE[kind]):
            cands.append(DetectedRegion(b, kind, s, None))
    kept: list[DetectedRegion] = []
    for r in sorted(cands, key=lambda r: -r.score):
        if all(overlap_of_smaller(r.box, k.box) < DUPLICATE_OVERLAP for k in kept):
            kept.append(r)
    for r in kept:
        cx, cy = _center(r.box)
        hosts = [b for b in bubbles if b[0] <= cx <= b[2] and b[1] <= cy <= b[3]]
        r.bubble_box = min(hosts, key=_area) if hosts else None
    return reading_order(kept, height, rtl, width)


def pad_box(box: Box, w: int, h: int, ratio: float, extra: float = 0) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = box
    dx, dy = (x1 - x0) * ratio + extra, (y1 - y0) * ratio + extra
    return (int(max(0, x0 - dx)), int(max(0, y0 - dy)), int(min(w, x1 + dx)), int(min(h, y1 + dy)))


# 긴 이미지(웹툰 스트립)는 겹치는 창으로 나눠 감지한다 (0단계 검증 5): 창 높이 = 폭 × 1.4, 겹침 420px
TILE_RATIO = 1.4
TILE_OVERLAP = 420
TALL = 2.0  # 높이가 폭의 이 배수를 넘으면 창으로 나눈다


def tiles(width: int, height: int) -> list[tuple[int, int]]:
    """겹치는 창 (y0, y1). 마지막 창은 아래 끝에 붙인다."""
    th = int(width * TILE_RATIO)
    if height <= th:
        return [(0, height)]
    step = max(1, th - TILE_OVERLAP)
    ys = list(range(0, height - th + 1, step))
    if ys[-1] + th < height:
        ys.append(height - th)
    return [(y, y + th) for y in ys]


def detect_tiled(detector, img: np.ndarray, min_score: float) -> list[tuple[int, float, Box]]:
    """창마다 감지해서 합친다. 창 경계에 잘린 상자는 버린다 (겹침 덕분에 다른 창에서 온전히 잡힌다).
    같은 대상을 여러 창에서 잡으면 점수가 높은 것 하나만 남긴다."""
    h, w = img.shape[:2]
    if h <= w * TALL:
        return detector(img, min_score)
    found = []
    for y0, y1 in tiles(w, h):
        for lab, s, (x0, a, x1, b) in detector(img[y0:y1], min_score):
            if (a <= 3 and y0 > 0) or (b >= (y1 - y0) - 3 and y1 < h):
                continue
            found.append((lab, s, (x0, a + y0, x1, b + y0)))
    keep: list[tuple[int, float, Box]] = []
    for d in sorted(found, key=lambda d: -d[1]):
        if not any(k[0] == d[0] and (_iou(k[2], d[2]) > 0.5 or overlap_of_smaller(k[2], d[2]) > 0.85) for k in keep):
            keep.append(d)
    return keep


def _iou(a: Box, b: Box) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = _area(a) + _area(b) - inter
    return inter / union if union > 0 else 0.0


class Vision:
    """모델을 한 번만 올리고 여러 캔버스에 쓴다. 원문 언어: ja (Baberu) | ko (PP-OCRv5)."""

    def __init__(self, source_lang: str):
        from .models import Baberu, Detector, GlyphSegmenter, KoreanOCR

        if source_lang not in ("ja", "ko"):
            raise NotImplementedError(f"source language {source_lang}")
        self.source_lang = source_lang
        self.detector = Detector()
        self.recognizer = Baberu() if source_lang == "ja" else KoreanOCR()
        self.segmenter = GlyphSegmenter()

    def read_region(self, img: np.ndarray, area: Box) -> DetectedRegion:
        """사람이 그린 상자(놓친 말풍선) 안의 글자를 읽는다. 그린 상자는 글자를 넣을 곳(말풍선)으로 보고,
        그 안의 글자 픽셀 덩어리를 글자 상자로 본다. 글자 픽셀이 없으면 그린 상자 전체를 글자 상자로."""
        h, w = img.shape[:2]
        x0, y0, x1, y1 = (round(v) for v in area)
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
        mask = self.segmenter(img[y0:y1, x0:x1])
        box = area
        if mask.any():
            ys, xs = np.nonzero(mask)
            box = (float(x0 + xs.min()), float(y0 + ys.min()), float(x0 + xs.max() + 1), float(y0 + ys.max() + 1))
        px0, py0, px1, py1 = pad_box(box, w, h, 0.06)
        text = self.recognizer(img[py0:py1, px0:px1])
        return DetectedRegion(box, "bubble_text", 1.0, tuple(float(v) for v in area), text, GlyphMask(x0, y0, mask))

    def find_text(self, img: np.ndarray) -> list[DetectedRegion]:
        h, w = img.shape[:2]
        dets = detect_tiled(self.detector, img, DETECTOR_FLOOR)
        regions = select_text_regions(dets, h, rtl=self.source_lang == "ja" and h <= w * TALL, width=w)
        for r in regions:
            x0, y0, x1, y1 = pad_box(r.box, w, h, 0.06)
            r.ocr_text = self.recognizer(img[y0:y1, x0:x1])
            gx0, gy0, gx1, gy1 = pad_box(r.box, w, h, 0.10, extra=6)
            r.glyph = GlyphMask(gx0, gy0, self.segmenter(img[gy0:gy1, gx0:gx1]))
        return regions
