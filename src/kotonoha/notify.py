"""작업 알림: 번역이 끝났거나, 실패했거나, 사람이 봐야 할 때(시험 번역 확인, 다시 로그인, 사용 한도) 알린다.

- 앱이 앞에 있으면 알리지 않는다(작업 목록이 이미 보여 준다).
- 뒤에 있으면 운영체제 알림으로 띄운다. 알림을 누르면 앱이 앞으로 오고 그 작업을 연다(끝난 작업은 결과 보기,
  나머지는 확인 카드가 있는 작품 화면).
  - macOS: 알림 센터. Dock 아이콘에 그동안 쌓인 수를 붙이고 앱이 앞으로 오면 지운다. 알림 센터는 앱 묶음
    (Kotonoha.app, 묶음 식별자가 있는 것)에서만 쓸 수 있어, 개발 중(파이썬으로 실행)에는 Dock 아이콘을 한 번 튕기는 것으로 대신한다.
    권한은 처음으로 번역을 시작할 때 묻는다.
  - Windows: 토스트(Windows 런타임, winrt). 앱 이름은 현재 사용자 레지스트리의 AppUserModelId에 적는다.
    작업 표시줄 단추를 앱이 앞으로 올 때까지 깜박인다.
  - Linux: 데스크톱 알림(notify-send, libnotify). 없으면 알리지 않는다. 누르기는 libnotify 0.7.10 이상에서만
    (notify-send --version으로 미리 고른다).
- 앱이 앞에 있는가: macOS는 앱 활성 알림, Windows·Linux는 화면의 창 focus·blur를 엔진에 알린다(app_front).
"""
from __future__ import annotations

import sys
import threading
import traceback
from collections.abc import Callable
from dataclasses import dataclass

from .i18n import tr
from .library import DONE, FAILED, PAUSED, RUNNING, Job, Library

_OPEN_JS = "window.dispatchEvent(new CustomEvent('kotonoha:open-job', {detail: %s}))"


@dataclass(frozen=True)
class Alert:
    job_id: int
    work_id: int
    kind: str  # done | failed | pilot | auth | limit
    title: str
    body: str


def alert_kind(job: Job) -> str | None:
    """이 작업 상태를 알리는가. 사용자가 멈춘 것·한도가 풀리면 저절로 이어지는 기다림은 알리지 않는다."""
    if job.status == DONE:
        return "done"
    if job.status == FAILED:
        return "failed"
    if job.status == PAUSED and job.pause_reason in ("pilot", "auth", "limit", "transient"):
        return job.pause_reason
    return None


def volume_label(volume: float | None) -> str:
    if volume is None:
        return ""
    n = f"{volume:g}"
    return tr("{n}권", "Vol. {n}", "{n}巻", n=n)


def alert_text(kind: str) -> str:
    return {
        "done": tr("번역을 마쳤어요.", "Translation finished.", "翻訳が終わりました。"),
        "failed": tr("번역하지 못했어요. 작업 목록에서 이유를 볼 수 있어요.",
                     "Translation failed. See the job list for why.", "翻訳できませんでした。理由はジョブ一覧で確認できます。"),
        "pilot": tr("시험 번역이 끝났어요. 확인하고 이어서 번역해 주세요.",
                    "The trial pages are ready. Check them to continue.", "お試し翻訳が終わりました。確認して続けてください。"),
        "auth": tr("AI에 다시 로그인하거나 API 키를 확인해야 이어서 번역해요.",
                   "Sign in to the AI again or check the API key to continue.",
                   "続けるには AI に再ログインするか、APIキーを確認してください。"),
        "limit": tr("사용 한도에 닿아 멈췄어요. 한도가 풀리면 이어서 번역할 수 있어요.",
                    "Paused at the usage limit. Continue once it resets.", "利用上限で止まりました。上限が戻ったら続けられます。"),
        "transient": tr("오류가 이어져 멈췄어요. 잠시 뒤 '이어서 하기'를 눌러 주세요.",
                        "Stopped after repeated errors. Press Resume in a while.",
                        "エラーが続いたため止まりました。少し待ってから「再開」を押してください。"),
    }[kind]


