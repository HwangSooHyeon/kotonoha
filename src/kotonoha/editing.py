"""결과 고치기 (product-decisions "편집"): 사람이 고친 것을 저장하고, 다시 할 일을 저장소에 남긴다.

    edit_region(lib, job_id, canvas_id, tag, {"translation": "...", "size": 40})
    add_region(lib, job_id, canvas_id, (x0, y0, x1, y1))     # 놓친 말풍선 → 읽기 → 그 영역만 번역 → 식자
    remove_region / merge_regions / paint / clear_brush

- 1단계 내용: 번역문(줄바꿈은 그대로 줄을 나눈다), 처리 방식, 화자·상대(그 대사를 이미지 없이 다시 번역),
  다시 번역(그 영역만, 이미지와 함께), 확인함(검토 필요 표시를 끔)
- 2단계 배치: 글자 크기, 글꼴, 글자 상자(위치와 크기), 원래대로
- 3단계 영역: 그려 넣기, 지우기, 합치기, 마스크 붓(지울 곳·남길 곳)

영역과 붓은 묶음 단위다(번역 언어가 달라도 같은 원고). 처리 방식·배치는 번역 작업 단위다.
실제로 다시 하는 일(읽기·번역·다시 그리기·내보내기)은 파이프라인이 한다 (JobPipeline.next_edit_step).
"""

from __future__ import annotations

import numpy as np

from . import cleaning
from .ai import FLAG_PARTICLE, FLAG_REDO, FLAG_REFUSED, FLAG_SPEAKER, FLAG_STALE, FLAG_TEXT_ONLY, FLAG_UNTRANSLATED
from .bible import names, normalize
from .i18n import tr
from .korean import particle_errors
from .library import CANCELLED, Library, RegionRec
from .pipeline import FLAG_OVERFLOW
from .typesetting import default_sizes
from .vision import Box, DetectedRegion, GlyphMask

TREATMENTS = ("replace", "annotate", "ignore")
ROLES = ("dialogue", "shout")
MIN_AREA = 8  # 그려 넣는 상자의 가장 짧은 변 (원본 픽셀)
MAX_STROKES = 200

# 사람이 고치면 풀리는 검토 필요 표시
_TEXT_FLAGS = {FLAG_UNTRANSLATED, FLAG_REFUSED, FLAG_TEXT_ONLY, FLAG_STALE, FLAG_REDO, FLAG_PARTICLE}
_SPEAKER_FLAGS = {FLAG_SPEAKER, FLAG_TEXT_ONLY}
_REVIEW_FLAGS = _TEXT_FLAGS | _SPEAKER_FLAGS | {FLAG_OVERFLOW}


class EditError(ValueError):
    """고칠 수 없는 요청 (없는 영역, 취소한 작업, 잘못된 값)."""


def _check_job(lib: Library, job_id: int, canvas_id: int) -> None:
    job = lib.job(job_id)
    if job.status == CANCELLED:
        raise EditError(tr("취소한 작업은 고칠 수 없습니다", "A cancelled job can't be edited", "取り消したジョブは編集できません"))
    if lib.canvas(canvas_id).bundle_id != job.bundle_id:
        raise EditError(f"canvas #{canvas_id} is not in job #{job_id}")


def _region(lib: Library, canvas_id: int, tag: int) -> RegionRec:
    r = next((r for r in lib.regions(canvas_id) if r.tag == tag), None)
    if r is None:
        raise EditError(f"no region #{tag}")
    return r


def _clean_text(text: str) -> str:
    """줄마다 공백을 정리한다. 줄바꿈은 사람이 나눈 줄이라 둔다."""
    lines = [" ".join(ln.split()) for ln in text.replace("\r\n", "\n").split("\n")]
    return "\n".join(ln for ln in lines if ln)


