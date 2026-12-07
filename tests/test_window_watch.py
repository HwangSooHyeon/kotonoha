"""회색 창 대비 (window_watch): 끄는 동안 여러 번 바뀌어도 끝에 한 번만 다시 그리고, 기록은 크면 갈아 둔다."""

import threading
import time

from kotonoha.window_watch import MAX_LOG, Recorder, Settler


def test_settler_runs_once_after_the_last_poke():
    calls = []
    done = threading.Event()
    s = Settler(0.05, lambda: (calls.append(time.monotonic()), done.set()))
    start = time.monotonic()
    for _ in range(10):  # 끄는 동안 화면이 여러 번 바뀐다
        s.poke()
        time.sleep(0.01)
    last = time.monotonic()
    assert done.wait(1)
    time.sleep(0.1)
    assert len(calls) == 1 and calls[0] - last >= 0.04 and calls[0] - start >= 0.1


def test_recorder_appends_lines_and_rotates_a_big_log(tmp_path):
    log = tmp_path / "logs" / "window.log"
    Recorder(log).write("screen screen=LG scale=1")
    Recorder(log).write("repaint")
    lines = log.read_text().splitlines()
    assert len(lines) == 2 and lines[0].endswith("screen screen=LG scale=1")
    log.write_text("x" * (MAX_LOG + 1))
    Recorder(log).write("start")
    assert (tmp_path / "logs" / "window.1.log").exists() and log.read_text().splitlines()[0].endswith("start")
