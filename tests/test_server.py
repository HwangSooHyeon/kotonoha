from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kotonoha import __version__
from kotonoha.export import ExportOptions
from kotonoha.jobs import Runner
from kotonoha.library import DONE, PAUSED, QUEUED, RUNNING, Library
from kotonoha.server import AppState, create_app
from kotonoha.typesetting import FontBook

from .fakes import BIBLE, PAGE1, PAGE3, FakeProvider, FakeVision, make_bundle, no_inpaint


def test_health_requires_token():
    client = TestClient(create_app(token="secret"))
    assert client.get("/api/health").status_code == 401
    assert client.get("/api/health", headers={"X-Kotonoha-Token": "wrong"}).status_code == 401


def test_health_reports_version():
    client = TestClient(create_app(token="secret"))
    r = client.get("/api/health", headers={"X-Kotonoha-Token": "secret"})
    assert r.status_code == 200
    assert r.json()["version"] == __version__


def test_serves_ui_when_built(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>Kotonoha</title>")
    client = TestClient(create_app(token="t", ui_dir=tmp_path))
    r = client.get("/")
    assert r.status_code == 200 and "Kotonoha" in r.text


# ---------- 서재·가져오기·작업 API (M3) ----------
H = {"X-Kotonoha-Token": "t"}


class Poked:
    state = "running"

    def __init__(self):
        self.pokes = 0

    def poke(self):
        self.pokes += 1


@pytest.fixture
def api(tmp_path):
    lib = Library(tmp_path / "lib")
    st = AppState(lib, runner=Poked())
    yield TestClient(create_app("t", state=st)), st, lib
    lib.close()


@pytest.mark.fonts
def test_import_then_translate_then_browse_results(api, tmp_path, monkeypatch):
    client, st, lib = api
    root, dets = make_bundle(tmp_path / "vol")

    plan = client.post("/api/import/plan", json={"paths": [str(root)]}, headers=H).json()
    (work,) = plan["works"]
    assert work["title"] == "vol" and work["bundles"][0]["pages"] == 3 and work["work_id"] is None
    cover = client.get("/api/import/cover", params={"source": work["bundles"][0]["source"], "token": "t"})
    assert cover.status_code == 200 and cover.headers["content-type"] == "image/jpeg"
    assert client.get("/api/import/cover", params={"source": "/etc/hosts", "token": "t"}).status_code == 403

    work["title"], work["author"] = "내 작품", "원작가"
    r = client.post("/api/import/commit", json={"plan": plan, "preset": "balanced"}, headers=H).json()
    (job_id,) = r["jobs"]
    assert st.runner.pokes == 1 and lib.job(job_id).status == QUEUED

    (w,) = client.get("/api/works", headers=H).json()
    assert w["title"] == "내 작품" and w["bundles"][0]["job"]["status"] == QUEUED and w["cover"]

    # 작업 실행기 대신 여기서 끝까지 돌린다
    names = {"title_target": "내 작품의 한국어 제목", "author_target": "김작가", "title_english": "My Work",
             "author_english": "원작가"}  # 원문 지은이와 같은 것은 빼고
    Runner(lib, FakeProvider(BIBLE | {"work_names": names}, PAGE1, PAGE3), vision=lambda _: FakeVision(dets),
           fonts=FontBook.for_target, inpaint=no_inpaint).run()
    (w,) = client.get("/api/works", headers=H).json()
    assert w["names"] == ["내 작품의 한국어 제목", "김작가", "My Work"]  # 서재 검색이 이것도 본다
    lib.set_work_names(w["id"], {"ja": {"title": "내 작품", "author": "김작가"}})  # 원문 제목·겹치는 이름은 한 번도 더하지 않는다
    assert client.get("/api/works", headers=H).json()[0]["names"] == ["내 작품의 한국어 제목", "김작가", "My Work"]
    j = client.get(f"/api/jobs/{job_id}", headers=H).json()
    assert j["status"] == DONE and j["fraction"] == 1.0 and j["stage"] == "done" and j["output_exists"]

    pages = client.get(f"/api/jobs/{job_id}/pages", headers=H).json()["pages"]
    assert [p["changed"] for p in pages] == [True, False, False]
    assert pages[0]["flags"] == ["speaker_check"]
    detail = client.get(f"/api/jobs/{job_id}/pages/{pages[0]['canvas_id']}", headers=H).json()
    (reg,) = detail["regions"]
    assert reg["translation"] == "오늘은 일찍 들어가고 싶은데" and reg["treatment"] == "replace" and reg["text_bbox"]

    for p in pages:  # 번역본(내보낸 출력에서)과 원본 미리보기
        img = client.get(f"/api/jobs/{job_id}/pages/{p['canvas_id']}/image", params={"w": 300, "token": "t"})
        orig = client.get(f"/api/canvases/{p['canvas_id']}/image", params={"w": 300, "token": "t"})
        assert img.status_code == orig.status_code == 200
        assert (img.content == orig.content) == (not p["changed"])

    revealed = []
    st.reveal = revealed.append
    assert client.post(f"/api/jobs/{job_id}/reveal", headers=H).status_code == 200
    assert revealed == [lib.job(job_id).output]

    # 내보내기 설정의 「폴더 열기」: 지난 출력이 그 폴더에 있으면 골라 보이고, 다른 폴더면 그 폴더를 연다 (12-11 기기 확인)
    opened = []
    st.open_folder = opened.append
    out = lib.job(job_id).output
    assert client.post(f"/api/jobs/{job_id}/open-folder", headers=H, json={"folder": ""}).status_code == 200
    assert revealed[-1] == out and opened == []
    other = tmp_path / "다른 폴더"
    other.mkdir()
    assert client.post(f"/api/jobs/{job_id}/open-folder", headers=H, json={"folder": str(other)}).status_code == 200
    assert opened == [other]
    link = tmp_path / "바로가기"  # 같은 폴더를 다른 이름(심볼릭 링크)으로 골라도 지난 출력을 골라 보인다
    link.symlink_to(out.parent, target_is_directory=True)
    assert client.post(f"/api/jobs/{job_id}/open-folder", headers=H, json={"folder": str(link)}).status_code == 200
    assert revealed[-1] == out and len(revealed) == 3 and opened == [other]
    (tmp_path / "파일.txt").write_text("x")
    monkeypatch.chdir(tmp_path)  # 상대 경로 「다른 폴더」가 실제로 있어도 받지 않는다. ~도 풀지 않는다(저장도 절대 경로만 받는다)
    for bad in (str(tmp_path / "없음"), "다른 폴더", "~", str(tmp_path / "파일.txt")):  # 없는 폴더, 상대 경로, 폴더가 아닌 것
        assert client.post(f"/api/jobs/{job_id}/open-folder", headers=H, json={"folder": bad}).status_code == 404
    assert opened == [other] and len(revealed) == 3
    # 지난 출력이 없으면 고를 것이 없다: 원본 옆 폴더를 연다
    moved = out.rename(out.with_name("옮김"))
    assert client.post(f"/api/jobs/{job_id}/open-folder", headers=H, json={"folder": "  "}).status_code == 200
    assert opened[-1] == lib.bundle(lib.job(job_id).bundle_id).source.parent and len(revealed) == 3
    moved.rename(out)
    # 사용자 지정 폴더로 내보냈다가 「원본 옆」으로 되돌리면: 원본이 있는 폴더를 연다(지난 출력의 폴더가 아니다) (12-11 리뷰)
    src_dir = lib.bundle(lib.job(job_id).bundle_id).source.parent
    assert client.get(f"/api/jobs/{job_id}", headers=H).json()["source_dir"] == str(src_dir)
    lib.set_export(job_id, ExportOptions(folder=str(other)), other / out.name)
    assert lib.job(job_id).output.parent == other
    assert client.post(f"/api/jobs/{job_id}/open-folder", headers=H, json={"folder": ""}).status_code == 200
    assert opened[-1] == src_dir != other
    assert client.get(f"/api/jobs/{job_id}", headers=H).json()["source_dir"] == str(src_dir)  # 출력이 다른 폴더여도
    assert client.post(f"/api/jobs/{job_id}/open-folder", json={"folder": ""}).status_code in (401, 403)  # 토큰 없이는 안 된다


def test_job_controls_and_auth_resume_all(api, tmp_path):
    client, _, lib = api
    jobs = []
    for name in ("a", "b"):
        root, _ = make_bundle(tmp_path / name)
        plan = client.post("/api/import/plan", json={"paths": [str(root)]}, headers=H).json()
        jobs += client.post("/api/import/commit", json={"plan": plan}, headers=H).json()["jobs"]
    a, b = jobs
    assert client.post(f"/api/jobs/{a}/pause", headers=H).json()["status"] == PAUSED
    assert client.post(f"/api/jobs/{a}/pause", headers=H).status_code == 409
    assert client.post(f"/api/jobs/{a}/resume", headers=H).json()["status"] == QUEUED
    # 로그인 문제로 멈춘 작업 하나를 재개하면 같은 이유로 멈춘 작업이 모두 대기열로
    for j in (a, b):
        lib.pause(j, "auth")
    client.post(f"/api/jobs/{a}/resume", headers=H)
    assert lib.job(b).status == QUEUED
    assert client.post("/api/jobs/999/pause", headers=H).status_code == 404
    assert client.get("/api/status", headers=H).json()["runner"] == "running"


def test_events_stream_requires_token(api):
    client, _, _ = api
    assert client.get("/api/events").status_code == 401


# ---------- 시험 번역과 설정집 API (M4) ----------
@pytest.mark.fonts
def test_pilot_then_bible_screen_then_edit(api, tmp_path):
    from .test_pilot_revision import ANALYSIS, P1

    client, st, lib = api
    root, dets = make_bundle(tmp_path / "vol")
    plan = client.post("/api/import/plan", json={"paths": [str(root)]}, headers=H).json()
    (job_id,) = client.post("/api/import/commit", json={"plan": plan}, headers=H).json()["jobs"]
    assert lib.job(job_id).spec.pilot == 10
    lib._update("UPDATE job SET spec=json_set(spec, '$.pilot', 1) WHERE id=?", (job_id,))  # 3쪽 묶음에서 시험 번역 1쪽
    Runner(lib, FakeProvider(ANALYSIS, P1), vision=lambda _: FakeVision(dets), fonts=FontBook.for_target,
           inpaint=no_inpaint).run()

    j = client.get(f"/api/jobs/{job_id}", headers=H).json()
    assert (j["status"], j["pause_reason"], j["stage"], j["pilot"]) == ("paused", "pilot", "pilot", "pending")
    pages = client.get(f"/api/jobs/{job_id}/pages", headers=H).json()["pages"]
    assert [p["pilot"] for p in pages] == [True, False, False] and {p["story"] for p in pages} == {"s1"}

    work_id = j["work_id"]
    b = client.get(f"/api/works/{work_id}/bible", headers=H).json()
    assert b["version"] == 1 and [c["id"] for c in b["data"]["characters"]] == ["haruto", "mayu"]
    face, line = b["scenes"]["haruto"]
    assert face["kind"] == "face" and line["kind"] == "line" and line["tag"] == 1
    assert b["story_pages"]["s1"] == [{"job_id": job_id, "bundle": "vol", "volume": None, "first": 1, "last": 3,
                                       "pilot": 1}]
    crop = client.get(f"/api/canvases/{face['canvas_id']}/image",
                      params={"w": 120, "crop": ",".join(map(str, face["crop"])), "token": "t"})
    assert crop.status_code == 200 and crop.headers["content-type"] == "image/jpeg"
    assert client.get(f"/api/canvases/{face['canvas_id']}/image", params={"crop": "1,2", "token": "t"}).status_code == 400

    data = b["data"]
    data["characters"][0]["name_target"] = "하룬"
    pre = client.post(f"/api/works/{work_id}/bible/preview", json={"data": data, "base": 1}, headers=H).json()
    assert (pre["lines"], pre["pages"], pre["jobs"]) == (1, 1, [job_id])
    assert pre["changes"] == [{"kind": "name", "key": "haruto", "before": "하루토", "after": "하룬", "what": ""}]
    assert client.post(f"/api/works/{work_id}/bible/preview", json={"data": data, "base": 0}, headers=H).status_code == 409
    pokes = st.runner.pokes
    saved = client.post(f"/api/works/{work_id}/bible", json={"data": data, "base": 1}, headers=H).json()
    assert saved["version"] == 2 and st.runner.pokes == pokes + 1
    assert lib.job(job_id).status == QUEUED  # 시험분의 그 대사를 다시 번역하러

    Runner(lib, FakeProvider({"items": [{"id": 1, "translation": "하룬은 어디 있어?", "memo": ""}]}),
           fonts=FontBook.for_target, inpaint=no_inpaint).run()
    assert client.get(f"/api/jobs/{job_id}", headers=H).json()["stage"] == "pilot"
    assert client.post(f"/api/jobs/{job_id}/approve", headers=H).json()["status"] == QUEUED
    assert client.post(f"/api/jobs/{job_id}/approve", headers=H).status_code == 409


# ---------- 결과 고치기 API (M5) ----------
@pytest.mark.fonts
def test_edit_api_adds_a_region_edits_and_paints(api, tmp_path):
    from kotonoha.jobs import EditWorker

    from .fakes import DRAWN_B, EditVision, make_edit_bundle, region
    from .test_editing import BIBLE, P1, P3

    client, st, lib = api
    root, dets = make_edit_bundle(tmp_path / "vol")
    plan = client.post("/api/import/plan", json={"paths": [str(root)]}, headers=H).json()
    (job_id,) = client.post("/api/import/commit", json={"plan": plan, "pilot": False}, headers=H).json()["jobs"]
    vision = EditVision(dets)
    fake = FakeProvider(BIBLE, P1, P3, {"regions": [region(2, translation="새 말풍선")], "missing_regions": []})
    runner = Runner(lib, fake, vision=lambda _: vision, fonts=FontBook.for_target, inpaint=no_inpaint)
    runner.run()

    class Editor:  # 편집 일꾼 대신: 깨운 작업을 기록하고, 테스트가 직접 끝까지 돌린다
        def __init__(self):
            self.poked = []

        def poke(self, j):
            self.poked.append(j)

    st.editor = Editor()
    worker = EditWorker(runner)
    pages = client.get(f"/api/jobs/{job_id}/pages", headers=H).json()["pages"]
    c1 = pages[0]["canvas_id"]
    v0 = pages[0]["version"]
    base = f"/api/jobs/{job_id}/pages/{c1}"

    r = client.post(f"{base}/regions", json={"box": list(DRAWN_B)}, headers=H).json()
    assert r["tag"] == 2 and st.editor.poked == [job_id]
    new = next(x for x in r["regions"] if x["id"] == 2)
    assert (new["origin"], new["state"]) == ("user", "reading")
    worker.drain(job_id)
    detail = client.get(base, headers=H).json()
    new = next(x for x in detail["regions"] if x["id"] == 2)
    assert (new["state"], new["translation"], new["treatment"]) == ("", "새 말풍선", "replace") and new["area"]
    assert detail["version"] == v0 + 1 and detail["sizes"]["min"] < detail["sizes"]["max"]

    r = client.patch(f"{base}/regions/1", json={"translation": "고침", "size": 30}, headers=H).json()
    one = next(x for x in r["regions"] if x["id"] == 1)
    assert one["translation"] == "고침" and one["edit"] == {"text": True, "size": 30}
    assert client.get(f"/api/jobs/{job_id}/pages", headers=H).json()["pages"][0]["redrawing"]
    # 다시 그리는 동안에도 지난번 번역본을 보여 준다
    assert client.get(f"{base}/image", params={"w": 200, "token": "t"}).status_code == 200
    assert client.patch(f"{base}/regions/1", json={"treatment": "burn"}, headers=H).status_code == 400
    assert client.patch(f"{base}/regions/9", json={"translation": "x"}, headers=H).status_code == 400

    r = client.post(f"{base}/brush", json={"strokes": [{"mode": "erase", "r": 10, "points": [[50, 50], [80, 60]]}]},
                    headers=H).json()
    assert r["brush"]["w"] > 0
    png = client.get(f"/api/canvases/{c1}/brush", params={"token": "t"})
    assert png.status_code == 200 and png.headers["content-type"] == "image/png"
    assert client.delete(f"{base}/brush", headers=H).json()["brush"] is None
    assert client.get(f"/api/canvases/{c1}/brush", params={"token": "t"}).status_code == 404

    r = client.delete(f"{base}/regions/2", headers=H).json()
    assert [x["id"] for x in r["regions"]] == [1]
    worker.drain(job_id)
    assert lib.job(job_id).status == DONE and lib.job(job_id).exported


# ---------- 연결 API (M7) ----------
def test_connect_api_settings_key_and_default_preset(api, tmp_path, monkeypatch):
    from kotonoha import connect as C

    from .test_connect import MemoryKeys

    monkeypatch.setenv("KOTONOHA_DATA_DIR", str(tmp_path / "data"))
    client, st, lib = api
    assert client.get("/api/connect", headers=H).status_code == 501  # 연결 관리자가 없는 엔진 (테스트·자체 시험)
    keys = MemoryKeys()
    st.conn = C.Connection(keys=keys, status=lambda: {"installed": True, "logged_in": True, "subscription": "pro",
                                                     "plan": "pro", "expiring": True, "path": "/x/claude"})
    d = client.get("/api/connect", headers=H).json()
    assert (d["recommended"], d["preset"], d["ready"]) == ("economy", "economy", True)
    assert [p["id"] for p in d["presets"]] == ["quality", "balanced", "economy"]
    s = client.get("/api/status", headers=H).json()
    assert s["ready"] and s["login_expiring"] and not s["notice_seen"]

    assert client.patch("/api/connect", json={"preset": "nope"}, headers=H).status_code == 400
    d = client.patch("/api/connect", json={"preset": "quality", "notice_seen": True}, headers=H).json()
    assert d["preset"] == "quality" and d["notice_seen"]
    assert client.put("/api/connect/api-key", json={"key": "nope"}, headers=H).status_code == 400
    assert client.post("/api/connect/login/code", json={"code": "x"}, headers=H).status_code == 409

    # 가져오기: 프리셋을 고르지 않으면 설정의 기본 프리셋, 직접 고른 조합도 받는다
    root, _ = make_bundle(tmp_path / "vol")
    plan = client.post("/api/import/plan", json={"paths": [str(root)]}, headers=H).json()
    (j1,) = client.post("/api/import/commit", json={"plan": plan}, headers=H).json()["jobs"]
    assert lib.job(j1).spec.translation.model == "opus"  # quality
    root2, _ = make_bundle(tmp_path / "vol2")
    plan = client.post("/api/import/plan", json={"paths": [str(root2)]}, headers=H).json()
    bad = client.post("/api/import/commit", json={"plan": plan, "models": {"analysis": "x:y", "translation": "a:b"}},
                      headers=H)
    assert bad.status_code == 400
    (j2,) = client.post("/api/import/commit", json={"plan": plan, "models": {"analysis": "sonnet:high",
                                                                            "translation": "haiku:low"}},
                        headers=H).json()["jobs"]
    spec = lib.job(j2).spec
    assert (spec.analysis.model, spec.translation.model, spec.translation.effort) == ("sonnet", "haiku", "low")
    assert client.post("/api/compare", json={"source": "/etc"}, headers=H).status_code == 501


def test_export_options_api_checks_values_and_moves_the_output(api, tmp_path):
    client, _, lib = api
    root, _ = make_bundle(tmp_path / "vol")
    job = client.post("/api/import/commit", json={"plan": client.post(
        "/api/import/plan", json={"paths": [str(root)]}, headers=H).json(), "pilot": False}, headers=H).json()["jobs"][0]
    put = lambda o: client.put(f"/api/jobs/{job}/export", json={"options": o}, headers=H)
    assert put({"form": "pdf", "image": "webp"}).status_code == 400
    assert put({"folder": str(tmp_path / "nowhere")}).status_code == 400
    (tmp_path / "out").mkdir()
    j = put({"form": "cbz", "folder": str(tmp_path / "out")}).json()
    assert j["output"] == str(tmp_path / "out" / "vol [ko].cbz") and j["export"]["form"] == "cbz"
    assert lib.work_export(j["work_id"]).form == "cbz"  # 작품의 설정으로 기억
    assert j["work_export"]["form"] == "cbz"  # 시트는 작품의 설정을 보인다 (작품 전체에 같다)
    (tmp_path / "out" / "vol [ko].pdf").write_text("someone else's file")
    assert put({"form": "pdf", "folder": str(tmp_path / "out")}).json()["output"].endswith("vol [ko] (2).pdf")
    # 같은 작품의 다른 권에서 설정을 바꾼 것처럼: 이 권 시트에는 작품의 설정이, 이 권 것(export)은 그대로
    with lib._tx() as db:
        db.execute("UPDATE work SET export=? WHERE id=?", ('{"form": "zip"}', j["work_id"]))
    again = client.get(f"/api/jobs/{job}", headers=H).json()
    assert again["work_export"]["form"] == "zip" and again["export"]["form"] == "pdf"


def test_ui_language_header_sets_engine_messages_and_new_jobs_display_language(api, tmp_path):
    client, _, lib = api
    root, _ = make_bundle(tmp_path / "vol")
    ja = {**H, "X-Kotonoha-Lang": "ja"}
    plan = client.post("/api/import/plan", json={"paths": [str(root), str(tmp_path / "nowhere")]}, headers=ja).json()
    assert plan["skipped"][0]["reason"] == "見つかりません"
    job = client.post("/api/import/commit", json={"plan": plan, "pilot": False}, headers=ja).json()["jobs"][0]
    assert lib.job(job).spec.display == "ja"  # 작품 분석 설명·번역 메모를 일본어로
    en = {**H, "X-Kotonoha-Lang": "en"}
    assert client.post("/api/import/plan", json={"paths": [str(tmp_path / "x")]}, headers=en).json()["skipped"][0][
        "reason"] == "Not found"


def test_jobs_can_leave_the_list_and_works_can_leave_the_library(api, tmp_path):
    client, _, lib = api
    ids = {}
    for name in ("a", "b"):
        root, _ = make_bundle(tmp_path / name)
        plan = client.post("/api/import/plan", json={"paths": [str(root)]}, headers=H).json()
        (ids[name],) = client.post("/api/import/commit", json={"plan": plan}, headers=H).json()["jobs"]
    a, b = ids["a"], ids["b"]
    assert client.post(f"/api/jobs/{a}/hide", headers=H).status_code == 409  # 기다리는 작업
    lib.claim(a)
    lib.finish(a)
    assert client.post(f"/api/jobs/{a}/hide", headers=H).json()["hidden"] is True
    work_a = lib.job(a).work_id
    assert any(w["id"] == work_a for w in client.get("/api/works", headers=H).json())  # 서재에는 남는다
    lib.cancel(b)
    assert client.post("/api/jobs/hide-finished", headers=H).json() == {"hidden": 1}

    work_b = lib.job(b).work_id
    lib._update("UPDATE job SET status=? WHERE id=?", (RUNNING, b))
    assert client.delete(f"/api/works/{work_b}", headers=H).status_code == 409  # 돌고 있다
    assert client.delete(f"/api/works/{work_a}", headers=H).json() == {"deleted": work_a, "kept_bible": False}
    assert [w["id"] for w in client.get("/api/works", headers=H).json()] == [work_b]
    assert client.delete(f"/api/works/{work_a}", headers=H).status_code == 404


def test_bible_files_move_a_series_bible_between_libraries(api, tmp_path):
    import json

    client, st, lib = api
    root, _ = make_bundle(tmp_path / "vol")
    plan = client.post("/api/import/plan", json={"paths": [str(root)]}, headers=H).json()
    plan["works"][0]["title"] = "ブラよろ: 1"
    (jid,) = client.post("/api/import/commit", json={"plan": plan}, headers=H).json()["jobs"]
    work = lib.job(jid).work_id
    lib.save_bible(jid, {"characters": [{"id": "eiji", "name_source": "斉藤英二郎", "name_target": "사이토"}],
                         "terms": [{"source": "研修医", "target": "수련의"}]})
    assert client.get(f"/api/works/{work}", headers=H).json()["has_bible"] is True

    # 내보내기: 저장 대화상자가 고른 곳에, 이름은 제목에서 (파일 이름에 못 쓰는 글자는 뺀다)
    assert client.post(f"/api/works/{work}/bible/export", headers=H).status_code == 501  # 창이 없다
    st.save_as = lambda name: str(tmp_path / name)
    out = client.post(f"/api/works/{work}/bible/export", headers=H).json()
    assert out["path"] == str(tmp_path / "ブラよろ 1.kotonoha-bible.json") and out["targets"] == ["ko"]
    saved = json.loads(Path(out["path"]).read_text(encoding="utf-8"))
    assert saved["format"] == "kotonoha-bible" and saved["work"] == {"title": "ブラよろ: 1", "author": ""}
    assert str(tmp_path) not in json.dumps(saved, ensure_ascii=False)  # 경로·이미지 없이 글만
    st.save_as = lambda name: None
    assert client.post(f"/api/works/{work}/bible/export", headers=H).json() == {"path": None}  # 취소

    # 고른 파일만 읽는다
    assert client.post(f"/api/works/{work}/bible/from-file", json={"path": out["path"]}, headers=H).status_code == 403
    bad = tmp_path / "x.json"
    bad.write_text('{"format": "other"}', encoding="utf-8")
    st.pick = lambda kind: [str(bad)] if kind == "bible" else []
    assert client.post("/api/bible-file/pick", headers=H).status_code == 422
    bad.write_text("[" * 100_000 + "]" * 100_000, encoding="utf-8")  # 지나치게 깊은 중첩 (200KB)
    assert client.post("/api/bible-file/pick", headers=H).status_code == 422

    # 다른 사람이 고친 파일을 합치기 / 덮어쓰기 (초안만 — 저장은 화면의 미리보기·적용으로)
    other = dict(saved, bibles={"ko": {"characters": [{"id": "eiji", "name_source": "斉藤英二郎", "name_target": "사이토 에이지로"},
                                                      {"id": "kita", "name_source": "北", "name_target": "기타"}]}})
    theirs = tmp_path / "theirs.kotonoha-bible.json"
    theirs.write_text(json.dumps(other, ensure_ascii=False), encoding="utf-8")
    st.pick = lambda kind: [str(theirs)]
    picked = client.post("/api/bible-file/pick", headers=H).json()
    assert picked == {"path": str(theirs), "title": "ブラよろ: 1", "author": "", "targets": ["ko"]}
    merged = client.post(f"/api/works/{work}/bible/from-file", json={"path": str(theirs), "mode": "merge"}, headers=H).json()
    names = {c["id"]: c["name_target"] for c in merged["data"]["characters"]}
    assert names == {"eiji": "사이토", "kita": "기타"}  # 지금 표기는 그대로, 새 인물은 더한다
    assert merged["data"]["terms"] == [{"source": "研修医", "target": "수련의", "note": ""}]
    replaced = client.post(f"/api/works/{work}/bible/from-file", json={"path": str(theirs), "mode": "replace"},
                           headers=H).json()
    assert [c["name_target"] for c in replaced["data"]["characters"]] == ["사이토 에이지로", "기타"]
    assert lib.latest_bible(work, "ko").version == 1  # 아직 저장하지 않았다
    en = client.post(f"/api/works/{work}/bible/from-file", json={"path": str(theirs), "target": "en"}, headers=H).json()
    assert en["from_target"] == "ko" and en["data"]["characters"][0]["name_target"] == ""  # 원작 정보만

    # 서재에서 가져오기: 같은 제목이 서재에 있으면 그 작품 설정집 화면으로
    assert client.post("/api/bible-file/import", json={"path": str(theirs)}, headers=H).json() == {
        "action": "open", "work_id": work, "title": "ブラよろ: 1"}

    # 새 컴퓨터: 서재가 비었으면 보관했다가, 같은 만화를 가져오면 이어 쓴다
    assert client.delete(f"/api/works/{work}?keep_bible=false", headers=H).json() == {"deleted": work, "kept_bible": False}
    r = client.post("/api/bible-file/import", json={"path": str(theirs)}, headers=H).json()
    assert r["action"] == "kept" and r["title"] == "ブラよろ: 1"
    assert client.get("/api/works", headers=H).json() == []
    (kept,) = client.get("/api/kept-bibles", headers=H).json()
    assert (kept["id"], kept["targets"]) == (r["work_id"], ["ko"])
    again = client.post("/api/bible-file/import", json={"path": str(theirs)}, headers=H).json()
    assert again == r and lib.latest_bible(r["work_id"], "ko").version == 2  # 같은 보관 작품에 합친다
    again_root, _ = make_bundle(tmp_path / "ブラよろ")  # 파일 이름의 제목이 비슷하면 후보로 (보관한 설정집 표시)
    plan = client.post("/api/import/plan", json={"paths": [str(again_root)]}, headers=H).json()
    assert {"id": r["work_id"], "title": "ブラよろ: 1", "author": "", "kept": True} in plan["works"][0]["candidates"]
    lib._update("UPDATE work SET title=? WHERE id=?", ("ブラよろ", r["work_id"]))
    plan = client.post("/api/import/plan", json={"paths": [str(again_root)]}, headers=H).json()
    assert plan["works"][0]["work_id"] == r["work_id"]  # 제목이 같으면 미리 골라 둔다
    client.post("/api/import/commit", json={"plan": plan}, headers=H)
    assert [w["id"] for w in client.get("/api/works", headers=H).json()] == [r["work_id"]]
    assert client.get("/api/kept-bibles", headers=H).json() == []

    # 보관한 설정집 지우기: 서재에 있는 작품은 여기서 못 지운다
    assert client.delete(f"/api/kept-bibles/{r['work_id']}", headers=H).status_code == 404

    # 보관한 설정집은 지우면 사라진다 (작품 기록까지)
    other_file = tmp_path / "other.kotonoha-bible.json"
    other_file.write_text(json.dumps(dict(other, work={"title": "다른 만화", "author": ""}), ensure_ascii=False),
                          encoding="utf-8")
    st.pick = lambda kind: [str(other_file)]
    client.post("/api/bible-file/pick", headers=H)
    k = client.post("/api/bible-file/import", json={"path": str(other_file)}, headers=H).json()
    assert k["action"] == "kept"
    assert client.delete(f"/api/kept-bibles/{k['work_id']}", headers=H).json() == {"deleted": k["work_id"]}
    assert client.get("/api/kept-bibles", headers=H).json() == []
    with pytest.raises(KeyError):
        lib.work(k["work_id"])
    assert client.delete(f"/api/kept-bibles/{k['work_id']}", headers=H).status_code == 404  # 이미 없다


def test_setup_is_done_once_and_stays_done(api, tmp_path, monkeypatch):
    # 시작하기: 모델·AI 연결·데이터 안내를 다 마치면 setup_done. 그 뒤로는 연결이 끊겨도 다시 가두지 않는다 (12-09)
    from types import SimpleNamespace

    from kotonoha import assets
    from kotonoha import connect as C

    monkeypatch.setenv("KOTONOHA_DATA_DIR", str(tmp_path / "data"))
    client, st, _ = api
    st.conn = C.Connection(status=lambda: {"installed": True, "logged_in": True})
    done = lambda: client.get("/api/status", headers=H).json()["setup_done"]
    # 셋 가운데 하나라도 빠지면 마치지 않았다 (검증 리뷰 12-09: 안내·연결이 빠진 경우를 보지 않았다)
    monkeypatch.setattr(assets, "missing", lambda _: [])
    assert done() is False  # 데이터 안내를 아직 확인하지 않았다
    client.patch("/api/connect", json={"notice_seen": True, "claude_off": True}, headers=H)
    assert done() is False  # AI가 연결되지 않았다
    client.patch("/api/connect", json={"claude_off": False}, headers=H)
    monkeypatch.setattr(assets, "missing", lambda _: [SimpleNamespace(name="base")])
    assert done() is False  # 모델이 아직 없다
    monkeypatch.setattr(assets, "missing", lambda _: [])
    assert done() is True
    assert C.Connection().settings.setup_done  # 마친 순간 저장된다 (다른 설정을 바꾸지 않아도)
    client.patch("/api/connect", json={"claude_off": True}, headers=H)
    s = client.get("/api/status", headers=H).json()
    assert not s["ready"] and s["setup_done"] is True and C.Connection().settings.setup_done  # 저장됐다


def test_people_who_already_have_works_are_not_sent_back_to_first_run(api, tmp_path, monkeypatch):
    from kotonoha import connect as C

    monkeypatch.setenv("KOTONOHA_DATA_DIR", str(tmp_path / "data"))
    client, st, _ = api
    st.conn = C.Connection(status=lambda: {"installed": False, "logged_in": False})
    assert client.get("/api/status", headers=H).json()["setup_done"] is False
    root, _ = make_bundle(tmp_path / "vol")
    plan = client.post("/api/import/plan", json={"paths": [str(root)]}, headers=H).json()
    client.post("/api/import/commit", json={"plan": plan}, headers=H)
    assert client.get("/api/status", headers=H).json()["setup_done"] is True


def test_status_says_ai_when_no_company_is_connected(api, tmp_path, monkeypatch):
    # 서재 알림: 아무 회사도 연결되지 않았으면 Claude가 아니라 「AI」를 연결하라고 한다 (QA 12-09)
    from kotonoha import connect as C

    monkeypatch.setenv("KOTONOHA_DATA_DIR", str(tmp_path / "data"))
    client, st, _ = api
    st.conn = C.Connection(status=lambda: {"installed": True, "logged_in": True})
    assert client.get("/api/status", headers=H).json()["ai_ready"] is True
    client.patch("/api/connect", json={"claude_off": True}, headers=H)
    assert client.get("/api/status", headers=H).json()["ai_ready"] is False


def test_status_reports_what_the_default_profile_uses_and_needs(api, tmp_path, monkeypatch):
    # 검증 리뷰 12-09: ai_ready·uses·need가 상태 응답까지 이어지는지 (GPT만 연결된 경우 포함)
    from kotonoha import connect as C

    monkeypatch.setenv("KOTONOHA_DATA_DIR", str(tmp_path / "data"))
    client, st, _ = api
    st.conn = C.Connection(status=lambda: {"installed": True, "logged_in": True, "expiring": True})
    s = lambda: client.get("/api/status", headers=H).json()
    assert (s()["uses"], s()["need"], s()["login_expiring"]) == (["claude"], [], True)
    client.patch("/api/connect", json={"claude_off": True}, headers=H)
    st.conn.save_openai_key("sk-test-0000", check=lambda k: None)
    d = s()
    # 기본 조합을 고른 적이 없으면 연결된 GPT의 추천을 따른다
    assert d["ai_ready"] is True and (d["uses"], d["need"], d["ready"]) == (["gpt"], [], True)
    assert d["login_expiring"] is False  # Claude를 끊었으면 Claude Code 만료를 알리지 않는다
    client.patch("/api/connect", json={"preset": "balanced"}, headers=H)  # Claude 조합을 고르면 Claude가 필요하다
    d = s()
    assert (d["uses"], d["need"], d["ready"], d["ai_ready"]) == (["claude"], ["claude"], False, True)
    client.patch("/api/connect", json={"preset": "gpt-balanced", "claude_off": False}, headers=H)
    d = s()
    assert (d["uses"], d["need"], d["ready"], d["login_expiring"]) == (["gpt"], [], True, False)


def test_translating_again_uses_the_default_combo_not_claude(api, tmp_path):
    """작업을 모두 취소한 권의 「번역하기」: 설정의 기본 조합·시험 번역 여부를 따른다 (GPT만 연결했는데 Claude로 돌지 않게)."""
    client, st, lib = api

    class Conn:
        def to_dict(self):
            return {"preset": "gpt-balanced", "custom": None, "pilot": False}

    st.conn = Conn()
    root, _ = make_bundle(tmp_path / "vol")
    b = lib.add_bundle(root)
    r = client.post(f"/api/bundles/{b.id}/translate", headers=H, json={"target": "ko"})
    assert r.status_code == 200, r.text
    j = lib.job(r.json()["id"])
    assert j.spec.analysis.model.startswith("gpt-") and j.spec.translation.model.startswith("gpt-")
    assert j.spec.pilot == 0


def test_engine_errors_follow_the_screen_language(api, tmp_path):
    client, st, _ = api
    bad = tmp_path / "x.kotonoha-bible.json"
    bad.write_text("not json")
    st.picked.add(str(bad))
    ja = {**H, "X-Kotonoha-Lang": "ja"}
    r = client.post("/api/bible-file/import", headers=ja, json={"path": str(bad)})
    assert r.status_code == 422 and r.json()["detail"] == "Kotonoha の設定集ファイルではありません。", r.text


def _custom_conn(preset="balanced"):
    class Conn:
        def to_dict(self):
            return {"preset": preset, "pilot": True,
                    "custom": {"analysis": "gpt-6.2-astra:high", "translation": "gpt-6.2-sol:medium"}}

    return Conn()


def test_translating_again_uses_the_saved_custom_combo(api, tmp_path):
    client, st, lib = api
    st.conn = _custom_conn()
    b = lib.add_bundle(make_bundle(tmp_path / "vol")[0])
    j = lib.job(client.post(f"/api/bundles/{b.id}/translate", headers=H, json={"target": "ko"}).json()["id"])
    assert (j.spec.analysis.model, j.spec.translation.model) == ("gpt-6.2-astra", "gpt-6.2-sol")


def test_a_preset_the_screen_picks_wins_over_the_saved_custom_combo(api, tmp_path):
    client, st, lib = api
    st.conn = _custom_conn()
    b = lib.add_bundle(make_bundle(tmp_path / "vol")[0])
    r = client.post(f"/api/bundles/{b.id}/translate", headers=H, json={"target": "ko", "preset": "balanced"})
    j = lib.job(r.json()["id"])
    assert not j.spec.analysis.model.startswith("gpt-") and not j.spec.translation.model.startswith("gpt-")


def test_every_api_route_requires_the_token(api):
    """화면 밖(브라우저의 다른 페이지 등)에서 127.0.0.1의 엔진을 부르지 못하게: /api 경로는 모두 토큰을 검사한다."""
    client, _, _ = api
    from fastapi.routing import APIRoute

    routes = [r for r in client.app.routes if isinstance(r, APIRoute) and r.path.startswith("/api/")]
    assert len(routes) > 40
    unguarded = [r.path for r in routes if not any(d.call.__name__ == "require_token" for d in r.dependant.dependencies)]
    assert unguarded == []


def test_more_engine_errors_follow_the_screen_language(api, tmp_path):
    client, st, lib = api
    ja = {**H, "X-Kotonoha-Lang": "ja"}
    newer = tmp_path / "new.kotonoha-bible.json"
    newer.write_text('{"format": "kotonoha-bible", "version": 999, "bibles": {}}')
    st.picked.add(str(newer))
    r = client.post("/api/bible-file/import", headers=ja, json={"path": str(newer)})
    assert r.status_code == 422 and "アプリを更新してください" in r.json()["detail"]

    b = lib.add_bundle(make_bundle(tmp_path / "vol")[0])
    from kotonoha.library import JobSpec

    j = lib.create_job(b.id, JobSpec(), tmp_path / "vol [ko]")
    r = client.post(f"/api/jobs/{j.id}/approve", headers=ja)
    assert r.status_code == 409 and "ジョブの状態が変わった" in r.json()["detail"]
    r = client.put(f"/api/jobs/{j.id}/export", headers=ja, json={"options": {"folder": str(tmp_path / "gone")}})
    assert r.status_code == 400 and r.json()["detail"].startswith("保存先のフォルダが見つかりません")
    lib.cancel(j.id)
    r = client.put(f"/api/jobs/{j.id}/export", headers=ja, json={"options": {}})
    assert r.status_code == 409 and r.json()["detail"] == "キャンセルしたジョブです。"


def test_stopping_a_revision_exports_what_is_left_without_queueing_it_again(api, tmp_path):
    client, st, lib = api
    from kotonoha.library import DONE, JobSpec

    pokes = []

    class Editor:
        def poke(self, job_id, requeue=True):
            pokes.append((job_id, requeue))

    st.editor = Editor()
    b = lib.add_bundle(make_bundle(tmp_path / "vol")[0])
    j = lib.create_job(b.id, JobSpec(), tmp_path / "vol [ko]")
    lib.claim(j.id)
    lib.finish(j.id)
    lib.reopen(j.id)  # 설정집을 고쳐 다시 대기열에 든 끝난 작업
    assert client.post(f"/api/jobs/{j.id}/cancel", headers=H).status_code == 200
    assert lib.job(j.id).status == DONE
    assert pokes == [(j.id, False)]  # 밀린 내보내기만 맡기고, 지금 못 하면 대기열로 돌리지 않는다


def test_an_unknown_preset_or_combo_is_explained_in_the_screen_language(api, tmp_path):
    client, st, lib = api
    ko = {**H, "X-Kotonoha-Lang": "ko"}
    b = lib.add_bundle(make_bundle(tmp_path / "vol")[0])
    r = client.post(f"/api/bundles/{b.id}/translate", headers=ko, json={"target": "ko", "preset": "no-such"})
    assert r.status_code == 400 and r.json()["detail"].startswith("이 버전에 없는 모델 조합입니다")
    st.conn = _custom_conn()
    st.conn.to_dict = lambda: {"custom": {"analysis": "nope:high", "translation": "nope:high"}}
    r = client.post(f"/api/bundles/{b.id}/translate", headers=ko, json={"target": "ko"})
    assert r.status_code == 400 and r.json()["detail"].startswith("이 버전에서 쓸 수 없는 모델 조합입니다")


@pytest.mark.parametrize("route", ["add", "remove", "merge", "paint", "clear"])
def test_region_and_brush_routes_redraw_the_other_languages_of_the_volume(api, tmp_path, route, monkeypatch):
    client, st, lib = api
    from kotonoha.library import JobSpec

    b = lib.add_bundle(make_bundle(tmp_path / "vol")[0])
    ko = lib.create_job(b.id, JobSpec(), tmp_path / "vol [ko]")
    en = lib.create_job(b.id, JobSpec(target="en"), tmp_path / "vol [en]")
    poked = []
    st.edited = poked.append
    import kotonoha.editing as E

    base = f"/api/jobs/{ko.id}/pages/1"
    calls = {"add": ("add_region", lambda: client.post(f"{base}/regions", headers=H, json={"box": [0, 0, 5, 5]})),
             "remove": ("remove_region", lambda: client.delete(f"{base}/regions/1", headers=H)),
             "merge": ("merge_regions", lambda: client.post(f"{base}/regions/merge", headers=H, json={"tags": [1, 2]})),
             "paint": ("paint", lambda: client.post(f"{base}/brush", headers=H, json={"strokes": []})),
             "clear": ("clear_brush", lambda: client.delete(f"{base}/brush", headers=H))}
    name, call = calls[route]
    monkeypatch.setattr(E, name, lambda *a, **k: 1)  # 편집 자체는 test_editing이 본다: 여기서는 어떤 작업을 깨우는지만
    r = call()
    assert sorted(poked) == sorted([ko.id, en.id]), r.text


def test_open_folder_never_launches_an_app_bundle(monkeypatch):
    # 이름이 .app인 폴더를 그냥 open하면 앱이 실행된다 → macOS는 Finder로 연다
    from kotonoha import server

    calls = []
    monkeypatch.setattr(server.subprocess, "run", lambda cmd, **kw: calls.append(cmd))
    app = Path("/x/Some.app")
    for plat, cmd in (("darwin", ["open", "-a", "Finder", str(app)]), ("win32", ["explorer", str(app)]),
                      ("linux", ["xdg-open", str(app)])):
        monkeypatch.setattr(server.sys, "platform", plat)
        server.open_folder(app)
        assert calls[-1] == cmd


def test_errors_a_person_can_see_follow_the_screen_language(api, tmp_path):
    # 12-11 기기 확인: 결과 폴더를 지운 뒤 「위치 열기」를 누르니 "output not found"가 영어로 나왔다
    client, _, lib = api
    root, _ = make_bundle(tmp_path / "vol")
    job = client.post("/api/import/commit", json={"plan": client.post(
        "/api/import/plan", json={"paths": [str(root)]}, headers=H).json(), "pilot": False}, headers=H).json()["jobs"][0]
    import shutil
    out = lib.job(job).output
    if out.exists():
        shutil.rmtree(out) if out.is_dir() else out.unlink()
    ja, en = {**H, "X-Kotonoha-Lang": "ja"}, {**H, "X-Kotonoha-Lang": "en"}
    r = client.post(f"/api/jobs/{job}/reveal", headers=ja)
    assert r.status_code == 404 and r.json()["detail"].startswith("翻訳結果が見つかりません")
    r = client.put(f"/api/jobs/{job}/export", json={"options": {"folder": "relative"}}, headers=en)
    assert r.status_code == 400 and r.json()["detail"].startswith("Enter the full path")
    r = client.post("/api/jobs/9999/reveal", headers={**H, "X-Kotonoha-Lang": "ko"})  # 그새 지운 것
    assert r.status_code == 404 and r.json()["detail"].startswith("이미 지웠거나")


def test_every_engine_error_shown_on_screen_is_translated():
    # 화면에 보이는 오류는 모두 tr(…) (세 언어). 남은 영어는 화면에 오지 않는 것뿐: 그림 주소(<img>), 개발용 연결, 토큰, 잘못 부른 주소.
    # str(e)는 그 자리에서 이미 tr로 만든 글을 넘긴다 (AI 연결·조합 비교·연결 설정·내보내기 설정. 12-11에 하나씩 확인)
    import re
    src = (Path(__file__).parents[1] / "src" / "kotonoha" / "server.py").read_text(encoding="utf-8")
    raw = re.findall(r"HTTPException\((?:status_code=)?\d+, (?:detail=)?(?!tr\()([^\n]+)", src)
    internal = {'"invalid token")', '"not rendered")', '"no window")', '"no connection manager")', '"no backdrop image")',
                '"no comparison service")', '"notices")', '"no updater")', "action)", "pack)", '"no brush")', "str(e))"}
    assert {r.removesuffix(" from e") for r in raw} <= internal, sorted(set(raw) - internal)
    assert "raise HTTPException(404, str(e))" not in src
    assert 'ValueError(f"unknown target' not in src  # 조합 비교도 str(e)로 화면에 간다 (12-11 리뷰: 하나 남아 있었다)
    export = (Path(__file__).parents[1] / "src" / "kotonoha" / "export.py").read_text(encoding="utf-8")
    for msg in ("PDF cannot hold WebP", "must be an absolute path", "refusing to overwrite"):
        assert msg not in export


def test_library_card_when_the_original_is_gone(api, tmp_path):
    """원본 폴더를 옮기거나 지우면 그 권의 그림을 못 읽는다: 표지는 원본이 남은 권에서, 다 없으면 표지 없음.
    서재 카드는 깨진 그림 대신 몇 권의 원본이 없는지 보인다 (2026-12-11 사용자: 서재에 깨진 그림)."""
    client, _, _ = api
    v1, _ = make_bundle(tmp_path / "작품 1권")
    v2, _ = make_bundle(tmp_path / "작품 2권")
    plan = client.post("/api/import/plan", json={"paths": [str(v1), str(v2)]}, headers=H).json()
    assert [len(w["bundles"]) for w in plan["works"]] == [2]
    client.post("/api/import/commit", json={"plan": plan, "preset": "balanced"}, headers=H)

    def work():
        (w,) = client.get("/api/works", headers=H).json()
        return w, {b["volume"]: b for b in w["bundles"]}

    w, b = work()
    assert w["missing_sources"] == 0 and w["cover"] == b[1]["cover"] and b[1]["source_exists"]
    assert client.get(f"/api/canvases/{w['cover']}/image", params={"token": "t"}).status_code == 200

    v1.rename(tmp_path / "옮김")  # 1권 원본이 사라짐 → 표지는 2권에서
    w, b = work()
    assert w["missing_sources"] == 1 and not b[1]["source_exists"] and b[1]["cover"] is None
    assert w["cover"] == b[2]["cover"] and w["cover"] is not None
    assert client.get(f"/api/canvases/{w['cover']}/image", params={"token": "t"}).status_code == 200

    v2.rename(tmp_path / "옮김2")  # 다 사라짐 → 표지 없음 (깨진 그림을 부르지 않는다)
    w, b = work()
    assert w["missing_sources"] == 2 and w["cover"] is None and b[2]["cover"] is None
    assert client.get("/api/works/{}".format(w["id"]), headers=H).json()["cover"] is None
