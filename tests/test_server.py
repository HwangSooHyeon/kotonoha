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
    Runner(lib, FakeProvider(BIBLE, PAGE1, PAGE3), vision=lambda _: FakeVision(dets), fonts=FontBook.korean,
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
    Runner(lib, FakeProvider(ANALYSIS, P1), vision=lambda _: FakeVision(dets), fonts=FontBook.korean,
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
           fonts=FontBook.korean, inpaint=no_inpaint).run()
    assert client.get(f"/api/jobs/{job_id}", headers=H).json()["stage"] == "pilot"
    assert client.post(f"/api/jobs/{job_id}/approve", headers=H).json()["status"] == QUEUED
    assert client.post(f"/api/jobs/{job_id}/approve", headers=H).status_code == 409
