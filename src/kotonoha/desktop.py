"""앱 진입점: 엔진 서버를 띄우고 pywebview 창으로 화면을 연다.

    kotonoha                  # 배포본과 같은 방식: 빈 포트 + 새 토큰, 화면은 ui/dist
    kotonoha --dev            # 개발: 엔진은 8765 포트/토큰 'dev', 화면은 Vite 개발 서버(5173)
    kotonoha --self-test      # 창 없이 서버를 띄워 /api/health 를 확인하고 종료 (CI용)
    kotonoha --self-test-ui   # 실제 창을 띄워 화면이 엔진 상태를 표시하는지 확인하고 닫음 (M0 완료 기준)
"""

from __future__ import annotations

import argparse
import json
import secrets
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

import uvicorn

from . import APP_NAME, __version__
from .server import create_app

DEV_PORT = 8765
VITE_URL = "http://localhost:5173"


def resource_dir() -> Path:
    """배포본(PyInstaller)에서는 압축이 풀린 자원 폴더, 개발 중에는 저장소 루트."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Engine:
    def __init__(self, port: int, token: str, ui_dir: Path | None):
        config = uvicorn.Config(create_app(token, ui_dir), host="127.0.0.1", port=port, log_level="warning")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.port, self.token = port, token

    def start(self, timeout: float = 15.0) -> None:
        self.thread.start()
        deadline = time.monotonic() + timeout
        while not self.server.started:
            if time.monotonic() > deadline:
                raise RuntimeError("engine did not start")
            time.sleep(0.05)

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5)


def health(port: int, token: str) -> dict:
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/health", headers={"X-Kotonoha-Token": token})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.load(r)


# 화면(App.tsx)이 엔진 상태를 표시한 요소. data-engine 값: pending | ok | error
_READ_ENGINE_STATUS = """
(() => {
  const el = document.querySelector('[data-engine]');
  return el ? { state: el.dataset.engine, text: el.textContent } : { state: 'missing', text: '' };
})()
"""


def probe_ui(window, timeout: float) -> dict:
    """창의 페이지가 다 뜬 뒤, 화면이 엔진 상태를 표시할 때까지 DOM을 읽는다."""
    import webview

    if not window.events.loaded.wait(timeout):
        return {"ui": "not-loaded", "renderer": webview.renderer}
    deadline = time.monotonic() + timeout
    status = {"state": "missing", "text": ""}
    while time.monotonic() < deadline:
        status = window.evaluate_js(_READ_ENGINE_STATUS) or status
        if status["state"] in ("ok", "error"):
            break
        time.sleep(0.2)
    return {"ui": status["state"], "ui_text": status["text"], "renderer": webview.renderer}


def report(result: dict, out: Path | None) -> None:
    print(json.dumps(result))  # ASCII로: 윈도우 콘솔/파이프의 코드 페이지와 상관없이 출력된다
    if out:
        out.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    # 윈도우 창 모드 exe(PyInstaller)에서는 sys.stdout/stderr가 None이라 로깅·uvicorn이 깨질 수 있다.
    # TODO(M2): 앱 데이터 폴더의 로그 파일로 보낸다.
    import os

    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115

    ap = argparse.ArgumentParser(prog="kotonoha")
    ap.add_argument("--dev", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--self-test-ui", action="store_true")
    ap.add_argument("--self-test-out", type=Path, help="결과 JSON을 파일로도 쓴다 (윈도우 창 모드 exe는 표준 출력이 없다)")
    ap.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    a = ap.parse_args(argv)

    ui_dir = resource_dir() / "ui" / "dist"
    if a.dev:
        port, token = DEV_PORT, "dev"
    else:
        port, token = free_port(), secrets.token_urlsafe(24)

    engine = Engine(port, token, None if a.dev else ui_dir)
    engine.start()

    if a.self_test:
        try:
            info = health(port, token)
            ui_ok = (ui_dir / "index.html").exists()
            report({"health": info, "ui_bundled": ui_ok}, a.self_test_out)
            return 0 if ui_ok or a.dev else 1
        finally:
            engine.stop()

    import webview  # 창이 필요할 때만 불러온다 (self-test/CI에서는 GUI 없이)

    url = VITE_URL if a.dev else f"http://127.0.0.1:{port}/"
    window = webview.create_window(
        APP_NAME, f"{url}?token={token}&port={port}", width=1280, height=820, min_size=(960, 640)
    )
    outcome: dict = {}

    def run_ui_probe() -> None:
        try:
            outcome.update(probe_ui(window, timeout=60))
        finally:
            window.destroy()

    try:
        if a.self_test_ui:
            webview.start(run_ui_probe)
        else:
            webview.start()
    finally:
        engine.stop()

    if a.self_test_ui:
        outcome["frozen"] = bool(getattr(sys, "frozen", False))
        report(outcome, a.self_test_out)
        return 0 if outcome.get("ui") == "ok" else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
