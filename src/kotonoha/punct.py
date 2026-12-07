"""번역 언어의 문장 부호 표기 (제품 결정 "문장 부호").

말줄임표는 AI가 원문을 따라 「……」 「...」 「…」 등으로 제각각 쓴다. 번역 언어의 관례로 맞춘다.
- 한국어: 가운데 세 점 「⋯」. 문장이 끝나면 마침표를 붙인다 「⋯.」, 문장 가운데는 점만 「⋯」 (한글 맞춤법 부록
  「문장 부호」 줄임표: 가운데 여섯 점이 원칙이고 가운데 세 점도 허용, 문장 끝에는 마침표를 함께 쓴다).
  물음표·느낌표가 뒤따르면 그것이 문장을 끝낸다 「⋯?」. 말줄임표만 있는 말풍선(말없음)은 마침표를 붙이지 않는다
  (맞춤법의 예는 「…….」이지만 말풍선을 채우는 말없음 표시는 만화 관례대로 점만).
- 일본어: 세 점 리더 둘 「……」 (출판 관례).
- 영어: 마침표 셋 「...」 (만화 식자 관례).

느낌표·물음표: 한국어·영어는 반각 「!?」, 일본어는 원문대로 둔다 (전각 「！？」가 섞여 온다).
"""

from __future__ import annotations

import re

_RUN = re.compile(r"(?:[…⋯‥]|\.{2,}|[・･·]{2,}|。{2,})+")
_CLOSE = "」』）)\"'’”"
_FORM = {"ko": "⋯", "ja": "……", "en": "..."}
_HALF = str.maketrans({"！": "!", "？": "?"})


def ellipses(text: str, lang: str) -> str:
    form = _FORM.get(lang)
    if form is None or not text:
        return text
    if lang != "ja":
        text = text.translate(_HALF)
    if lang != "ko":
        return _RUN.sub(form, text)

    def sub(m: re.Match) -> str:
        before, after = text[: m.start()], text[m.end():]
        if after.strip(_CLOSE + " ") == "" and any(c.isalnum() for c in before):
            return form + "."  # 문장 끝
        return form

    return _RUN.sub(sub, text)
