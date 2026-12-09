"""창 맨 위 (macOS): 제목 막대를 없애고 화면의 52px 띠에 창 버튼(신호등)을 들인다.

- 창: 내용을 창 맨 위까지 펴고(full-size content view) 제목 막대를 투명하게, 제목 글자는 숨긴다. 빈 NSToolbar를
  달아 신호등이 52px 띠의 가운데 높이(26px)에 오게 한다. 띠의 생김새는 화면(App.tsx·styles.css)이 그린다.
- 끌기: 웹뷰는 창을 끌 줄 모른다. 화면은 띠 안에서 눌러 쓰는 것(버튼·메뉴)의 자리를 drag_zone으로 미리 알린다
  (시트가 띠를 덮으면 None). 띠의 그 밖 자리를 누르면 앱이 창을 끈다(performWindowDragWithEvent: 화면 가장자리
  붙이기·다른 화면으로 옮기기까지 시스템 그대로). 두 번 누르면 시스템 설정(데스크탑 및 Dock → 제목 막대 두 번
  클릭)대로 한다. 누르는 순간 자리표로 바로 판단하므로, 버튼으로 빨리 옮겨 눌러도 끌기로 먹히지 않는다.
- 전체 화면에서는 신호등이 숨으므로 화면에 알려(data-fullscreen) 왼쪽 여백을 거둔다.
- Windows·Linux는 기본 제목 막대를 그대로 둔다 (아무것도 하지 않는다).
"""

from __future__ import annotations

import sys
import threading

BAND = 52  # 띠 높이 (styles.css --band 와 같다)

# 창에서 지켜보는 알림: 전체 화면 드나듦(띠를 떼고 다시 단다), 앞으로 옴(pywebview가 메뉴를 새로 만든 뒤 ⌘,를 다시 단다)
_WATCHED = (
    "NSWindowWillEnterFullScreenNotification",
    "NSWindowWillExitFullScreenNotification",
    "NSWindowDidExitFullScreenNotification",
    "NSWindowDidBecomeKeyNotification",
)

_INSET_JS = "document.documentElement.toggleAttribute('data-fullscreen', %s)"
# 띠의 왼쪽 여백 = 신호등 끝 + 이만큼. 신호등의 크기·간격은 실행 파일이 빌드된 SDK에 따라 다르다
# (macOS 26 SDK: 지름 14·간격 23, 옛 SDK: 12·20) → 창에서 직접 재서 화면에 알린다
LIGHTS_GAP = 11
# 띠의 오른쪽 여백 = 창 왼쪽 끝에서 신호등(닫기 버튼)까지와 같은 거리 (12-09 사용자: 좌우 여백을 맞추자)
_LIGHTS_JS = ("document.documentElement.style.setProperty('--lights-end', '%dpx');"
              "document.documentElement.style.setProperty('--lights-start', '%dpx')")


def lights_end(zoom_max_x: float) -> int:
    """확대 버튼의 오른쪽 끝(창 좌표, pt) → 띠 내용이 시작할 x (옛 SDK에서 84: 예전 고정값과 같다)."""
    import math

    return math.ceil(zoom_max_x) + LIGHTS_GAP


def lights_start(close_min_x: float) -> int:
    """닫기 버튼의 왼쪽 끝(창 좌표, pt) → 띠의 오른쪽 여백 (macOS 26 SDK에서 19)."""
    return round(close_min_x)


def inset_frame() -> bool:
    """이 플랫폼에서 신호등을 화면 띠 안에 들이는가."""
    return sys.platform == "darwin"


def y_from_top(content_height: float, y: float) -> float:
    """AppKit의 창 좌표(아래에서 잰 y)를 화면 좌표(위에서 잰 y)로."""
    return content_height - y


def in_band(y_from_top: float) -> bool:
    """창 위에서 잰 y가 띠 안인가."""
    return 0 <= y_from_top < BAND


def should_drag(x: float, y_from_top: float, holes: list | None) -> bool:
    """띠 안의 이 자리를 누르면 창을 끄는가. holes: 화면이 알린 버튼 자리 [x, y, 너비, 높이] (None = 띠가 덮였다)."""
    if holes is None or not in_band(y_from_top):
        return False
    return not any(hx <= x < hx + hw and hy <= y_from_top < hy + hh for hx, hy, hw, hh in holes)


