import pytest
from fastapi.testclient import TestClient

from kotonoha import __version__
from kotonoha.jobs import Runner
from kotonoha.library import DONE, PAUSED, QUEUED, Library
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
def test_import_then_translate_then_browse_results(api, tmp_path):
    client, st, lib = api
    root, dets = make_bundle(tmp_path / "vol")

    plan = client.post("/api/import/plan", json={"paths": [str(root)]}, headers=H).json()
    (work,) = plan["works"]
    assert work["title"] == "vol" and work["bundles"][0]["pages"] == 3 and work["work_id"] is None
    cover = client.get("/api/import/cover", params={"source": work["bundles"][0]["source"], "token": "t"})
    assert cover.status_code == 200 and cover.headers["content-type"] == "image/jpeg"
    assert client.get("/api/import/cover", params={"source": "/etc/hosts", "token": "t"}).status_code == 403

    work["title"] = "내 작품"
    r = client.post("/api/import/commit", json={"plan": plan, "preset": "balanced"}, headers=H).json()
    (job_id,) = r["jobs"]
    assert st.runner.pokes == 1 and lib.job(job_id).status == QUEUED

    (w,) = client.get("/api/works", headers=H).json()
    assert w["title"] == "내 작품" and w["bundles"][0]["job"]["status"] == QUEUED and w["cover"]

    # 작업 실행기 대신 여기서 끝까지 돌린다
    Runner(lib, FakeProvider(BIBLE, PAGE1, PAGE3), vision=lambda _: FakeVision(dets), fonts=FontBook.for_target,
           inpaint=no_inpaint).run()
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
    (tmp_path / "out" / "vol [ko].pdf").write_text("someone else's file")
    assert put({"form": "pdf", "folder": str(tmp_path / "out")}).json()["output"].endswith("vol [ko] (2).pdf")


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
