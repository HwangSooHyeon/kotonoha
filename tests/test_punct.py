"""번역 언어의 말줄임표 표기 (제품 결정 "문장 부호")."""

import numpy as np

from kotonoha.ai import PageInput, RegionInput, Translator
from kotonoha.punct import ellipses

from .fakes import FakeProvider, region


def test_korean_ellipsis_is_three_middle_dots_with_a_period_only_at_the_end_of_a_sentence():
    assert ellipses("이런 대수술은…… 난…… 해 본 적 없어……", "ko") == "이런 대수술은⋯ 난⋯ 해 본 적 없어⋯."
    assert ellipses("어디 나하고 한번....", "ko") == "어디 나하고 한번⋯."  # 마침표가 이미 붙어 있어도 하나만
    assert ellipses("어떻게 해야 하지……?", "ko") == "어떻게 해야 하지⋯?"  # 물음표가 문장을 끝낸다
    assert ellipses("싫어……!!", "ko") == "싫어⋯!!"
    assert ellipses("「그만……」", "ko") == "「그만⋯.」"
    assert ellipses("……", "ko") == "⋯"  # 말없음 말풍선
    assert ellipses("사실은・・・ 내가", "ko") == "사실은⋯ 내가"
    assert ellipses("！！", "ko") == "!!" and ellipses("뭐？……", "ko") == "뭐?⋯."


def test_japanese_and_english_follow_their_own_conventions():
    assert ellipses("無理だ…", "ja") == ellipses("無理だ...", "ja") == "無理だ……"
    assert ellipses("No way……", "en") == ellipses("No way⋯", "en") == "No way..."
    assert ellipses("無理だ…", "zz") == "無理だ…"
    assert ellipses("！？", "ja") == "！？" and ellipses("What？！", "en") == "What?!"


def test_translations_from_claude_use_the_target_conventions():
    page = PageInput(1, np.full((200, 150, 3), 255, np.uint8), [RegionInput(1, (10, 10, 18, 40), "bubble_text", "x", 12)])
    fake = FakeProvider({"regions": [region(1, translation="무리야……")], "missing_regions": []},
                        {"items": [{"id": 1, "translation": "그게……"}]})
    tr = Translator(fake, "ja", "ko")
    assert tr.translate_page(page, {}).regions[1].translation == "무리야⋯."
    from kotonoha.ai import ShortenItem

    assert tr.shorten([ShortenItem(1, "그게 말이야……", 5)]) == {1: "그게⋯."}


def test_japanese_phrase_boundaries_still_join_into_the_translation():
    # 문절 경계를 이어 붙이면 번역문과 같아야 식자가 쓴다 (같지 않으면 버린다)
    page = PageInput(1, np.full((200, 150, 3), 255, np.uint8), [RegionInput(1, (10, 10, 18, 40), "bubble_text", "x", 12)])
    fake = FakeProvider({"regions": [region(1, translation="無理だ...", segments=["無理だ..."])], "missing_regions": []})
    r = Translator(fake, "ko", "ja").translate_page(page, {}).regions[1]
    assert r.translation == "無理だ……" and "".join(r.segments) == r.translation


def test_other_ellipsis_spellings_and_a_space_before_the_closing_bracket():
    assert ellipses("無理。。。", "ko") == "無理⋯."
    assert ellipses("그게..", "ko") == "그게⋯."
    assert ellipses("그게‥", "ko") == "그게⋯."
    assert ellipses("「그만…… 」", "ko") == "「그만⋯. 」"