def double_click_action(pref: str | None) -> str:
    """제목 막대 두 번 클릭 설정(AppleActionOnDoubleClick) → 'zoom' | 'fill' | 'minimize' | 'none'. 설정이 없으면 확대.
    macOS 15부터 「채우기」(Fill)가 있다: 창이 화면(Dock·메뉴 막대를 뺀 곳)을 채우고, 다시 누르면 되돌아간다."""
    p = (pref or "").strip().lower()
    if p == "minimize":
        return "minimize"
    if p == "fill":
        return "fill"
    if p in ("none", "do nothing"):
        return "none"
    return "zoom"


class DragZone:
    """화면이 알려 준 띠 안의 버튼 자리. 처음에는 모른다(None) → 화면이 알리기 전에는 끌지 않는다."""

    def __init__(self) -> None:
        self.holes: list | None = None

    def drag_zone(self, holes: list | None) -> None:
        self.holes = None if holes is None else [tuple(float(v) for v in h[:4]) for h in holes]


def settings_title() -> str:
    from .i18n import tr

    return tr("설정…", "Settings…", "設定…")


_OPEN_SETTINGS_JS = "window.dispatchEvent(new Event('kotonoha:settings'))"


def app_menu(window) -> list:
    """macOS 앱 메뉴(Kotonoha)에 「설정…」(⌘,)을 넣는다. 화면의 설정 버튼과 같은 화면을 연다. 다른 OS는 []."""
    if not inset_frame():
        return []
    from webview.menu import Menu, MenuAction

    return [Menu("__app__", [MenuAction(settings_title(), lambda: window.run_js(_OPEN_SETTINGS_JS))])]


def attach(window) -> DragZone | None:
    """창을 만든 뒤 부른다. macOS가 아니면 아무것도 하지 않는다."""
    if not inset_frame():
        return None
    zone = DragZone()

    def drag_zone(holes: list | None) -> None:  # 화면(band.ts)에서 window.pywebview.api.drag_zone(자리표)
        zone.drag_zone(holes)

    window.expose(drag_zone)
    window.events.shown += lambda: _on_main(lambda: _style(window, zone))
    # 화면이 (다시) 읽히면 신호등 끝을 다시 알린다 (_style이 잰 값)
    window.events.loaded += lambda: _send_lights(window)
    return zone


_lights: dict = {}


def _send_lights(window) -> None:
    if "end" in _lights:  # evaluate_js는 메인 스레드에서 멈출 수 있다 → 다른 스레드에서
        js = _LIGHTS_JS % (_lights["end"], _lights["start"])
        threading.Thread(target=window.run_js, args=(js,), daemon=True).start()


def _measure_lights(window) -> None:
    import AppKit

    z = window.native.standardWindowButton_(AppKit.NSWindowZoomButton)
    c = window.native.standardWindowButton_(AppKit.NSWindowCloseButton)
    if z is None or c is None:
        return
    r = z.convertRect_toView_(z.bounds(), None)  # 창 좌표
    _lights["start"] = lights_start(c.convertRect_toView_(c.bounds(), None).origin.x)
    _lights["end"] = lights_end(r.origin.x + r.size.width)
    _send_lights(window)


def _on_main(fn) -> None:
    import AppKit
    from PyObjCTools import AppHelper

    if AppKit.NSThread.isMainThread():
        fn()
    else:
        AppHelper.callAfter(fn)


