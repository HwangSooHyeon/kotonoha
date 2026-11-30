"""식자: 단어 중간에서 줄을 바꾸지 않는다. 금칙, 외톨이 줄, 페이지 단위 크기, 넘침, 글꼴 대체."""

import numpy as np
import pytest

from kotonoha.typesetting import (
    NO_LINE_START,
    ORPHAN_SHRINK,
    FontBook,
    Placement,
    _half_width,
    anchor_ellipse,
    fit,
    layout,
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
        assert chain.length(line, lay.size) <= 2 * min(_half_width(ell, y0), _half_width(ell, y1)) + 1e-6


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
