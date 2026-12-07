"""작업 알림: 무엇을 언제 알리고, Dock 수를 어떻게 쌓고 지우는가 (OS 쪽 없이)."""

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


@pytest.mark.parametrize(
    ("reason", "kind"), [("pilot", "pilot"), ("auth", "auth"), ("limit", "limit"), ("user", None)]
)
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


def test_clicking_an_alert_opens_the_job_in_the_ui():
    js = notify.open_job_js(7, 3, "done")
    assert "kotonoha:open-job" in js and '"jobId": 7' in js and '"workId": 3' in js
    app = (ROOT / "ui" / "src" / "App.tsx").read_text(encoding="utf-8")
    assert 'window.addEventListener("kotonoha:open-job", on)' in app
    assert 'd.kind === "done" ? { kind: "viewer", jobId: d.jobId, workId: d.workId } : { kind: "work", id: d.workId }' in app
    desktop = (ROOT / "src" / "kotonoha" / "desktop.py").read_text(encoding="utf-8")
    assert "notify.attach(window, state.runner.runner.events, state.lib)" in desktop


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


def fake_notify_send(tmp_path, monkeypatch, script):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "notify-send"
    exe.write_text("#!/bin/sh\necho \"$@\" >> " + str(tmp_path / "calls") + "\n" + script)
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    return tmp_path / "calls"


@pytest.mark.skipif(sys.platform == "win32", reason="가짜 notify-send는 sh 스크립트")
def test_linux_alerts_through_notify_send_and_clicking_opens_the_job(lib, tmp_path, monkeypatch):
    calls = fake_notify_send(tmp_path, monkeypatch, 'case "$*" in *--wait*) echo default;; esac\n')
    monkeypatch.setattr(notify.sys, "platform", "linux")
    w = FakeWindow()
    n = notify.attach(w, EventBus(), lib)
    w.exposed["app_front"](False)  # 화면이 blur를 알렸다
    j = job_for(lib, tmp_path, "vol", work="W", volume=1)
    lib.claim(j.id)
    lib.finish(j.id)
    n.on_event(JobEvent(j.id, "status"))
    assert wait_for(lambda: w.js)  # 누르면(가짜가 default를 찍음) 앱을 앞으로 가져와 결과 보기를 연다
    assert w.restored == 1 and f'"jobId": {j.id}' in w.js[0] and '"kind": "done"' in w.js[0]
    line = calls.read_text()
    assert "--app-name=Kotonoha" in line and "--wait" in line and "W 1권" in line and "번역을 마쳤어요." in line


@pytest.mark.skipif(sys.platform == "win32", reason="가짜 notify-send는 sh 스크립트")
def test_linux_falls_back_without_click_on_old_libnotify(lib, tmp_path, monkeypatch):
    # libnotify 0.7.10 전: --action을 모르면 실패한다 → 누르기 없이 다시 보낸다
    calls = fake_notify_send(tmp_path, monkeypatch, 'case "$*" in *--action*) exit 1;; esac\n')
    monkeypatch.setattr(notify.sys, "platform", "linux")
    w = FakeWindow()
    n = notify.attach(w, EventBus(), lib)
    n.set_front(False)
    j = job_for(lib, tmp_path, "vol")
    lib.claim(j.id)
    lib.fail(j.id, "x")
    n.on_event(JobEvent(j.id, "status"))
    assert wait_for(lambda: calls.exists() and len(calls.read_text().splitlines()) == 2)
    first, second = calls.read_text().splitlines()
    assert "--action" in first and "--action" not in second and "--wait" not in second and w.js == []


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
