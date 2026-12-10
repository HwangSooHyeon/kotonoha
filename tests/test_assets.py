"""M8 모델 다운로드 관리: 묶음 단위로 받고 지우고 확인한다. 처음 쓰는 언어의 작업은 그 언어의 묶음을 먼저 받는다."""

import pytest

from kotonoha import assets
from kotonoha.connect import AssetDownload
from kotonoha.jobs import Runner, enqueue
from kotonoha.library import DONE, WAITING, JobSpec, Library
from kotonoha.typesetting import FontBook

from .fakes import BIBLE, PAGE1, PAGE3, FakeProvider, FakeVision, make_bundle, no_inpaint


@pytest.fixture
def cache(tmp_path, monkeypatch):
    """가짜 묶음 하나를 받아 둔 개발용 폴더 (같은 구조)."""
    monkeypatch.setenv("KOTONOHA_DATA_DIR", str(tmp_path / "data"))
    src = tmp_path / "cache"
    files = []
    for name, data in (("models/a.bin", b"aaaa"), ("models/b.bin", b"bbbbbb")):
        (src / name).parent.mkdir(parents=True, exist_ok=True)
        (src / name).write_bytes(data)
        files.append(assets.Asset(name, "https://example.invalid/" + name, assets._sha256(src / name), len(data), "MIT"))
    monkeypatch.setitem(assets.PACKS, "src_xx", files)
    return src, files


def test_packs_cover_every_file_once():
    files = [a for p in assets.PACKS.values() for a in p]
    assert sorted(a.name for a in files) == sorted(a.name for a in assets.ALL)
    assert assets.packs_for("ja", "ko") == ["base", "src_ja", "font_ko"]
    assert {a for p in assets.packs_for("ko", "en") for a in assets.PACKS[p]} == set(assets.needed("ko", "en"))


def test_fetch_a_pack_then_verify_and_remove(cache):
    src, files = cache
    d = AssetDownload(source_dir=src)
    d._fetch(files)
    info = assets.pack_info("src_xx")
    assert info["ready"] and info["size"] == 10 and info["files"][0]["source"] == "example.invalid"
    assets.path(files[1]).write_bytes(b"tamper")  # 크기는 같고 내용이 다름
    assert assets.verify("src_xx") == ["models/b.bin"]
    assert assets.pack_info("src_xx")["partial"]
    assets.remove("src_xx")
    assert assets.pack_info("src_xx")["missing_bytes"] == 10


@pytest.mark.fonts
def test_a_job_fetches_the_files_its_languages_need_first(tmp_path, monkeypatch):
    fetched = []
    fake = assets.Asset("models/new-lang.bin", "https://example.invalid/x", "0" * 64, 3, "MIT")
    monkeypatch.setattr(assets, "needed", lambda s, t: [fake])
    monkeypatch.setattr(assets, "missing", lambda files: [a for a in files if a == fake and not fetched])

    def fetch(files):
        fetched.extend(files)

    root, dets = make_bundle(tmp_path / "vol")
    lib = Library(tmp_path / "lib")
    job, _ = enqueue(lib, root, JobSpec(pilot=0))
    stages = []
    runner = Runner(lib, FakeProvider(BIBLE, PAGE1, PAGE3), vision=lambda _: FakeVision(dets), fonts=FontBook.for_target,
                    inpaint=no_inpaint, sleep=lambda s: None, fetch_assets=fetch)
    runner.events.subscribe(lambda ev: ev.stage and stages.append(ev.stage))
    runner.run()
    assert fetched == [fake] and stages[0] == "assets"
    assert lib.job(job.id).status == DONE
    lib.close()


@pytest.mark.fonts
def test_offline_fetch_makes_the_job_wait_and_retry(tmp_path, monkeypatch):
    fake = assets.Asset("models/new-lang.bin", "https://example.invalid/x", "0" * 64, 3, "MIT")
    monkeypatch.setattr(assets, "needed", lambda s, t: [fake])
    monkeypatch.setattr(assets, "missing", lambda files: [a for a in files if a == fake])

    def offline(files):
        raise OSError("no network")

    root, dets = make_bundle(tmp_path / "vol")
    lib = Library(tmp_path / "lib")
    job, _ = enqueue(lib, root, JobSpec(pilot=0))
    runner = Runner(lib, FakeProvider(), vision=lambda _: FakeVision(dets), fonts=FontBook.for_target,
                    inpaint=no_inpaint, sleep=lambda s: runner.stop(), fetch_assets=offline)
    runner.run()
    j = lib.job(job.id)
    assert j.status == WAITING and j.pause_reason == "transient"
    lib.close()


def test_mirror_first_then_the_pinned_source(tmp_path, monkeypatch):
    """미러가 없거나 내용이 다르면 원래 배포처에서 받는다. 어디서 받든 체크섬이 같아야 쓴다."""
    import hashlib
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    good = b"model-bytes"
    served = {"/orig/m.bin": good, "/mirror/models__m.bin": b"tampered!!!"}
    hits = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            hits.append(self.path)
            body = served.get(self.path)
            self.send_response(200 if body else 404)
            self.end_headers()
            if body:
                self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    monkeypatch.setenv("KOTONOHA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("KOTONOHA_ASSETS_MIRROR", base + "/mirror/")
    a = assets.Asset("models/m.bin", base + "/orig/m.bin", hashlib.sha256(good).hexdigest(), len(good), "MIT")
    try:
        assets.fetch([a])
        assert assets.path(a).read_bytes() == good
        assert hits == ["/mirror/models__m.bin", "/orig/m.bin"]  # 미러의 내용이 달라 원래 배포처로
        assets.path(a).unlink()
        served["/mirror/models__m.bin"] = good
        hits.clear()
        assets.fetch([a])
        assert hits == ["/mirror/models__m.bin"]
    finally:
        srv.shutdown()


def test_a_full_disk_is_told_before_downloading_in_the_screen_language(cache, monkeypatch):
    """받다가 가득 차기 전에 알린다. 오류는 파이썬 오류 이름이 아니라 화면 언어의 할 일로 보인다."""
    import time
    from collections import namedtuple

    from kotonoha import connect as C
    from kotonoha import i18n

    src, files = cache
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(C.shutil, "disk_usage", lambda p: Usage(10**9, 10**9, 1000))
    d = AssetDownload(source_dir=src)
    i18n.set_lang("ko")
    d.start(["src_xx"])
    for _ in range(200):
        if d.state != "running":
            break
        time.sleep(0.01)
    assert d.state == "failed" and d.error.startswith("디스크 공간이 부족합니다")
    assert not any(assets.path(a).exists() for a in files)
