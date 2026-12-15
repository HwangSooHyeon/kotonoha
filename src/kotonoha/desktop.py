"""앱 진입점: 엔진 서버를 띄우고 pywebview 창으로 화면을 연다.

    kotonoha                  # 배포본과 같은 방식: 빈 포트 + 새 토큰, 화면은 ui/dist
    kotonoha 원고.zip ...      # 열면서 가져오기 미리보기를 띄움 ("이 앱으로 열기"와 같은 경로)
    kotonoha --dev            # 개발: 엔진은 8765 포트/토큰 'dev', 화면은 Vite 개발 서버(5173)
    kotonoha --self-test      # 창 없이 서버를 띄워 /api/health 를 확인하고 종료 (CI용)
    kotonoha --self-test-ui   # 실제 창을 띄워 화면이 엔진 상태를 표시하는지 확인하고 닫음 (M0 완료 기준)
    kotonoha --self-test-drop 원고.zip  # 창에 파일을 놓은 것처럼 해서 가져오기 미리보기가 뜨는지 확인 (M3)

앱 안에서 작업 실행기가 계속 돈다(BackgroundRunner). 창에 파일·폴더를 끌어다 놓으면 pywebview가 받은 전체 경로를
화면에 drop 알림으로 보내고, 화면이 가져오기 미리보기를 연다. 자체 시험은 임시 저장소를 써서 사용자 데이터를 건드리지 않는다.
"""

from __future__ import annotations

import argparse
import json
import secrets
import socket
import sqlite3
import sys
import threading
import time
import urllib.request
from contextlib import suppress
from pathlib import Path

import uvicorn

from . import APP_NAME, __version__
from .i18n import tr
from .server import AppState, Hub, create_app

DEV_PORT = 8765
VITE_URL = "http://localhost:5173"


