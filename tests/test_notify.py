"""작업 알림: 무엇을 언제 알리고, Dock 수를 어떻게 쌓고 지우는가 (OS 쪽 없이)."""

import inspect
import sys
from pathlib import Path

import pytest

from kotonoha import notify
from kotonoha.jobs import EventBus, JobEvent
from kotonoha.library import JobSpec, Library

from .fakes import make_bundle

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def lib(tmp_path):
    lib = Library(tmp_path / "lib")
    yield lib
    lib.close()


def job_for(lib, tmp_path, name, work=None, volume=None):
    root, _ = make_bundle(tmp_path / name)
    b = lib.add_bundle(root, work_title=work, volume=volume)
    return lib.create_job(b.id, JobSpec(), tmp_path / f"{name} [ko]")


class Fake:
    def __init__(self, lib):
        self.posts, self.badges, self.asks = [], [], 0
        self.n = notify.Notifier(lib, self.posts.append, self.badges.append, self.ask)

    def ask(self):
        self.asks += 1

    def status(self, job_id):
        self.n.on_event(JobEvent(job_id, "status"))


def test_alerts_only_when_the_app_is_behind_and_counts_on_the_dock(lib, tmp_path):
    j = job_for(lib, tmp_path, "v2", work="星の海", volume=2)
    f = Fake(lib)
    lib.claim(j.id)
    f.status(j.id)
    assert f.asks == 1 and f.posts == []  # 처음 번역을 시작할 때 권한을 묻는다, 시작은 알리지 않는다
    lib.finish(j.id)
    f.status(j.id)
    assert f.posts == [] and f.badges == []  # 앱이 앞에 있다: 작업 목록이 보여 준다

    k = job_for(lib, tmp_path, "v3", work="星の海", volume=3)
    f.n.set_front(False)
    lib.claim(k.id)
    f.status(k.id)
    lib.fail(k.id, "boom")
    f.status(k.id)
    f.status(k.id)  # 실행기는 같은 상태를 다시 보낼 수 있다 → 한 번만
    assert [(a.kind, a.title, a.work_id) for a in f.posts] == [("failed", "星の海 3권", k.work_id)]
    assert f.badges == [1] and f.asks == 1
    f.n.set_front(True)
    assert f.badges == [1, 0]  # 앞으로 오면 지운다
    f.n.set_front(True)
    assert f.badges == [1, 0]  # 지울 것이 없으면 다시 부르지 않는다


@pytest.mark.parametrize(("reason", "kind"), [("pilot", "pilot"), ("auth", "auth"), ("limit", "limit"), ("transient", "transient"),
                                           ("user", None), ("stop", None)])
def test_pauses_that_need_a_person_are_alerted_and_the_users_own_pause_is_not(lib, tmp_path, reason, kind):
    j = job_for(lib, tmp_path, "vol")
    f = Fake(lib)
    f.n.set_front(False)
    lib.claim(j.id)
    lib.pause(j.id, reason)
    f.status(j.id)
    assert [a.kind for a in f.posts] == ([kind] if kind else [])


def test_waiting_for_the_limit_to_reset_is_not_alerted(lib, tmp_path):
    j = job_for(lib, tmp_path, "vol")
    f = Fake(lib)
    f.n.set_front(False)
    lib.claim(j.id)
    lib.wait(j.id, 1e12, "limit")  # 한도가 풀리면 저절로 이어진다
    f.status(j.id)
    assert f.posts == []


def test_the_same_job_alerts_again_after_it_runs_again(lib, tmp_path):
    j = job_for(lib, tmp_path, "vol", work="W")
    f = Fake(lib)
    f.n.set_front(False)
    lib.claim(j.id)
    lib.pause(j.id, "pilot")
    f.status(j.id)
    lib.resume(j.id)  # 사람이 확인하고 이어서
    lib.claim(j.id)
    f.status(j.id)
    lib.finish(j.id)
    f.status(j.id)
    assert [a.kind for a in f.posts] == ["pilot", "done"] and f.badges == [1, 2]
    assert [a.title for a in f.posts] == ["W", "W"]  # 권 번호가 없으면 제목만


def test_a_different_pause_alerts_again_and_permission_is_asked_only_when_translating_starts(lib, tmp_path):
    j = job_for(lib, tmp_path, "vol")
    f = Fake(lib)
    f.n.set_front(False)
    lib.claim(j.id)
    lib.pause(j.id, "pilot")
    f.status(j.id)  # 처음 받은 상태가 RUNNING이 아니다 → 아직 묻지 않는다
    assert f.asks == 0
    lib._update("UPDATE job SET pause_reason=? WHERE id=?", ("limit", j.id))  # 확인을 기다리다 한도로 바뀜
    f.status(j.id)
    assert [a.kind for a in f.posts] == ["pilot", "limit"]
    lib.resume(j.id)
    lib.claim(j.id)
    f.status(j.id)
    assert f.asks == 1


