"""식자: 단어 중간에서 줄을 바꾸지 않는다. 금칙, 외톨이 줄, 페이지 단위 크기, 넘침, 글꼴 대체."""

import numpy as np
import pytest
from PIL import Image

from kotonoha.typesetting import (
    NO_LINE_START,
    ORPHAN_SHRINK,
    FontBook,
    Placement,
    anchor_ellipse,
    as_area,
    bubble_area,
    fit,
    layout,
    source_size,
    tokens,
    typeset,
)

pytestmark = pytest.mark.fonts

SENTENCES = [
    "응, 오늘은 일찍 들어가고 싶은데",
    "그 가게 아줌마가 자꾸 말을 걸어서 좀 귀찮단 말이야",
    "마유도 스마트폰 보고 있잖아",
    "에~ 진짜? 그런 거 처음 들었어!",
    "아…… 그렇구나",
    "내일은 세탁소에 옷 찾으러 가 줘",
    "데",
]
ELLIPSES = [(300, 300, 90, 200), (300, 300, 160, 120), (300, 300, 220, 260), (300, 300, 70, 300)]


@pytest.fixture(scope="module")
def book():
    return FontBook.korean()


@pytest.mark.parametrize("text", SENTENCES)
@pytest.mark.parametrize("ell", ELLIPSES)
def test_lines_break_only_between_words_and_fit_the_bubble(book, text, ell):
    chain = book.chain("dialogue")
    lay = fit(text, chain, ell, 60, 14)
    if lay is None:
        return
    assert " ".join(lay.lines).split() == text.split()  # 어절이 그대로, 순서대로
    for i, line in enumerate(lay.lines):
        assert line[0] not in NO_LINE_START or i == 0
        y0, y1 = lay.top + i * lay.line_height, lay.top + (i + 1) * lay.line_height
        lo, hi = as_area(ell).hspan(y0, y1)
        assert chain.length(line, lay.size) <= hi - lo + 1e-6


def test_punctuation_only_words_stick_to_the_previous_word():
    assert tokens("정말 … 그래?") == ["정말 …", "그래?"]


@pytest.mark.parametrize("text", SENTENCES[:6])
@pytest.mark.parametrize("ell", ELLIPSES)
def test_orphan_lines_are_avoided_when_a_slightly_smaller_size_works(book, text, ell):
    chain = book.chain("dialogue")
    lay = fit(text, chain, ell, 60, 14)
    if lay is None or not lay.has_orphan():
        return
    words = tokens(text)
    for size in range(lay.size, int(lay.size * ORPHAN_SHRINK) - 1, -1):
        alt = layout(words, chain, size, ell)
        assert alt is None or alt.has_orphan()


def test_one_font_size_per_page_except_small_bubbles(book):
    img = np.full((1200, 1200, 3), 255, np.uint8)
    places = [
        Placement(1, SENTENCES[0], (300, 300, 200, 160)),
        Placement(2, SENTENCES[2], (800, 300, 200, 160)),
        Placement(3, SENTENCES[1], (300, 900, 60, 60)),  # 작은 말풍선에 긴 대사
    ]
    res = typeset(img, places, book, sizes=(60, 10))
    size = {p.region_id: p.size for p in res.placed}
    assert size[1] == size[2] > size[3]


def test_overflow_is_reported_then_forced_with_stroke(book):
    img = np.full((600, 600, 3), 255, np.uint8)
    p = Placement(7, SENTENCES[1] * 3, (300, 300, 40, 30))
    res = typeset(img, [p], book, sizes=(40, 20))
    assert res.overflow == [7] and not res.placed and (res.image == img).all()
    forced = typeset(img, [p], book, sizes=(40, 20), force=True)
    assert forced.placed[0].overflow


def test_drawing_stays_inside_reported_bbox(book):
    img = np.full((800, 800, 3), 200, np.uint8)
    res = typeset(img, [Placement(1, SENTENCES[3], (400, 400, 200, 150), ink=(10, 10, 10), stroke=(255, 255, 255))],
                  book, sizes=(50, 12))
    x0, y0, x1, y1 = res.placed[0].bbox
    changed = (res.image != img).any(axis=2)
    inside = np.zeros_like(changed)
    inside[y0:y1, x0:x1] = True
    assert changed.any() and not (changed & ~inside).any()


def test_missing_glyphs_fall_back_to_another_font(book):
    chain = book.chain("dialogue")
    if len(chain.faces) < 2 or not any(f.covers("─") for f in chain.faces):
        pytest.skip("no fallback font with box-drawing characters on this system")
    assert not chain.faces[0].covers("─")  # Pretendard에는 없다 (0단계 4-1)
    assert chain.face_for("─") != chain.faces[0] and chain.face_for("가") == chain.faces[0]


