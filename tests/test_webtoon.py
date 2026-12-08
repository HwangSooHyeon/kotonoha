"""M6 완료 기준 (웹툰): 한국어 웹툰 → 일본어. 화 하나를 스트립으로 이어 처리하고 원래 조각으로 내보낸다.

시험 묶음(tests/fakes.py make_toon_bundle): ep1/ 조각 4개(600×1600). 말풍선 셋 가운데 하나는 1·2번 조각 경계에
걸치고, 4번 조각에는 글자가 없다.
"""

import numpy as np
import pytest
from PIL import Image

from kotonoha.importing import read_bundle, strips
from kotonoha.jobs import Runner, enqueue
from kotonoha.library import DONE, JobSpec, Library
from kotonoha.pipeline import JobPipeline
from kotonoha.typesetting import FontBook

from .fakes import (
    TOON_BUBBLES,
    TOON_PIECE,
    FakeProvider,
    FakeVision,
    has_image,
    make_toon_bundle,
    no_inpaint,
    region,
    texts,
)

pytestmark = pytest.mark.fonts

ANALYSIS = {"summary": "남매", "characters": [{"id": "nuna", "name_source": "누나", "name_target": "姉"}]}


def unit_reply(tag, text, segments):
    return {"regions": [region(tag, translation=text, segments=segments, speaker="nuna")], "missing_regions": []}


@pytest.fixture
def toon(tmp_path):
    root, dets = make_toon_bundle(tmp_path / "toon")
    lib = Library(tmp_path / "lib")
    yield root, dets, lib
    lib.close()


def test_webtoon_chapter_is_one_strip_translated_by_windows_and_written_back_to_its_pieces(toon):
    root, dets, lib = toon
    job, _ = enqueue(lib, root, JobSpec(target="ja", pilot=0), source_lang="ko", format="webtoon")
    (c,) = lib.canvases(job.bundle_id)
    assert [str(p) for p, _, _ in c.parts] == [f"ep1/00{i}.png" for i in range(1, 5)]

    fake = FakeProvider(ANALYSIS, unit_reply(1, "やめて……", ["やめて……"]),
                        unit_reply(2, "やめてって言ったでしょ!?", ["やめてって", "言ったでしょ!?"]),
                        unit_reply(3, "痛いですよ", ["痛いですよ"]))
    vision = FakeVision(dets)
    Runner(lib, fake, vision=lambda lang: vision, fonts=FontBook.for_target, inpaint=no_inpaint,
           sleep=lambda s: None).run()
    j = lib.job(job.id)
    assert j.status == DONE, j.error

    # 작품 분석 1회 + 말풍선이 든 창마다 번역 1회 (창은 폭×1.6 안팎, 말풍선을 자르지 않는 자리에서 나눈다)
    _analysis, *calls = fake.requests
    assert len(calls) == 3 and all(has_image(r) for r in calls)
    for req, tag in zip(calls, (1, 2, 3), strict=True):
        assert f"#{tag} [" in texts(req) and texts(req).count(" [bubble_text]") == 1
    assert "Japanese" in calls[0]["system"] and "segments" in calls[0]["system"]
    units = JobPipeline.units(lib.canvas(c.id), lib.regions(c.id))
    assert len(units) >= 4 and all(not (a < 1605 < b) or a < 1450 and b > 1760 for a, b in units)

    # 문절이 저장되고, 웹툰이라 일본어도 가로쓰기
    t2 = next(t for t in lib.translations(job.id, c.id).values() if t.result.translation.startswith("やめてって"))
    assert t2.result.segments == ["やめてって", "言ったでしょ!?"] and t2.font_size > 0

    # 원래 조각으로: 파일 이름·크기 그대로, 글자 없는 4번 조각은 바이트 그대로, 경계에 걸친 말풍선은 양쪽 조각 모두 고침
    out = j.output
    for i in range(1, 5):
        a, b = Image.open(root / "ep1" / f"00{i}.png"), Image.open(out / "ep1" / f"00{i}.png")
        assert a.size == b.size and b.format == "PNG"
    assert (out / "ep1/004.png").read_bytes() == (root / "ep1/004.png").read_bytes()
    src = np.concatenate([np.array(Image.open(root / "ep1" / f"00{i}.png").convert("RGB")) for i in range(1, 5)])
    res = np.concatenate([np.array(Image.open(out / "ep1" / f"00{i}.png").convert("RGB")) for i in range(1, 5)])
    changed = np.any(src != res, axis=2)
    allowed = np.zeros_like(changed)
    for (x0, y0, x1, y1), _, _ in TOON_BUBBLES:
        allowed[y0:y1, x0:x1] = True
    assert changed.any() and not (changed & ~allowed).any()
    assert changed[TOON_PIECE - 40 : TOON_PIECE].any() and changed[TOON_PIECE : TOON_PIECE + 40].any()


