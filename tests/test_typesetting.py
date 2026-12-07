"""식자: 단어 중간에서 줄을 바꾸지 않는다. 금칙, 외톨이 줄, 페이지 단위 크기, 넘침, 글꼴 대체."""

import numpy as np
import pytest
from PIL import Image

from kotonoha.typesetting import (
    NO_LINE_START,
    ORPHAN_SHRINK,
    FontBook,
    FontChain,
    Placement,
    anchor_ellipse,
    as_area,
    at_size,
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


class _Shaped(FontChain):
    """줄을 한 번에 조판하면 어절 폭의 합보다 넓어지는 글꼴 (HarfBuzz가 있는 Pillow에서 실제로 생긴다, CI Linux)."""

    def squeezed(self, k: float) -> FontChain:
        return _Shaped(self.faces, k)

    def length(self, text: str, size: int) -> float:
        inner = sum(1 for i, c in enumerate(text) if c == " " and 0 < i < len(text) - 1)
        return super().length(text, size) + 0.15 * size * inner


@pytest.mark.parametrize("text", SENTENCES)
@pytest.mark.parametrize("ell", ELLIPSES)
def test_lines_are_measured_whole_not_as_a_sum_of_words(book, text, ell):
    chain = _Shaped(book.chain("dialogue").faces)
    lay = fit(text, chain, ell, 60, 14)
    if lay is None:
        return
    for i, line in enumerate(lay.lines):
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
    if len(chain.faces) < 2 or not any(f.covers("ʕ") for f in chain.faces):
        pytest.skip("no fallback font with IPA letters on this system")
    assert chain.faces[0].covers("─")  # 본명조에는 있다 (0단계 4-1에서 Pretendard에 없던 글자)
    assert not chain.faces[0].covers("ʕ")
    assert chain.face_for("ʕ") != chain.faces[0] and chain.face_for("가") == chain.faces[0]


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


def test_sfx_in_a_bubble_is_placed_inside_the_bubble_even_when_its_box_sticks_out():
    from types import SimpleNamespace

    import cv2

    from kotonoha.pipeline import RegionStyle, sfx_placement
    from kotonoha.vision import DetectedRegion

    img = np.full((1000, 1000, 3), 120, np.uint8)
    cv2.ellipse(img, (300, 500), (100, 300), 0, 0, 360, (255, 255, 255), -1)  # 지운 말풍선 (200~400, 200~800)
    cv2.ellipse(img, (300, 500), (100, 300), 0, 0, 360, (0, 0, 0), 4)
    shout = DetectedRegion((250, 300, 360, 950), "text_bubble", 1.0, (200, 200, 400, 800), "うあああ", None)
    p = sfx_placement(1, SimpleNamespace(translation="으아아아"), shout, RegionStyle(), "ko", img.shape, 9, bubble=img)
    ys, xs = np.nonzero(p.area().mask)
    ax, ay = p.area().x, p.area().y
    assert 200 < ax + xs.min() and ax + xs.max() < 400 and 200 < ay + ys.min() and ay + ys.max() < 800
    _, cy, _, ry = p.ellipse
    assert cy + ry <= 800  # 글자 상자(아래 950까지)가 아니라 말풍선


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

    semi = FontChain([FontFace(assets.path(assets.NOTO_SERIF_KR_SEMIBOLD))])
    black = FontChain([FontFace(assets.path(assets.NOTO_SANS_KR_BLACK))])
    assert face_stroke(black.faces[0]) > face_stroke(semi.faces[0]) * 1.2
    fb = FontBook({"dialogue": semi, "shout": black, "sfx": black}, weights={"dialogue": [semi, black]})
    assert fb.chain("dialogue", 1.0) is semi
    assert fb.chain("dialogue", 2.0) is black  # 원문 획이 굵으면 굵은 글꼴
    assert fb.chain("shout", 1.0) is semi  # 잰 굵기가 어조보다 먼저
    assert fb.chain("shout") is black and fb.chain("sfx", 2.0) is black  # 못 쟀거나 효과음이면 역할대로


def test_korean_default_is_myeongjo_following_the_source_weight_with_gothic_for_heavy_lines():
    from pathlib import Path

    from kotonoha.typesetting import FontBook

    fb = FontBook.korean()
    name = lambda c: Path(c.faces[0].path).stem
    assert name(fb.chain("dialogue")) == "NotoSerifKR-Bold"  # 원문 굵기를 못 재면
    assert name(fb.chain("dialogue", 1.0)).startswith("NotoSerifKR-")  # 보통 대사는 명조
    assert name(fb.chain("dialogue", 0.6)) == "NotoSerifKR-Light"  # 가는 내레이션은 더 가늘게 (대비)
    # 대비 2.0 (비교 그림 3번): 원문 굵기 비를 제곱해 고른다. 대비가 없으면 0.8은 Medium, 1.3은 본명조 Bold가 된다
    assert name(fb.chain("dialogue", 0.8)) == "NotoSerifKR-Regular"
    assert name(fb.chain("dialogue", 1.3)) == "NotoSansKR-Black"
    assert name(fb.chain("shout", 1.6)).startswith("NotoSansKR-")  # 아주 굵은 외침은 고딕
    assert name(fb.chain("sfx")) == name(fb.chain("annotation")) == "BlackHanSans-Regular"
    assert fb.contrast > 1


def test_narrow_bubble_squeezes_the_width_before_shrinking_and_never_breaks_inside_a_word(book):
    # 세로로 긴 좁은 말풍선 (원문은 세로쓰기라 꽉 찬다): 원문 크기로 안 들어가면 장평을 90%로 줄여 글자를 덜 줄인다.
    # 어절 안에서는 끊지 않는다 (2026-12-07 결정, 제품 결정 "좁은 말풍선")
    chain = book.chain("dialogue")
    narrow = (300, 300, 40, 160)
    plain = fit("무리야……", chain, narrow, 35, 9)
    lay = fit("무리야……", chain, narrow, 35, 9, squeeze=True)
    assert plain.squeeze == 1 and lay.squeeze == 0.9 and lay.size >= plain.size * 1.05
    assert lay.lines == plain.lines == ["무리야……"]
    for text, ell in [("구급차 도착했습니다!!", (300, 300, 60, 160)), ("아니 그러니까 정말로 괜찮다니까요", (300, 300, 120, 150))]:
        words = text.split()
        assert all(w in words for ln in fit(text, chain, ell, 38, 9, squeeze=True).lines for w in ln.split())
    # 원문 크기로 들어가면 그대로, 5% 넘게 커지지 않으면 그대로 (27 → 28뿐)
    assert fit("내일 세탁소에 가", chain, (300, 300, 160, 120), 35, 9, squeeze=True).squeeze == 1
    assert fit("아니 그러니까 정말로 괜찮다니까요", chain, (300, 300, 170, 50), 40, 9, squeeze=True).squeeze == 1
    # 식자 전체 흐름: 원문 크기를 아는 대사만 장평을 줄이고, 그린 글자 폭이 그만큼 좁다
    img = np.full((600, 600, 3), 255, np.uint8)
    known = typeset(img, [Placement(1, "무리야……", narrow, target=35)], book, (60, 9)).placed[0]
    unknown = typeset(img, [Placement(1, "무리야……", narrow)], book, (35, 9)).placed[0]
    assert known.size >= unknown.size * 1.05
    natural = chain.length("무리야……", known.size)
    assert abs((known.bbox[2] - known.bbox[0]) - natural * 0.9) < known.size * 0.15
    # 다시 그릴 때 지난번 크기로도 장평을 줄인 같은 배치
    again = typeset(img, [Placement(1, "무리야……", narrow, size=known.size, target=35)], book, (60, 9))
    assert not again.overflow and again.placed[0].bbox == known.bbox
    assert at_size("무리야……", chain, narrow, lay.size, squeeze=True).squeeze == 0.9
    assert at_size("무리야……", chain, narrow, lay.size) is None


def test_short_single_column_source_is_measured_by_its_width_not_its_strokes():
    from kotonoha.typesetting import source_size

    # 한 열에 글자 셋: 글자마다 획 둘이 가운데 틈을 두고 선다 (「い」처럼). 투영하면 띠가 둘로 갈린다
    g = np.zeros((200, 80), bool)
    for y in (10, 75, 140):
        g[y:y + 50, 15:33] = True
        g[y:y + 50, 37:55] = True
    assert source_size(g, True) < 25  # 글자 수를 모르면 예전처럼 획 폭을 잰다
    assert source_size(g, True, "はい！") == pytest.approx(40, abs=1)
    # 여러 열이면 (열 폭이 한 글자 칸보다 훨씬 넓다) 글자 수를 알아도 띠 두께 그대로
    cols = np.zeros((200, 160), bool)
    for x in (10, 60, 110):
        cols[10:190, x:x + 36] = True
    assert source_size(cols, True, "あいうえおかきくけこさしすせそ") == pytest.approx(36, abs=1)


def test_previous_size_that_no_longer_fits_is_refitted_but_a_human_size_overflows(book):
    # 지난번 크기는 글꼴이 바뀌면 안 들어갈 수 있다: 넘치게 두지 않고 다시 맞춘다. 사람이 정한 크기는 그대로 (넘침 표시)
    from kotonoha.typesetting import Placement, typeset

    img = np.full((600, 600, 3), 255, np.uint8)
    ell = (300, 300, 60, 60)
    prev = typeset(img, [Placement(1, "이런 대수술은 해 본 적 없어", ell, size=40, refit=True)], book, (40, 9))
    assert not prev.overflow and prev.placed[0].size < 40
    human = typeset(img, [Placement(1, "이런 대수술은 해 본 적 없어", ell, size=40)], book, (40, 9))
    assert human.overflow == [1]


@pytest.mark.parametrize("role", ["dialogue", "sfx"])
@pytest.mark.parametrize("squeeze", [False, True])
def test_text_ink_is_centered_on_the_bubble_not_pushed_down(book, role, squeeze):
    # 줄 위쪽 선에 맞춰 그리면 본명조는 크기의 28% 아래로, 검은고딕은 9% 위로 치우쳤다
    img = np.full((600, 600, 3), 255, np.uint8)
    ell = (300, 300, 32, 200) if squeeze else (300, 300, 220, 160)
    text = "무리야⋯." if squeeze else "간이 파열됐고 소화관도 어딘가 구멍이 났어"
    res = typeset(img, [Placement(1, text, ell, role=role, target=40 if squeeze else None)], book, (40, 9))
    pl = res.placed[0]
    ys, xs = np.nonzero((res.image < 128).any(axis=2))
    assert abs((ys.min() + ys.max() + 1) / 2 - 300) <= pl.size * 0.05
    assert abs((xs.min() + xs.max() + 1) / 2 - 300) <= pl.size * 0.05  # 장평을 줄여도 가로 가운데


@pytest.mark.parametrize("asset", ["GENEI_ANTIQUE_N", "NOTO_SERIF_KR_BOLD", "BLACK_HAN_SANS"])
def test_vertical_cell_ink_is_centered_on_its_cell(asset):
    # 세로쓰기 칸도 글꼴마다 재서 맞춘다 (글꼴 높이 한가운데에 맞추면 4~8% 치우쳤다)
    from PIL import Image, ImageDraw

    from kotonoha import assets
    from kotonoha.typesetting import FontChain, FontFace, _vcell

    chain = FontChain([FontFace(assets.path(getattr(assets, asset)))])
    for cell in ("国" if asset == "GENEI_ANTIQUE_N" else "가", "!?"):
        im = Image.new("L", (300, 300), 0)
        _vcell(im, ImageDraw.Draw(im), cell, 150, 150, 80, chain)
        b = im.getbbox()
        assert abs((b[1] + b[3]) / 2 - 150) <= 80 * 0.03, cell


def _line_ink_centers(img: np.ndarray, n: int) -> list[float]:
    ink = (img < 128).any(axis=2)
    rows = np.nonzero(ink.any(axis=1))[0]
    bands, start = [], rows[0]
    for a, b in zip(rows, list(rows[1:]) + [None], strict=True):
        if b is None or b - a > 3:
            bands.append((start, a + 1))
            start = b
    assert len(bands) == n
    out = []
    for y0, y1 in bands:
        xs = np.nonzero(ink[y0:y1].any(axis=0))[0]
        out.append((xs.min() + xs.max() + 1) / 2)
    return out


def test_lines_share_one_center_axis_in_a_bubble_with_a_jagged_edge(book):
    # 줄마다 그 높이의 가로 구간 가운데에 두면 들쭉날쭉한 테두리를 따라 줄이 어긋났다 (ブラよろ 63쪽 「이대로 / 시골에」)
    from kotonoha.typesetting import Area

    mask = np.zeros((400, 400), bool)
    mask[:, 40:360] = True
    mask[180:220, 300:] = False  # 가운데 줄 높이에서만 오른쪽 테두리가 안으로 들어왔다 (줄 높이 51, 세 줄은 123~277)
    area = Area(0, 0, mask, 200, 200)
    img = np.full((400, 400, 3), 255, np.uint8)
    res = typeset(img, [Placement(1, "이대로\n시골에\n돌아가고", area, size=40)], book, (40, 9))
    assert not res.overflow
    cs = _line_ink_centers(res.image, 3)
    assert max(cs) - min(cs) <= 2


def test_lines_are_centered_by_their_cells_with_end_punctuation_trimmed_to_ink(book):
    # 한글은 글자 칸으로 맞춘다: 음절 수가 같은 줄은 칸이 포개져 「이대로 / 시골에」의 첫 'ㅣ'가 같은 자리에 온다.
    # 잉크 끝으로 맞추면 「이」(ㅇ에서 시작)와 「시」(ㅅ에서 시작)가 3px 어긋났다 (2026-12-07)
    img = np.full((400, 600, 3), 255, np.uint8)
    res = typeset(img, [Placement(1, "이대로\n시골에", (300, 200, 260, 160), size=57)], book, (57, 9))
    ink = (res.image < 128).any(axis=2)
    rows = np.nonzero(ink.any(axis=1))[0]
    mid = (rows.min() + rows.max()) // 2
    stems = [int(np.argmax(ink[a:b, :300].sum(axis=0))) for a, b in [(rows.min(), mid), (mid, rows.max() + 1)]]
    assert abs(stems[0] - stems[1]) <= 1
    # 줄 끝의 칸 안이 빈 문장부호(「」」)는 잉크 끝까지 잘라 낸다: 칸 폭으로 맞추면 잉크가 한쪽으로 쏠린다
    res = typeset(img, [Placement(1, "가나다라\n가나」", (300, 200, 260, 160), size=40)], book, (40, 9))
    cs = _line_ink_centers(res.image, 2)
    assert abs(cs[0] - cs[1]) <= 3


def test_korean_ellipsis_never_starts_a_line():
    assert tokens("정말 ⋯ 그래?") == ["정말 ⋯", "그래?"]


def test_line_pitch_is_the_decided_leading(book):
    lay = fit("내일은 세탁소에 옷 찾으러 가 줘", book.chain("dialogue"), (300, 300, 160, 120), 60, 14)
    assert len(lay.lines) > 1 and lay.line_height == pytest.approx(lay.size * 1.28)  # 행간 128% (2026-12-07)


def test_only_korean_is_squeezed():
    narrow = (300, 300, 40, 160)
    for lang in ("en", "ja"):
        book = FontBook.for_target(lang)
        lay = fit("Nooo..." if lang == "en" else "むりだよ……", book.chain("dialogue"), narrow, 35, 9, lang, squeeze=True)
        assert lay is None or lay.squeeze == 1, lang
    # 이 크기면 장평을 줄여야 들어간다: 한국어가 아니면 줄이지 않고 안 들어간다고 답한다
    assert at_size("NOOOO", FontBook.for_target("en").chain("dialogue"), narrow, 26, "en", squeeze=True) is None
    assert at_size("むりだよ……", FontBook.for_target("ja").chain("dialogue"), narrow, 15, "ja", squeeze=True) is None


def test_single_column_measured_right_keeps_its_band():
    from kotonoha.typesetting import source_size

    # 한 열 (띠 40) 옆에 후리가나 같은 가는 열: 잉크 폭(55)이 아니라 띠 두께가 크기다
    g = np.zeros((160, 70), bool)
    for y in (5, 55, 105):
        g[y:y + 45, 10:50] = True
    g[20:140, 60:65] = True
    assert source_size(g, True, "あいう") == pytest.approx(40, abs=1)