def test_clicking_an_alert_opens_the_job_in_the_ui():
    js = notify.open_job_js(7, 3, "done")
    assert "kotonoha:open-job" in js and '"jobId": 7' in js and '"workId": 3' in js
    app = (ROOT / "ui" / "src" / "App.tsx").read_text(encoding="utf-8")
    assert 'window.addEventListener("kotonoha:open-job", on)' in app
    assert (
        'd.kind === "done" ? { kind: "viewer", jobId: d.jobId, workId: d.workId } : { kind: "work", id: d.workId }'
        in app
    )
    desktop = (ROOT / "src" / "kotonoha" / "desktop.py").read_text(encoding="utf-8")
    assert "notify.attach(window, state.runner.runner.events, state.lib)" in desktop
    assert "if state.runner is not None and not self_test:" in desktop  # 자체 시험 실행은 알리지 않는다
    # Windows·Linux: 화면이 창의 앞뒤를 엔진에 알린다
    for line in (
        "const focus = () => tell(true);",
        "const blur = () => tell(false);",
        "const ready = () => tell(document.hasFocus());",
        'window.addEventListener("blur", blur);',
        'window.addEventListener("pywebviewready", ready);',
    ):
        assert line in app, line


def test_volume_labels():
    assert notify.volume_label(None) == "" and notify.volume_label(2.0) == "2권" and notify.volume_label(1.5) == "1.5권"


# ---------- Windows · Linux ----------
class FakeWindow:
    def __init__(self):
        self.js, self.exposed, self.restored, self.shown = [], {}, 0, 0

        class Events:
            def __init__(self):
                self.minimized = self.restored = self.shown = self

            def __iadd__(self, _fn):
                return self

        self.events = Events()

    def run_js(self, js):
        self.js.append(js)

    def expose(self, fn):
        self.exposed[fn.__name__] = fn

    def restore(self):
        self.restored += 1

    def show(self):
        self.shown += 1


def wait_for(cond, timeout=5.0):
    import time

    end = time.monotonic() + timeout
    while not cond() and time.monotonic() < end:
        time.sleep(0.02)
    return cond()


def fake_notify_send(tmp_path, monkeypatch, script, version="0.8.3"):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "notify-send"
    exe.write_text(
        f'#!/bin/sh\ncase "$1" in --version) echo "notify-send {version}"; exit 0;; esac\n'
        'echo "$@" >> ' + str(tmp_path / "calls") + "\n" + script
    )
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    return tmp_path / "calls"


def linux(lib, monkeypatch):
    monkeypatch.setattr(notify.sys, "platform", "linux")
    w = FakeWindow()
    n = notify.attach(w, EventBus(), lib)
    w.exposed["app_front"](False)  # 화면이 blur를 알렸다
    return w, n


def finish(lib, n, j):
    lib.claim(j.id)
    lib.finish(j.id)
    n.on_event(JobEvent(j.id, "status"))


def calls_of(calls, k):
    assert wait_for(lambda: calls.exists() and len(calls.read_text().splitlines()) >= k)
    import time

    time.sleep(0.2)  # 더 오는지
    return calls.read_text().splitlines()


@pytest.mark.skipif(sys.platform == "win32", reason="가짜 notify-send는 sh 스크립트")
def test_linux_alerts_through_notify_send_and_clicking_opens_the_job(lib, tmp_path, monkeypatch):
    calls = fake_notify_send(tmp_path, monkeypatch, 'case "$*" in *--wait*) echo default;; esac\n')
    w, n = linux(lib, monkeypatch)
    j = job_for(lib, tmp_path, "vol", work="W", volume=1)
    finish(lib, n, j)
    assert wait_for(lambda: w.js)  # 누르면(가짜가 default를 찍음) 앱을 앞으로 가져와 결과 보기를 연다
    assert w.restored == 1 and f'"jobId": {j.id}' in w.js[0] and '"kind": "done"' in w.js[0]
    (line,) = calls_of(calls, 1)
    assert "--app-name=Kotonoha" in line and "--wait" in line and "W 1권" in line and "번역을 마쳤어요." in line


@pytest.mark.skipif(sys.platform == "win32", reason="가짜 notify-send는 sh 스크립트")
def test_linux_dismissing_an_alert_opens_nothing(lib, tmp_path, monkeypatch):
    calls = fake_notify_send(tmp_path, monkeypatch, "exit 0\n")  # 닫기: 아무것도 찍지 않고 0
    w, n = linux(lib, monkeypatch)
    finish(lib, n, job_for(lib, tmp_path, "vol"))
    assert len(calls_of(calls, 1)) == 1 and w.js == [] and w.restored == 0