def test_anchor_uses_text_center_and_nearest_bubble_edge():
    # 글자가 가운데 근처면 타원이 말풍선 안에 들어간다
    cx, cy, rx, ry = anchor_ellipse((180, 150, 220, 250), (100, 50, 300, 350))
    assert (cx, cy) == (200, 200) and cx - rx >= 100 and cy - ry >= 50
    # 한쪽으로 치우치면 가까운 쪽 거리를 쓰되, 말풍선 반지름의 70%보다 작아지지는 않는다
    _, _, rx, _ = anchor_ellipse((140, 150, 160, 250), (100, 50, 300, 350))
    assert rx == pytest.approx(0.7 * 100 * 0.86)


# ---------- 사람이 고친 배치 (M5) ----------
def test_line_breaks_written_by_hand_are_kept(book):
    img = np.full((800, 600, 3), 255, np.uint8)
    text = "오늘은 일찍\n들어가고 싶은데"
    res = typeset(img, [Placement(1, text, (300, 300, 220, 160))], book)
    (p,) = res.placed
    assert p.lines == ["오늘은 일찍", "들어가고 싶은데"] and not p.overflow
    lay = fit("한 줄로 써도\n\n 빈 줄은   빼고", book.chain("dialogue"), (300, 300, 220, 160), 60, 10)
    assert lay.lines == ["한 줄로 써도", "빈 줄은 빼고"]


def test_fixed_size_is_drawn_as_is_and_left_out_of_the_page_size(book):
    img = np.full((800, 600, 3), 255, np.uint8)
    ell = (300, 300, 220, 200)
    auto = [Placement(i, "응", ell) for i in (1, 2)]
    res = typeset(img, [*auto, Placement(3, "응", ell, size=20, page_size=False)], book, (60, 10))
    sizes = {p.region_id: p.size for p in res.placed}
    assert sizes[3] == 20 and sizes[1] == sizes[2] == 60  # 사람이 정한 작은 크기가 다른 대사를 끌어내리지 않는다
    # 지난번 크기로 그대로 그리는 대사(page_size=True)는 새 대사의 크기 기준에 들어간다
    res = typeset(img, [Placement(1, "응", ell, size=30), Placement(2, "응", ell)], book, (60, 10))
    assert {p.region_id: p.size for p in res.placed} == {1: 30, 2: 45}


# ---------- 말풍선 안쪽 모양, 원문 크기 ----------
def _bubble_page(text_box_offset: int = 0):
    """흰 타원 말풍선 + 아래로 뻗은 꼬리 (지운 뒤처럼 글자는 없다)."""
    from PIL import ImageDraw as D

    im = Image.new("RGB", (600, 600), (120, 120, 120))
    d = D.Draw(im)
    d.ellipse((100, 100, 500, 400), fill="white", outline="black", width=4)
    d.polygon([(280, 390), (320, 390), (300, 520)], fill="white")
    return np.array(im)


def test_bubble_area_is_the_white_interior_with_padding_and_centered():
    img = _bubble_page()
    # 원문 글자 자리가 오른쪽으로 치우쳐 있어도 기준점은 말풍선 가운데
    a = bubble_area(img, (330, 200, 420, 300), (96, 96, 504, 524))
    assert a is not None
    assert abs(a.cx - 300) < 6 and abs(a.cy - 250) < 8
    lo, hi = a.hext()
    assert 100 + 10 < lo and hi < 500 - 10  # 외곽선 안쪽으로 여백
    assert a.vext()[1] < 400  # 꼬리로 내려가지 않는다


def test_bubble_area_gives_up_when_the_outline_is_open():
    img = np.full((300, 300, 3), 255, np.uint8)  # 외곽선이 없는 흰 바탕
    assert bubble_area(img, (120, 120, 180, 180), (100, 100, 200, 200)) is None


def test_text_in_a_bubble_area_stays_inside_and_centered(book):
    img = _bubble_page()
    a = bubble_area(img, (330, 200, 420, 300), (96, 96, 504, 524))
    res = typeset(img, [Placement(1, SENTENCES[1], (375, 250, 45, 50), shape=a)], book, (60, 10))
    (p,) = res.placed
    x0, y0, x1, y1 = p.bbox
    assert not p.overflow and abs((x0 + x1) / 2 - 300) < 15 and abs((y0 + y1) / 2 - 250) < 15
    inside = np.zeros(img.shape[:2], bool)
    inside[a.y : a.y + a.mask.shape[0], a.x : a.x + a.mask.shape[1]] = a.mask
    drawn = (res.image != img).any(axis=2)
    assert (drawn & ~inside).sum() < drawn.sum() * 0.02  # 안티에일리어싱 정도만


def test_source_size_is_the_column_width_of_vertical_text():
    g = np.zeros((300, 200), bool)
    for x in (20, 80, 140):  # 40px 열 세 개, 사이 20px
        g[10:290, x : x + 40] = True
    g[10:290, 62:64] = True  # 열 사이에 걸친 얇은 줄 (두껍게 칠한 마스크)
    assert source_size(g, vertical=True) == pytest.approx(40, abs=1)
    assert source_size(np.zeros((10, 10), bool), vertical=True) is None


