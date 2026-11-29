from fastapi.testclient import TestClient

from kotonoha import __version__
from kotonoha.server import create_app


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
