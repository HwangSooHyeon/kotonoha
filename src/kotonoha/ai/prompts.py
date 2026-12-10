"""프롬프트와 JSON 스키마. 0단계 검증 2+3(spike_02b)에서 동작을 확인한 형태를 바탕으로, 거기서 나온 교훈을 반영했다.

- 교정은 잘못 읽은 글자만 고치고 원래 표기(히라가나, 사투리 형태)는 유지
- 번역문에 줄바꿈을 넣지 않음 (식자 엔진이 정함)
- 화자 확신도를 받음 → 낮으면 검토 필요 표시
- 감지가 놓친 글자는 missing_regions로 (위치는 믿지 않음 → "위치 확인 필요")
"""

from __future__ import annotations

import json

LANG = {"ja": "Japanese", "ko": "Korean", "en": "English"}

KINDS = ["dialogue", "narration", "aside", "sfx", "scene_text"]
TONES = ["normal", "shout", "thought", "whisper", "electronic", "none"]

# 인물 이름을 앱 화면 언어 셋으로: 화면에 보이기만 한다 (번역에는 name_target을 쓴다)
CHARACTER_NAMES = {
    "type": "object",
    "description": "the character's name as readers of each language know it: the official localized name if one "
                   "exists, otherwise the usual way to write it in that language; used only to show the name in the "
                   "app's own language",
    "properties": {"ko": {"type": "string"}, "en": {"type": "string"}, "ja": {"type": "string"}},
    "required": ["ko", "en", "ja"],
}


_BIBLE_PROPS = {
    "summary": {"type": "string", "description": "plot summary of the whole work so far"},
    "stories": {
        "type": "array",
        "description": "groups of chapters that share characters and forms of address. A serial is one story; "
        "an omnibus has one per tale",
        "items": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "short stable id, e.g. 's1'"},
                "title": {"type": "string"},
                "summary": {"type": "string"},
            },
            "required": ["id", "title", "summary"],
        },
    },
    "characters": {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "short stable id, e.g. 'mayu'"},
                "name_source": {"type": "string"},
                "name_target": {"type": "string"},
                "aliases": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "other names and nicknames used for this character in the source text",
                },
                "description": {"type": "string"},
                "visual_cues": {
                    "type": "string",
                    "description": "how to recognise this character's lines: appearance, bubble colour/shape, speech style",
                },
                "names": CHARACTER_NAMES,
            },
            "required": ["id", "name_source", "name_target", "aliases", "description", "visual_cues", "names"],
        },
    },
    "address_relations": {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "story": {"type": "string", "description": "story id, or '' if it holds in every story"},
                "from": {"type": "string"},
                "to": {"type": "string"},
                "speech_level": {"type": "string"},
                "form_of_address": {"type": "string"},
                "target_rendering": {"type": "string", "description": "how to render this in the target language"},
            },
            "required": ["story", "from", "to", "speech_level", "form_of_address", "target_rendering"],
        },
    },
    "terms": {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {"source": {"type": "string"}, "target": {"type": "string"}, "note": {"type": "string"}},
            "required": ["source", "target", "note"],
        },
    },
    "style_notes": {"type": "string", "description": "translation policy: dialect, register, catchphrases"},
    "line_attribution_cautions": {
        "type": "array",
        "items": {"type": "string"},
        "description": "lines whose speaker is easy to get wrong, and why",
    },
}

# 작품 제목과 지은이를 다른 언어로: 서재 검색에만 쓴다 (원문 제목을 못 읽는 사람도 찾게). 설정집에는 넣지 않는다.
WORK_NAMES = {
    "type": "object",
    "description": "the work's title and author as readers in other languages know them; used only for library search",
    "properties": {
        "title_target": {"type": "string", "description": "title in the target language: the official localized "
                         "title if one exists, otherwise a natural translation; '' if unknown"},
        "author_target": {"type": "string", "description": "author's name as written in the target language, '' if unknown"},
        "title_english": {"type": "string", "description": "title in English: the official English title if one "
                          "exists, otherwise a natural translation; '' if unknown"},
        "author_english": {"type": "string", "description": "author's name in English (romanized), '' if unknown"},
    },
    "required": ["title_target", "author_target", "title_english", "author_english"],
}

