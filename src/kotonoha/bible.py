"""설정집 (GLOSSARY "설정집"): 작품에 쌓이는 번역 기준. (작품, 번역 언어)마다 버전을 매긴 JSON 문서 하나다.

    b = normalize(raw)                 # 빠진 칸을 채우고 id를 붙인다 (M2·M3에서 만든 옛 모양도 읽는다)
    b = merge(old, analysed)           # 다음 묶음의 작품 분석 결과를 기존 설정집에 보탠다
    b = source_only(other)             # 다른 번역 언어의 설정집에서 원작 정보만 (번역 방침은 비운다)
    b = localize(b, loc)               # 번역 방침을 채운다 (비어 있는 칸만)
    changes = diff(old, new)           # 사람이 고친 것 → 바뀐 항목들
    affected(changes, line, old)       # 이 대사가 바뀐 항목에 기대어 번역됐나 → 그 대사만 다시 번역
    for_story(b, story)                # 번역 호출에 넣을 부분 (그 이야기의 호칭 관계만)

숨기는 것:
- 문서 모양. 원작 정보(원문 이름, 말의 높낮이, 용어 원문)와 번역 방침(이름 표기, 호칭 옮기는 방식, 용어 번역,
  번역 방침 메모)이 한 문서에 함께 있다. 같은 묶음을 다른 언어로도 옮기면 작품 분석을 다시 하지 않고, 먼저 분석한
  언어의 설정집에서 원작 정보를 옮겨 와 번역 방침만 채운다(M6).
- 이어 쓰기 규칙: 기존 항목의 id와 번역 방침은 그대로 둔다(사람이 고친 표기가 다음 권 분석에 덮이지 않게).
- 대사가 어느 항목에 기대었는지: AI가 번역하며 알려 준 것(이름이 나온 인물, 쓴 용어)과 글자 대조를 함께 본다.
  이름은 받침에 따라 조사가 바뀌므로(하루토는 → 하룬은) 글자만 바꿔치기하지 않고 그 대사를 다시 번역한다.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from .ai import FLAG_UNTRANSLATED
from .korean import rename

# 바뀐 항목 종류. 앞의 넷은 이미 번역한 대사에 영향을 준다. info는 앞으로 번역할 페이지에만 쓰인다.
NAME, RELATION, TERM, STYLE, INFO = "name", "relation", "term", "style", "info"
REVISING = (NAME, RELATION, TERM, STYLE)


@dataclass(frozen=True)
class Change:
    kind: str
    key: str  # 인물 id, "이야기|누가|누구에게", 용어 원문, "" (번역 방침 메모)
    before: str = ""
    after: str = ""
    what: str = ""  # info일 때: character | story | summary | cautions | relation_detail

    def to_dict(self) -> dict:
        return {"kind": self.kind, "key": self.key, "before": self.before, "after": self.after, "what": self.what}


@dataclass
class Line:
    """이미 번역한 대사 하나가 설정집의 어느 부분에 기대는지."""

    speaker: str
    addressee: str
    story: str
    source_text: str
    translation: str
    mentions: list[str] = field(default_factory=list)  # 이름이 나온 인물 id (AI가 알려 줌)
    terms: list[str] = field(default_factory=list)  # 쓴 용어 원문 (AI가 알려 줌)


# ---------- 모양 ----------
def _s(v) -> str:
    return v.strip() if isinstance(v, str) else ""


def _strs(v) -> list[str]:
    return [x.strip() for x in v if isinstance(x, str) and x.strip()] if isinstance(v, list) else []


LIST_MAX = 20_000  # 긴 시리즈의 호칭(이야기마다)도 넉넉히 넘지 않는다: 손으로 고치거나 깨진 파일이 끝없이 길어도 버틴다


def _list(v) -> list:
    """설정집 칸의 목록. 목록이 아니면(숫자·글자 등) 빈 목록, 너무 길면 앞부분만."""
    return v[:LIST_MAX] if isinstance(v, list) else []


def _slug(name: str, taken: set[str], last: dict[str, int] | None = None) -> str:
    """겹치지 않는 id. last: 이름마다 마지막으로 붙인 번호 (같은 이름이 아주 많아도 처음부터 세지 않게)."""
    base = re.sub(r"[^0-9a-z]+", "_", name.lower()).strip("_") or "c"
    out, n = base, (last or {}).get(base, 1)
    while out in taken:
        n += 1
        out = f"{base}{n}"
    if last is not None:
        last[base] = n
    return out


NAME_LANGS = ("ko", "en", "ja")


def _names(v) -> dict[str, str]:
    """화면 언어별 인물 이름 (화면에 보이기만 한다). 예전 설정집에는 없다: 빈 값."""
    v = v if isinstance(v, dict) else {}
    return {lang: _s(v.get(lang)) for lang in NAME_LANGS}


def normalize(raw: dict | None) -> dict:
    """AI 응답이나 화면에서 온 설정집을 정해진 모양으로. 모르는 칸은 버리고, 빠진 칸은 빈 값으로."""
    raw = raw if isinstance(raw, dict) else {}
    chars, ids, last = [], set(), {}
    for c in _list(raw.get("characters")):
        if not isinstance(c, dict):
            continue
        cid = _s(c.get("id"))
        if not cid or cid in ids:
            cid = _slug(cid or _s(c.get("name_source")) or _s(c.get("name_target")), ids, last)
        ids.add(cid)
        chars.append({
            "id": cid,
            "name_source": _s(c.get("name_source")),
            "name_target": _s(c.get("name_target")),
            "aliases": _strs(c.get("aliases")),
            "description": _s(c.get("description")),
            "visual_cues": _s(c.get("visual_cues")),
            "names": _names(c.get("names")),
        })
    stories, sids = [], set()
    for s in _list(raw.get("stories")):
        if isinstance(s, dict) and (sid := _s(s.get("id"))) and sid not in sids:
            sids.add(sid)
            stories.append({"id": sid, "title": _s(s.get("title")), "summary": _s(s.get("summary"))})
    rels, rkeys = [], set()
    for r in _list(raw.get("address_relations")):
        if not isinstance(r, dict) or not _s(r.get("from")) or not _s(r.get("to")):
            continue
        rel = {
            "story": _s(r.get("story")),  # "" = 모든 이야기
            "from": _s(r.get("from")),
            "to": _s(r.get("to")),
            "speech_level": _s(r.get("speech_level")),
            "form_of_address": _s(r.get("form_of_address")),
            "target_rendering": _s(r.get("target_rendering")),
        }
        if (k := rel_key(rel)) not in rkeys:
            rkeys.add(k)
            rels.append(rel)
    terms, tkeys = [], set()
    for t in _list(raw.get("terms")):
        if isinstance(t, dict) and (src := _s(t.get("source"))) and src not in tkeys:
            tkeys.add(src)
            terms.append({"source": src, "target": _s(t.get("target")), "note": _s(t.get("note"))})
    return {
        "summary": _s(raw.get("summary")),
        "stories": stories,
        "characters": chars,
        "address_relations": rels,
        "terms": terms,
        "style_notes": _s(raw.get("style_notes")),
        "line_attribution_cautions": _strs(raw.get("line_attribution_cautions")),
    }


def rel_key(r: dict) -> str:
    return f"{r['story']}|{r['from']}|{r['to']}"


def character(b: dict, cid: str) -> dict | None:
    return next((c for c in b["characters"] if c["id"] == cid), None)


def names(b: dict) -> list[str]:
    """번역 언어로 쓴 인물 이름들 (조사 검사용)."""
    return [c["name_target"] for c in b["characters"] if c["name_target"]]


# ---------- 이어 쓰기 ----------
POLICY = {"characters": "name_target", "address_relations": "target_rendering", "terms": "target"}


def source_only(b: dict) -> dict:
    """원작 정보만 남긴 사본: 번역 방침(이름 표기, 호칭 옮기는 방식, 용어 번역, 번역 방침 메모)을 비운다.
    설명·줄거리는 화면 언어 글이라 번역 언어와 상관없이 그대로 쓴다."""
    out = copy.deepcopy(b)
    for key, field_ in POLICY.items():
        for item in out[key]:
            item[field_] = ""
    out["style_notes"] = ""
    return out


def localize(b: dict, loc: dict) -> dict:
    """비어 있는 번역 방침 칸을 loc(LOCALIZE_SCHEMA 모양)으로 채운다. 이미 있는 것은 그대로 둔다."""
    out = copy.deepcopy(b)
    if not isinstance(loc, dict):
        return out
    names = {_s(c.get("id")): _s(c.get("name_target")) for c in _list(loc.get("characters")) if isinstance(c, dict)}
    for c in out["characters"]:
        c["name_target"] = c["name_target"] or names.get(c["id"], "")
    rels = {rel_key({"story": _s(r.get("story")), "from": _s(r.get("from")), "to": _s(r.get("to"))}):
            _s(r.get("target_rendering")) for r in _list(loc.get("address_relations")) if isinstance(r, dict)}
    for r in out["address_relations"]:
        r["target_rendering"] = r["target_rendering"] or rels.get(rel_key(r), "")
    terms = {_s(t.get("source")): _s(t.get("target")) for t in _list(loc.get("terms")) if isinstance(t, dict)}
    for t in out["terms"]:
        t["target"] = t["target"] or terms.get(t["source"], "")
    out["style_notes"] = out["style_notes"] or _s(loc.get("style_notes"))
    return out


def needs_localizing(b: dict) -> bool:
    return (not b["style_notes"] or any(not item[f] for key, f in POLICY.items() for item in b[key]))


def merge(old: dict, new: dict) -> dict:
    """다음 묶음의 분석 결과(new)를 기존 설정집(old)에 보탠다. 둘 다 normalize한 것.

    - 기존 항목은 id와 번역 방침(이름 표기, 호칭 옮기는 방식, 용어 번역, 번역 방침 메모)을 그대로 둔다.
    - 설명, 생김새, 별명, 줄거리는 새 분석으로 보탠다. 새 인물·관계·용어·이야기는 덧붙인다.
    - 분석이 기존 인물을 다른 id로 불렀으면 원문 이름으로 알아보고 기존 id로 바꾼다.
    """
    out = copy.deepcopy(old)
    rename = renamed_ids(old, new)

    def rid(x: str) -> str:
        return rename.get(x, x)

    for c in new["characters"]:
        c = {**c, "id": rid(c["id"])}
        if (o := character(out, c["id"])) is None:
            out["characters"].append(c)
            continue
        for k in ("description", "visual_cues"):
            o[k] = c[k] or o[k]
        o["name_target"] = o["name_target"] or c["name_target"]
        o["name_source"] = o["name_source"] or c["name_source"]
        o["names"] = {lang: o["names"][lang] or c["names"][lang] for lang in NAME_LANGS}
        o["aliases"] = list(dict.fromkeys(o["aliases"] + c["aliases"]))
    old_stories = {s["id"]: s for s in out["stories"]}
    for s in new["stories"]:
        if s["id"] in old_stories:
            o = old_stories[s["id"]]
            o["summary"] = s["summary"] or o["summary"]
            o["title"] = o["title"] or s["title"]
        else:
            out["stories"].append(dict(s))
    have = {rel_key(r) for r in out["address_relations"]}
    for r in new["address_relations"]:
        r = {**r, "from": rid(r["from"]), "to": rid(r["to"])}
        if rel_key(r) not in have:
            have.add(rel_key(r))
            out["address_relations"].append(r)
    terms = {t["source"] for t in out["terms"]}
    out["terms"] += [dict(t) for t in new["terms"] if t["source"] not in terms]
    out["style_notes"] = out["style_notes"] or new["style_notes"]
    out["summary"] = new["summary"] or out["summary"]
    out["line_attribution_cautions"] = list(
        dict.fromkeys(out["line_attribution_cautions"] + new["line_attribution_cautions"]))[-30:]
    return out


def renamed_ids(old: dict, new: dict) -> dict[str, str]:
    """분석이 기존 인물을 다른 id로 부른 경우: 새 id → 기존 id (원문 이름이 같으면 같은 인물)."""
    by_source = {c["name_source"]: c["id"] for c in old["characters"] if c["name_source"]}
    return {c["id"]: by_source[c["name_source"]] for c in new["characters"]
            if character(old, c["id"]) is None and c["name_source"] in by_source}


# ---------- 바뀐 것과 영향 ----------
def diff(old: dict, new: dict) -> list[Change]:
    """old → new에서 바뀐 항목. 둘 다 normalize한 것.

    이름 표기를 바꾸면 설정집 글 속 그 이름도 함께 바뀐다(carry_renames). 그렇게 이름만 바뀐 호칭 설명·용어·
    방침 메모는 따로 바뀐 항목으로 치지 않는다 (그 이름이 나온 대사는 이름 바뀜으로 이미 다시 번역한다)."""
    out: list[Change] = []
    oc = {c["id"]: c for c in old["characters"]}
    nc = {c["id"]: c for c in new["characters"]}
    names: list[tuple[str, str]] = []
    for cid in oc.keys() | nc.keys():
        a, b = oc.get(cid), nc.get(cid)
        if a and b and a["name_target"] != b["name_target"]:
            out.append(Change(NAME, cid, a["name_target"], b["name_target"]))
            names.append((a["name_target"], b["name_target"]))
        # 화면에 보이는 이름(names)만 바뀐 것은 번역에 영향이 없다
        if a != b and (a is None or b is None or {**a, "name_target": "", "names": {}} != {**b, "name_target": "", "names": {}}):
            out.append(Change(INFO, cid, what="character"))

    def same(before: str, after: str) -> bool:
        for o, n in names:
            before = rename(before, o, n)
        return before == after

    orl = {rel_key(r): r for r in old["address_relations"]}
    nrl = {rel_key(r): r for r in new["address_relations"]}
    for k in orl.keys() | nrl.keys():
        a, b = orl.get(k), nrl.get(k)
        ra, rb = (a or {}).get("target_rendering", ""), (b or {}).get("target_rendering", "")
        if a is None or b is None or not same(ra, rb):
            out.append(Change(RELATION, k, ra, rb))
        elif a != b:
            out.append(Change(INFO, k, what="relation_detail"))
    ot = {t["source"]: t for t in old["terms"]}
    nt = {t["source"]: t for t in new["terms"]}
    for k in ot.keys() | nt.keys():
        a, b = ot.get(k), nt.get(k)
        ta, tb = (a or {}).get("target", ""), (b or {}).get("target", "")
        if a is None or b is None or not same(ta, tb):
            out.append(Change(TERM, k, ta, tb))
        elif a != b:
            out.append(Change(INFO, k, what="term_note"))
    if not same(old["style_notes"], new["style_notes"]):
        out.append(Change(STYLE, "", old["style_notes"], new["style_notes"]))
    if old["stories"] != new["stories"]:
        out.append(Change(INFO, "", what="story"))
    if old["summary"] != new["summary"]:
        out.append(Change(INFO, "", what="summary"))
    if old["line_attribution_cautions"] != new["line_attribution_cautions"]:
        out.append(Change(INFO, "", what="cautions"))
    order = {k: i for i, k in enumerate((NAME, RELATION, TERM, STYLE, INFO))}
    return sorted(out, key=lambda c: (order[c.kind], c.key))


def carry_renames(b: dict, changes: list[Change]) -> dict:
    """이름 표기를 바꾸면 설정집 글(호칭 설명, 용어, 방침 메모, 인물 설명, 줄거리) 속 옛 이름도 새 이름으로
    (뒤 조사도 받침에 맞게). 안 그러면 "반말, '마유'로 부름" 같은 설명이 남아 다음 페이지를 옛 이름으로 번역한다."""
    out = copy.deepcopy(b)
    for ch in changes:
        if ch.kind != NAME or not ch.before or not ch.after:
            continue

        def r(t: str, ch=ch) -> str:
            return rename(t, ch.before, ch.after)

        for x in out["address_relations"]:
            x["target_rendering"] = r(x["target_rendering"])
        for t in out["terms"]:
            t["target"], t["note"] = r(t["target"]), r(t["note"])
        for c in out["characters"]:
            c["description"] = r(c["description"])
        for s in out["stories"]:
            s["summary"] = r(s["summary"])
        out["style_notes"], out["summary"] = r(out["style_notes"]), r(out["summary"])
    return out


_NAME_SPLIT = re.compile(r"[\s・·=＝]+")


def _source_names(c: dict) -> list[str]:
    """원문에서 그 인물을 가리키는 표기들. 한 글자 이름 조각은 다른 낱말과 겹치기 쉬워 빼고 본다."""
    full = [c["name_source"], *c["aliases"]]
    parts = [p for n in full for p in _NAME_SPLIT.split(n)]
    return [n for n in dict.fromkeys(full + parts) if len(n) >= 2]


def affected(changes: list[Change], line: Line, old: dict) -> list[Change]:
    """이 대사에 영향을 주는 바뀐 항목들. old는 이 대사를 번역할 때 쓴 설정집."""
    hits = []
    for ch in changes:
        if ch.kind == NAME:
            c = character(old, ch.key) or {"name_source": "", "aliases": []}
            if (ch.key in line.mentions or (ch.before and ch.before in line.translation)
                    or any(n in line.source_text for n in _source_names(c))):
                hits.append(ch)
        elif ch.kind == RELATION:
            story, frm, to = ch.key.split("|", 2)
            if (line.speaker == frm and (not story or not line.story or story == line.story)
                    and (line.addressee == to or to in line.mentions)):
                hits.append(ch)
        elif ch.kind == TERM:
            if (ch.key in line.terms or ch.key in line.source_text
                    or (ch.before and ch.before in line.translation)):
                hits.append(ch)
        elif ch.kind == STYLE:
            hits.append(ch)
    return hits


def describe(ch: Change, b: dict) -> str:
    """다시 번역 호출에 넣는 설명 (AI용, 영어)."""
    if ch.kind == NAME:
        c = character(b, ch.key) or {"name_source": ""}
        return (f'Character "{ch.key}" ({c["name_source"]}): the name in the translation changes from '
                f'"{ch.before}" to "{ch.after}".')
    if ch.kind == RELATION:
        story, frm, to = ch.key.split("|", 2)
        where = f" in story {story}" if story else ""
        return (f'How "{frm}" addresses "{to}"{where} changes from "{ch.before}" to "{ch.after}".')
    if ch.kind == TERM:
        return f'The term "{ch.key}" is now rendered as "{ch.after}" (was "{ch.before}").'
    if ch.kind == STYLE:
        return f'The translation policy notes changed to: "{ch.after}" (was: "{ch.before}").'
    return ""


def for_story(b: dict, story: str) -> dict:
    """번역 호출에 넣는 설정집: 그 이야기(또는 모든 이야기)의 호칭 관계만, 이야기 목록 대신 현재 이야기."""
    out = {k: v for k, v in b.items() if k not in ("stories", "address_relations", "characters")}
    out["characters"] = [{k: v for k, v in c.items() if k != "names"} for c in b["characters"]]  # 화면용 이름은 빼고
    out["address_relations"] = [r for r in b["address_relations"] if not r["story"] or not story or r["story"] == story]
    if cur := next((s for s in b["stories"] if s["id"] == story), None):
        out["current_story"] = cur
    return out


def excerpt(b: dict, results: list) -> dict:
    """몇 대사만 다시 쓸 때 넣는 설정집: 그 대사의 화자·상대·나온 인물, 그 사이 호칭 관계, 쓴 용어만 (호출을 작게)."""
    ids = {x for r in results for x in (r.speaker, r.addressee, *r.mentions) if x}
    used = {t for r in results for t in r.terms}
    return {
        "characters": [{k: c[k] for k in ("id", "name_target", "aliases")} for c in b["characters"] if c["id"] in ids],
        "address_relations": [r for r in b["address_relations"] if r["from"] in ids and r["to"] in ids],
        "terms": [t for t in b["terms"] if t["source"] in used],
        "style_notes": b.get("style_notes", ""),
    }


# ---------- 고친 설정집 적용 (저장소와 함께) ----------
def split_lines(lines: list, new: dict, bible_at: Callable[[int | None], dict]) -> tuple[list[tuple], list[int]]:
    """옛 설정집으로 번역한 대사들(library.StaleLine)을 새 설정집(new) 기준으로 나눈다.
    반환: ([(대사, 영향을 준 항목들)], 영향이 없는 대사의 영역 id). bible_at: 버전 → 그 버전의 설정집 (normalize 전)."""
    olds: dict[int | None, tuple[dict, list[Change]]] = {}
    hits, skip = [], []
    for line in lines:
        r = line.result
        if not (r.is_text and r.translation) or FLAG_UNTRANSLATED in r.flags:  # 번역문이 없으면 다시 번역할 것도 없다
            skip.append(line.region_id)
            continue
        if line.bible_version not in olds:
            old = normalize(bible_at(line.bible_version))
            olds[line.bible_version] = (old, diff(old, new))
        old, changes = olds[line.bible_version]
        dep = Line(r.speaker, r.addressee, line.story, r.source_text, r.translation, r.mentions, r.terms)
        if h := affected(changes, dep, old):
            hits.append((line, h))
        else:
            skip.append(line.region_id)
    return hits, skip


@dataclass
class EditPlan:
    """사람이 고친 설정집을 적용하면 무엇이 다시 번역되는가 (화면에서 적용 전에 보여 준다)."""

    work_id: int
    target: str
    base: int | None
    data: dict
    changes: list[Change]
    revise: dict[int, list[int]]  # 작업 id → 다시 번역할 대사(영역 id)
    unaffected: dict[int, list[int]]  # 작업 id → 영향이 없는 대사
    pages: dict[int, set[int]]  # 작업 id → 다시 그릴 페이지(캔버스 id)

    def summary(self) -> dict:
        return {
            "base": self.base,
            "changes": [c.to_dict() for c in self.changes],
            "lines": sum(len(v) for v in self.revise.values()),
            "pages": sum(len(v) for v in self.pages.values()),
            "jobs": sorted(j for j, v in self.revise.items() if v),
        }


def plan_edit(lib, work_id: int, target: str, data: dict, base: int | None) -> EditPlan:
    """lib: library.Library. base: 고치기 시작한 설정집 버전 (그새 바뀌었으면 BibleConflict)."""
    from .library import CANCELLED, BibleConflict

    latest = lib.latest_bible(work_id, target)
    if (latest.version if latest else None) != base:
        raise BibleConflict(f"bible is at version {latest.version if latest else None}, edit started from {base}")
    old = normalize(latest.data if latest else {})
    new = normalize(data)
    changes = diff(old, new)
    new = carry_renames(new, changes)
    changes = diff(old, new)  # 이름 따라 바뀐 글은 바뀐 항목이 아니다 (같은 결과여야 한다)
    revise, unaffected, pages = {}, {}, {}
    nxt = (base or 0) + 1
    for job in lib.jobs():
        if job.work_id != work_id or job.spec.target != target or job.bible_version is None or job.status == CANCELLED:
            continue
        hits, skip = split_lines(lib.stale_lines(job.id, nxt), new,
                                 lambda v, j=job: lib.bible_at(j.work_id, j.spec.target, v))
        revise[job.id] = [line.region_id for line, _ in hits]
        unaffected[job.id] = skip
        pages[job.id] = {line.canvas_id for line, _ in hits}
    return EditPlan(work_id, target, base, new, changes, revise, unaffected, pages)


def apply_edit(lib, plan: EditPlan) -> int:
    """고친 설정집을 새 버전으로 저장하고, 다시 번역할 대사가 있는 작업을 대기열로. 반환: 새 버전."""
    return lib.save_bible_edit(plan.work_id, plan.target, plan.data, plan.base,
                               {j for j, v in plan.revise.items() if v}, plan.unaffected)


# ---------- 설정집 파일 (내보내기·가져오기) ----------
# 컴퓨터를 옮기거나 남과 나눌 때 쓰는 JSON 파일. 글만 담는다 (얼굴·장면 이미지, 파일 경로, 번역 기록은 없다).
FILE_FORMAT = "kotonoha-bible"
FILE_VERSION = 1
FILE_SUFFIX = ".kotonoha-bible.json"
FILE_MAX_BYTES = 5 * 1024 * 1024
FILE_LANGS = ("ko", "en", "ja")


@dataclass
class BibleFile:
    title: str
    author: str
    bibles: dict[str, dict]  # 번역 언어 → 설정집 (normalize한 것)


def to_file(title: str, author: str, bibles: dict[str, dict], app: str = "") -> dict:
    return {
        "format": FILE_FORMAT,
        "version": FILE_VERSION,
        "app": app,
        "work": {"title": title, "author": author},
        "bibles": {t: normalize(b) for t, b in sorted(bibles.items()) if t in FILE_LANGS},
    }


def file_name(title: str) -> str:
    """내보낼 파일 이름: 제목에서 파일 이름에 못 쓰는 글자를 뺀다."""
    safe = re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", title)).strip(" .") or "bible"
    return safe[:80] + FILE_SUFFIX


class NewerFile(ValueError):
    """더 새 버전의 앱이 만든 설정집 파일."""


def read_file(raw: object) -> BibleFile:
    """설정집 파일을 읽는다. 모양이 다르면 ValueError."""
    if not isinstance(raw, dict) or raw.get("format") != FILE_FORMAT:
        raise ValueError("not a Kotonoha bible file")
    if not isinstance(raw.get("version"), int) or raw["version"] > FILE_VERSION:
        raise NewerFile(f"bible file version {raw.get('version')!r} is newer than this app")
    work = raw.get("work") if isinstance(raw.get("work"), dict) else {}
    bibles = raw.get("bibles") if isinstance(raw.get("bibles"), dict) else {}
    out = {t: normalize(b) for t, b in bibles.items() if t in FILE_LANGS and isinstance(b, dict)}
    if not out:
        raise ValueError("bible file has no bible")
    return BibleFile(_s(work.get("title")), _s(work.get("author")), out)


def for_target(f: BibleFile, target: str) -> dict:
    """이 번역 언어에 쓸 설정집: 같은 언어가 있으면 그것, 없으면 다른 언어 것에서 원작 정보만."""
    if target in f.bibles:
        return copy.deepcopy(f.bibles[target])
    return source_only(f.bibles[min(f.bibles)])


def combine(current: dict | None, incoming: dict, mode: str) -> dict:
    """파일에서 온 설정집을 지금 설정집과 합친다.
    merge: 지금 것의 이름 표기·호칭·용어 번역·방침 메모는 그대로 두고, 파일에만 있는 인물·관계·용어·이야기를 보탠다
           (설명·생김새·줄거리는 다음 권 분석을 보탤 때처럼 파일 것을 쓴다 — merge()와 같은 규칙).
    replace: 파일 내용으로 바꾼다."""
    if mode not in ("merge", "replace"):
        raise ValueError(mode)
    incoming = normalize(incoming)
    if mode == "replace" or not current:
        return incoming
    return merge(normalize(current), incoming)
