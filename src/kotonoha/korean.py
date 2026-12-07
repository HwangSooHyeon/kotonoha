"""한국어 번역문 검사: 이름 뒤 조사가 받침에 맞는가 (하루토는 / 하룬은).

이름 표기를 바꾸면 그 대사를 다시 번역하므로 조사는 AI가 고친다(ADR-0006). 이 검사는 그 결과를 한 번 더 보는
안전망이다. AI가 쓴 번역문의 틀린 꼴은 받침에 맞춰 고쳐 쓰고(fix_particles), 어느 꼴인지 정할 수 없는 것만 검토 필요
표시("조사 확인")를 붙인다. 사람이 쓴 번역문은 고치지 않는다.
"""

from __future__ import annotations

import re

# 받침 있는 이름 뒤에 오면 틀린 꼴 / 받침 없는 이름 뒤에 오면 틀린 꼴
_AFTER_BATCHIM_WRONG = {"는", "가", "를", "와", "야", "랑", "나", "예요", "라고", "라", "여", "로"}
_AFTER_OPEN_WRONG = {"은", "을", "과", "아", "으로", "이랑", "이나", "이에요", "이야", "이라고", "이라", "이여"}
_RIEUL = 8  # ㄹ 받침: "로"가 맞다 (카일로)
_QUOTES = "'\"’”」』"  # 이름과 조사 사이에 올 수 있는 닫는 따옴표 ('하룬'이라고)


def _hangul(ch: str) -> bool:
    return "가" <= ch <= "힣"


def _jong(ch: str) -> int:
    return (ord(ch) - 0xAC00) % 28


def particle_errors(text: str, names: list[str]) -> list[tuple[str, str]]:
    """(이름, 뒤에 붙은 틀린 조사) 목록. 이름 바로 뒤에 조사만 붙고 낱말이 끝나는 경우만 본다
    (하룬이가, 하룬 씨는, 하룬한테처럼 다른 말이 끼면 그 말의 몫이다)."""
    out = []
    for name in sorted({n for n in names if n and _hangul(n[-1])}, key=len, reverse=True):
        start = 0
        while (i := text.find(name, start)) >= 0:
            start = i + len(name)
            if i > 0 and _hangul(text[i - 1]):
                continue  # 다른 낱말 속
            q = start
            while q < len(text) and text[q] in _QUOTES:
                q += 1
            j = q
            while j < len(text) and _hangul(text[j]):
                j += 1
            token = text[q:j]
            if not token:
                continue
            if _wrong(token, name):
                out.append((name, token))
    return out


def _wrong(token: str, name: str) -> bool:
    jong = _jong(name[-1])
    if jong == 0:
        return token in _AFTER_OPEN_WRONG
    if jong == _RIEUL:
        return token in _AFTER_BATCHIM_WRONG - {"로"} or token == "으로"
    return token in _AFTER_BATCHIM_WRONG


# 받침 있는 이름 뒤 「야」는 부름(하룬아)인지 「이다」(하룬이야)인지 글만 보고 정할 수 없다
_UNSURE_AFTER_BATCHIM = {"야"}


def fix_particles(text: str, names: list[str]) -> str:
    """AI가 쓴 번역문에서 이름 바로 뒤 틀린 조사를 받침에 맞춘다 (하룬는 → 하룬은, 하루토을 → 하루토를).
    어느 꼴인지 정할 수 없는 것은 그대로 둔다 (particle_errors가 여전히 찾아서 표시가 붙는다)."""
    for name in sorted({n for n in names if n and _hangul(n[-1])}, key=len, reverse=True):
        out, i = [], 0
        while (j := text.find(name, i)) >= 0:
            k = j + len(name)
            q = k
            while q < len(text) and text[q] in _QUOTES:
                q += 1
            e = q
            while e < len(text) and _hangul(text[e]):
                e += 1
            token = text[q:e]
            inside = j > 0 and _hangul(text[j - 1])  # 다른 낱말 속
            if inside or not _wrong(token, name) or (_jong(name[-1]) and token in _UNSURE_AFTER_BATCHIM):
                out.append(text[i:k])
                i = k
                continue
            out.append(text[i:q] + _fit(token, name))
            i = e
        out.append(text[i:])
        text = "".join(out)
    return text


