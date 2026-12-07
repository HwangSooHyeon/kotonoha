"""좁은 말풍선 (제품 결정 "좁은 말풍선"): 원문 크기보다 많이 작아진 대사만 더 짧은 번역을 받고, 말투가 바뀌면 버린다."""

import numpy as np
import pytest
from PIL import Image, ImageDraw

from kotonoha.ai import PageInput, RegionInput, RegionResult, Translator
from kotonoha.canvas import Canvas
from kotonoha.importing import read_bundle
from kotonoha.pipeline import RegionStyle, render_page
from kotonoha.typesetting import FontBook
from kotonoha.vision import DetectedRegion, GlyphMask

from .fakes import FakeProvider, _png, no_inpaint, region, texts

pytestmark = pytest.mark.fonts

BIBLE = {"characters": [{"id": "nurse", "name_target": "간호사", "aliases": []},
                        {"id": "saito", "name_target": "사이토", "aliases": []},
                        {"id": "other", "name_target": "다른 사람", "aliases": []}],
         "address_relations": [{"story": "", "from": "nurse", "to": "saito", "speech_level": "formal",
                                "form_of_address": "", "target_rendering": "선생님"},
                               {"story": "", "from": "other", "to": "saito", "speech_level": "casual",
                                "form_of_address": "", "target_rendering": ""}],
         "terms": [], "style_notes": ""}


def narrow_page(tmp_path, width=190.0):
    """세로로 긴 말풍선에 세로쓰기 한 열 (40px 글자 여덟 개). 가로쓰기 번역은 한 줄에 세 글자쯤 들어간다."""
    im = Image.new("RGB", (600, 800), (180, 190, 200))
    d = ImageDraw.Draw(im)
    bubble = (310 - width / 2, 120.0, 310 + width / 2, 680.0)
    d.ellipse(bubble, fill="white", outline="black", width=4)
    mask = Image.new("L", im.size, 0)
    md = ImageDraw.Draw(mask)
    for i in range(8):
        y = 240 + i * 42
        for k in range(3):
            d.rectangle([292, y + k * 15, 332, y + k * 15 + 6], fill="black")
            md.rectangle([292, y + k * 15, 332, y + k * 15 + 6], fill=255)
    glyph = np.array(mask) > 0
    ys, xs = np.nonzero(glyph)
    box = (float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1))
    x0, y0, x1, y1 = int(box[0]) - 8, int(box[1]) - 8, int(box[2]) + 8, int(box[3]) + 8
    root = tmp_path / "vol"
    root.mkdir(parents=True)
    (root / "1.png").write_bytes(_png(im))
    canvas = Canvas(read_bundle(root).images[0])
    det = DetectedRegion(box, "bubble_text", 0.9, bubble, "救急車到着です！！", GlyphMask(x0, y0, glyph[y0:y1, x0:x1]))
    return canvas, canvas.image(), det


def render(tmp_path, translation, fake, style=None, width=190.0):
    canvas, img, det = narrow_page(tmp_path, width)
    page = PageInput(1, img, [RegionInput(1, det.box, "bubble_text", det.ocr_text, 0)])
    res = RegionResult(**region(1, translation=translation, speaker="nurse", addressee="saito",
                                source_text=det.ocr_text))
    _, reports = render_page(canvas, img, [det], page, {1: res}, "ko", FontBook.korean, Translator(fake, "ja", "ko"),
                             no_inpaint, styles={1: style} if style else None, bible=BIBLE)
    return reports[0]


def test_small_line_in_a_narrow_bubble_gets_shorter_words_and_grows(tmp_path):
    long = render(tmp_path / "a", "구급차 도착했습니다!!", FakeProvider({"items": []}))
    fake = FakeProvider({"items": [{"id": 1, "translation": "구급차 왔습니다!!"}]})
    rep = render(tmp_path / "b", "구급차 도착했습니다!!", fake)
    assert rep.translation == "구급차 왔습니다!!" and rep.font_size >= long.font_size * 1.15
    # 한 줄 글자 수와 원문, 화자 → 상대와 그 사이 말 높이를 같이 보낸다 (관계없는 인물은 빼고)
    ask = texts(fake.requests[0])
    assert "nurse → saito" in ask and "≤3 per line" in ask and "救急車到着です" in ask
    assert '"speech_level": "formal"' in fake.requests[0]["system"] and "다른 사람" not in fake.requests[0]["system"]
    assert '"casual"' not in fake.requests[0]["system"]