def _box(v, size: tuple[int, int] | None) -> Box:
    try:
        x0, y0, x1, y1 = (float(x) for x in v)
    except (TypeError, ValueError) as e:
        raise EditError(f"bad box {v}") from e
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    if size:
        w, h = size
        x0, y0, x1, y1 = max(0.0, x0), max(0.0, y0), min(float(w), x1), min(float(h), y1)
    if x1 - x0 < MIN_AREA or y1 - y0 < MIN_AREA:
        raise EditError(tr("상자가 너무 작습니다", "The box is too small", "ボックスが小さすぎます"))
    return (round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1))


# ---------- 1·2단계: 대사 하나 ----------
def edit_region(lib: Library, job_id: int, canvas_id: int, tag: int, changes: dict) -> None:
    """changes (모두 골라서):
    translation: str — 사람이 쓴 번역문 (줄바꿈 = 직접 나눈 줄)
    treatment: replace | annotate | ignore | "" (자동)
    speaker, addressee: str — 인물 id. 번역문을 함께 쓰지 않았으면 그 대사를 다시 번역한다
    retranslate: true — 그 영역만 이미지와 함께 다시 번역
    size: int | None, role: dialogue | shout | "", box: [x0, y0, x1, y1] | None — 배치
    reset_layout: true — 배치를 원래대로
    reviewed: true — 확인함 (검토 필요 표시를 끈다)
    """
    _check_job(lib, job_id, canvas_id)
    r = _region(lib, canvas_id, tag)
    t = lib.translation(job_id, r.id)
    if t is None:
        raise EditError(tr("아직 번역하지 않은 영역입니다", "This region isn't translated yet", "まだ翻訳していない領域です"))
    unknown = set(changes) - {"translation", "treatment", "speaker", "addressee", "retranslate", "size", "role", "box",
                              "reset_layout", "reviewed"}
    if unknown:
        raise EditError(f"unknown fields {sorted(unknown)}")
    res = t.result
    edit = dict(t.edit)
    cols: dict = {}
    flags = list(res.flags)
    redraw = False
    job = lib.job(job_id)

    if "translation" in changes:
        text = _clean_text(str(changes["translation"]))
        flags = [f for f in flags if f not in _TEXT_FLAGS]
        if job.spec.target == "ko" and text and particle_errors(text, names(normalize(lib.bible(job)))):
            flags.append(FLAG_PARTICLE)
        cols.update(text=text, redo={})
        edit["text"] = True
        if text and not res.is_text and "treatment" not in edit:  # AI가 글자가 아니라고 본 영역에 직접 써 넣음
            edit["treatment"] = "replace"
        redraw = True
    if "speaker" in changes or "addressee" in changes:
        speaker = str(changes.get("speaker", res.speaker))
        addressee = str(changes.get("addressee", res.addressee))
        if (speaker, addressee) != (res.speaker, res.addressee):
            cols.update(speaker=speaker, addressee=addressee)
            edit["speaker"] = True
            flags = [f for f in flags if f not in _SPEAKER_FLAGS]
            if "translation" not in changes and res.translation:
                cols["redo"] = {"kind": "speaker", "was": res.speaker}
    if changes.get("retranslate"):
        cols["redo"] = {"kind": "translate"}
        edit.pop("text", None)
    if "treatment" in changes:
        v = changes["treatment"] or ""
        if v and v not in TREATMENTS:
            raise EditError(f"bad treatment {v}")
        if v:
            edit["treatment"] = v
        else:
            edit.pop("treatment", None)
        if v in ("replace", "annotate") and not res.translation and "translation" not in changes:
            cols["redo"] = {"kind": "translate"}  # 번역문이 없는 영역(글자 아님, 번역되지 않음)을 교체하려면
        redraw = True
    if changes.get("reset_layout"):
        for k in ("size", "role", "box"):
            edit.pop(k, None)
        redraw = True
    if "size" in changes:
        v = changes["size"]
        if v is None:
            edit.pop("size", None)
        else:
            try:
                edit["size"] = max(6, min(400, int(v)))
            except (TypeError, ValueError) as e:
                raise EditError(f"bad size {v}") from e
        redraw = True
    if "role" in changes:
        v = changes["role"] or ""
        if v and v not in ROLES:
            raise EditError(f"bad role {v}")
        if v:
            edit["role"] = v
        else:
            edit.pop("role", None)
        redraw = True
    if "box" in changes:
        if changes["box"] is None:
            edit.pop("box", None)
        else:
            edit["box"] = list(_box(changes["box"], lib.canvas(canvas_id).size))
        redraw = True
    if changes.get("reviewed"):
        flags = [f for f in flags if f not in _REVIEW_FLAGS]
        edit["reviewed"] = cols.get("text", res.translation)

    cols.update(flags=flags, edit=edit)
    if redraw:
        cols["font_size"] = 0  # 새로 배치한다
    lib.update_line(job_id, r.id, **cols)
    if redraw:
        lib.dirty(job_id, canvas_id)