def test_strips_follow_chapters_and_cap_height(tmp_path, monkeypatch):
    import kotonoha.importing as I

    root = tmp_path / "b"
    for ep in ("ep1", "ep2"):
        (root / ep).mkdir(parents=True)
        for i in range(3):
            Image.new("RGB", (100, 400)).save(root / ep / f"{i}.png")
    monkeypatch.setattr(I, "STRIP_MAX", 900)
    groups = strips(read_bundle(root))
    assert [[str(p) for p, _, _ in g] for g in groups] == [
        ["ep1/0.png", "ep1/1.png"], ["ep1/2.png"], ["ep2/0.png", "ep2/1.png"], ["ep2/2.png"]]


def test_paged_japanese_target_is_set_vertically(tmp_path):
    """한→일 페이지 만화는 세로쓰기: 열(위→아래)로 그린다."""
    from .fakes import make_bundle

    root, dets = make_bundle(tmp_path / "vol")
    lib = Library(tmp_path / "lib")
    job, _ = enqueue(lib, root, JobSpec(target="ja", pilot=0), source_lang="ko")
    p1 = {"regions": [region(1, translation="今日は早く帰りたい", segments=["今日は", "早く", "帰りたい"])],
          "missing_regions": []}
    p3 = {"regions": [region(1, is_text=False)], "missing_regions": []}
    Runner(lib, FakeProvider({"summary": "s"}, p1, p3), vision=lambda _: FakeVision(dets), fonts=FontBook.for_target,
           inpaint=no_inpaint, sleep=lambda s: None).run()
    assert lib.job(job.id).status == DONE
    c = lib.job_canvases(job.id)[0].canvas
    (t,) = lib.translations(job.id, c.id).values()
    x0, y0, x1, y1 = t.text_bbox
    assert y1 - y0 > x1 - x0  # 세로로 긴 글자 덩어리
    lib.close()


def test_second_target_reuses_the_analysis_and_only_fills_its_policy(toon):
    """한→일·한→영: 번역 언어마다 작업이 하나씩, 작품 분석은 한 번 (영어는 번역 방침만 글로 채운다)."""
    from kotonoha import bible as B
    from kotonoha.importplan import commit_import, plan_import

    root, dets, lib = toon
    plan = plan_import([root], lib).to_dict()
    (pb,) = plan["works"][0]["bundles"]
    assert (pb["format"], pb["source_lang"]) == ("webtoon", "ko")
    ja, en = commit_import(lib, plan, JobSpec(pilot=0), targets=["ja", "en", "ko"])  # 원문과 같은 ko는 건너뜀
    assert (ja.spec.target, en.spec.target) == ("ja", "en") and en.output.name.endswith("[en]")

    analysis = {"summary": "남매 이야기", "stories": [{"id": "s1", "title": "", "summary": ""}],
                "characters": [{"id": "nuna", "name_source": "누나", "name_target": "姉", "description": "누나"}],
                "address_relations": [{"story": "", "from": "jun", "to": "nuna", "speech_level": "존댓말",
                                       "form_of_address": "누나", "target_rendering": "姉さん"}],
                "terms": [], "style_notes": "関西弁は使わない",
                "work_names": {"title_target": "姉の話", "author_target": "", "title_english": "", "author_english": ""}}
    localized = {"characters": [{"id": "nuna", "name_target": "Sis"}],
                 "address_relations": [{"story": "", "from": "jun", "to": "nuna", "target_rendering": "Sis"}],
                 "terms": [], "style_notes": "casual",
                 "work_names": {"title_target": "My Sister's Story", "author_target": "Kim"}}
    fake = FakeProvider(analysis, *(unit_reply(t, "やめて", ["やめて"]) for t in (1, 2, 3)),
                        localized, *(unit_reply(t, "Stop it", []) for t in (1, 2, 3)))
    vision = FakeVision(dets)
    Runner(lib, fake, vision=lambda lang: vision, fonts=FontBook.for_target, inpaint=no_inpaint,
           sleep=lambda s: None).run()
    assert lib.job(ja.id).status == lib.job(en.id).status == DONE
    loc = fake.requests[4]
    assert not has_image(loc) and "English" in loc["system"] and '"name_target": ""' in texts(loc)
    assert "누나" in texts(loc)  # 원작 정보(원문 이름, 설명)는 그대로 넘어간다
    assert "work_names" in loc["system"] and 'lists this work as "' in loc["system"]
    # 작품 분석을 다시 하지 않는 언어도 그 언어의 제목·지은이로 찾힌다 (서재 검색)
    assert lib.work_names(lib.job(en.id).work_id) == {"ja": {"title": "姉の話"},
                                                       "en": {"title": "My Sister's Story", "author": "Kim"}}
    b = B.normalize(lib.bible(lib.job(en.id)))
    assert B.character(b, "nuna")["name_target"] == "Sis" and b["style_notes"] == "casual"
    assert b["address_relations"][0]["target_rendering"] == "Sis"
    assert B.character(B.normalize(lib.bible(lib.job(ja.id))), "nuna")["name_target"] == "姉"
    assert [p.story for p in lib.job_canvases(en.id)] == [p.story for p in lib.job_canvases(ja.id)]
    assert (lib.job(en.id).output / "ep1/001.png").exists()


