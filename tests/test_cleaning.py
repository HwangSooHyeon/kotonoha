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


def test_bubble_with_only_marks_is_sized_by_the_height_of_the_marks():
    # 「！！」: 획 굵기로 재면 세로획이 가늘어 원문보다 훨씬 작게 나온다 (ブラよろ 44쪽 9.5px). 기호 높이로 잰다
    import numpy as np

    from kotonoha.pipeline import MARK_HEIGHT, marks_size, source_target
    from kotonoha.vision import DetectedRegion, GlyphMask

    side = np.zeros((40, 30), bool)  # 높이 36의 「!」 둘이 옆으로 (세로쓰기의 가로 묶음)
    for x in (4, 20):
        side[2:28, x:x + 5] = True
        side[32:38, x:x + 5] = True
    det = DetectedRegion((0, 0, 30, 40), "bubble_text", 0.9, None, "！！", GlyphMask(0, 0, side))
    assert source_target(det, (2000, 1400, 3), 12) == round(36 / MARK_HEIGHT)
    stacked = np.zeros((80, 10), bool)  # 위아래로 쌓인 둘: 하나의 높이로
    stacked[2:38, 2:8] = stacked[42:78, 2:8] = True
    assert marks_size(stacked, "!!", True) == 38 / MARK_HEIGHT
    assert marks_size(side, "はい!!", True) is None and marks_size(side, "……", True) is None


def _ellipse(shape, center=(120, 150), axes=(71, 121)):
    import cv2

    m = np.zeros(shape[:2], np.uint8)
    cv2.ellipse(m, center, axes, 0, 0, 360, 1, -1)
    return m > 0


def _inside(img, hole=False):
    """_bubble_page 말풍선 안쪽을 잡은 것처럼 돌려주는 가짜 모델 (외곽선 포함). hole: 글자 자리를 빼고 잡는다."""

    def segment(crop, boxes, point):
        assert crop.shape[:2] == img.shape[:2]  # 넓혀 자른 곳이 페이지 전체 (원점 0, 0)
        m = _ellipse(crop.shape)
        if hole:
            m[98:203, 93:148] = False
        return [m, m.copy()]

    return segment


def test_bubble_fill_paints_the_whole_bubble_and_keeps_the_outline():
    from kotonoha.cleaning import bubble_fill

    img = _bubble_page()
    img[235:245, 110:130] = 100  # 글자 상자에서 먼 말풍선 안의 얼룩: 규칙으로는 지우지 않는다
    bubble = (50, 30, 190, 270)
    seen = []

    def segment(crop, boxes, point):
        seen.append((crop.shape, boxes, point))
        return _inside(img, hole=True)(crop, boxes, point)

    e = bubble_fill(img, (60, 60, 180, 210), bubble, segment)
    assert e is not None and e.spill is None and e.bg == (255, 255, 255)
    (shape, boxes, point), = seen
    assert shape[:2] == (300, 240)  # 말풍선 상자를 넓혀 잘랐다 (페이지 끝에서 멈춤)
    assert point == (120, 135)
    assert boxes[0] == bubble and boxes[1] == pytest.approx((50 - 16.8, 30 - 28.8, 190 + 16.8, 270 + 28.8))
    res = clean(img, [RegionToClean((60, 60, 180, 210), None, bubble)], inpaint=lambda c, m: c, segment=segment)
    assert len(seen) == 2  # clean()도 모델을 먼저 쓴다
    out = res.image
    assert (out[100:201, 95:146] == 255).all()  # 모델이 뺀 글자 자리(구멍)도: 속 빈 글자와 그 속 스크린톤
    assert (out[66:75, 76:115] == 255).all()  # 외곽선에 붙은 굵은 획 (외곽선 바로 옆 몇 픽셀은 외곽선으로 남는다)
    assert (out[235:245, 110:130] == 255).all()  # 말풍선 안은 통째로
    assert out[150, 49:53].min() < 60 and out[150, 187:191].min() < 60  # 외곽선은 남는다
    changed = (out != img).any(axis=2)
    assert not (changed & ~res.changed_mask()).any()  # 마스크 밖은 그대로


def test_bubble_fill_erases_strokes_by_the_edge_when_the_model_stops_inside_the_outline():
    img = _bubble_page()
    img[130:170, 178:182] = 0  # 외곽선 몇 픽셀 안쪽의 세로 획

    def segment(crop, boxes, point):
        m = _ellipse(crop.shape, axes=(66, 116))  # 외곽선 안쪽 2픽셀에서 멈춘 모양
        return [m, m.copy()]

    out = clean(img, [RegionToClean((60, 60, 180, 210), None, (50, 30, 190, 270))], inpaint=lambda c, m: c,
                segment=segment).image
    assert (out[130:170, 178:182] > 240).all()
    assert out[150, 187:191].min() < 60  # 외곽선은 남는다


