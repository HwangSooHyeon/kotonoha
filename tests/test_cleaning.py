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


def test_glyph_pieces_outside_the_text_box_are_not_erased():
    # 분할 모델이 상자 밖의 말풍선 외곽선 조각까지 글자로 잡아도 외곽선은 지우지 않는다
    img = np.full((200, 200, 3), 255, np.uint8)
    img[40:60, 80:120] = 0  # 글자
    img[150:154, 60:140] = 0  # 외곽선
    seg = np.zeros((200, 200), bool)
    seg[40:60, 80:120] = True
    seg[150:154, 60:140] = True
    res = clean(img, [RegionToClean((75, 35, 125, 65), GlyphMask(0, 0, seg))], inpaint=lambda c, m: c)
    assert (res.image[40:60, 80:120] == 255).all()
    assert (res.image[150:154, 60:140] == 0).all()


def test_thin_strokes_the_segmenter_missed_are_erased_on_a_flat_background():
    # 설명 칸의 "7月――": 분할이 가는 줄표를 놓쳐도 상자 안 잉크면 지운다. 상자를 스치는 외곽선은 남긴다.
    img = np.full((300, 200, 3), 255, np.uint8)
    img[40:70, 80:120] = 0  # 글자 (분할이 잡음)
    img[80:200, 99:101] = 30  # 가는 줄표 (분할이 놓침)
    img[20:280, 128:131] = 0  # 상자 오른쪽 끝을 스치고 위아래로 길게 이어지는 외곽선
    seg = np.zeros((300, 200), bool)
    seg[40:70, 80:120] = True
    res = clean(img, [RegionToClean((75, 35, 130, 205), GlyphMask(0, 0, seg))], inpaint=lambda c, m: c)
    assert (res.image[80:200, 99:101] == 255).all()
    assert (res.image[20:280, 128:131] == 0).all()


def _bubble_page():
    """회색 바탕에 검은 외곽선 타원 말풍선, 안에 속 빈 글자(테두리만)와 외곽선에 붙은 굵은 획."""
    import cv2

    img = np.full((300, 240, 3), 150, np.uint8)
    cv2.ellipse(img, (120, 150), (70, 120), 0, 0, 360, (255, 255, 255), -1)
    cv2.ellipse(img, (120, 150), (70, 120), 0, 0, 360, (0, 0, 0), 3)
    cv2.rectangle(img, (95, 100), (145, 200), (0, 0, 0), 3)  # 속 빈 글자
    img[110:190, 105:135] = 200  # 글자 속 스크린톤
    cv2.line(img, (52, 70), (120, 70), (0, 0, 0), 9)  # 외곽선에 붙은 굵은 획
    return img


def test_bubble_erase_clears_hollow_letters_and_strokes_touching_the_outline():
    img = _bubble_page()
    res = clean(img, [RegionToClean((60, 60, 180, 210), None, (50, 30, 190, 270))], inpaint=lambda c, m: c)
    out = res.image
    assert (out[100:201, 95:146] > 240).all()  # 글자와 그 속까지
    assert (out[66:75, 70:115] > 240).all()  # 외곽선에 붙은 굵은 획
    assert out[150, 50:53].min() < 60 and out[150, 187:190].min() < 60  # 외곽선은 남는다
    assert (out[5:20, 5:20] == 150).all()  # 바깥은 그대로


def test_bubble_erase_keeps_art_just_outside_the_bubble():
    img = _bubble_page()
    img[275:282, 20:220] = 0  # 말풍선 바로 아래 그림
    img[150, 5:45] = 0  # 말풍선 옆 가는 선
    res = clean(img, [RegionToClean((60, 60, 180, 210), None, (50, 30, 190, 270))], inpaint=lambda c, m: c)
    assert (res.image[276:281, 25:215] < 60).all()
    assert (res.image[150, 5:45] < 60).all()