def make_alert(lib: Library, job: Job) -> Alert | None:
    kind = alert_kind(job)
    if kind is None:
        return None
    work = lib.work(job.work_id)
    vol = volume_label(lib.bundle(job.bundle_id).volume)
    title = f"{work.title} {vol}".strip()
    return Alert(job.id, job.work_id, kind, title, alert_text(kind))


class Notifier:
    """작업 상태 알림을 받아, 앱이 뒤에 있을 때만 post로 보내고 badge로 쌓인 수를 알린다.

    post·badge·ask는 OS 쪽(아래 attach)이 준다. 같은 상태가 잇달아 다시 오면 알리지 않는다(실행기는 상태를 여러 번
    보낼 수 있다). 다시 돌다가 또 멈추거나 끝나면 다시 알린다.
    """

    def __init__(self, lib: Library, post: Callable[[Alert], None], badge: Callable[[int], None],
                 ask: Callable[[], None] = lambda: None):
        self.lib, self.post, self.badge, self.ask = lib, post, badge, ask
        self.front = True
        self.count = 0
        self._last: dict[int, tuple[str, str]] = {}
        self._asked = False
        self._lock = threading.Lock()

    def on_event(self, ev) -> None:
        if ev.kind != "status":
            return
        job = self.lib.job(ev.job_id)
        key = (job.status, job.pause_reason)
        with self._lock:
            if self._last.get(job.id) == key:
                return
            self._last[job.id] = key
            if job.status == RUNNING and not self._asked:
                self._asked = True  # 처음 번역을 시작할 때 알림 권한을 묻는다 (OS가 답을 기억한다)
                ask = True
            else:
                ask = False
        if ask:
            self.ask()
        alert = make_alert(self.lib, job)
        if alert is None:
            return
        with self._lock:
            if self.front:
                return
            self.count += 1
            n = self.count
        self.post(alert)
        self.badge(n)

    def set_front(self, front: bool) -> None:
        with self._lock:
            self.front = front
            cleared = front and self.count > 0
            if front:
                self.count = 0
        if cleared:
            self.badge(0)


def open_job_js(job_id: int, work_id: int, kind: str) -> str:
    import json

    return _OPEN_JS % json.dumps({"jobId": job_id, "workId": work_id, "kind": kind})


def bundled_app() -> bool:
    """앱 묶음(.app)으로 실행 중인가 (알림 센터는 묶음 식별자가 있어야 쓸 수 있다)."""
    import AppKit

    b = AppKit.NSBundle.mainBundle()
    return bool(b.bundleIdentifier()) and str(b.bundlePath()).endswith(".app")


def attach(window, runner_events, lib: Library) -> Notifier | None:
    """창을 만든 뒤 부른다. 이 운영체제에서 알릴 수 없으면 None."""
    try:
        hooks = {"darwin": _mac_hooks, "win32": _windows_hooks}.get(sys.platform, _linux_hooks)(window)
    except Exception:  # noqa: BLE001 — 알림을 못 띄워도 앱은 뜬다 (오류는 기록에)
        traceback.print_exc()
        return None
    if hooks is None:
        return None
    post, badge, ask, watch_front = hooks
    n = Notifier(lib, post, badge, ask)
    runner_events.subscribe(n.on_event)
    watch_front(n)
    return n


def _open_in_window(window, before: Callable[[], None] = lambda: None) -> Callable[[int, int, str], None]:
    def open_job(job_id: int, work_id: int, kind: str) -> None:
        def go() -> None:
            before()
            window.run_js(open_job_js(job_id, work_id, kind))

        # evaluate_js는 메인 스레드에서 결과를 기다리다 멈춘다 → 다른 스레드에서 보낸다
        threading.Thread(target=go, daemon=True).start()

    return open_job


def _front_from_page(window) -> Callable[[Notifier], None]:
    """Windows·Linux: 화면이 창 focus·blur를 window.pywebview.api.app_front(앞인가)로 알린다 (App.tsx)."""

    def watch(n: Notifier) -> None:
        def app_front(front: bool) -> None:
            n.set_front(bool(front))

        window.expose(app_front)

    return watch


