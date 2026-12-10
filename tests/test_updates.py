"""M8 업데이트 확인: 켤 때 최신 릴리스를 보고, 누르면 설치 파일을 받아(체크섬 확인) 연다. 작업 중이면 미룬다."""

import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from kotonoha.updates import Updater, asset_name, newer, parse_version


def test_versions_compare_with_release_candidates():
    assert newer("1.0.0", "0.9.9") and newer("v1.0.0", "1.0.0-rc.2") and newer("1.0.0-rc.2", "1.0.0-rc.1")
    assert not newer("1.0.0", "1.0.0") and not newer("0.9", "1.0.0")
    assert parse_version("1.2") == (1, 2, 0, 1, 0)
    assert asset_name("v1.0.0", "darwin") == "Kotonoha-1.0.0-macos-arm64.dmg"
    assert asset_name("1.0.0", "win32") == "Kotonoha-1.0.0-windows-x64-setup.exe"


@pytest.fixture
def release():
    """가짜 GitHub: 릴리스 API, 설치 파일, SHA256SUMS.txt"""
    files = {"/Kotonoha-1.1.0-windows-x64-setup.exe": b"installer-bytes" * 1000}
    sums = "".join(f"{hashlib.sha256(v).hexdigest()}  {k[1:]}\n" for k, v in files.items())
    files["/SHA256SUMS.txt"] = sums.encode()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            base = f"http://127.0.0.1:{self.server.server_port}"
            if self.path == "/latest":
                body = json.dumps({"tag_name": "v1.1.0", "html_url": base + "/page", "body": "notes",
                                   "assets": [{"name": k[1:], "browser_download_url": base + k} for k in files]}).encode()
            elif self.path in files:
                body = files[self.path]
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", files
    srv.shutdown()


def wait_for(u, *states, timeout=5.0):
    end = time.time() + timeout
    while u.state not in states and time.time() < end:
        time.sleep(0.02)
    return u.state


def test_check_download_verify_then_install_waits_for_running_jobs(release, tmp_path):
    base, files = release
    opened, quit_ = [], []
    u = Updater("1.0.0", tmp_path, api=base + "/latest", platform="win32", opener=opened.append,
                is_installed=lambda: True)
    d = u.check()
    assert d["state"] == "available" and d["latest"]["version"] == "1.1.0" and d["can_install"]
    u.download()
    assert wait_for(u, "ready", "failed") == "ready"
    assert u.file.read_bytes() == files["/Kotonoha-1.1.0-windows-x64-setup.exe"]

    busy = [True]
    u.install(lambda: busy[0], lambda: quit_.append(1))
    assert u.state == "waiting" and not opened  # 번역 작업이 끝날 때까지 미룬다
    busy[0] = False
    assert wait_for(u, "installing", timeout=8) == "installing"
    assert opened == [u.file] and quit_ == [1]


def test_up_to_date_and_offline(release, tmp_path):
    base, _ = release
    assert Updater("1.1.0", tmp_path, api=base + "/latest").check()["state"] == "none"
    d = Updater("1.0.0", tmp_path, api="http://127.0.0.1:9/nothing").check()
    assert d["state"] == "failed" and d["error"]


def test_a_tampered_download_is_rejected(release, tmp_path):
    base, files = release
    files["/Kotonoha-1.1.0-windows-x64-setup.exe"] = b"something else"
    u = Updater("1.0.0", tmp_path, api=base + "/latest", platform="win32", opener=lambda p: None,
                is_installed=lambda: True)
    u.check()
    u.download()
    assert wait_for(u, "ready", "failed") == "failed" and "checksum" in u.error.lower() or "체크섬" in u.error
    assert not list(tmp_path.glob("*.exe"))


def test_a_failed_install_says_so_in_the_screen_language(release, tmp_path):
    from kotonoha import i18n

    base, _ = release

    def broken(path):
        raise OSError("cannot open")

    u = Updater("1.0.0", tmp_path, api=base + "/latest", platform="win32", opener=broken, is_installed=lambda: True)
    u.check()
    u.download()
    assert wait_for(u, "ready", "failed") == "ready"
    i18n.set_lang("ko")
    u.install(lambda: False, None)
    assert wait_for(u, "failed", timeout=8) == "failed" and u.error.startswith("업데이트를 설치하지 못했습니다")


def test_an_offline_update_check_says_so_in_the_screen_language(tmp_path):
    from kotonoha import i18n

    i18n.set_lang("ko")
    d = Updater("1.0.0", tmp_path, api="http://127.0.0.1:9/nothing").check()
    assert d["state"] == "failed" and "인터넷 연결을 확인한 뒤" in d["error"]