# ---------- 3단계: 영역 ----------
def add_region(lib: Library, job_id: int, canvas_id: int, area) -> int:
    """놓친 말풍선을 그려 넣는다. 그린 상자 안의 글자를 읽고(편집 일꾼), 그 영역만 번역해 식자한다.
    반환: 새 영역 번호."""
    _check_job(lib, job_id, canvas_id)
    c = lib.canvas(canvas_id)
    if not c.detected:
        raise EditError(tr("아직 감지하지 않은 페이지입니다", "This page hasn't been scanned for text yet", "まだ文字を検出していないページです"))
    tag = lib.add_region(canvas_id, _box(area, c.size)).tag
    _dirty_volume(lib, job_id, canvas_id)  # 다른 번역 언어도 이 영역을 번역해 그려 넣는다
    return tag


def sharing_jobs(lib: Library, job_id: int) -> list[int]:
    """같은 권(묶음)의 다른 번역 언어 작업. 영역과 마스크 붓은 권에 속해서 함께 바뀐다 (취소한 작업은 빼고)."""
    j = lib.job(job_id)
    return [o.id for o in lib.jobs() if o.bundle_id == j.bundle_id and o.id != job_id and o.status != CANCELLED]


def _dirty_volume(lib: Library, job_id: int, canvas_id: int) -> None:
    """영역·붓을 바꿨다: 이 권의 모든 번역 언어에서 그 페이지를 다시 그리고 다시 내보낸다."""
    for jid in (job_id, *sharing_jobs(lib, job_id)):
        lib.dirty(jid, canvas_id)


def remove_region(lib: Library, job_id: int, canvas_id: int, tag: int) -> None:
    """영역을 지운다 (글자가 아닌 것을 잡았거나, 다시 그리려고). 그 자리는 원본대로 돌아간다."""
    _check_job(lib, job_id, canvas_id)
    lib.remove_regions([_region(lib, canvas_id, tag).id])
    _dirty_volume(lib, job_id, canvas_id)