# 받침 있을 때 꼴 ↔ 없을 때 꼴 (이름을 바꿔 쓸 때 뒤 조사를 맞춘다). 받침 뒤 "야"는 부름(아)으로 본다.
_PAIRS = [("은", "는"), ("이", "가"), ("을", "를"), ("과", "와"), ("으로", "로"), ("이랑", "랑"), ("이나", "나"),
          ("이에요", "예요"), ("아", "야"), ("이야", "야"), ("이라고", "라고"), ("이라", "라"), ("이여", "여")]
# 받침 있는 이름 뒤에 붙는 "이" 다음에 오는 조사 (하룬이가 → 하루토가)
_AFTER_I = {"가", "는", "를", "도", "만", "한테", "에게", "의", "랑", "와", "나", "까지", "부터", "처럼", "보다", "야"}


def _fit(token: str, name: str) -> str:
    """이름 뒤 조사 하나를 이름의 받침에 맞춘다. 조사가 아니면 그대로."""
    if not token or not _hangul(name[-1]):
        return token
    jong = _jong(name[-1])
    if jong == 0:
        for closed, open_ in _PAIRS:
            if token == closed:
                return open_
        if token[:1] == "이" and token[1:] in _AFTER_I:
            return token[1:]
        return token
    if jong == _RIEUL and token == "으로":  # ㄹ 받침 뒤는 '로' (카일로)
        return "로"
    for closed, open_ in _PAIRS:
        if token == open_:
            return token if open_ == "로" and jong == _RIEUL else closed
    return token


def rename(text: str, old: str, new: str) -> str:
    """설정집 글(호칭 설명, 인물 설명 등) 속 이름을 바꾸고 바로 뒤 조사를 받침에 맞춘다.
    번역문에는 쓰지 않는다 — 번역문은 그 대사를 다시 번역한다(ADR-0006)."""
    if not old or old == new:
        return text
    out, i = [], 0
    while (j := text.find(old, i)) >= 0:
        out.append(text[i:j])
        k = j + len(old)
        if j > 0 and _hangul(text[j - 1]):  # 다른 낱말 속
            out.append(old)
            i = k
            continue
        q = k
        while q < len(text) and text[q] in _QUOTES:
            q += 1
        e = q
        while e < len(text) and _hangul(text[e]):
            e += 1
        out.append(new + text[k:q] + _fit(text[q:e], new))
        i = e
    out.append(text[i:])
    return "".join(out)


# ---------- 말 높이 (줄인 번역문이 말투를 바꾸지 않았는가) ----------
_NOUN_YO = ("필요", "중요", "주요", "수요", "강요", "소요", "요요")  # 요로 끝나는 명사 (어미가 아니다)


def speech_levels(text: str) -> frozenset[str]:
    """어미로 본 높임 (합쇼체 "formal": 습니다·합니까, 해요체 "polite": 요·죠). 반말이나 이름·명사만 있는 말은
    넣지 않는다. 줄인 번역문의 말투가 바뀌었는지 보는 데 쓴다 (원래 있던 높임이 사라지거나 없던 높임이 생김).
    문장 끝만 보지 않는다: 「일어나세요, 선생님!!」처럼 부르는 말이 뒤에 붙는다."""
    out = set()
    for w in text.split():
        core = "".join(c for c in w if _hangul(c))
        if not core or core.endswith(_NOUN_YO):
            continue
        if len(core) >= 3 and core[-2:] in ("니다", "니까") and _jong(core[-3]) == 17:  # ㅂ 받침: 합니다, 습니까
            out.add("formal")
        elif core[-1] in "요죠":
            out.add("polite")
    return frozenset(out)


_MARKS = re.compile(r"[!?！？⋯…]+")
_DRAWN = re.compile(r"([가-힣])\1\1|([아어오우으이야여요유])\2{1,}")  # 늘인 소리 (싶어어어, 아아아)


def keeps_tone(before: str, after: str) -> bool:
    """느낌표·물음표·줄임표 묶음과 늘인 소리를 지켰는가 (「싶어어어어!!」 → 「갈래!」는 외침이 약해진다)."""
    return _MARKS.findall(before) == _MARKS.findall(after) and (not _DRAWN.search(before) or bool(_DRAWN.search(after)))


def keeps_voice(before: str, after: str, names: list[str]) -> bool:
    """줄인 번역문이 높임, 어조(문장 부호, 늘인 소리), 나온 이름, 이름 뒤 조사를 지켰는가."""
    return (speech_levels(before) == speech_levels(after) and keeps_tone(before, after)
            and all(n in after for n in names if n and n in before)
            and not particle_errors(after, names))