def test_shorter_line_that_changes_the_speech_level_or_barely_grows_is_dropped(tmp_path):
    # 합쇼체 → 해요체: 말투가 바뀌었다
    rep = render(tmp_path / "a", "구급차 도착했습니다!!", FakeProvider({"items": [{"id": 1, "translation": "구급차 왔어요!!"}]}))
    assert rep.translation == "구급차 도착했습니다!!"
    # 거의 커지지 않는다
    rep = render(tmp_path / "b", "구급차 도착했습니다!!",
                 FakeProvider({"items": [{"id": 1, "translation": "구급차 도착했답니다!!"}]}))
    assert rep.translation == "구급차 도착했습니다!!"


def test_no_extra_call_when_shortening_cannot_help_or_on_rerender(tmp_path):
    no_call = FakeProvider()
    # 원문 크기로 들어간다
    assert render(tmp_path / "a", "도착!!", no_call).font_size >= 41 * 0.8
    # 원문보다 많이 작지만 한 줄보다 긴 어절이 없다 (짧은 말로 바꿔도 커지지 않는다)
    assert render(tmp_path / "b", " ".join(["네"] * 40) + "!!", no_call).font_size < 41 * 0.8
    # 한 줄에 두 글자뿐인 말풍선 (한국어로는 줄일 수 없었다)
    assert render(tmp_path / "d", "구급차 도착했습니다!!", no_call, width=140.0).font_size < 41 * 0.8
    # 지난번 크기로 다시 그릴 때 (그 대사가 바뀌지 않게)
    rep = render(tmp_path / "c", "구급차 도착했습니다!!", no_call, RegionStyle(pinned=26))
    assert rep.translation == "구급차 도착했습니다!!" and no_call.requests == []


def test_speech_level_check_sees_endings_before_a_vocative_and_ignores_nouns_in_yo():
    from kotonoha.korean import keeps_voice, speech_levels

    assert speech_levels("응급 환자입니다!! 수술이 필요할지도 모릅니다!!") == {"formal"}
    assert speech_levels("일어나세요, 선생님!!") == {"polite"}  # 부르는 말이 뒤에 붙어도
    assert speech_levels("수술 필요!!") == speech_levels("됐으니까 닥치고 수혈해!!") == set()
    assert not keeps_voice("일어나세요, 선생님!!", "일어나, 선생님!!", [])
    assert not keeps_voice("사이토 선생님!!", "선생님!!", ["사이토"])  # 이름을 뺐다
    assert not keeps_voice("사이토는 어디야?", "사이토은 어디?", ["사이토"])  # 조사
    assert keeps_voice("사이토는 어디 있어?", "사이토는 어디?", ["사이토"])
    # 어조: 문장 부호 묶음과 늘인 소리 (ブラよろ 63쪽 「싶어어어어!!」 → 「갈래!」)
    assert not keeps_voice("이대로 시골에 돌아가고 싶어어어어!!", "이대로 시골 갈래!", [])
    assert not keeps_voice("이대로 시골에 돌아가고 싶어어어어!!", "시골 갈래!!", [])
    assert not keeps_voice("무리야⋯.", "무리.", [])
    assert keeps_voice("이대로 시골에 돌아가고 싶어어어어!!", "시골 가고 싶어어어!!", [])