def _style(window, zone: DragZone) -> None:
    import AppKit
    from PyObjCTools import AppHelper

    w = window.native
    frame = w.frame()  # 바꾸기 전 창 크기 (제목 막대를 거두면 AppKit이 창을 줄인다)
    w.setStyleMask_(w.styleMask() | AppKit.NSWindowStyleMaskFullSizeContentView)
    w.setTitlebarAppearsTransparent_(True)
    w.setTitleVisibility_(AppKit.NSWindowTitleHidden)
    w.setTitlebarSeparatorStyle_(AppKit.NSTitlebarSeparatorStyleNone)
    _band(w, True)
    w.setFrame_display_(frame, False)
    _settings_shortcut()
    _measure_lights(window)

    def on_mouse_down(event):
        if event.window() != w:
            return event
        p = event.locationInWindow()
        hit = w.contentView().superview().hitTest_(p)
        if hit is not None and hit.isKindOfClass_(AppKit.NSButton):
            return event  # 신호등 (닫기·최소화·확대)
        if not should_drag(p.x, y_from_top(w.contentView().frame().size.height, p.y), zone.holes):
            return event
        if event.clickCount() >= 2:
            pref = AppKit.NSUserDefaults.standardUserDefaults().stringForKey_("AppleActionOnDoubleClick")
            action = double_click_action(pref)
            if action == "zoom":
                w.zoom_(None)
            elif action == "fill":
                _fill(w)
            elif action == "minimize":
                w.miniaturize_(None)
            return None
        w.performWindowDragWithEvent_(event)
        return None  # 끌기로 썼으니 웹뷰에는 넘기지 않는다 (빈 곳이라 받을 것도 없다)

    def on_fullscreen(note) -> None:
        name = str(note.name())
        if name == "NSWindowDidBecomeKeyNotification":
            # pywebview는 창이 앞으로 올 때마다 메뉴를 새로 만든다 → 그 뒤에 단축키를 다시 단다
            AppHelper.callAfter(_settings_shortcut)
            return
        if name == "NSWindowDidExitFullScreenNotification":
            keep = w.frame()
            _band(w, True)
            w.setFrame_display_(keep, True)
            return
        full = name == "NSWindowWillEnterFullScreenNotification"
        if full:
            # 전체 화면에서는 신호등이 숨고 제목 막대가 마우스를 올릴 때만 내려온다. 빈 도구 막대가 남으면
            # 띠 자리가 비어 화면의 띠를 가리므로 떼었다가, 나온 뒤 다시 단다.
            _band(w, False)
        # evaluate_js는 메인 스레드에서 결과를 기다리다 멈춘다 → 다른 스레드에서 보낸다
        js = _INSET_JS % ("true" if full else "false")
        threading.Thread(target=window.run_js, args=(js,), daemon=True).start()

    monitor = AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
        AppKit.NSEventMaskLeftMouseDown, on_mouse_down
    )
    center = AppKit.NSNotificationCenter.defaultCenter()
    for name in _WATCHED:
        center.addObserverForName_object_queue_usingBlock_(name, w, None, on_fullscreen)
    _style.keep = (on_mouse_down, on_fullscreen, monitor)  # 블록이 사라지지 않게 잡아 둔다


def _same_frame(a, b, slack: float = 2.0) -> bool:
    """AppKit이 크기를 조금 맞춰도(최소 크기·반올림) 같은 자리로 본다."""
    return all(abs(x - y) <= slack for x, y in zip(_rect(a), _rect(b), strict=True))


def _rect(r) -> tuple[float, float, float, float]:
    return (r.origin.x, r.origin.y, r.size.width, r.size.height)


def _fill(w) -> None:
    """「채우기」: 화면의 쓸 수 있는 곳(메뉴 막대와 Dock 사이)을 채운다 (Apple 도움말).
    이미 채워 있으면 채우기 전 크기로 되돌린다: 이것은 Apple 문서에 없고 이 앱이 정한 것이다 (Finder와 같은지는 기기에서 본다)."""
    screen = w.screen()
    if screen is None:
        return
    full = screen.visibleFrame()
    before = getattr(_fill, "before", {}).get(id(w))
    if before is not None and _same_frame(w.frame(), full):
        w.setFrame_display_animate_(before, True, True)
        _fill.before.pop(id(w), None)
        return
    _fill.before = {**getattr(_fill, "before", {}), id(w): w.frame()}
    w.setFrame_display_animate_(full, True, True)


def _band(w, on: bool) -> None:
    """빈 NSToolbar를 달아 제목 막대를 띠 높이(52px)로 키우고 신호등을 그 가운데에 둔다. on=False면 뗀다."""
    import AppKit

    if not on:
        w.setToolbar_(None)
        return
    bar = AppKit.NSToolbar.alloc().initWithIdentifier_("kotonoha.band")
    bar.setShowsBaselineSeparator_(False)
    w.setToolbar_(bar)
    w.setToolbarStyle_(AppKit.NSWindowToolbarStyleUnified)
    # pywebview는 제목 막대 바탕을 창 바탕색으로 칠해 둔다(cocoa.py). 띠가 보이도록 투명하게 되돌린다.
    for v in w.contentView().superview().subviews():
        if v.className() == "NSTitlebarContainerView" and v.respondsToSelector_("setBackgroundColor:"):
            v.setBackgroundColor_(AppKit.NSColor.clearColor())


def _settings_shortcut() -> None:
    """앱 메뉴의 「설정…」에 ⌘,를 단다 (pywebview 메뉴는 단축키를 받지 않는다)."""
    import AppKit

    app_item = AppKit.NSApp.mainMenu().itemAtIndex_(0) if AppKit.NSApp.mainMenu() else None
    if app_item is None or app_item.submenu() is None:
        return
    for item in app_item.submenu().itemArray():
        if item.title() == settings_title():
            item.setKeyEquivalent_(",")
            item.setKeyEquivalentModifierMask_(AppKit.NSEventModifierFlagCommand)
