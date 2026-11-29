from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from kotonoha.vision import GlyphMask, overlap_of_smaller, select_text_regions
from kotonoha.vision.models import Detector

B, TB, TF = Detector.BUBBLE, Detector.TEXT_BUBBLE, Detector.TEXT_FREE


def test_score_thresholds_differ_by_kind():
    dets = [(TB, 0.40, (0, 0, 10, 10)), (TF, 0.40, (50, 50, 60, 60)), (TF, 0.55, (80, 80, 90, 90))]
    got = select_text_regions(dets, height=100, rtl=True)
    assert [(r.kind_hint, r.score) for r in got] == [("bubble_text", 0.40), ("free_text", 0.55)]


def test_weak_text_inside_a_confident_bubble_is_kept():
    dets = [(B, 0.49, (70, 1588, 266, 1898)), (TB, 0.33, (132, 1691, 207, 1808)), (TF, 0.33, (132, 1691, 207, 1808)),
            (TB, 0.33, (500, 500, 560, 600))]  # 말풍선 밖의 약한 후보는 버림
    got = select_text_regions(dets, height=3500, rtl=True)
    assert [(r.box, r.bubble_box) for r in got] == [((132, 1691, 207, 1808), (70, 1588, 266, 1898))]


def test_duplicate_detection_keeps_higher_score():
    dets = [(TB, 0.6, (10, 10, 50, 90)), (TB, 0.9, (12, 12, 48, 88)), (TB, 0.8, (200, 10, 240, 90))]
    got = select_text_regions(dets, height=300, rtl=True)
    assert sorted(r.score for r in got) == [0.8, 0.9]


def test_text_is_linked_to_smallest_containing_bubble():
    dets = [(B, 0.9, (0, 0, 200, 200)), (B, 0.9, (20, 20, 80, 80)), (TB, 0.9, (30, 30, 70, 70))]
    (r,) = select_text_regions(dets, height=200, rtl=True)
    assert r.bubble_box == (20, 20, 80, 80)


def test_japanese_order_is_top_band_then_right_to_left():
    dets = [(TB, 0.9, (0, 0, 10, 10)), (TB, 0.9, (90, 0, 100, 10)), (TB, 0.9, (50, 80, 60, 90))]
    got = select_text_regions(dets, height=100, rtl=True)
    assert [r.box[0] for r in got] == [90, 0, 50]


def test_overlap_and_glyph_mask_helpers():
    assert overlap_of_smaller((0, 0, 10, 10), (0, 0, 100, 100)) == 1.0
    g = GlyphMask(2, 3, np.ones((2, 2), bool))
    full = g.full((10, 10))
    assert full.sum() == 4 and full[3, 2] and full[4, 3]


JA_FONT = Path("/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc")


def synthetic_page(text: str, size=(900, 1200)) -> np.ndarray:
    """흰 말풍선 하나에 세로쓰기 일본어를 넣은 합성 페이지."""
    im = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, size[0], size[1]], fill=(235, 235, 235))
    d.ellipse([250, 200, 650, 800], fill="white", outline="black", width=5)
    f = ImageFont.truetype(str(JA_FONT), 52)
    for i, ch in enumerate(text):
        d.text((450, 300 + i * 60), ch, font=f, fill="black", anchor="mt")
    return np.array(im)


@pytest.mark.models
@pytest.mark.skipif(not JA_FONT.exists(), reason="needs a Japanese system font")
def test_finds_and_reads_synthetic_bubble():
    from kotonoha.vision import Vision

    regions = Vision("ja").find_text(synthetic_page("こんにちは"))
    assert len(regions) == 1
    r = regions[0]
    assert r.kind_hint == "bubble_text" and r.bubble_box is not None
    assert "こんにちは" in r.ocr_text
    assert r.glyph is not None and r.glyph.mask.sum() > 500
