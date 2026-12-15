"""말풍선 밖 글자 (QA 2026-12-14, 1·3·6쪽): 배경 위 내레이션이 페이지·칸 밖으로 나가고, 바탕에 묻히고, 간판 번역이 너무 작았다."""

import numpy as np
import pytest

from kotonoha import pipeline as P
from kotonoha.typesetting import default_sizes


def two_panels(w=1400, h=1980):
    """흰 페이지에 칸 둘: 위 칸(테두리 안쪽 40..1360 × 40..800)과 아래 칸. 위 칸은 회색 그림."""
    im = np.full((h, w, 3), 255, np.uint8)
    im[40:800, 40:1360] = 160
    for y0, y1 in ((40, 800), (840, 1940)):
        im[y0:y0 + 4, 40:1360] = 0
        im[y1 - 4:y1, 40:1360] = 0
        im[y0:y1, 40:44] = 0
        im[y0:y1, 1356:1360] = 0
    return im


def inside(area, box):
    x0, y0, x1, y1 = box
    h, w = area.mask.shape
    return area.x >= x0 and area.y >= y0 and area.x + w <= x1 and area.y + h <= y1


def test_scene_is_the_panel_around_the_text():
    assert P.scene_bounds(two_panels(), (1137, 63, 1313, 733)) == (44, 44, 1356, 796)


def test_scene_is_the_page_when_the_panel_bleeds():
    im = np.full((1980, 1400, 3), 160, np.uint8)
    assert P.scene_bounds(im, (1137, 63, 1313, 733)) == (0, 0, 1400, 1980)


def test_vertical_narration_by_the_edge_lies_down_inside_its_panel():
    # 3쪽 오른쪽 위 「永禄大学医学部卒業から3ヵ月――」: 상자 176×670, 칸 오른쪽 끝에 붙어 있다
    im = two_panels()
    box = (1137.0, 63.0, 1313.0, 733.0)
    a = P.free_area(box, im, margin=12)
    w = a.mask.shape[1]
    assert inside(a, (56, 56, 1344, 784))  # 칸 안 (여백 12)
    assert w >= 670 * P.FREE_WIDTH - 1  # 가로로 눕혀 넉넉한 폭
    assert a.y == 63  # 원문 첫 글자 높이에서 시작한다


def test_free_text_does_not_spread_into_the_next_bubble():
    im = two_panels()
    box = (600.0, 100.0, 680.0, 600.0)
    bubble = (300.0, 150.0, 520.0, 500.0)  # 왼쪽 옆 말풍선
    a = P.free_area(box, im, [bubble], margin=12)
    assert a.x >= 520 + 12


def test_free_narration_gets_a_contrasting_outline_and_signs_get_readable_notes(monkeypatch):
    assert P.contrast((0, 0, 0)) == (255, 255, 255)
    assert P.contrast((250, 250, 250)) == (0, 0, 0)
    max_size, min_size = default_sizes((1980, 1400))
    assert P.note_size((1980, 1400)) >= max_size * 0.7 > min_size * 1.6  # 예전 최대(최소 × 1.6 = 20px)는 안 보였다


@pytest.mark.fonts
def test_render_puts_free_narration_in_the_panel_with_an_outline(tmp_path, monkeypatch):
    from PIL import Image

    from kotonoha.ai import PageInput, RegionInput, RegionResult, Translator
    from kotonoha.canvas import Canvas
    from kotonoha.importing import read_bundle
    from kotonoha.typesetting import FontBook
    from kotonoha.vision import DetectedRegion, GlyphMask

    from .fakes import FakeProvider, no_inpaint, region

    im = two_panels()
    box = (1137, 63, 1313, 733)
    glyph = np.zeros((box[3] - box[1], box[2] - box[0]), bool)
    for i in range(10):  # 세로 한 열의 글자들
        y = 10 + i * 64
        im[box[1] + y:box[1] + y + 44, 1200:1250] = 20
        glyph[y:y + 44, 63:113] = True
    root = tmp_path / "vol"
    root.mkdir()
    Image.fromarray(im).save(root / "1.png")
    canvas = Canvas(read_bundle(root).images[0])
    img = canvas.image()
    det = DetectedRegion(tuple(map(float, box)), "free_text", 0.9, None, "永禄大学医学部卒業から３ヵ月――",
                         GlyphMask(box[0], box[1], glyph))
    page = PageInput(1, img, [RegionInput(1, det.box, "free_text", det.ocr_text, 0)])
    res = RegionResult(**region(1, kind="narration", translation="에이로쿠 대학 의학부를 졸업한 지 3개월――",
                                source_text=det.ocr_text))
    seen = []
    real = P.typeset
    monkeypatch.setattr(P, "typeset", lambda image, pls, *a, **k: (seen.extend(pls), real(image, pls, *a, **k))[1])
    _, reports = P.render_page(canvas, img, [det], page, {1: res}, "ko", FontBook.korean,
                               Translator(FakeProvider(), "ja", "ko"), no_inpaint)
    pl = next(p for p in seen if p.region_id == 1)
    assert pl.stroke == (255, 255, 255) and pl.stroke_ratio == P.FREE_STROKE
    x0, y0, x1, y1 = reports[0].text_bbox
    assert 44 <= x0 and x1 <= 1356 and 44 <= y0 and y1 <= 796  # 페이지·칸 밖으로 나가지 않는다