ANALYSIS_SCHEMA = {
    "type": "object",
    "properties": {
        **_BIBLE_PROPS,
        "work_names": WORK_NAMES,
        "segments": {
            "type": "array",
            "description": "where each story starts in this volume, in page order",
            "items": {
                "type": "object",
                "properties": {"story": {"type": "string"}, "start_page": {"type": "integer"}},
                "required": ["story", "start_page"],
            },
        },
        "appearances": {
            "type": "array",
            "description": "for each main character, up to two pages with an image where they clearly appear",
            "items": {
                "type": "object",
                "properties": {
                    "character": {"type": "string"},
                    "page": {"type": "integer"},
                    "region": {"type": "integer", "description": "tag of a line they speak on that page, 0 if none"},
                    "face": {
                        "type": "array",
                        "items": {"type": "number"},
                        "description": "their face as [x, y, width, height] in percent of the page image, [] if unclear",
                    },
                },
                "required": ["character", "page", "region", "face"],
            },
        },
    },
    "required": [*_BIBLE_PROPS, "work_names", "segments", "appearances"],
}

_REGION_PROPS = {
    "id": {"type": "integer"},
    "is_text": {"type": "boolean", "description": "false if the tagged region contains no real text"},
    "reading_order": {"type": "integer", "description": "1-based order within its page"},
    "kind": {"type": "string", "enum": KINDS},
    "tone": {"type": "string", "enum": TONES},
    "speaker": {"type": "string", "description": "character id from the bible, or '' if none/unknown"},
    "speaker_confidence": {"type": "string", "enum": ["high", "medium", "low"]},
    "addressee": {"type": "string"},
    "source_text": {"type": "string", "description": "corrected transcription"},
    "translation": {"type": "string", "description": "one line, no line breaks"},
    "memo": {"type": "string"},
    "mentions": {
        "type": "array",
        "items": {"type": "string"},
        "description": "ids of bible characters whose name or nickname appears in this line (source or translation)",
    },
    "terms": {"type": "array", "items": {"type": "string"}, "description": "bible term sources this line uses"},
    "segments": {
        "type": "array",
        "items": {"type": "string"},
        "description": "Japanese translations only: the translation split into bunsetsu (the phrases where a line may "
        "break); joined together they must equal the translation exactly. [] for other languages",
    },
}

TRANSLATE_SCHEMA = {
    "type": "object",
    "properties": {
        "regions": {
            "type": "array",
            "items": {"type": "object", "properties": _REGION_PROPS, "required": list(_REGION_PROPS)},
        },
        "missing_regions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "location_hint": {"type": "string"},
                    "kind": {"type": "string", "enum": KINDS},
                    "source_text": {"type": "string"},
                    "translation": {"type": "string"},
                },
                "required": ["location_hint", "kind", "source_text", "translation"],
            },
        },
    },
    "required": ["regions", "missing_regions"],
}

REVISE_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "translation": {"type": "string"}, "memo": {"type": "string"}},
                "required": ["id", "translation", "memo"],
            },
        }
    },
    "required": ["items"],
}

SHORTEN_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "translation": {"type": "string"}},
                "required": ["id", "translation"],
            },
        }
    },
    "required": ["items"],
}

# 번역 관례 (product-decisions "작품 구조와 번역 맥락")
_EN = ("Write natural, idiomatic spoken English as in current official English releases (American spelling). "
       "Spell honorifics and forms of address out in natural English (e.g. a name alone, 'sis', 'sir') unless the "
       "bible says to keep them; keep names in their usual romanization. Render sound effects as short English "
       "onomatopoeia.")
CONVENTIONS = {
    ("ja", "ko"): "Render names by their original Japanese pronunciation in Hangul and honorifics with natural "
    "Korean forms of address (e.g. 선배, 오빠, 씨), following current official Korean releases. Use standard "
    "Korean spelling and grammar (e.g. 네가, not 너가) unless the bible says a character speaks non-standard Korean.",
    ("ja", "en"): _EN,
    ("ko", "en"): _EN,
    ("ko", "ja"): "Write Korean names in katakana by their Korean pronunciation (e.g. 지훈 → ジフン) unless the bible "
    "localises them. Render Korean forms of address with natural Japanese ones (누나 → 姉さん/お姉ちゃん, 오빠 → "
    "お兄ちゃん/兄さん, 선배 → 先輩) and keep each speaker's politeness (존댓말 → です/ます, 반말 → casual). "
    "Give segments (bunsetsu) for every Japanese translation.",
}
JA_SEGMENTS = ("For Japanese translations also give segments: the translation split into bunsetsu, the natural phrase "
               "units where a line or column may break, which joined together equal the translation exactly.")


