"""회색 창 대비 (macOS): 창이 다른 화면으로 넘어갈 때 기록을 남기고, 조용해지면 웹뷰를 한 번 다시 그리게 한다.

창을 손으로 끌며 배율이 다른 모니터(Retina 2배 ↔ 외부 1배) 경계를 빠르게 오가면, 가끔 웹뷰(WKWebView)가 내용을 그리지
않고 창 바탕 회색만 남았다(2026-12-07, 두 번). 그때도 엔진·화면 코드·WebKit 프로세스는 모두 살아 있었고, 창을 MacBook
화면으로 옮기면 돌아왔다. 코드로 창을 옮겨서는 재현되지 않아 조건을 확정하지 못했다.

- 기록: 화면·배율·가림 상태가 바뀔 때마다 logs/window.log에 시각과 함께 한 줄. 다시 그리게 한 뒤에는 페이지가 보는
  상태(document.visibilityState)도 남긴다. 다음에 회색이 되면 이 기록으로 직전 상황을 본다.
- 복구: 화면·배율이 바뀌거나 가려졌던 창이 다시 보이게 된 뒤 SETTLE초 동안 더 바뀌지 않으면, 웹뷰 크기를 1px 줄였다가
  되돌리고 다시 그리기를 요청한다. MacBook 화면으로 옮기면 돌아오던 것(새 배율로 다시 그림)을 앱이 스스로 하게 한다.
  끄는 동안에는 하지 않는다(마지막 변화 뒤 한 번).
- 앞으로 옴(12-11): 창이 앞(키 창)이 되고 밀려날 때도 남긴다. 켠 직후 클릭이 먹지 않는다는 보고가 있어, 그때 창이
  앞에 있었는지(key·active)를 보려고. 앞으로 오지 못했다면 첫 클릭들은 창을 깨우는 데 쓰인다.
"""

from __future__ import annotations

import contextlib
import sys
import threading
import time
from pathlib import Path

SETTLE = 0.4  # 마지막 변화 뒤 이만큼 조용하면 다시 그린다 (초)
MAX_LOG = 1_000_000

_NOTES = {
    "NSWindowDidChangeScreenNotification": "screen",
    "NSWindowDidChangeBackingPropertiesNotification": "backing",
    "NSWindowDidChangeOcclusionStateNotification": "occlusion",
    "NSWindowDidBecomeKeyNotification": "key",
    "NSWindowDidResignKeyNotification": "unkey",
}


def _since_launch() -> float:
    """프로세스가 시작된 뒤 지난 초 (ps etime). 새 빌드를 처음 켤 때 늦게 떠서 창이 앞으로 오지 못하는지 본다."""
    try:
        import os
        import subprocess

        out = subprocess.run(["ps", "-o", "etime=", "-p", str(os.getpid())], check=False, capture_output=True, text=True,
                             timeout=2).stdout
        return _etime_seconds(out)
    except Exception:  # noqa: BLE001 — 기록용일 뿐
        return -1.0


def _etime_seconds(etime: str) -> float:
    """ps etime([[dd-]hh:]mm:ss) → 초."""
    days, _, rest = etime.strip().rpartition("-")
    parts = [int(p) for p in rest.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    h, m, sec = parts
    return (int(days) if days else 0) * 86400 + h * 3600 + m * 60 + sec


def should_settle(kind: str, visible: bool, was_visible: bool) -> bool:
    """이 알림 뒤에 다시 그릴 차례를 잡는가: 화면·배율이 바뀌었거나, 가려졌던 창이 다시 보이게 됐을 때."""
    return kind in ("screen", "backing") or (kind == "occlusion" and visible and not was_visible)


class Recorder:
    """window.log에 한 줄씩. 크면 한 번 갈아 둔다."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > MAX_LOG:
            path.replace(path.with_suffix(".1.log"))
        self.lock = threading.Lock()

    def write(self, line: str) -> None:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S") + f".{int(time.time() * 1000) % 1000:03d}"
        with self.lock, open(self.path, "a", encoding="utf-8") as f:
            f.write(f"{stamp} {line}\n")


class Settler:
    """마지막 신호 뒤 delay초 동안 조용하면 action을 한 번 부른다 (끄는 동안 여러 번 와도 끝에 한 번)."""

    def __init__(self, delay: float, action):
        self.delay, self.action = delay, action
        self.timer: threading.Timer | None = None
        self.lock = threading.Lock()

    def poke(self) -> None:
        with self.lock:
            if self.timer is not None:
                self.timer.cancel()
            self.timer = threading.Timer(self.delay, self.action)
            self.timer.daemon = True
            self.timer.start()


def watch(window, log_path: Path) -> None:
    """창이 보인 뒤 부른다. macOS가 아니면 아무것도 하지 않는다."""
    if sys.platform != "darwin":
        return
    import AppKit
    from PyObjCTools import AppHelper

    rec = Recorder(log_path)
    nswin = window.native

    def describe() -> str:
        scr = nswin.screen()
        visible = bool(nswin.occlusionState() & AppKit.NSWindowOcclusionStateVisible)
        f = nswin.frame()
        return (f"screen={scr.localizedName() if scr else None} scale={nswin.backingScaleFactor():g} "
                f"visible={visible} key={bool(nswin.isKeyWindow())} active={bool(AppKit.NSApp.isActive())} "
                f"frame=({f.origin.x:.0f},{f.origin.y:.0f},{f.size.width:.0f}x{f.size.height:.0f})")

    def repaint() -> None:
        view = nswin.contentView()
        f = view.frame()
        view.setFrameSize_(AppKit.NSMakeSize(f.size.width, f.size.height - 1))
        view.setFrameSize_(f.size)
        view.setNeedsDisplay_(True)
        nswin.displayIfNeeded()
        rec.write(f"repaint {describe()}")

    def after_repaint() -> None:
        AppHelper.callAfter(repaint)
        time.sleep(0.5)
        try:
            page = window.evaluate_js("document.visibilityState")
        except Exception as e:  # noqa: BLE001 — 창이 닫히는 중 등. 기록만 남긴다
            page = f"error {e!r}"
        rec.write(f"page visibility={page}")

    settler = Settler(SETTLE, after_repaint)
    last_visible = [True]

    def on_note(note) -> None:
        kind = _NOTES.get(str(note.name()), str(note.name()))
        visible = bool(nswin.occlusionState() & AppKit.NSWindowOcclusionStateVisible)
        if should_settle(kind, visible, last_visible[0]):
            settler.poke()
        last_visible[0] = visible
        # 기록 폴더가 지워졌어도 AppKit 알림 블록 밖으로 예외를 내보내지 않는다
        with contextlib.suppress(Exception):
            rec.write(f"{kind} {describe()}")

    def setup() -> None:
        center = AppKit.NSNotificationCenter.defaultCenter()
        for name in _NOTES:
            center.addObserverForName_object_queue_usingBlock_(name, nswin, None, on_note)
        rec.write(f"start {describe()} launched={_since_launch():.2f}s")

    watch.keep = on_note  # 블록이 사라지지 않게 잡아 둔다
    AppHelper.callAfter(setup)