def test_regions_that_are_not_replaced_are_protected_from_cleaning(tmp_path, monkeypatch):
    from kotonoha import pipeline

    canvas, img, det = narrow_page(tmp_path)
    other = DetectedRegion((40.0, 40.0, 90.0, 60.0), "bubble_text", 0.9, None, "OK", None)
    untranslated = DetectedRegion((40.0, 700.0, 90.0, 720.0), "bubble_text", 0.9, None, "…", None)
    page = PageInput(1, img, [RegionInput(1, det.box, "bubble_text", det.ocr_text, 0),
                              RegionInput(2, other.box, "bubble_text", "OK", 0)])
    res = {1: RegionResult(**region(1, translation="구급차!!", source_text=det.ocr_text)),
           2: RegionResult(**region(2, translation="OK", source_text="OK"))}
    seen = {}
    real = pipeline.clean
    monkeypatch.setattr(pipeline, "clean", lambda *a, **k: seen.setdefault("protect", a[5]) and real(*a, **k))
    render_page(canvas, img, [det, other], page, res, "ko", FontBook.korean, Translator(FakeProvider({"items": []}),
                "ja", "ko"), no_inpaint, styles={2: RegionStyle(treatment="ignore")}, others=[untranslated])
    assert sorted(r.box for r in seen["protect"]) == sorted([other.box, untranslated.box])


def test_a_size_the_person_chose_is_not_sent_for_shorter_words(tmp_path):
    # 짧은 말도 사람이 정한 크기로 그리니 커지지 않는다: 물어도 늘 버리므로 묻지 않는다
    fake = FakeProvider({"items": [{"id": 1, "translation": "구급차 왔습니다!!"}]})
    rep = render(tmp_path, "구급차 도착했습니다!!", fake, RegionStyle(size=20))
    assert fake.requests == [] and rep.translation == "구급차 도착했습니다!!"


def test_jo_ending_counts_as_polite():
    from kotonoha.korean import speech_levels

    assert speech_levels("그렇죠") == {"polite"} and speech_levels("그렇지") == set()


def _ask(tmp_path, fake, *, style=None, target="ko", translation="구급차 도착했습니다!!"):
    canvas, img, det = narrow_page(tmp_path)
    page = PageInput(1, img, [RegionInput(1, det.box, "bubble_text", det.ocr_text, 0)])
    res = RegionResult(**region(1, translation=translation, speaker="nurse", addressee="saito", source_text=det.ocr_text))
    _, reports = render_page(canvas, img, [det], page, {1: res}, target, lambda: FontBook.for_target(target),
                             Translator(fake, "ja", target), no_inpaint, styles={1: style} if style else None,
                             bible=BIBLE)
    return reports[0]


@pytest.mark.parametrize("case", ["sfx-role", "japanese"])
def test_narrow_bubble_is_not_sent_for_shorter_words_where_it_cannot_help(tmp_path, case):
    # 효과음 글꼴, 일본어(어절이 없다)는 짧은 말로 바꿔도 커지지 않는다: 묻지 않는다 (유료 호출)
    fake = FakeProvider({"items": [{"id": 1, "translation": "짧게"}]})
    kw = {"sfx-role": {"style": RegionStyle(role="sfx")},
          "japanese": {"target": "ja", "translation": "救急車が到着しました、今すぐ運びます!!"}}[case]
    _ask(tmp_path, fake, **kw)
    assert fake.requests == []


def test_shorter_line_that_drops_a_name_is_dropped(tmp_path):
    fake = FakeProvider({"items": [{"id": 1, "translation": "구급차 왔어요!!"}]})
    rep = _ask(tmp_path, fake, translation="사이토 선생님 구급차 도착했습니다!!")
    assert len(fake.requests) == 1 and rep.translation == "사이토 선생님 구급차 도착했습니다!!"


def test_vertical_lines_are_not_sent_for_shorter_words(tmp_path, monkeypatch):
    # 세로쓰기는 한 줄 글자 수로 말을 줄여도 커지지 않는다: 가로쓰기에서 물을 대사도 세로면 묻지 않는다
    from dataclasses import replace

    from kotonoha import pipeline

    seen = []
    real = pipeline._narrow
    monkeypatch.setattr(pipeline, "_narrow", lambda p, size, target: seen.append((p, size)) or real(p, size, target))
    render(tmp_path, "구급차 도착했습니다!!", FakeProvider({"items": []}))
    p, size = seen[0]
    assert real(p, size, "ko") and not real(replace(p, vertical=True), size, "ko")