def analysis_system(src: str, tgt: str, display: str, existing: dict | None = None, title: str = "",
                    author: str = "") -> str:
    known = _known(title, author)
    cont = ""
    if existing:
        cont = f"""
This work already has a series bible from earlier volumes, below. Keep its ids, names and renderings exactly; when
this volume continues one of its stories, use that story's id; add only what is new, and update the summary.

Existing series bible:
{json.dumps(existing, ensure_ascii=False)}"""
    return f"""You analyse a published comic before it is translated from {LANG[src]} to {LANG[tgt]}.
Some page images are included as a sample; magenta numbered tags on them match the OCR lines (#n) of that page.
{known}From the pages and the OCR text, build a series bible:
- the stories in this volume and where each one starts (segments, by page number)
- the characters, the other names and nicknames used for them, and how to recognise each one's lines (appearance,
  bubble colour or shape, speech style)
- how each character addresses each other (speech level and form of address, per direction and per story) and how
  that should be rendered in {LANG[tgt]} following current official-release conventions
- recurring terms and their renderings, the translation policy for dialect and register
- lines whose speaker is easy to get wrong (e.g. a line placed in one character's panel but spoken by another)
- where each main character appears on the sample pages (a line they speak, and their face), so a reader who does
  not know the source language can tell who is who
- each character's name in Korean, English and Japanese (names), so the app can show it in its own language
Also give the work's title and author in {LANG[tgt]} and in English (work_names), so people can find it in their
library without reading the original: use the official localized title when the work has one, otherwise translate it
naturally; leave a field empty rather than guess an author.
{CONVENTIONS.get((src, tgt), "")}
Write descriptions, notes and summaries in {LANG[display]}.{cont}"""


LOCALIZE_SCHEMA = {
    "type": "object",
    "properties": {
        "characters": {
            "type": "array",
            "items": {"type": "object", "properties": {"id": {"type": "string"}, "name_target": {"type": "string"}},
                      "required": ["id", "name_target"]},
        },
        "address_relations": {
            "type": "array",
            "items": {"type": "object", "properties": {"story": {"type": "string"}, "from": {"type": "string"},
                                                       "to": {"type": "string"},
                                                       "target_rendering": {"type": "string"}},
                      "required": ["story", "from", "to", "target_rendering"]},
        },
        "terms": {
            "type": "array",
            "items": {"type": "object", "properties": {"source": {"type": "string"}, "target": {"type": "string"}},
                      "required": ["source", "target"]},
        },
        "style_notes": {"type": "string"},
        "work_names": {
            "type": "object",
            "description": "the work's title and author in the target language; used only for library search",
            "properties": {k: WORK_NAMES["properties"][k] for k in ("title_target", "author_target")},
            "required": ["title_target", "author_target"],
        },
    },
    "required": ["characters", "address_relations", "terms", "style_notes", "work_names"],
}


def _known(title: str, author: str) -> str:
    if not title:
        return ""
    by = f" by {author}" if author else ""
    return f"\nThe library lists this work as \"{title}\"{by}, taken from file names; it may be inaccurate.\n"


def localize_system(src: str, tgt: str, display: str, title: str = "", author: str = "") -> str:
    """같은 묶음을 다른 언어로도 옮길 때: 작품 분석을 다시 하지 않고 번역 방침만 채운다 (이미지 없음).
    서재 검색용으로 그 언어의 작품 제목·지은이도 받는다 (work_names)."""
    return f"""A {LANG[src]} comic has already been analysed into a series bible (characters, how they address each
other per story, recurring terms). It will now also be translated into {LANG[tgt]}. Decide the {LANG[tgt]} side,
following current official-release conventions:
- name_target: each character's name as written in {LANG[tgt]}
- target_rendering: how each form of address should be rendered in {LANG[tgt]}
- target: each recurring term's {LANG[tgt]} rendering
- style_notes: the translation policy for {LANG[tgt]} (dialect, register, catchphrases), written in {LANG[display]}
- work_names: the work's title and author in {LANG[tgt]}, so people can find it in their library: the official
  localized title when the work has one, otherwise a natural translation; leave a field empty rather than guess
Fill only the entries listed with empty values; keep ids, stories and directions exactly.
{_known(title, author)}{CONVENTIONS.get((src, tgt), "")}"""