@pytest.mark.skipif(sys.platform == "win32", reason="가짜 notify-send는 sh 스크립트")
def test_linux_server_without_actions_shows_the_alert_once(lib, tmp_path, monkeypatch):
    # libnotify 0.7.10부터: 알림 서버가 누르기를 모르면 알림을 띄운 뒤 1로 끝난다 → 다시 보내면 두 번 뜬다
    calls = fake_notify_send(tmp_path, monkeypatch, 'case "$*" in *--action*) exit 1;; esac\n')
    w, n = linux(lib, monkeypatch)
    finish(lib, n, job_for(lib, tmp_path, "vol"))
    assert len(calls_of(calls, 1)) == 1 and w.js == []


@pytest.mark.skipif(sys.platform == "win32", reason="가짜 notify-send는 sh 스크립트")
def test_linux_old_libnotify_sends_plain_alerts(lib, tmp_path, monkeypatch):
    # 0.7.10 전: --action·--wait를 모른다 → 처음부터 누르기 없이 (알림마다 프로세스 하나)
    calls = fake_notify_send(tmp_path, monkeypatch, 'case "$*" in *--action*) exit 1;; esac\n', version="0.7.9")
    w, n = linux(lib, monkeypatch)
    finish(lib, n, job_for(lib, tmp_path, "a"))
    finish(lib, n, job_for(lib, tmp_path, "b"))
    lines = calls_of(calls, 2)
    assert len(lines) == 2 and not any("--action" in x or "--wait" in x for x in lines) and w.js == []


@pytest.mark.parametrize(
    ("text", "ok"),
    [
        ("notify-send 0.7.9", False),
        ("notify-send 0.7.10", True),
        ("notify-send 0.8.3", True),
        ("notify-send 1.0", True),
        ("", False),
        ("notify-send unknown", False),
    ],
)
def test_click_support_is_chosen_by_libnotify_version(text, ok):
    assert notify.clickable_version(text) is ok


def test_a_hung_notify_send_cannot_hang_the_app():
    src = inspect.getsource(notify._linux_hooks)
    assert 'subprocess.run(["notify-send", "--version"], capture_output=True, text=True, timeout=5, check=False)' in src


def test_linux_without_notify_send_does_not_alert(lib, monkeypatch, tmp_path):
    monkeypatch.setattr(notify.sys, "platform", "linux")
    monkeypatch.setenv("PATH", str(tmp_path))
    assert notify.attach(FakeWindow(), EventBus(), lib) is None


def test_windows_toast_carries_the_job_to_open():
    a = notify.Alert(7, 3, "pilot", "星の海 <2>권 & co", "본문")
    xml = notify.toast_xml(a)
    import xml.etree.ElementTree as ET

    root = ET.fromstring(xml)  # 제목의 <, &가 그대로 들어가도 깨지지 않는다
    assert [t.text for t in root.iter("text")] == ["星の海 <2>권 & co", "본문"]
    assert notify.parse_launch(root.get("launch")) == (7, 3, "pilot")
    assert notify.parse_launch("") is None and notify.parse_launch("a:b:c") is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 런타임(winrt)")
def test_windows_toast_objects_build_with_winrt():
    from winrt.windows.data.xml.dom import XmlDocument
    from winrt.windows.ui.notifications import ToastNotification, ToastNotificationManager

    doc = XmlDocument()
    doc.load_xml(notify.toast_xml(notify.Alert(1, 2, "done", "T", "B")))
    toast = ToastNotification(doc)
    toast.add_activated(lambda _s, _a: None)
    assert ToastNotificationManager.get_default().create_toast_notifier(notify.WIN_APP_ID) is not None


def test_every_pause_reason_has_a_label_in_every_screen_language():
    """멈춘 까닭마다 화면에 보일 말이 세 언어 모두 있다 (없으면 그냥 '일시정지'로만 보여 무엇을 할지 모른다)."""
    import re
    from pathlib import Path

    src = (Path(__file__).parents[1] / "ui" / "src" / "format.ts").read_text(encoding="utf-8")
    block = src[src.index("export const PAUSE_REASON"):]
    block = block[: block.index("});")]
    keys = {lang: set(re.findall(r"^\s*(\w+):\s*\"", part, re.MULTILINE))
            for lang, part in re.findall(r"^  (ko|en|ja): \{(.*?)^  \}", block, re.MULTILINE | re.DOTALL)}
    assert set(keys) == {"ko", "en", "ja"}
    assert keys["ko"] == keys["en"] == keys["ja"] >= {"user", "limit", "auth", "pilot", "transient", "stop"}