def resource_dir() -> Path:
    """배포본(PyInstaller)에서는 압축이 풀린 자원 폴더, 개발 중에는 저장소 루트."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]


def window_icon() -> str | None:
    """Linux 창 아이콘 (GTK). macOS·Windows는 앱 꾸러미·exe의 아이콘을 쓴다."""
    if not sys.platform.startswith("linux"):
        return None
    for p in (resource_dir() / "icons" / "icon-512.png", resource_dir() / "packaging" / "icons" / "icon-512.png"):
        if p.is_file():
            return str(p)
    return None


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Engine:
    def __init__(self, port: int, token: str, ui_dir: Path | None, state: AppState | None = None):
        app = create_app(token, ui_dir, state)
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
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


def connection_deps() -> dict:
    """묶은 앱에 연결에 필요한 것이 들어갔는지 (자체 시험): API SDK, 운영체제 키체인 백엔드."""
    out: dict = {}
    try:
        import anthropic

        out["anthropic"] = anthropic.__version__
    except Exception as e:  # noqa: BLE001 — 시험 결과로 보고한다
        out["anthropic"] = f"error: {type(e).__name__}: {e}"
    try:
        import keyring

        k = keyring.get_keyring()
        out["keyring"] = f"{type(k).__module__}.{type(k).__name__}"
    except Exception as e:  # noqa: BLE001
        out["keyring"] = f"error: {type(e).__name__}: {e}"
    return out


def _sweep(lib) -> None:
    try:
        lib.sweep_files()
    except (OSError, sqlite3.Error) as e:  # 치우기는 다음에 켤 때 다시 해도 된다
        print(f"sweep_files failed: {e!r}", file=sys.stderr)


def make_state(self_test: bool, library: Path | None = None) -> AppState:
    """서재와 작업 실행기. 자체 시험은 임시 저장소에서 실행기 없이."""
    import tempfile
    from dataclasses import asdict

    from .library import Library

    if self_test:
        return AppState(Library(Path(tempfile.mkdtemp(prefix="kotonoha-selftest-"))))
    import os

    from .connect import Connection
    from .jobs import BackgroundRunner, EditWorker, Runner
    from .library import PAUSED

    hub = Hub()
    lib = Library.open(library)
    if not self_test:
        # 작품을 지울 때 막 쓰인 조각 파일은 남겨 둔다(library.FILE_GRACE). 켤 때 뒤에서 오래된 것만 치운다.
        threading.Thread(target=_sweep, args=(lib,), name="sweep-files", daemon=True).start()
    holder: dict = {}

    def changed(what: str) -> None:
        hub.publish("connect", {"what": what})
        conn = holder.get("conn")
        signed_in = conn is not None and ((what == "login" and conn.login.state == "done")
                                         or (what == "chatgpt" and conn.chatgpt_login.state == "done"))
        if signed_in:
            # 브라우저에서 로그인을 마쳤다: 앱 창을 앞으로 (Claude·ChatGPT 같게)
            if (st := holder.get("state")) is not None and st.focus is not None:
                with suppress(Exception):
                    st.focus()
            # 로그인이 끝났다: 로그인 문제로 멈춘 작업을 대기열로 돌리고 실행기를 깨운다
            for j in lib.jobs():
                if j.status == PAUSED and j.pause_reason == "auth":
                    lib.resume(j.id)
            if holder.get("bg") is not None:
                holder["bg"].poke()

    src = os.environ.get("KOTONOHA_ASSETS_FROM")  # 개발용: 같은 구조로 받아 둔 폴더에서 복사
    conn = Connection(changed, assets_from=Path(src) if src else None)
    holder["conn"] = conn
    runner = Runner(lib, conn.switch, fetch_assets=conn.download.fetch_for_job)  # 처음 쓰는 언어면 그때 받는다
    runner.events.subscribe(lambda ev: hub.publish("job", asdict(ev)))
    bg = BackgroundRunner(runner, on_state=lambda s: hub.publish("runner", {"state": s}))
    holder["bg"] = bg
    # 결과를 고치면 대기열과 따로 바로 (이 앱의 실행기가 저장소 잠금을 가졌을 때만. 아니면 대기열로 넘긴다)
    editor = EditWorker(runner, can_run=lambda: bg.state == "running", on_requeue=bg.poke)
    from .assets import data_dir
    from .compare import CompareService

    compare = CompareService(data_dir() / "compare", runner, on_change=lambda d: hub.publish("compare", d))
    from .updates import Updater

    updater = Updater(__version__, data_dir() / "updates", on_change=lambda: hub.publish("update", {}))
    holder["state"] = st = AppState(lib, hub, bg, editor=editor, conn=conn, compare=compare, updater=updater)
    return st


def attach_window(state: AppState, window) -> threading.Event:
    """창이 생긴 뒤: 파일 고르기 대화상자와 끌어다 놓기를 엔진에 잇는다. 반환: 끌어다 놓기 준비 끝 신호."""
    import webview
    from webview.dom import DOMEventHandler

    def pick(kind: str) -> list[str]:
        if kind == "folder":
            r = window.create_file_dialog(webview.FileDialog.FOLDER, allow_multiple=True)
        elif kind == "bible":
            r = window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=False,
                                          file_types=(tr("설정집 (*.json)", "Series bible (*.json)", "設定集 (*.json)"),
                                                      tr("모든 파일 (*.*)", "All files (*.*)", "すべてのファイル (*.*)")))
        elif kind == "image":
            exts = "*.jpg;*.jpeg;*.png;*.webp" + (";*.heic" if sys.platform == "darwin" else "")  # backdrop.py
            r = window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=False,
                                          file_types=(tr(f"이미지 ({exts})", f"Images ({exts})", f"画像 ({exts})"),
                                                      tr("모든 파일 (*.*)", "All files (*.*)", "すべてのファイル (*.*)")))
        else:
            r = window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True,
                                          file_types=(tr("만화 (*.zip;*.cbz)", "Comics (*.zip;*.cbz)", "漫画 (*.zip;*.cbz)"),
                                                      tr("모든 파일 (*.*)", "All files (*.*)", "すべてのファイル (*.*)")))
        return list(r or [])

    def on_drop(e: dict) -> None:
        state.drops_seen += 1
        files = (e.get("dataTransfer") or {}).get("files") or []
        paths = [f["pywebviewFullPath"] for f in files if f.get("pywebviewFullPath")]
        if paths:
            state.hub.publish("drop", {"paths": paths})

    ready = threading.Event()

    def on_loaded() -> None:
        if not ready.is_set():  # 한 번만 (화면은 한 페이지짜리라 다시 불러올 일이 거의 없다)
            window.dom.document.events.drop += DOMEventHandler(on_drop, prevent_default=True)
            ready.set()

    def save_as(name: str) -> str | None:
        r = window.create_file_dialog(webview.FileDialog.SAVE, save_filename=name)
        if isinstance(r, (list, tuple)):
            r = r[0] if r else None
        return str(r) if r else None

    state.pick = pick
    state.save_as = save_as
    window.events.loaded += on_loaded
    return ready


def bring_to_front(window, platform: str = sys.platform, win_front=None) -> None:
    """앱 창을 앞으로 가져온다 (브라우저 로그인이 끝났을 때). 최소화돼 있으면 되살린다."""
    if platform == "win32":
        # Windows는 창을 Win32로 직접 부른다. pywebview의 on_top은 다른 스레드에서 폼 속성(TopMost)을 바로 바꾸는데,
        # 그동안 파이썬 잠금(GIL)을 쥔 채 창 스레드를 기다린다. 창 스레드가 마침 파이썬 처리기(창 활성화 등)를 돌리려
        # 하면 서로 기다려 앱이 "응답 없음"이 되고, 로그인 콜백을 기다리던 브라우저 탭도 멈춘다
        # (Windows QA 2026-12-14: Claude·ChatGPT 로그인 직후). ctypes 호출은 GIL을 놓는다.
        (win_front or _win_front)()
        return
    with suppress(Exception):
        window.restore()
    with suppress(Exception):
        window.show()
    if platform == "darwin":
        import AppKit
        from PyObjCTools import AppHelper

        AppHelper.callAfter(lambda: AppKit.NSApp.activateIgnoringOtherApps_(True))
        return

    def nudge() -> None:  # Linux: 잠깐 맨 위에 두었다 푼다 (포커스를 빼앗지 못하는 창 관리자도 보이게는 된다)
        with suppress(Exception):
            window.on_top = True
            time.sleep(0.3)
            window.on_top = False

    threading.Thread(target=nudge, name="kotonoha-focus", daemon=True).start()


def _win_front() -> None:
    """우리 프로세스의 보이는 창을 찾아 최소화를 풀고 앞으로. Windows가 포커스를 넘겨주지 않으면 작업 표시줄 단추가 깜박인다."""
    import ctypes
    import os

    user32 = ctypes.windll.user32
    found: list[int] = []
    pid = os.getpid()

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def each(hwnd, _):
        owner = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
            found.append(hwnd)
            return False
        return True

    with suppress(Exception):
        user32.EnumWindows(each, None)
        if not found:
            return
        hwnd = ctypes.c_void_p(found[0])
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)


APP_MUTEX = "Kotonoha.App"  # packaging/windows/kotonoha.iss의 제거 프로그램이 이 이름으로 앱이 켜져 있는지 본다
_mutex = None  # 프로세스가 끝날 때까지 쥐고 있는다 (끝나면 Windows가 놓는다)


def hold_app_mutex(platform: str = sys.platform) -> None:
    """Windows: 켜져 있다는 표시. 켜진 채로 제거하면 잠긴 파일이 남으므로 제거 프로그램이 먼저 닫는다."""
    global _mutex
    if platform != "win32" or _mutex is not None:
        return
    import ctypes

    with suppress(Exception):
        _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, APP_MUTEX)


def open_paths_when_ready(state: AppState, paths: list[Path], timeout: float = 60) -> None:
    """화면이 알림(SSE)을 받기 시작하면 끌어다 놓은 것과 같은 알림을 보낸다."""

    def wait_and_send() -> None:
        deadline = time.monotonic() + timeout
        while state.hub.subscribers == 0 and time.monotonic() < deadline:
            time.sleep(0.1)
        state.hub.publish("drop", {"paths": [str(p) for p in paths]})

    threading.Thread(target=wait_and_send, daemon=True).start()


def log_to_file() -> None:
    """창 모드 배포본은 표준 출력이 없다. 오류 기록은 PC에만 남긴다 (product-decisions "데이터와 저장")."""
    from .assets import data_dir

    logs = data_dir() / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / "kotonoha.log"
    if log.exists() and log.stat().st_size > 5_000_000:
        log.replace(logs / "kotonoha.1.log")
    stream = open(log, "a", encoding="utf-8", buffering=1)  # noqa: SIM115 — 앱이 끝날 때까지 쓴다
    sys.stdout = sys.stderr = stream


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


def attach_watch(window, self_test: bool) -> None:
    """회색 창 대비: 창이 보이면 화면 변화를 기록하고 조용해지면 다시 그리게 한다 (window_watch). 자체 시험에서는 뺀다."""
    if self_test:
        return
    from .assets import data_dir
    from .window_watch import watch

    window.events.shown += lambda: watch(window, data_dir() / "logs" / "window.log")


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


_DISPATCH_DROP = """
(() => {
  window.__kotonohaErrors = window.__kotonohaErrors || [];
  if (!window.__kotonohaErrorHook) {
    window.__kotonohaErrorHook = true;
    window.addEventListener('error', (e) => window.__kotonohaErrors.push(String(e.message)));
  }
  const dt = new DataTransfer();
  dt.items.add(new File([''], %s));
  document.dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));
  return true;
})()
"""
# WebView2: pywebview는 drop 때 파일 객체를 네이티브로 넘겨 경로를 받는다(FilesDropped). 자바스크립트로 만든 파일은
# 실제 파일이 아니라서 이 단계가 실패할 수 있다. 자체 시험에서는 이 운영체제 쪽 단계를 위 (이름, 경로) 주입으로 대신한다.
_STUB_FILES_DROPPED = """
(() => {
  if (window.chrome && chrome.webview && chrome.webview.postMessageWithAdditionalObjects) {
    chrome.webview.postMessageWithAdditionalObjects = () => {};
    return true;
  }
  return false;
})()
"""
_READ_ERRORS = "(() => (window.__kotonohaErrors || []).slice(0, 5))()"
_READ_DIALOG = "(() => { const d = document.querySelector('[role=dialog]'); return d ? d.textContent : ''; })()"


def probe_drop(window, state: AppState, drop_ready: threading.Event, path: Path, timeout: float) -> dict:
    """창에 파일을 끌어다 놓은 것처럼 한다: 운영체제 쪽이 기록하는 (이름, 경로)를 pywebview에 넣고 DOM drop 이벤트를
    보낸다. 그 뒤로는 실제 경로 그대로다 (pywebview → 우리 drop 처리 → SSE → 화면의 가져오기 미리보기)."""
    import webview
    from webview.dom import _dnd_state

    deadline = time.monotonic() + timeout
    if not window.events.loaded.wait(timeout) or not drop_ready.wait(timeout):
        return {"drop": "not-loaded", "renderer": webview.renderer}
    while state.hub.subscribers == 0 and time.monotonic() < deadline:  # 화면이 알림을 받을 준비가 될 때까지
        time.sleep(0.1)
    diag: dict = {"renderer": webview.renderer, "subscribers": state.hub.subscribers, "stubbed": False}

    def drop_once() -> None:
        _dnd_state["paths"].append((path.name, str(path)))
        window.evaluate_js(_DISPATCH_DROP % json.dumps(path.name))

    drop_once()
    retry_at = time.monotonic() + 5
    text = ""
    while time.monotonic() < deadline:
        text = window.evaluate_js(_READ_DIALOG) or ""
        if path.name in text:
            return {"drop": "ok", "dialog": text[:300], **diag, "drops_seen": state.drops_seen}
        if not diag["stubbed"] and state.drops_seen == 0 and time.monotonic() > retry_at:
            diag["js_errors_before_stub"] = window.evaluate_js(_READ_ERRORS)
            diag["stubbed"] = bool(window.evaluate_js(_STUB_FILES_DROPPED))
            drop_once()
        time.sleep(0.2)
    return {"drop": "missing", "dialog": text[:300], **diag, "drops_seen": state.drops_seen,
            "js_errors": window.evaluate_js(_READ_ERRORS)}


def report(result: dict, out: Path | None) -> None:
    print(json.dumps(result))  # ASCII로: 윈도우 콘솔/파이프의 코드 페이지와 상관없이 출력된다
    if out:
        out.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="kotonoha")
    ap.add_argument("--dev", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--self-test-ui", action="store_true")
    ap.add_argument("--self-test-drop", type=Path, metavar="PATH")
    ap.add_argument("--library", type=Path, help="작품 저장소 폴더 (기본: 앱 데이터 폴더의 library)")
    ap.add_argument("--self-test-out", type=Path, help="결과 JSON을 파일로도 쓴다 (윈도우 창 모드 exe는 표준 출력이 없다)")
    ap.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    ap.add_argument("paths", nargs="*", type=Path, help="열면서 가져올 zip·CBZ·폴더")
    a = ap.parse_args(argv)
    self_test = a.self_test or a.self_test_ui or a.self_test_drop is not None
    hold_app_mutex()
    if sys.platform.startswith("linux"):  # 시스템 프로그램이 묶은 라이브러리를 쓰지 않게, 시스템 GTK·WebKitGTK를 쓰게 (linux.py)
        from . import linux

        linux.prepare()
    # 창 모드 exe(PyInstaller)에서는 sys.stdout/stderr가 None이라 로깅·uvicorn이 깨진다 → 로그 파일로.
    # 자체 시험은 결과를 표준 출력과 --self-test-out 파일로 내므로 건드리지 않는다.
    if not self_test and (sys.stdout is None or getattr(sys, "frozen", False)):
        log_to_file()
    if sys.stdout is None or sys.stderr is None:
        import os

        sys.stdout = sys.stdout or open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
        sys.stderr = sys.stderr or open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115

    ui_dir = resource_dir() / "ui" / "dist"
    if a.dev:
        port, token = DEV_PORT, "dev"
    else:
        port, token = free_port(), secrets.token_urlsafe(24)

    state = make_state(self_test, a.library)
    engine = Engine(port, token, None if a.dev else ui_dir, state)
    engine.start()

    if a.self_test:
        try:
            info = health(port, token)
            ui_ok = (ui_dir / "index.html").exists()
            from .updates import installed

            report({"health": info, "ui_bundled": ui_ok, "connect": connection_deps(), "installed": installed()},
                   a.self_test_out)
            return 0 if ui_ok or a.dev else 1
        finally:
            engine.stop()

    if sys.platform.startswith("linux") and (msg := linux.check()) is not None:
        engine.stop()  # 화면이 없거나 WebKitGTK가 없다: 무엇을 할지 알리고 끝낸다 (linux.check)
        if a.self_test_ui or a.self_test_drop is not None:
            report({"ui": "error", "error": msg}, a.self_test_out)
        else:
            linux.tell(msg)
        return 1

    import webview  # 창이 필요할 때만 불러온다 (self-test/CI에서는 GUI 없이)

    url = VITE_URL if a.dev else f"http://127.0.0.1:{port}/"
    from . import titlebar

    frame = "&frame=inset" if titlebar.inset_frame() else ""  # macOS: 신호등을 화면 띠 안에 (titlebar)
    window = webview.create_window(
        APP_NAME, f"{url}?token={token}&port={port}{frame}", width=1280, height=820, min_size=(960, 640)
    )
    titlebar.attach(window)
    drop_ready = attach_window(state, window)
    attach_watch(window, self_test)
    if state.runner is not None and not self_test:
        from . import notify

        notify.attach(window, state.runner.runner.events, state.lib)  # 끝남·실패·확인할 때 알림 (OS 알림)
    if state.runner is not None:
        state.runner.start()
    if state.editor is not None:
        state.editor.start()
    if a.paths and not self_test:
        open_paths_when_ready(state, [p.resolve() for p in a.paths])
    state.quit = window.destroy  # 업데이트 설치 파일을 연 뒤 앱을 닫는다
    state.focus = lambda: bring_to_front(window)
    if state.updater is not None and not self_test and state.conn is not None and state.conn.settings.check_updates:
        threading.Thread(target=state.updater.check, name="kotonoha-update-check", daemon=True).start()
    outcome: dict = {}

    def run_ui_probe() -> None:
        try:
            outcome.update(probe_ui(window, timeout=60))
        finally:
            window.destroy()

    def run_drop_probe() -> None:
        try:
            outcome.update(probe_drop(window, state, drop_ready, a.self_test_drop.resolve(), timeout=60))
        finally:
            window.destroy()

    try:
        if a.self_test_ui:
            webview.start(run_ui_probe)
        elif a.self_test_drop is not None:
            webview.start(run_drop_probe)
        else:
            webview.start(menu=titlebar.app_menu(window), icon=window_icon())
    finally:
        if state.editor is not None:
            state.editor.stop()
        if state.runner is not None:
            state.runner.stop()
        engine.stop()

    if a.self_test_ui or a.self_test_drop is not None:
        outcome["frozen"] = bool(getattr(sys, "frozen", False))
        report(outcome, a.self_test_out)
        ok = outcome.get("ui") == "ok" if a.self_test_ui else outcome.get("drop") == "ok"
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