def _story_line(bible: dict) -> str:
    cur = bible.get("current_story")
    return f"This page belongs to story {cur['id']} ({cur['title']}).\n" if cur else ""


def translation_system(src: str, tgt: str, display: str, bible: dict) -> str:
    return f"""You are a professional comic translator for a licensed release, {LANG[src]} → {LANG[tgt]}.
The page image has magenta numbered tags on the regions a local detector found. The region list gives each region's
OCR text, which may contain small misreadings, and roughly how many {LANG[tgt]} characters fit.
For every listed region id:
- decide whether it is real text (is_text=false for detector noise or duplicates), its reading order on the page,
  kind, tone, speaker and addressee (character ids from the bible) and how sure you are of the speaker
- correct the transcription using the image: fix only misread characters and keep the original spelling,
  kana and dialect forms as written
- translate so the scene reads naturally and every speaker's speech level toward each addressee follows the bible;
  use the bible's names and term renderings; keep it within the given length so it fits the bubble; write it as one
  line without line breaks
- list the bible characters named in the line and the bible terms it uses (mentions, terms)
Also list visible text that has no tag (missing_regions). Write memos in {LANG[display]}.
{CONVENTIONS.get((src, tgt), "")}
{JA_SEGMENTS if tgt == "ja" else ""}
{_story_line(bible)}
Series bible:
{json.dumps(bible, ensure_ascii=False)}"""


def text_only_system(src: str, tgt: str, display: str, bible: dict) -> str:
    """페이지 단위로도 거절됐을 때 대사만 한 번 더 보낸다 (product-decisions "이미지 없이 대사만 다시 요청").
    출간된 만화의 대사 번역이라는 사실을 그대로 담는다. 대사를 가리거나 바꾸지 않는다."""
    return f"""You are a professional comic translator for a licensed release of a published comic,
{LANG[src]} → {LANG[tgt]}. You get the dialogue of one page as OCR text (no image) with the series bible.
For every region id: decide whether it is real text, its kind, tone, likely speaker and addressee, keep the
transcription as given unless clearly misread, and translate it following the bible's speech levels, as one line.
Write memos in {LANG[display]}.
{CONVENTIONS.get((src, tgt), "")}

Series bible:
{json.dumps(bible, ensure_ascii=False)}"""


def revise_system(src: str, tgt: str, display: str, bible: dict) -> str:
    """설정집을 고친 뒤 영향받은 대사만 다시 번역한다 (ADR-0006). 이름을 글자만 바꿔치기하지 않는다:
    한국어 조사는 이름의 받침에 따라 바뀐다."""
    return f"""You update existing {LANG[tgt]} translations of a licensed comic ({LANG[src]} → {LANG[tgt]}) after the
user edited the series bible. For every listed line, apply the edits: change what the edits require, plus the grammar
that depends on it (in Korean, the particles after a changed name: 은/는, 이/가, 을/를, 과/와, 아/야, (으)로, 이에요/예요,
and the 이 that follows a name ending in a consonant), and keep the rest of the translation as it is. If an edit does
not apply to a line, return that line unchanged. One line each, without line breaks. Leave memo empty unless the
reviewer needs to know something; write memos in {LANG[display]}.
{CONVENTIONS.get((src, tgt), "")}

Series bible after the edits:
{json.dumps(bible, ensure_ascii=False)}"""


def shorten_system(tgt: str, bible: dict | None = None) -> str:
    """넘치거나 좁은 말풍선에서 많이 작아진 대사를 줄인다. 내용을 빼지 않고 짧은 말을 고르게 한다 (제품 결정 "좁은 말풍선")."""
    ref = f"\nSeries bible (characters, speech levels, terms for these lines):\n{json.dumps(bible, ensure_ascii=False)}" if bible else ""
    return f"""You shorten {LANG[tgt]} comic translations that do not fit their speech bubbles.
Keep everything the line says: make it shorter with shorter words and endings, not by dropping content. Keep the
speaker's speech level toward the addressee as the bible gives it, the names and terms as the bible renders them, and
the tone: the same exclamation and question marks and ellipses, and drawn-out sounds (싶어어어) stay drawn out. Stay within each item's character limit. When an item says "≤K per line", the bubble is narrow: make every
space-separated word, counting punctuation attached to it, at most K characters where a natural wording allows, because
a word is never broken across lines and one longer than a line shrinks the whole text. If no natural shorter wording
keeps all of this, return the current translation unchanged. One line each.{ref}"""