def test_sfx_in_a_bubble_is_replaced():
    from kotonoha.pipeline import in_bubble, treatment_of

    assert in_bubble((60, 60, 100, 100), (50, 50, 120, 120))
    assert not in_bubble((40, 60, 100, 100), (50, 50, 120, 120))  # 1/3 이상 밖
    assert not in_bubble((60, 60, 100, 100), None)
    from kotonoha.ai import RegionResult

    sfx = RegionResult(1, True, 1, "sfx", "shout", "", "", "", "プルルル", "따르르릉", "")
    assert treatment_of(sfx, "ko", bubble=True) == "replace"
    assert treatment_of(sfx, "ko", bubble=False) == "annotate"
    assert treatment_of(sfx, "ko", "ignore", bubble=True) == "ignore"  # 사람이 고른 것이 먼저


def _inside(img):
    """_bubble_page 말풍선 안쪽을 잡은 것처럼 돌려주는 가짜 모델 (외곽선 안쪽 가장자리 포함)."""
    import cv2

    def segment(crop, boxes, point):
        assert crop.shape[:2] == img.shape[:2]  # 넓혀 자른 곳이 페이지 전체 (원점 0, 0)
        m = np.zeros(crop.shape[:2], np.uint8)
        cv2.ellipse(m, (120, 150), (71, 121), 0, 0, 360, 1, -1)
        return [m > 0, m > 0]

    return segment


def test_bubble_fill_paints_the_whole_bubble_and_keeps_the_outline():
    from kotonoha.cleaning import bubble_fill

    img = _bubble_page()
    bubble = (50, 30, 190, 270)
    seen = []

    def segment(crop, boxes, point):
        seen.append((crop.shape, boxes, point))
        return _inside(img)(crop, boxes, point)

    e = bubble_fill(img, (60, 60, 180, 210), bubble, segment)
    assert e is not None and e.spill is None and e.bg == (255, 255, 255)
    (shape, boxes, point), = seen
    assert shape[:2] == (300, 240)  # 말풍선 상자를 넓혀 잘랐다 (페이지 끝에서 멈춤)
    assert len(boxes) == 2 and point == (120, 135)
    res = clean(img, [RegionToClean((60, 60, 180, 210), None, bubble)], inpaint=lambda c, m: c, segment=segment)
    out = res.image
    assert (out[100:201, 95:146] == 255).all()  # 속 빈 글자와 그 속 스크린톤
    assert (out[66:75, 76:115] == 255).all()  # 외곽선에 붙은 굵은 획 (외곽선 바로 옆 몇 픽셀은 외곽선으로 남는다)
    assert out[150, 49:53].min() < 60 and out[150, 187:191].min() < 60  # 외곽선은 남는다
    changed = (out != img).any(axis=2)
    assert not (changed & ~res.changed_mask()).any()  # 마스크 밖은 그대로


@pytest.mark.parametrize("answer", ["none", "leak", "miss"])
def test_bubble_fill_falls_back_to_rules_when_the_model_is_missing_or_wrong(answer):
    from kotonoha.cleaning import bubble_fill

    img = _bubble_page()

    def segment(crop, boxes, point):
        if answer == "none":  # 모델 파일이 없다
            return None
        m = np.zeros(crop.shape[:2], bool)
        if answer == "leak":  # 말풍선 상자를 크게 넘었다
            m[:, :] = True
        else:  # 글자를 덮지 않는 작은 조각
            m[5:20, 5:20] = True
        return [m, m]

    assert bubble_fill(img, (60, 60, 180, 210), (50, 30, 190, 270), segment) is None
    res = clean(img, [RegionToClean((60, 60, 180, 210), None, (50, 30, 190, 270))], inpaint=lambda c, m: c,
                segment=segment)
    assert (res.image[100:201, 95:146] > 240).all()  # 규칙으로 지웠다
    assert (res.image[5:20, 5:20] == 150).all()


@pytest.mark.models
def test_sam_finds_the_bubble():
    from kotonoha.cleaning import bubble_fill, lazy_sam

    img = _bubble_page()
    e = bubble_fill(img, (60, 60, 180, 210), (50, 30, 190, 270), lazy_sam())
    assert e is not None
    full = e.fill.full(img.shape[:2])
    assert full[100:201, 95:146].all() and not full[5:20, 5:20].any()