def test_bubble_fill_adds_the_tip_the_detector_cut_off_but_not_the_art_beside_it():
    from kotonoha.cleaning import bubble_fill

    img = _bubble_page()
    img[45:51, 112:128] = 0  # 감지 상자가 잘라 먹은 말풍선 끝의 글자 획 (プ의 윗획)

    def segment(crop, boxes, point):
        full = _ellipse(crop.shape, axes=(68, 118))  # 외곽선 안쪽까지
        cut = full.copy()
        cut[:60] = False  # 감지 상자대로 잡으면 끝이 잘린다
        wide = full.copy()
        wide[140:160, 20:60] = True  # 넓힌 상자로는 말풍선 옆에 붙은 그림(회색 바탕)도 딸려 온다
        return [cut, wide]

    e = bubble_fill(img, (60, 62, 180, 210), (50, 60, 190, 270), segment)
    assert e is not None
    fill = e.fill.full(img.shape[:2])
    assert fill[45:51, 112:128].all()  # 바탕색인 끝은 더한다
    assert not fill[140:160, 20:45].any()  # 바탕색이 아닌 그림은 더하지 않는다


def test_bubble_fill_takes_the_bubble_color_even_when_text_covers_most_of_the_box():
    from kotonoha.cleaning import bubble_fill

    img = _bubble_page()
    img[60:210:5, 60:180] = 0
    img[61:210:5, 60:180] = 0
    img[62:210:5, 60:180] = 0  # 글자 상자의 60%가 잉크

    def segment(crop, boxes, point):
        m = _ellipse(crop.shape)
        return [m, m.copy()]

    e = bubble_fill(img, (60, 60, 180, 210), (50, 30, 190, 270), segment)
    assert e is not None and e.bg == (255, 255, 255)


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
        else:  # 말풍선 상자 안이지만 글자를 덮지 않는 조각
            m[35:58, 100:140] = True
        return [m, m]

    assert bubble_fill(img, (60, 60, 180, 210), (50, 30, 190, 270), segment) is None
    res = clean(img, [RegionToClean((60, 60, 180, 210), None, (50, 30, 190, 270))], inpaint=lambda c, m: c,
                segment=segment)
    assert (res.image[100:201, 95:146] > 240).all()  # 규칙으로 지웠다
    assert (res.image[5:20, 5:20] == 150).all()


def test_lazy_sam_waits_for_the_model_files(monkeypatch):
    from kotonoha import assets
    from kotonoha.cleaning import lazy_sam
    from kotonoha.vision import models

    class Fake:
        def __call__(self, crop, boxes, point):
            return ["mask"]

    have = [False]
    monkeypatch.setattr(assets, "missing", lambda files: [] if have[0] else list(files))
    monkeypatch.setattr(models, "BubbleSegmenter", Fake)
    seg = lazy_sam()
    crop = np.zeros((10, 10, 3), np.uint8)
    assert seg(crop, [(0, 0, 5, 5)], (2, 2)) is None  # 아직 없다: 규칙으로
    have[0] = True  # 나중에 받았다
    assert seg(crop, [(0, 0, 5, 5)], (2, 2)) == ["mask"]


def test_sam_inputs_scale_each_axis_and_normalize_rgb():
    from kotonoha.vision.models import BubbleSegmenter

    p = BubbleSegmenter.prompt((300, 600, 3), (60, 30, 300, 150), (150, 75))
    assert p["input_points"].shape == (1, 1, 1, 2) and p["input_boxes"].shape == (1, 1, 4)
    assert p["input_points"].ravel() == pytest.approx([150 * 1024 / 600, 75 * 1024 / 300])
    assert p["input_boxes"].ravel() == pytest.approx([60 * 1024 / 600, 30 * 1024 / 300, 300 * 1024 / 600, 512])
    assert p["input_labels"].tolist() == [[[1]]] and p["input_labels"].dtype == np.int64
    crop = np.zeros((300, 600, 3), np.uint8)
    crop[..., 0] = 255  # 빨강 (RGB)
    x = BubbleSegmenter.pixels(crop)
    assert x.shape == (1, 3, 1024, 1024) and x.dtype == np.float32
    assert x[0, :, 0, 0] == pytest.approx([(1 - 0.485) / 0.229, -0.456 / 0.224, -0.406 / 0.225], rel=1e-5)


@pytest.mark.sam
def test_sam_finds_the_bubble():
    from kotonoha.cleaning import bubble_fill, lazy_sam

    img = _bubble_page()
    e = bubble_fill(img, (60, 60, 180, 210), (50, 30, 190, 270), lazy_sam())
    assert e is not None
    full = e.fill.full(img.shape[:2])
    assert full[100:201, 95:146].all() and not full[5:20, 5:20].any()