# ---------- macOS ----------
def _mac_hooks(window):
    import AppKit
    from PyObjCTools import AppHelper

    def badge(n: int) -> None:
        AppHelper.callAfter(lambda: AppKit.NSApp.dockTile().setBadgeLabel_(str(n) if n else None))

    center = _center(_open_in_window(window)) if bundled_app() else None

    def post(a: Alert) -> None:
        if center is not None:
            _post(center, a)
        else:  # 개발 중: 알림 센터 대신 Dock 아이콘을 한 번 튕긴다
            AppHelper.callAfter(lambda: AppKit.NSApp.requestUserAttention_(AppKit.NSInformationalRequest))

    def ask() -> None:
        if center is not None:
            _ask(center)

    def watch_front(n: Notifier) -> None:
        def setup() -> None:
            n.set_front(bool(AppKit.NSApp.isActive()))
            nc = AppKit.NSNotificationCenter.defaultCenter()
            on_active = lambda _note: n.set_front(True)
            on_resign = lambda _note: n.set_front(False)
            nc.addObserverForName_object_queue_usingBlock_("NSApplicationDidBecomeActiveNotification", None, None,
                                                           on_active)
            nc.addObserverForName_object_queue_usingBlock_("NSApplicationDidResignActiveNotification", None, None,
                                                           on_resign)
            _mac_hooks.keep = (on_active, on_resign, center)  # 블록이 사라지지 않게 잡아 둔다

        window.events.shown += lambda: AppHelper.callAfter(setup)

    return post, badge, ask, watch_front


# ---------- macOS 알림 센터 (UserNotifications) ----------
def _center(open_job: Callable[[int, int, str], None]):
    import objc
    import UserNotifications as UN
    from Foundation import NSObject

    class _Delegate(NSObject, protocols=[objc.protocolNamed("UNUserNotificationCenterDelegate")]):
        def userNotificationCenter_didReceiveNotificationResponse_withCompletionHandler_(self, _c, response, done):
            info = response.notification().request().content().userInfo()
            try:
                open_job(int(info["job"]), int(info["work"]), str(info["kind"]))
            finally:
                done()

        def userNotificationCenter_willPresentNotification_withCompletionHandler_(self, _c, _n, done):
            done(UN.UNNotificationPresentationOptionBanner | UN.UNNotificationPresentationOptionList)

    center = UN.UNUserNotificationCenter.currentNotificationCenter()
    delegate = _Delegate.alloc().init()
    center.setDelegate_(delegate)
    _center.keep = delegate  # 알림 센터는 대리자를 약하게 잡는다
    return center


def _ask(center) -> None:
    import UserNotifications as UN

    opts = UN.UNAuthorizationOptionAlert | UN.UNAuthorizationOptionSound | UN.UNAuthorizationOptionBadge
    center.requestAuthorizationWithOptions_completionHandler_(opts, lambda _granted, _err: None)


def _post(center, a: Alert) -> None:
    import UserNotifications as UN

    c = UN.UNMutableNotificationContent.alloc().init()
    c.setTitle_(a.title)
    c.setBody_(a.body)
    c.setUserInfo_({"job": a.job_id, "work": a.work_id, "kind": a.kind})
    c.setSound_(UN.UNNotificationSound.defaultSound())
    req = UN.UNNotificationRequest.requestWithIdentifier_content_trigger_(f"job-{a.job_id}-{a.kind}", c, None)
    center.addNotificationRequest_withCompletionHandler_(req, lambda _err: None)


# ---------- Windows (토스트) ----------
WIN_APP_ID = "Kotonoha"  # 토스트의 출처 (AppUserModelId). 알림 머리에 보이는 이름


def toast_xml(a: Alert) -> str:
    """토스트 내용. 누르면 launch 값이 그대로 돌아온다 (job:work:kind)."""
    from xml.etree.ElementTree import Element, SubElement, tostring

    toast = Element("toast", {"launch": f"{a.job_id}:{a.work_id}:{a.kind}"})
    binding = SubElement(SubElement(toast, "visual"), "binding", {"template": "ToastGeneric"})
    SubElement(binding, "text").text = a.title
    SubElement(binding, "text").text = a.body
    SubElement(toast, "audio", {"src": "ms-winsoundevent:Notification.Default"})
    return tostring(toast, encoding="unicode")


def parse_launch(arg: str) -> tuple[int, int, str] | None:
    try:
        job, work, kind = arg.split(":")
        return int(job), int(work), kind
    except ValueError:
        return None


