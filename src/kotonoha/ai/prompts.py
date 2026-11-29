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

BIBLE_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "description": "plot summary so far"},
        "characters": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "short stable id, e.g. 'mayu'"},
                    "name_source": {"type": "string"},
                    "name_target": {"type": "string"},
                    "description": {"type": "string"},
                    "visual_cues": {
                        "type": "string",
                        "description": "how to recognise this character's lines: appearance, bubble colour/shape, speech style",
                    },
                },
                "required": ["id", "name_source", "name_target", "description", "visual_cues"],
            },
        },
        "address_relations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "from": {"type": "string"},
                    "to": {"type": "string"},
                    "speech_level": {"type": "string"},
                    "form_of_address": {"type": "string"},
                    "target_rendering": {"type": "string", "description": "how to render this in the target language"},
                },
                "required": ["from", "to", "speech_level", "form_of_address", "target_rendering"],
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
    },
    "required": ["summary", "characters", "address_relations", "terms", "style_notes", "line_attribution_cautions"],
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
CONVENTIONS = {
    ("ja", "ko"): "Render names by their original Japanese pronunciation in Hangul and honorifics with natural "
    "Korean forms of address (e.g. 선배, 오빠, 씨), following current official Korean releases. Use standard "
    "Korean spelling and grammar (e.g. 네가, not 너가) unless the bible says a character speaks non-standard Korean.",
    ("ja", "en"): "Spell honorifics out naturally in English unless the bible says to keep them.",
    ("ko", "en"): "Spell honorifics out naturally in English unless the bible says to keep them.",
    ("ko", "ja"): "Write Korean names in katakana.",
}


def analysis_system(src: str, tgt: str, display: str) -> str:
    return f"""You analyse a published comic before it is translated from {LANG[src]} to {LANG[tgt]}.
From the pages and the OCR text, build a series bible:
- the characters, and how to recognise each one's lines (appearance, bubble colour or shape, speech style)
- how each character addresses each other (speech level and form of address, per direction) and how that should
  be rendered in {LANG[tgt]} following current official-release conventions
- recurring terms and their renderings, the translation policy for dialect and register
- lines whose speaker is easy to get wrong (e.g. a line placed in one character's panel but spoken by another)
{CONVENTIONS.get((src, tgt), "")}
Write descriptions, notes and the summary in {LANG[display]}."""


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
  keep it within the given length so it fits the bubble; write it as one line without line breaks
Also list visible text that has no tag (missing_regions). Write memos in {LANG[display]}.
{CONVENTIONS.get((src, tgt), "")}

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


def shorten_system(tgt: str) -> str:
    return f"""You shorten {LANG[tgt]} comic translations that do not fit their speech bubbles.
Keep the meaning, the speaker's speech level and tone. Stay within each item's character limit. One line each."""