def _box_over_art_with_missed_dots():
    """글자 상자 왼쪽이 말풍선 밖 그림(회색)에 걸쳤다. 분할 마스크는 세로 줄임표의 마지막 점 둘을 놓쳤다 (ブラよろ 44쪽)."""
    img = np.full((200, 200, 3), 255, np.uint8)
    img[:, :60] = 140  # 그림
    img[:, 60:63] = 0  # 말풍선 외곽선
    dots = [(100, 40 + 12 * k) for k in range(6)]
    for x, y in dots:
        img[y : y + 4, x : x + 4] = 0
    img[50:72, 108:128] = 150  # 말풍선 안 회색 무늬와 그 속의 점: 글자 곁이지만 둘레가 바탕이 아니라 남긴다
    img[58:62, 110:114] = 0
    img[112:115, 122:125] = 0  # 말풍선 안이지만 글자에서 먼 점: 글자의 일부가 아니다
    mask = np.zeros((200, 200), bool)
    for x, y in dots[:4]:
        mask[y : y + 4, x : x + 4] = True
    return img, RegionToClean((20, 30, 130, 120), GlyphMask(0, 0, mask)), dots


def test_dots_the_segmenter_missed_are_erased_even_when_the_box_overlaps_art():
    img, r, dots = _box_over_art_with_missed_dots()
    out = clean(img, [r], inpaint=lambda im, m: im).image
    for x, y in dots:
        assert out[y : y + 4, x : x + 4].min() > 200, (x, y)
    assert out[58:62, 110:114].max() < 60 and out[112:115, 122:125].max() < 60  # 무늬 속 점, 글자에서 먼 점
    assert (out[:, 60:63] < 60).all()  # 외곽선


def test_source_left_just_outside_the_box_is_wiped_but_thin_outline_pieces_stay():
    # 감지 상자가 줄임표 끝을 잘라 먹었다: 상자 바로 밑의 점 둘은 분할도 상자 안 잉크 규칙도 못 본다
    import cv2

    img = np.full((240, 200, 3), 255, np.uint8)
    img[40:100, 90:110] = 0  # 글자 (분할이 잡음)
    dots = [(97, 106), (97, 116)]
    for x, y in dots:
        img[y : y + 5, x : x + 5] = 0
    cv2.ellipse(img, (100, 70), (40, 60), 0, 20, 70, (0, 0, 0), 2)  # 말풍선 외곽선 조각: 가늘고 휘었다
    seg = np.zeros((240, 200), bool)
    seg[40:100, 90:110] = True
    res = clean(img, [RegionToClean((88, 38, 112, 102), GlyphMask(0, 0, seg))], inpaint=lambda c, m: c)
    out = res.image
    for x, y in dots:
        assert out[y : y + 5, x : x + 5].min() > 200, (x, y)
    arc = np.zeros((240, 200), np.uint8)
    cv2.ellipse(arc, (100, 70), (40, 60), 0, 20, 70, 1, 2)
    assert (out[arc > 0] < 128).mean() > 0.9  # 외곽선 조각은 남는다
    changed = res.changed_mask()
    assert all(changed[y + 2, x + 2] for x, y in dots)  # 바꾼 픽셀에 들어간다 (다시 그릴 때 조각에 담긴다)


def test_residue_keeps_outline_like_pieces_and_marks_on_patterned_ground():
    import cv2

    from kotonoha.cleaning import residue

    img = np.full((240, 240, 3), 255, np.uint8)
    erased = np.zeros((240, 240), bool)
    erased[60:140, 100:120] = True  # 지운 곳 (이미 흰색)
    cv2.ellipse(img, (110, 100), (24, 50), 0, 180, 270, (0, 0, 0), 4)  # 굵어도 휜 외곽선 조각: 제 상자를 못 채운다
    img[60:90, 128:134] = 0  # 굵어도 길쭉한 선 (6×30): 앞서 지우며 끊긴 칸 테두리 조각
    img[48:54, 121:123] = 0  # 짧고 가는 획 (2×6): 덩어리지지만 가늘다
    img[110:140, 126:146] = 150  # 회색 무늬 속의 점: 둘레가 바탕이 아니다
    img[120:126, 128:134] = 0
    assert residue(img, (100, 60, 120, 140), GlyphMask(0, 0, erased), (0, 0, 0)) is None
    img[142:148, 106:112] = 0  # 지운 곳 바로 밑의 점은 남은 원문
    left = residue(img, (100, 60, 120, 140), GlyphMask(0, 0, erased), (0, 0, 0))
    assert left is not None and left[142:148, 106:112].all() and not left[:140].any()