def _windows_hooks(window):
    import ctypes
    import os
    import winreg

    try:
        from winrt.windows.data.xml.dom import XmlDocument
        from winrt.windows.ui.notifications import ToastActivatedEventArgs, ToastNotification, ToastNotificationManager
    except ImportError:
        return None
    # 꾸러미로 설치하지 않은 앱은 토스트의 출처 이름을 현재 사용자 레지스트리에 적어 둔다
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, rf"SOFTWARE\Classes\AppUserModelId\{WIN_APP_ID}") as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, "Kotonoha")
    notifier = ToastNotificationManager.get_default().create_toast_notifier(WIN_APP_ID)
    minimized = [False]
    window.events.minimized += lambda: minimized.__setitem__(0, True)
    window.events.restored += lambda: minimized.__setitem__(0, False)

    def to_front() -> None:
        if minimized[0]:
            window.restore()
        window.show()  # Activate

    open_job = _open_in_window(window, to_front)
    shown: dict[str, object] = {}  # 토스트를 잡아 둔다 (놓으면 누르기 신호가 오지 않는다)

    def on_activated(sender, boxed) -> None:
        if sender is None or boxed is None:
            return
        target = parse_launch(boxed.as_(ToastActivatedEventArgs).arguments)
        if target is not None:
            open_job(*target)

    def post(a: Alert) -> None:
        doc = XmlDocument()
        doc.load_xml(toast_xml(a))
        toast = ToastNotification(doc)
        toast.add_activated(on_activated)
        shown[f"{a.job_id}-{a.kind}"] = toast
        notifier.show(toast)

    user32 = ctypes.windll.user32

    def own_window() -> int | None:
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

        user32.EnumWindows(each, None)
        return found[0] if found else None

    class FLASHWINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("hwnd", ctypes.c_void_p), ("dwFlags", ctypes.c_uint),
                    ("uCount", ctypes.c_uint), ("dwTimeout", ctypes.c_uint)]

    def badge(n: int) -> None:
        """작업 표시줄 단추를 앱이 앞으로 올 때까지 깜박인다 (FLASHW_TRAY | FLASHW_TIMERNOFG). 수는 붙이지 않는다."""
        hwnd = own_window() if n else None
        if hwnd:
            info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, 0x2 | 0xC, 0, 0)
            user32.FlashWindowEx(ctypes.byref(info))

    return post, badge, lambda: None, _front_from_page(window)


# ---------- Linux (notify-send) ----------
def notify_send_args(a: Alert, *, clickable: bool) -> list[str]:
    args = ["notify-send", "--app-name=Kotonoha"]
    if clickable:  # --wait: 닫히거나 누를 때까지 기다리고, 누르면 동작 이름(default)을 찍는다
        args += [f"--action=default={tr('열기', 'Open', '開く')}", "--wait"]
    return [*args, "--", a.title, a.body]


def clickable_version(version_text: str) -> bool:
    """notify-send --version 출력으로 --action·--wait를 쓸 수 있는지 (libnotify 0.7.10부터). 모르면 쓰지 않는다."""
    import re

    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", version_text)
    return m is not None and tuple(int(x or 0) for x in m.groups()) >= (0, 7, 10)


def _linux_hooks(window):
    import shutil
    import subprocess

    if shutil.which("notify-send") is None:
        return None
    open_job = _open_in_window(window, window.restore)  # GTK: 최소화를 풀고 앞으로 (present)
    try:
        v = subprocess.run(["notify-send", "--version"], capture_output=True, text=True, timeout=5, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        v = ""
    # 실패한 뒤 다시 보내지 않는다: 0.7.10부터는 알림 서버가 누르기를 모르면 알림을 띄운 뒤에도 1로 끝나서,
    # 실패를 보고 다시 보내면 같은 알림이 두 번 뜬다. 그래서 버전으로 미리 고른다.
    clickable = clickable_version(v)

    def send(a: Alert) -> None:
        r = subprocess.run(notify_send_args(a, clickable=clickable), capture_output=True, text=True, check=False)
        if clickable and r.returncode == 0 and r.stdout.strip() == "default":  # 닫기만 하면 아무것도 찍지 않는다
            open_job(a.job_id, a.work_id, a.kind)

    def post(a: Alert) -> None:
        threading.Thread(target=send, args=(a,), daemon=True).start()  # --wait는 알림이 닫힐 때까지 막힌다

    return post, lambda _n: None, lambda: None, _front_from_page(window)