def test_regions_follow_their_source_size_with_a_page_floor(book):
    img = np.full((1200, 1200, 3), 255, np.uint8)
    places = [
        Placement(1, "응", (300, 300, 200, 160), target=30),
        Placement(2, "응", (800, 300, 200, 160), target=32),
        Placement(3, "젠장!!", (300, 800, 250, 200), target=90),  # 크게 외치는 대사
        Placement(4, "!!", (800, 800, 200, 160), target=8),  # 짧아서 가늘게 재진 원문
    ]
    size = {p.region_id: p.size for p in typeset(img, places, book, sizes=(40, 10)).placed}
    assert size[1] == 30 and size[2] == 32 and size[3] == 90
    assert size[4] >= 0.85 * 31 - 1


def test_sfx_is_written_over_the_original_in_its_direction():
    from types import SimpleNamespace

    from kotonoha.pipeline import RegionStyle, sfx_placement
    from kotonoha.vision import DetectedRegion

    tall = DetectedRegion((100, 100, 160, 400), "text_free", 1.0, None, "プルルル", None)
    p = sfx_placement(1, SimpleNamespace(translation="따르르릉"), tall, RegionStyle(), "ko", (1000, 1000), 9)
    assert p.vertical and p.ellipse[:2] == (130, 250) and p.target >= 42 and p.stroke == (255, 255, 255)
    wide = DetectedRegion((100, 100, 400, 160), "text_free", 1.0, None, "ドン", None)
    assert not sfx_placement(2, SimpleNamespace(translation="쾅"), wide, RegionStyle(), "ko", (1000, 1000), 9).vertical


def test_outline_surrounds_the_glyphs_on_every_side(book):
    # 테두리는 글자 모양을 넓혀 직접 그린다: 어느 글꼴이든 사방으로 고르게 (Pillow 테두리는 글꼴에 따라 한쪽으로 밀린다)
    img = np.full((200, 300, 3), 60, np.uint8)
    res = typeset(img, [Placement(1, "아", (150, 100, 80, 80), (0, 0, 0), (255, 255, 255), "sfx", 80, page_size=False,
                                  stroke_ratio=0.15)], book, (80, 10), force=True)
    ink = (res.image == 0).all(axis=2)
    white = (res.image == 255).all(axis=2)
    ys, xs = np.nonzero(ink)
    cy, cx = int(ys.mean()), int(xs.mean())
    assert white[cy, : xs.min()].any() and white[cy, xs.max() + 1 :].any()
    assert white[: ys.min(), cx].any() or white[: ys.min(), xs.min() : xs.max()].any()
    assert white[ys.max() + 1 :, xs.min() : xs.max()].any()



def _bar(w):
    g = np.full((60, 160), 255, np.uint8)
    g[20 : 20 + w, 20:140] = 0  # 길이 120
    m = np.zeros_like(g, bool)
    m[10:40, 10:150] = True
    return g, m


@pytest.mark.parametrize("w", [3, 5, 7])
def test_stroke_width_is_ink_over_skeleton_length(w):
    from kotonoha.typesetting import stroke_width

    g, m = _bar(w)
    assert stroke_width(g, m) == pytest.approx(w, rel=0.1)
    assert stroke_width(g, np.zeros_like(m)) is None


@pytest.mark.xfail(strict=True, reason="형태학적 뼈대가 짝수 두께에서 2픽셀이라 두께를 반으로 잰다 (알려진 문제)")
@pytest.mark.parametrize("w", [4, 6])
def test_stroke_width_of_even_strokes(w):
    from kotonoha.typesetting import stroke_width

    g, m = _bar(w)
    assert stroke_width(g, m) == pytest.approx(w, rel=0.1)


def test_measured_weight_picks_the_nearest_font_weight():
    from kotonoha import assets
    from kotonoha.typesetting import FontBook, FontChain, FontFace, face_stroke

    semi = FontChain([FontFace(assets.path(assets.PRETENDARD_SEMIBOLD))])
    extra = FontChain([FontFace(assets.path(assets.PRETENDARD_EXTRABOLD))])
    assert face_stroke(extra.faces[0]) > face_stroke(semi.faces[0]) * 1.2
    fb = FontBook({"dialogue": semi, "shout": extra, "sfx": extra}, weights={"dialogue": [semi, extra]})
    assert fb.chain("dialogue", 1.0) is semi
    assert fb.chain("dialogue", 2.0) is extra  # 원문 획이 굵으면 굵은 글꼴
    assert fb.chain("shout", 1.0) is semi  # 잰 굵기가 어조보다 먼저
    assert fb.chain("shout") is extra and fb.chain("sfx", 2.0) is extra  # 못 쟀거나 효과음이면 역할대로
