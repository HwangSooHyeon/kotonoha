"""회색 창 대비 (window_watch): 끄는 동안 여러 번 바뀌어도 끝에 한 번만 다시 그리고, 기록은 크면 갈아 둔다."""

import threading
import time
from pathlib import Path

import pytest

from kotonoha.window_watch import _NOTES, MAX_LOG, Recorder, Settler, _since_launch, should_settle


def test_settler_runs_once_after_the_last_poke():
    calls = []
    done = threading.Event()
    s = Settler(0.05, lambda: (calls.append(time.monotonic()), done.set()))
    start = time.monotonic()
    for _ in range(10):  # 끄는 동안 화면이 여러 번 바뀐다
        s.poke()
        last = time.monotonic()  # 마지막 신호 시각 (잠든 뒤가 아니라 바로 그때)
        time.sleep(0.01)
    assert done.wait(1)
    time.sleep(0.1)
    assert len(calls) == 1 and calls[0] - last >= 0.045 and calls[0] - start >= 0.1


def test_recorder_appends_lines_and_rotates_a_big_log(tmp_path):
    log = tmp_path / "logs" / "window.log"
    Recorder(log).write("screen screen=LG scale=1")
    Recorder(log).write("repaint")
    lines = log.read_text().splitlines()
    assert len(lines) == 2 and lines[0].endswith("screen screen=LG scale=1")
    log.write_text("x" * (MAX_LOG + 1))
    Recorder(log).write("start")
    assert (tmp_path / "logs" / "window.1.log").exists() and log.read_text().splitlines()[0].endswith("start")


@pytest.mark.parametrize(("kind", "visible", "was", "expect"), [
    ("screen", True, True, True),  # 다른 화면으로 넘어감
    ("backing", True, True, True),  # 배율이 바뀜 (Retina ↔ 외부 모니터)
    ("occlusion", True, False, True),  # 가려졌던 창이 다시 보임
    ("occlusion", True, True, False),  # 보이던 창이 계속 보임
    ("occlusion", False, True, False),  # 가려짐: 보일 때 다시 그린다
    ("other", True, False, False),
])
def test_repaint_is_scheduled_after_screen_scale_or_reappearing(kind, visible, was, expect):
    assert should_settle(kind, visible, was) is expect


class _Event:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, fn):
        self.handlers.append(fn)
        return self


def test_the_app_window_is_watched_but_self_tests_are_not(monkeypatch, tmp_path):
    import inspect

    from kotonoha import desktop, window_watch

    seen = []
    monkeypatch.setattr(window_watch, "watch", lambda w, path: seen.append((w, path.name)))
    monkeypatch.setattr("kotonoha.assets.data_dir", lambda: tmp_path)
    win = type("Win", (), {})()
    win.events = type("Events", (), {})()
    win.events.shown = _Event()
    desktop.attach_watch(win, self_test=True)
    assert win.events.shown.handlers == []
    desktop.attach_watch(win, self_test=False)
    for fn in win.events.shown.handlers:
        fn()
    assert seen == [(win, "window.log")]
    # 앱을 띄우는 길이 실제로 이것을 부른다
    assert "attach_watch(window, self_test)" in inspect.getsource(desktop.main)


def test_focus_changes_are_logged_without_repainting():
    # 12-11: 켠 직후 클릭이 먹지 않는다는 보고 → 창이 앞(키 창)이 된 때와 밀려난 때를 남긴다. 다시 그리기는 걸지 않는다
    assert _NOTES["NSWindowDidBecomeKeyNotification"] == "key" and _NOTES["NSWindowDidResignKeyNotification"] == "unkey"
    assert not should_settle("key", True, False) and not should_settle("unkey", True, True)
    src = (Path(__file__).parents[1] / "src" / "kotonoha" / "window_watch.py").read_text(encoding="utf-8")
    assert "key={bool(nswin.isKeyWindow())} active={bool(AppKit.NSApp.isActive())}" in src
    assert 'rec.write(f"start {describe()} launched={_since_launch():.2f}s")' in src


def test_launch_time_counts_from_app_start_below_a_second(monkeypatch):
    # 12-11 리뷰: ps etime은 1초 단위라 0.3초와 0.9초를 가르지 못했다 → 앱 코드가 시작된 때부터 잰다
    from kotonoha import desktop

    monkeypatch.setattr(desktop, "STARTED", time.monotonic() - 0.42)
    assert 0.42 <= _since_launch() < 1.0
