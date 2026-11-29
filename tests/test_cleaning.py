"""지우기 불변 조건: 마스크 바깥 픽셀은 바뀌지 않는다. 메우는 방법(단색/LaMa)과 잉크·테두리 추정."""

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from kotonoha.cleaning import RegionToClean, clean
from kotonoha.vision import GlyphMask

FONT = ImageFont.load_default(44)


def page(bg="texture", bubble=(255, 255, 255), ink=(0, 0, 0), stroke=None, outline=True):
    """말풍선 하나에 글자 한 줄. 반환: (이미지, 글자 상자, 정확한 글자 픽셀 마스크)."""
    w, h = 420, 300
    rng = np.random.default_rng(0)
    if bg == "texture":
        base = rng.integers(60, 200, (h, w, 3), dtype=np.uint8)
    else:
        base = np.full((h, w, 3), 200, np.uint8)
    im = Image.fromarray(base)
    d = ImageDraw.Draw(im)
    d.ellipse([40, 40, 380, 260], fill=bubble, outline=(0, 0, 0) if outline else None, width=4)
    text_mask = Image.new("L", (w, h), 0)
    md = ImageDraw.Draw(text_mask)
    sw = 4 if stroke else 0
    for target, fill in ((d, ink), (md, 255)):
        target.text((210, 150), "Hi there", font=FONT, anchor="mm", fill=fill,
                    stroke_width=sw, stroke_fill=stroke if target is d else 255)
    glyph = np.array(text_mask) > 0
    ys, xs = np.nonzero(glyph)
    box = (float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1))
    return np.array(im), box, glyph


def as_region(box, glyph, with_seg=True):
    if not with_seg:
        return RegionToClean(box)
    x0, y0 = int(box[0]) - 10, int(box[1]) - 10
    return RegionToClean(box, GlyphMask(x0, y0, glyph[y0 : int(box[3]) + 10, x0 : int(box[2]) + 10]))


def noisy_inpaint(crop, mask):
    return np.random.default_rng(1).integers(0, 255, crop.shape, dtype=np.uint8)


@pytest.mark.parametrize("bubble", [(255, 255, 255), (230, 80, 80)])
@pytest.mark.parametrize("with_seg", [True, False])
def test_pixels_outside_mask_never_change(bubble, with_seg):
    img, box, glyph = page(bubble=bubble)
    original = img.copy()
    res = clean(img, [as_region(box, glyph, with_seg)], inpaint=noisy_inpaint)
    changed = (res.image != original).any(axis=2)
    assert changed.any()
    assert not (changed & ~res.changed_mask()).any()
    assert (img == original).all()  # 입력은 그대로


def test_white_bubble_is_filled_with_flat_color_even_next_to_outline():
    img, box, glyph = page(bubble=(255, 255, 255))
    called = []
    res = clean(img, [as_region(box, glyph)], inpaint=lambda c, m: called.append(1) or c)
    assert res.regions[0].method == "fill" and not called
    x0, y0, x1, y1 = (int(v) for v in box)
    assert res.image[y0:y1, x0:x1].min() >= 250  # 글자가 사라지고 흰색만 남음


def test_text_over_artwork_uses_inpainting():
    img, box, glyph = page(bubble=(255, 255, 255))
    x0, y0, x1, y1 = (int(v) for v in box)
    img[y0 - 12 : y1 + 12, x0 - 12 : x1 + 12] = np.random.default_rng(2).integers(0, 255, (y1 - y0 + 24, x1 - x0 + 24, 3))
    res = clean(img, [as_region(box, glyph)], inpaint=noisy_inpaint)
    assert res.regions[0].method == "lama"


def test_ink_and_stroke_follow_the_original_lettering():
    img, box, glyph = page(bubble=(220, 60, 60), ink=(0, 0, 0), stroke=(255, 255, 255), outline=False)
    r = clean(img, [as_region(box, glyph)], inpaint=noisy_inpaint).regions[0]
    assert max(r.ink) < 60
    assert r.stroke is not None and min(r.stroke) > 200


@pytest.mark.models
def test_lama_keeps_outside_pixels():
    img, box, glyph = page(bubble=(230, 80, 80))
    x0, y0, x1, y1 = (int(v) for v in box)
    img[y0 - 12 : y1 + 12, x0 - 12 : x1 + 12] = np.random.default_rng(2).integers(0, 255, (y1 - y0 + 24, x1 - x0 + 24, 3))
    img[glyph] = 0  # 그림 위의 검은 글자
    original = img.copy()
    res = clean(img, [as_region(box, glyph)])
    changed = (res.image != original).any(axis=2)
    assert res.regions[0].method == "lama" and not (changed & ~res.changed_mask()).any()