def test_residue_is_also_wiped_after_a_whole_bubble_erase(monkeypatch):
    from kotonoha import cleaning

    seen = []
    real = cleaning.residue
    monkeypatch.setattr(cleaning, "residue", lambda *a: seen.append(a[1]) or real(*a))
    img = _bubble_page()
    clean(img, [RegionToClean((60, 60, 180, 210), None, (50, 30, 190, 270))], inpaint=lambda c, m: c)
    assert seen == [(60, 60, 180, 210)]


def _line_with_a_kept_neighbour():
    """흰 바탕에 지울 세로줄 하나와 그 왼쪽 10px 옆에 둘 줄 하나 (원문을 두는 줄: 번역 못 함, 이미 도착 언어 등)."""
    img = np.full((240, 300, 3), 255, np.uint8)
    seg = np.zeros((240, 300), bool)
    for y in range(40, 180, 18):
        img[y : y + 13, 220:244] = 0  # 지울 줄 (굵은 획 덩어리)
        seg[y : y + 13, 220:244] = True
        img[y : y + 13, 199:210] = 0  # 둘 줄 (11×13 덩어리, 지울 줄에서 10px)
    keep = np.zeros((240, 300), bool)
    keep[40:180, 199:210] = True
    return img, RegionToClean((220, 40, 244, 175), GlyphMask(0, 0, seg)), keep


def test_residue_wipe_leaves_text_of_regions_that_are_not_replaced():
    img, line, kept = _line_with_a_kept_neighbour()
    ink = kept & (img.max(axis=2) < 60)

    def left(out):
        return (out.image.max(axis=2) < 60)[ink].sum()

    assert left(clean(img, [line], inpaint=lambda c, m: c)) == 0  # 지키지 않으면 남은 원문으로 보고 지운다
    out = clean(img, [line], inpaint=lambda c, m: c, protect=[RegionToClean((199, 40, 210, 175), GlyphMask(0, 0, ink))])
    assert left(out) == ink.sum()  # 둘 줄은 그대로
    assert (out.image[40:180, 220:244] > 200).all()  # 지울 줄은 지운다
    # 마스크 없이 상자만 있어도 지킨다
    assert left(clean(img, [line], inpaint=lambda c, m: c, protect=[RegionToClean((199, 40, 210, 175))])) == ink.sum()


def test_protected_text_overlapping_the_replaced_glyph_does_not_save_the_glyph():
    # 겹친 감지(같은 글자를 두 번 잡음)로 지키는 상자가 지울 글자를 덮어도, 지울 글자는 지운다
    import cv2

    img = _bubble_page()
    glyph = np.zeros(img.shape[:2], np.uint8)
    cv2.rectangle(glyph, (95, 100), (145, 200), 1, 3)
    sfx = RegionToClean((60, 60, 180, 210), GlyphMask(0, 0, glyph > 0), (50, 30, 190, 270))
    out = clean(img, [sfx], inpaint=lambda c, m: c, protect=[RegionToClean((90, 95, 150, 205))]).image
    assert (out[glyph > 0] > 240).all()


def test_whole_bubble_erase_leaves_text_of_regions_that_are_not_replaced():
    img = _bubble_page()
    img[215:225, 100:140] = 0  # 말풍선 안, 효과음 상자 밖의 다른 글자 (바꾸지 않는 영역)
    sfx = RegionToClean((60, 60, 180, 210), None, (50, 30, 190, 270))

    def left(out):
        return (out[215:225, 100:140].max(axis=2) < 60).sum()

    assert left(clean(img, [sfx], inpaint=lambda c, m: c).image) < 400  # 지키지 않으면 말풍선과 함께 지워진다
    out = clean(img, [sfx], inpaint=lambda c, m: c, protect=[RegionToClean((100, 215, 140, 225))]).image
    assert left(out) == 400
    assert (out[100:201, 95:146] > 240).all()  # 효과음은 그대로 지운다



def test_residue_wipe_leaves_what_the_keep_brush_covers():
    from kotonoha.cleaning import KEEP, Brush

    img, line, kept = _line_with_a_kept_neighbour()
    ink = kept & (img.max(axis=2) < 60)
    brush = Brush(195, 36, np.where(np.ones((150, 20), bool), KEEP, 0).astype(np.uint8))
    out = clean(img, [line], inpaint=lambda c, m: c, brush=brush).image
    assert (out.max(axis=2) < 60)[ink].sum() == ink.sum()


def test_question_marks_are_sized_like_exclamation_marks():
    from kotonoha.pipeline import marks_size

    stacked = np.zeros((80, 10), bool)
    stacked[2:38, 2:8] = stacked[42:78, 2:8] = True
    assert marks_size(stacked, "??", True) == marks_size(stacked, "？！", True) == marks_size(stacked, "!!", True)