def test_api_serves_webtoon_pieces_and_takes_target_languages(toon):
    from fastapi.testclient import TestClient

    from kotonoha.server import AppState, create_app

    root, dets, lib = toon
    st = AppState(lib)
    client = TestClient(create_app("t", state=st))
    h = {"X-Kotonoha-Token": "t"}
    plan = client.post("/api/import/plan", json={"paths": [str(root)]}, headers=h).json()
    assert client.post("/api/import/commit", json={"plan": plan, "targets": ["xx"]}, headers=h).status_code == 400
    r = client.post("/api/import/commit", json={"plan": plan, "pilot": False, "targets": ["ja"]}, headers=h).json()
    (job_id,) = r["jobs"]
    vision = FakeVision(dets)
    Runner(lib, FakeProvider(ANALYSIS, *(unit_reply(t, "やめて", ["やめて"]) for t in (1, 2, 3))),
           vision=lambda lang: vision, fonts=FontBook.for_target, inpaint=no_inpaint, sleep=lambda s: None).run()

    (page,) = client.get(f"/api/jobs/{job_id}/pages", headers=h).json()["pages"]
    assert [p["h"] for p in page["parts"]] == [TOON_PIECE] * 4 and page["size"] == [600, TOON_PIECE * 4]
    detail = client.get(f"/api/jobs/{job_id}/pages/{page['canvas_id']}", headers=h).json()
    assert len(detail["parts"]) == 4 and len(detail["regions"]) == 3
    q = {"w": 300, "token": "t"}
    orig = [client.get(f"/api/canvases/{page['canvas_id']}/image", params={**q, "part": k}) for k in range(4)]
    tr = [client.get(f"/api/jobs/{job_id}/pages/{page['canvas_id']}/image", params={**q, "part": k}) for k in range(4)]
    assert all(x.status_code == 200 for x in orig + tr)
    assert tr[3].content == orig[3].content and tr[0].content != orig[0].content  # 4번 조각은 고치지 않았다
    crop = client.get(f"/api/canvases/{page['canvas_id']}/image", params={**q, "crop": "100,1400,500,1800"})
    assert crop.status_code == 200  # 조각 경계에 걸친 자리
    w = client.get("/api/works", headers=h).json()[0]["bundles"][0]
    assert w["format"] == "webtoon" and [j["target"] for j in w["jobs"]] == ["ja"]


def test_sound_effect_notes_go_to_the_calmest_free_side():
    from kotonoha.pipeline import note_ellipse

    rng = np.random.default_rng(0)
    img = np.full((800, 600, 3), 255, np.uint8)
    img[420:800] = rng.integers(0, 255, (380, 600, 3), dtype=np.uint8)  # 아래쪽은 그림이 복잡하다
    sfx = (250.0, 380.0, 350.0, 410.0)
    cx, cy, _, _ = note_ellipse(sfx, img.shape, img)
    assert cy < 380  # 위로
    cx, cy, _, _ = note_ellipse(sfx, img.shape, img, avoid=[(200.0, 300.0, 400.0, 379.0)])  # 위에는 다른 글자
    assert cx > 350 or cx < 250  # 옆으로
    assert note_ellipse(sfx, img.shape)[1] > 410  # 이미지가 없으면 아래


def test_webtoon_strips_use_width_based_text_sizes():
    from kotonoha.typesetting import default_sizes

    assert default_sizes((15655, 1080, 3)) == (54, 24)  # 웹툰 스트립: 폭의 5% / 2.2%
    assert default_sizes((3500, 2400, 3)) == (72, 22)  # 페이지 만화: 짧은 변의 3% / 0.9%
