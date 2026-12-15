"""Windows QA(2026-12-14)에서 나온 문제들: 콘솔 창, 로그인 뒤 멈춤, 폴더 열기, 보통·굵게."""

import importlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

from kotonoha import console


# ---------- 콘솔 창 ----------
def test_console_programs_start_without_a_window_on_windows(monkeypatch):
    try:
        monkeypatch.setattr(sys, "platform", "win32")
        assert importlib.reload(console).NO_WINDOW == {"creationflags": 0x08000000}  # CREATE_NO_WINDOW
        monkeypatch.setattr(sys, "platform", "darwin")
        assert importlib.reload(console).NO_WINDOW == {}  # 다른 OS에서는 아무것도 넘기지 않는다
    finally:
        monkeypatch.undo()
        importlib.reload(console)


@pytest.fixture
def flagged(monkeypatch):
    """NO_WINDOW에 표시를 넣고, 하위 프로세스에 넘어간 인자를 모은다."""
    seen: list[dict] = []
    mark = {"creationflags": 12345}
    from kotonoha import connect
    from kotonoha.ai import claude_cli

    monkeypatch.setattr(connect, "NO_WINDOW", mark)
    monkeypatch.setattr(claude_cli, "NO_WINDOW", mark)

    def run(cmd, **kw):
        seen.append(kw)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    class Popen:
        def __init__(self, cmd, **kw):
            seen.append(kw)
            raise OSError("not started")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(subprocess, "Popen", Popen)
    return seen


def test_claude_status_install_login_and_translation_hide_the_console(flagged):
    from kotonoha import connect
    from kotonoha.ai.claude_cli import ClaudeCodeCLI

    connect._run(["claude", "--version"])  # 상태 보기
    connect.Installer(command=["powershell", "-c", "x"]).start()  # 설치
    connect.Login().start(exe="claude")  # 로그인
    with pytest.raises(Exception):  # noqa: B017 — 빈 출력은 오류다. 넘긴 인자만 본다
        ClaudeCodeCLI("claude").complete("sys", [], {}, "claude-sonnet-4-5", "low")  # 번역
    assert len(flagged) == 4 and all(kw.get("creationflags") == 12345 for kw in flagged)


# ---------- 폴더 열기 ----------
def test_reveal_passes_the_path_quoted_to_explorer(monkeypatch):
    from kotonoha import server

    calls = []
    monkeypatch.setattr(server.sys, "platform", "win32")
    monkeypatch.setattr(server.subprocess, "run", lambda cmd, **kw: calls.append(cmd))
    p = Path("C:/Users/me/Downloads/ブラックジャックによろしく 1巻 (16p) [ko].zip")
    server.reveal_in_file_manager(p)
    # 목록이면 "/select,경로"가 통째로 따옴표에 싸여 탐색기가 문서 폴더를 연다: 문자열로, 경로만 따옴표에
    assert calls == [f'explorer /select,"{p}"']


# ---------- 로그인 뒤 창을 앞으로 ----------
class Window:
    def __init__(self):
        self.touched: list[str] = []

    def restore(self):
        self.touched.append("restore")

    def show(self):
        self.touched.append("show")

    @property
    def on_top(self):
        return False

    @on_top.setter
    def on_top(self, v):  # Windows에서는 다른 스레드에서 폼 속성을 바꾸다 창 스레드와 서로 기다린다
        self.touched.append(f"on_top={v}")


def test_windows_brings_the_window_forward_without_touching_pywebview():
    from kotonoha.desktop import bring_to_front

    w, called = Window(), []
    bring_to_front(w, platform="win32", win_front=lambda: called.append(1))
    assert called == [1] and w.touched == []


def test_linux_still_nudges_on_top(monkeypatch):
    import time

    from kotonoha import desktop

    w = Window()
    monkeypatch.setattr(desktop.time, "sleep", lambda _s: None)
    desktop.bring_to_front(w, platform="linux")
    deadline = time.monotonic() + 2
    while len(w.touched) < 4 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert w.touched == ["restore", "show", "on_top=True", "on_top=False"]


# ---------- 보통·굵게 ----------
def test_choosing_bold_in_the_editor_picks_a_heavier_font():
    from kotonoha.typesetting import FontBook

    fb = FontBook.korean()
    name = lambda c: Path(c.faces[0].path).stem
    assert name(fb.chain("dialogue", None, chosen=True)) == "NotoSerifKR-Bold"  # 보통
    assert name(fb.chain("shout", None, chosen=True)) == "NotoSansKR-Bold"  # 굵게: 한 단계 굵게
    assert name(fb.chain("shout")) == "NotoSerifKR-Bold"  # 고르지 않았으면 그대로 (못 재면 본명조 Bold)


def test_the_editor_choice_reaches_the_font_book(tmp_path, monkeypatch):
    from kotonoha.pipeline import RegionStyle
    from kotonoha.typesetting import FontBook
    from tests.fakes import FakeProvider
    from tests.test_narrow_bubble import render

    seen = []
    real = FontBook.chain
    monkeypatch.setattr(FontBook, "chain", lambda self, role, weight=None, chosen=False:
                        seen.append((role, chosen)) or real(self, role, weight, chosen))
    render(tmp_path / "a", "구급차 도착!!", FakeProvider({"items": []}), RegionStyle(role="shout"))
    assert seen and all(s == ("shout", True) for s in seen)
    seen.clear()
    render(tmp_path / "b", "구급차 도착!!", FakeProvider({"items": []}))
    assert seen and not any(chosen for _, chosen in seen)


# ---------- 제거 프로그램 ----------
ISS = Path(__file__).resolve().parents[1] / "packaging" / "windows" / "kotonoha.iss"


def test_uninstaller_looks_for_the_mutex_the_app_holds():
    from kotonoha import desktop

    assert f"AppMutex = '{desktop.APP_MUTEX}'" in ISS.read_text(encoding="utf-8")


def test_uninstaller_deletes_data_only_when_asked_and_never_the_install_folder():
    iss = ISS.read_text(encoding="utf-8")
    assert "if not UninstallSilent then" in iss  # 조용한 제거(업데이트·관리 도구)는 묻지도 지우지도 않는다
    assert "and DeleteData then" in iss
    assert "DelTree(ExpandConstant('{localappdata}\\Kotonoha')" in iss
    assert "DelTree(ExpandConstant('{app}" not in iss  # 사용자가 고른 설치 폴더를 통째로 지우지 않는다


def test_app_mutex_is_only_held_on_windows(monkeypatch):
    from kotonoha import desktop

    monkeypatch.setattr(desktop, "_mutex", None)
    desktop.hold_app_mutex(platform="darwin")
    assert desktop._mutex is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 뮤텍스")
def test_app_mutex_is_visible_to_other_processes(monkeypatch):
    import ctypes

    from kotonoha import desktop

    monkeypatch.setattr(desktop, "_mutex", None)
    monkeypatch.setattr(desktop, "APP_MUTEX", f"Kotonoha.Test.{os.getpid()}")  # 같은 프로세스의 다른 시험이 main()으로 이미 쥐었을 수 있다
    k32 = ctypes.windll.kernel32
    assert not k32.OpenMutexW(0x00100000, False, desktop.APP_MUTEX)  # SYNCHRONIZE
    desktop.hold_app_mutex()
    try:
        h = k32.OpenMutexW(0x00100000, False, desktop.APP_MUTEX)
        assert h
        k32.CloseHandle(h)
    finally:
        k32.CloseHandle(desktop._mutex)