def merge_regions(lib: Library, job_id: int, canvas_id: int, tags: list[int]) -> int:
    """한 말풍선이 여러 영역으로 나뉘었을 때 하나로 합친다. 원문은 읽는 순서대로 잇고, 합친 영역만 다시 번역한다.
    반환: 새 영역 번호."""
    _check_job(lib, job_id, canvas_id)
    if len(set(tags)) < 2:
        raise EditError(tr("합칠 영역을 둘 이상 고르세요", "Select two or more regions to merge", "結合する領域を2つ以上選んでください"))
    regs = [_region(lib, canvas_id, t) for t in dict.fromkeys(tags)]
    if any(r.pending for r in regs):
        raise EditError(tr("아직 읽는 중인 영역이 있습니다", "Some regions are still being read", "まだ読み取り中の領域があります"))
    trs = lib.translations(job_id, canvas_id)
    regs.sort(key=lambda r: (trs[r.id].result.reading_order if r.id in trs else 10**6, r.tag))
    dets = [lib.detected(r) for r in regs]

    def union(boxes: list[Box]) -> Box:
        return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))

    bubbles = [d.bubble_box for d in dets if d.bubble_box]
    glyphs = [d.glyph for d in dets if d.glyph is not None]
    glyph = None
    if glyphs:
        gx0, gy0 = min(g.x for g in glyphs), min(g.y for g in glyphs)
        gx1 = max(g.x + g.mask.shape[1] for g in glyphs)
        gy1 = max(g.y + g.mask.shape[0] for g in glyphs)
        m = np.zeros((gy1 - gy0, gx1 - gx0), bool)
        for g in glyphs:
            m[g.y - gy0 : g.y - gy0 + g.mask.shape[0], g.x - gx0 : g.x - gx0 + g.mask.shape[1]] |= g.mask
        glyph = GlyphMask(gx0, gy0, m)
    merged = DetectedRegion(union([d.box for d in dets]), dets[0].kind_hint, max(d.score for d in dets),
                            union(bubbles) if bubbles else None, "".join(d.ocr_text for d in dets), glyph)
    new = lib.insert_region(canvas_id, merged)
    lib.remove_regions([r.id for r in regs])
    _dirty_volume(lib, job_id, canvas_id)
    return new.tag


def paint(lib: Library, job_id: int, canvas_id: int, strokes: list[dict]) -> None:
    """마스크 붓: stroke = {"mode": erase | keep | clear, "r": 반지름, "points": [[x, y], ...]} (원본 픽셀)."""
    _check_job(lib, job_id, canvas_id)
    c = lib.canvas(canvas_id)
    if not c.size:
        raise EditError(tr("아직 감지하지 않은 페이지입니다", "This page hasn't been scanned for text yet", "まだ文字を検出していないページです"))
    if not strokes or len(strokes) > MAX_STROKES:
        raise EditError(tr("붓질이 없거나 너무 많습니다", "No brush strokes, or too many", "ブラシの塗りがないか、多すぎます"))
    for st in strokes:
        if st.get("mode") not in ("erase", "keep", "clear") or not st.get("points"):
            raise EditError(f"bad stroke {str(st)[:80]}")
        try:
            r = float(st.get("r", 0))
            np.asarray(st["points"], float).reshape(-1, 2)
        except (TypeError, ValueError) as e:
            raise EditError("bad stroke points") from e
        if not 0.5 <= r <= 400:
            raise EditError(f"bad brush radius {r}")
    b = lib.brush(canvas_id)
    old = cleaning.Brush(b.x, b.y, lib.brush_mask(b)) if b else None
    new = cleaning.paint(old, strokes, c.size)
    if new is None:
        lib.set_brush(canvas_id, 0, 0, None)
    else:
        lib.set_brush(canvas_id, new.x, new.y, new.mask)
    _dirty_volume(lib, job_id, canvas_id)


def clear_brush(lib: Library, job_id: int, canvas_id: int) -> None:
    _check_job(lib, job_id, canvas_id)
    lib.set_brush(canvas_id, 0, 0, None)
    _dirty_volume(lib, job_id, canvas_id)


def dismiss_missing(lib: Library, job_id: int, canvas_id: int, missing_id: int) -> None:
    """"위치 확인" 안내를 지운다 (이미 그려 넣었거나 번역할 필요가 없는 글자)."""
    _check_job(lib, job_id, canvas_id)
    lib.dismiss_missing(job_id, [missing_id])


def page_sizes(size: tuple[int, int] | None) -> dict:
    """화면의 글자 크기 고르기 범위 (원본 픽셀)."""
    w, h = size or (1000, 1414)
    max_size, min_size = default_sizes((h, w))
    return {"min": min_size, "max": max_size}
