"""창 맨 위 띠 (titlebar.py, band.ts, styles.css): 제목 막대 없이 신호등을 띠에 들이고, 띠의 빈 곳을 끌면 창이 움직인다.

AppKit 부분(창 스타일·끌기·전체 화면)은 기기에서 본다. 여기서는 판단(어디를 끌 것인가)과 배선, 스타일 규칙을 지킨다.
"""

import inspect
import re
import subprocess
import sys
from pathlib import Path

import pytest

from kotonoha import titlebar

ROOT = Path(__file__).parents[1]
CSS = (ROOT / "ui" / "src" / "styles.css").read_text(encoding="utf-8")
BAND_TS = (ROOT / "ui" / "src" / "band.ts").read_text(encoding="utf-8")

GEAR = (1039.0, 12.0, 28.0, 28.0)  # 띠 오른쪽 설정 버튼 자리 (x, y, 너비, 높이)


@pytest.mark.parametrize(
    ("x", "top", "holes", "drag"),
    [
        (600, 26, [GEAR], True),  # 띠의 빈 곳
        (130, 26, [GEAR], True),  # 앱 이름 글자 위도 빈 곳 (macOS 제목처럼 끌린다)
        (1050, 26, [GEAR], False),  # 버튼 위
        (1039, 12, [GEAR], False),  # 버튼 왼쪽 위 모서리
        (1067, 26, [GEAR], True),  # 버튼 오른쪽 끝 바로 밖
        (600, 0, [], True),  # 띠 맨 위
        (600, 51.9, [], True),
        (600, 52, [], False),  # 띠 아래 (내용)
        (600, -1, [], False),
        (600, 26, None, False),  # 시트가 띠를 덮었거나 화면이 아직 알리지 않았다
    ],
)
def test_drag_only_on_the_empty_part_of_the_band(x, top, holes, drag):
    assert titlebar.should_drag(x, top, holes) is drag


def test_appkit_points_are_measured_from_the_top_for_the_band():
    # AppKit은 아래에서 잰다: 높이 800인 창의 맨 위 10pt는 y=790
    assert titlebar.y_from_top(800, 790) == 10 and titlebar.in_band(titlebar.y_from_top(800, 790))
    assert not titlebar.in_band(titlebar.y_from_top(800, 10))
    src = inspect.getsource(titlebar._style)
    assert "should_drag(p.x, y_from_top(w.contentView().frame().size.height, p.y), zone.holes)" in src
    assert "if event.clickCount() >= 2:" in src
    assert 'elif action == "fill":' in src and "_fill(w)" in src


def run_band(tmp_path, body: str):
    """ui/src/band.ts를 node로 그대로 불러 body를 돌린다 (react는 ui/node_modules에서)."""
    import json
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("node 없음")
    if not (ROOT / "ui" / "node_modules").exists():
        pytest.skip("ui/node_modules 없음 (npm --prefix ui ci 먼저)")
    script = tmp_path / "band.mts"
    script.write_text(
        f'import {{ dragHoles }} from "{(ROOT / "ui" / "src" / "band.ts").as_uri()}";\n{body}\n', encoding="utf-8"
    )
    out = subprocess.run(
        [node, "--experimental-strip-types", "--no-warnings", str(script)],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return json.loads(out.stdout)


def test_band_reports_its_controls_as_holes_and_nothing_while_covered(tmp_path):
    got = run_band(
        tmp_path,
        """
const el = (x, y, w, h) => ({ getBoundingClientRect: () => ({ x, y, width: w, height: h }) });
let asked = "", cover = "";
const band = { querySelectorAll: (sel) => { asked = sel; return [el(10, 9, 34, 34), el(0, 0, 0, 0)]; } };
const open = dragHoles(band, { querySelector: (s) => { cover = s; return null; } });
const covered = dragHoles(band, { querySelector: () => ({}) });
console.log(JSON.stringify({ open, covered, asked, cover }));""",
    )
    assert got["open"] == [[10, 9, 34, 34]]  # 숨은(크기 0) 것은 빼고 보이는 단추만
    assert got["covered"] is None  # 시트가 띠를 덮으면 어디서도 끌지 않는다 ([]면 어디서나 끌린다)
    for sel in ("button", "a", "input", "select", "textarea", "label", '[role="button"]', ".menu", ".popover"):
        assert sel in [s.strip() for s in got["asked"].split(",")], sel
    assert ".scrim" in got["cover"]
    assert "useDragZone(band);" in APP and "ref={band}" in APP


def test_band_height_matches_the_screen():
    assert titlebar.BAND == 52
    assert re.search(r"--band:\s*52px", CSS)


@pytest.mark.parametrize(
    ("pref", "action"),
    [
        (None, "zoom"),
        ("Maximize", "zoom"),
        ("Fill", "fill"),
        ("Minimize", "minimize"),
        ("None", "none"),
        ("Do Nothing", "none"),
    ],
)
def test_double_click_follows_the_system_setting(pref, action):
    assert titlebar.double_click_action(pref) == action


def test_drag_zone_starts_unknown_and_takes_rects_from_the_screen():
    z = titlebar.DragZone()
    assert z.holes is None  # 화면이 알리기 전에는 아무 데서도 끌지 않는다
    z.drag_zone([[1039, 12, 28, 28, "extra"]])
    assert z.holes == [GEAR]
    z.drag_zone(None)
    assert z.holes is None


class _Event:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, fn):
        self.handlers.append(fn)
        return self


def _window():
    win = type("Win", (), {})()
    win.events = type("Events", (), {})()
    win.events.shown = _Event()
    win.events.before_show = _Event()
    win.events.loaded = _Event()  # 화면을 (다시) 읽으면 신호등 끝을 다시 알린다
    win.exposed = []
    win.expose = lambda *fns: win.exposed.extend(fns)
    return win


def test_only_macos_brings_the_window_buttons_into_the_band(monkeypatch):
    monkeypatch.setattr(titlebar.sys, "platform", "win32")
    win = _window()
    assert titlebar.attach(win) is None
    assert win.exposed == [] and win.events.shown.handlers == []

    monkeypatch.setattr(titlebar.sys, "platform", "darwin")
    win = _window()
    zone = titlebar.attach(win)
    assert [f.__name__ for f in win.exposed] == ["drag_zone"]  # 화면이 부르는 이름 (band.ts)
    win.exposed[0]([[1, 2, 3, 4]])
    assert zone.holes == [(1.0, 2.0, 3.0, 4.0)]
    # 창 스타일은 창이 보인 뒤에 바꾼다. 보이기 전(before_show)에 바꾸면 띠 안의 버튼이 눌리지 않았다.
    assert len(win.events.shown.handlers) == 1 and win.events.before_show.handlers == []
    assert len(win.events.loaded.handlers) == 1


def test_the_app_window_uses_the_band():
    from kotonoha import desktop

    src = inspect.getsource(desktop.main)
    assert "titlebar.attach(window)" in src
    assert "&frame=inset" in src
    assert "drag_zone" in BAND_TS and 'params.get("frame") === "inset"' in (ROOT / "ui" / "src" / "api.ts").read_text(
        encoding="utf-8"
    )


def block(selector: str) -> str:
    # 같은 선택자를 뒤에서 다시 쓰면 앞 규칙을 덮는다 → 맨 위 규칙이 하나뿐이어야 이 검사가 뜻이 있다
    found = re.findall(r"(?m)^" + re.escape(selector) + r"\s*\{([^}]*)\}", CSS)
    assert len(found) == 1, (selector, len(found))
    return found[0]


def test_band_has_no_pill_and_leaves_room_for_the_window_buttons():
    bar = block(".toolbar")
    assert "position: absolute" in bar and "height: var(--band)" in bar
    assert "border-radius" not in bar  # 막대 없이 바탕 위에
    app = (ROOT / "ui" / "src" / "App.tsx").read_text(encoding="utf-8")
    assert 'className={under ? "toolbar under" : "toolbar"}' in app  # 유리(glass) 막대가 아니다
    inset = block(':root[data-frame="inset"]:not([data-fullscreen]) .toolbar')
    assert "padding-left: var(--lights-end, 84px)" in inset
    assert "padding-right: var(--lights-start, 20px)" in inset  # 좌우 여백을 같게 (신호등 왼쪽 = 버튼 오른쪽)


def test_band_inset_follows_the_measured_window_buttons():
    # 12-09: macOS 26 SDK로 빌드한 창은 신호등이 크고(지름 14·간격 23) 확대 버튼이 79pt에서 끝난다.
    # 옛 SDK(12·20)에서는 73pt. 여백은 잰 끝에서 같은 간격을 둔다 (옛 고정값 84와 같다)
    from kotonoha import titlebar

    assert titlebar.lights_end(73) == 84 and titlebar.lights_end(79) == 90 and titlebar.lights_end(78.4) == 90
    assert titlebar.lights_start(19) == 19 and titlebar.lights_start(19.4) == 19  # 오른쪽 여백 = 닫기 버튼까지


def test_measured_button_end_reaches_the_band_on_show_and_on_every_load(monkeypatch):
    # 창에서 잰 확대 버튼 끝(창 좌표) → 화면의 CSS 변수. 이름은 styles.css가 읽는 것과 같아야 한다
    import sys
    from types import SimpleNamespace as NS

    inset = block(':root[data-frame="inset"]:not([data-fullscreen]) .toolbar')
    var = re.search(r"padding-left: var\((--[\w-]+), 84px\)", inset).group(1)
    var_r = re.search(r"padding-right: var\((--[\w-]+), 20px\)", inset).group(1)
    monkeypatch.setitem(sys.modules, "AppKit", NS(NSWindowZoomButton=2, NSWindowCloseButton=0))
    monkeypatch.setattr(titlebar, "_lights", {})

    class Now:  # 스레드를 바로 돌린다
        def __init__(self, target, args, daemon):
            self.run = lambda: target(*args)

        def start(self):
            self.run()

    monkeypatch.setattr(titlebar.threading, "Thread", Now)
    calls = []
    zoom = NS(bounds=lambda: "bounds",  # 버튼 안 좌표: 창 좌표로 바꿔야 한다 (superview 좌표 frame()이 아니라)
              convertRect_toView_=lambda rect, view: NS(origin=NS(x=65.0), size=NS(width=14.0))
              if rect == "bounds" and view is None else None)
    monkeypatch.setattr(titlebar.sys, "platform", "darwin")
    win = _window()
    close = NS(bounds=lambda: "bounds",
               convertRect_toView_=lambda rect, view: NS(origin=NS(x=19.0), size=NS(width=14.0))
               if rect == "bounds" and view is None else None)
    win.native = NS(standardWindowButton_=lambda which: {2: zoom, 0: close}.get(which))
    win.run_js = calls.append
    titlebar.attach(win)
    win.events.loaded.handlers[0]()  # 재기 전에 페이지가 먼저 뜨면 아직 보낼 것이 없다
    assert calls == []
    titlebar._measure_lights(win)
    js = (f"document.documentElement.style.setProperty('{var}', '90px');"
          f"document.documentElement.style.setProperty('{var_r}', '19px')")
    assert calls == [js]
    win.events.loaded.handlers[0]()  # 다시 읽으면(새로 고침) 다시 보낸다
    assert calls == [js, js]
    assert "_measure_lights(window)" in inspect.getsource(titlebar._style)  # 창 스타일을 바꾼 뒤 잰다


@pytest.mark.parametrize(("exe_sdk", "fixed"), [((14, 2, 0), True), ((26, 2, 0), False)])
def test_mac_launcher_keeps_the_sdk_it_was_built_with(monkeypatch, exe_sdk, fixed):
    # PyInstaller가 낮춘 SDK 표시(Python 14.2)를 부트로더(runw)의 것으로 되돌리고 다시 서명해야 macOS 26의 창 모양
    # (신호등 크기)이 나온다. CI에는 macOS 빌드가 없으니 spec의 그 부분을 가짜 osx로 돌려 본다
    import sys
    from types import SimpleNamespace as NS

    pytest.importorskip("PyInstaller")
    import PyInstaller.utils

    spec = (ROOT / "packaging" / "kotonoha.spec").read_text(encoding="utf-8")
    part = spec[spec.index('if sys.platform == "darwin":'):spec.index("coll = COLLECT(")]  # 묶기 전에
    log, boot = [], (26, 2, 0)
    osx = NS(get_macos_sdk_version=lambda p: boot if p.replace("\\", "/").endswith("Darwin-64bit/runw") else exe_sdk,
             set_macos_sdk_version=lambda name, *v: log.append(("set", name, v)),
             sign_binary=lambda name, identity: log.append(("sign", name, identity)))
    monkeypatch.setattr(PyInstaller.utils, "osx", osx, raising=False)
    monkeypatch.setitem(sys.modules, "PyInstaller.utils.osx", osx)
    exec(part, {"sys": NS(platform="darwin"), "Path": Path, "exe": NS(name="/b/Kotonoha")})  # noqa: S102 — 우리 spec
    assert log == ([("set", "/b/Kotonoha", boot), ("sign", "/b/Kotonoha", None)] if fixed else [])


def test_line_and_blur_only_when_content_scrolls_under_the_band():
    edge = block(".toolbar::before")
    assert "opacity: 0" in edge and "backdrop-filter" in edge and "border-bottom: 1px solid var(--line)" in edge
    assert "z-index: -1" in edge  # 띠 자체에는 흐림이 없다 (그 안의 메뉴 유리가 띠 안만 비추게 된다)
    assert "backdrop-filter" not in block(".toolbar")
    assert "opacity: 1" in block(".toolbar.under::before")
    assert "calc(var(--band) +" in block(".content") and "calc(var(--band) +" in block(".content-full")


# ---------- 띠 오른쪽: 검색 · [설정 | 작업] 묶음 · 가져오기 ----------
APP = (ROOT / "ui" / "src" / "App.tsx").read_text(encoding="utf-8")
COMPONENTS = (ROOT / "ui" / "src" / "components.tsx").read_text(encoding="utf-8")


def px(decl: str, prop: str) -> list[int]:
    m = re.search(r"(?m)^\s*" + re.escape(prop) + r":\s*([^;]+);", decl)
    assert m, prop
    return [int(v) for v in re.findall(r"(\d+)(?:px)?(?=\s|$)", m.group(1).strip())]  # 0 도 센다 (padding: 0 9px …)


def test_right_edge_gap_equals_the_top_gap():
    # 34px 단추가 52px 띠 가운데 → 위아래 9px. 오른쪽 여백도 9px이어야 모서리에서 같은 간격으로 떨어진다.
    top = (titlebar.BAND - 34) // 2
    assert px(block(".toolbar"), "padding")[1] == top == 9
    assert px(block(".band-group"), "height") == [34]
    assert px(block(".search-field"), "height") == [34]
    assert re.search(r'<div className="band-group" data-no-drag>\s*(?:\{/\*[^*]*\*/\}\s*)?<Button\s+kind="plain"\s+icon="gear"', APP)
    assert "<ActivityButton" in APP.split('<div className="band-group" data-no-drag>')[1].split("</div>")[0]


def test_icons_sit_on_whole_pixels_inside_buttons():
    # 단추 안쪽(테두리 1px씩 뺀 26·32px) - 아이콘이 짝수여야 양옆 여백이 정수 (홀수면 1배 화면에서 반 픽셀 밀린다)
    m = re.search(r'size=\{size === "sm" \? (\d+) : (\d+)\}', COMPONENTS)
    assert m
    sm, md = int(m.group(1)), int(m.group(2))
    assert (26 - sm) % 2 == 0 and (32 - md) % 2 == 0
    assert (36 - md) % 2 == 0  # 묶음 안의 아이콘 단추 폭 36
    assert px(block(".band-group .btn-icon"), "width") == [36]


def test_jobs_button_uses_the_list_icon():
    activity = (ROOT / "ui" / "src" / "Activity.tsx").read_text(encoding="utf-8")
    assert '<Icon name="jobs"' in activity and 'name="activity"' not in activity
    assert re.search(r"^\s*jobs: \(", COMPONENTS, re.MULTILINE) and re.search(
        r"^\s*search: \(", COMPONENTS, re.MULTILINE
    )


def test_scrollbar_has_no_track_and_starts_below_the_band():
    assert "background: transparent" in block("::-webkit-scrollbar-track,\n::-webkit-scrollbar-corner")
    assert "margin-top: var(--band)" in block(".content::-webkit-scrollbar-track")
    assert "border-radius: 999px" in block("::-webkit-scrollbar-thumb")


def test_search_lives_in_the_band_and_filters_the_library():
    assert "<SearchField" in APP.split('<div className="band-tools">')[1].split("</header>")[0]
    assert "query={query}" in APP  # 서재가 받는다
    assert "const next = searchOver(view.kind, q);" in APP  # 다른 화면에서 치면 서재가 덮인다 (searchNav.ts)
    # 덮개를 걷을 때는 검색어를 전환 안에서 지운다: 먼저 지우면 서재 전체가 옛 화면으로 찍혀 깜빡인다
    assert "if (!next) return withTransition(() => {\n      setQuery(q);\n      setOverNow(false);\n    });" in APP
    assert APP.split("const search = (q: string) => {")[1].split("};")[0].count("setQuery(q)") == 3
    # ⌘F(macOS) / Ctrl+F 로 들어가고, Esc로 지운다
    assert 'e.key.toLowerCase() === "f"' in COMPONENTS and 'e.key === "Escape"' in COMPONENTS
    lib = (ROOT / "ui" / "src" / "Library.tsx").read_text(encoding="utf-8")
    assert 'import { matches } from "./searchNav";' in lib and "works.filter((w) => matches(w, query))" in lib
    assert "{!searching && <AddCard" in lib  # 검색 중에는 가져오기 칸을 숨긴다


# ---------- macOS 앱 메뉴의 「설정…」 ----------
def test_settings_menu_only_on_macos(monkeypatch):
    monkeypatch.setattr(titlebar.sys, "platform", "win32")
    assert titlebar.app_menu(object()) == []

    monkeypatch.setattr(titlebar.sys, "platform", "darwin")
    sent = []
    win = type("Win", (), {"run_js": lambda self, js: sent.append(js)})()
    [menu] = titlebar.app_menu(win)
    assert menu.title == "__app__"  # pywebview: 앱 이름 메뉴에 붙는다
    [item] = menu.items
    assert item.title == titlebar.settings_title()
    item.function()
    assert sent == [titlebar._OPEN_SETTINGS_JS]
    assert "kotonoha:settings" in titlebar._OPEN_SETTINGS_JS
    assert 'window.addEventListener("kotonoha:settings"' in APP  # 화면이 받아 설정을 연다


def test_settings_shortcut_survives_menu_rebuilds():
    # pywebview는 창이 앞으로 올 때마다 메뉴를 새로 만들어 ⌘,가 사라진다 → 그때마다 다시 단다
    assert "NSWindowDidBecomeKeyNotification" in titlebar._WATCHED
    src = inspect.getsource(titlebar._style)
    assert "for name in _WATCHED:" in src and "AppHelper.callAfter(_settings_shortcut)" in src
    from kotonoha import desktop

    assert "menu=titlebar.app_menu(window)" in inspect.getsource(desktop.main)


# ---------- 줄바꿈: 낱말 가운데서 꺾지 않는다 ----------
def test_text_never_breaks_inside_a_word_in_any_ui_language():
    # 기본 줄바꿈은 한글을 글자 단위로 끊는다 ("화|자"). 화면 언어와 상관없이 띄어쓰기 자리에서만 끊는다
    # (영어·일본어 화면의 한국어 메모·설명도). 일본어는 phrase.ts가 구절 사이에 넣은 줄바꿈 기회에서만 꺾는다.
    rule = block("html")
    assert "word-break: keep-all" in rule and "overflow-wrap: break-word" in rule
    # 일본어 화면: 구절 기회가 없는 긴 일본어(원문 등)가 칸을 밀어 넓히지 않게 칸 끝에서 끊을 수 있다
    assert "overflow-wrap: anywhere" in block("html:lang(ja)")
    i18n = (ROOT / "ui" / "src" / "i18n.ts").read_text(encoding="utf-8")
    assert i18n.count("document.documentElement.lang = ") == 2  # 처음과 바꿀 때 모두 html lang을 적는다
    assert "return { ...c, ja: phraseDeep(c.ja) };" in i18n and "const c = msgs(cat);" in i18n  # 모든 화면 문구
    # 이 규칙을 덮어 다시 글자 단위로 끊는 곳은 주소 칸뿐이다 (경로는 구분자 뒤에서 꺾는다: pathBreaks)
    assert set(re.findall(r"(?m)^([^\n{]+)\{[^}]*word-break: break-all", CSS)) == {".setup-url "}
    # 다른 곳에서 keep-all을 되돌리지 않는다 (body { word-break: normal } 등)
    assert sorted(re.findall(r"word-break: ([\w-]+)", CSS)) == ["break-all", "keep-all", "keep-all"]


# ---------- 설정집 남기기 · 설정집 파일 (화면 배선) ----------
def test_deleting_keeps_the_bible_unless_asked_and_files_have_entry_points():
    lib_ui = (ROOT / "ui" / "src" / "Library.tsx").read_text(encoding="utf-8")
    assert "const [alsoBible, setAlsoBible] = useState(false)" in lib_ui  # 기본: 설정집은 남긴다
    assert "deleteWork(work.id, keep)" in lib_ui and "{work.has_bible && (" in lib_ui
    assert "onExport={menu.work.has_bible && canPick" in lib_ui  # 카드 메뉴의 설정집 내보내기
    assert "onBibleFile={importBible}" in APP and 'setView({ kind: "bible", workId: r.work_id, file: f })' in APP
    bible_ui = (ROOT / "ui" / "src" / "Bible.tsx").read_text(encoding="utf-8")
    assert "<BibleFileActions" in bible_ui and 'hasCurrent ? mode : "replace"' in bible_ui
    # 파일에서 불러온 것은 초안일 뿐: 설정집이 없을 때도 적용해야 저장된다
    assert "const dirty = !!draft && (server ? !same(draft, server) : true);" in bible_ui
    setup = (ROOT / "ui" / "src" / "Setup.tsx").read_text(encoding="utf-8")
    assert "<KeptBibles />" in setup
    imp = (ROOT / "ui" / "src" / "ImportSheet.tsx").read_text(encoding="utf-8")
    assert "c.kept ? m.keptWork(c.title)" in imp
    # 안내는 띠 아래에 뜬다 (화면 아래의 적용 막대를 가리지 않게)
    assert "top: 60px" in block(".notices") and "bottom" not in block(".notices")


def test_fill_fills_the_visible_frame_and_a_second_double_click_restores():
    from types import SimpleNamespace as NS

    def rect(x, y, w, h):
        return NS(origin=NS(x=x, y=y), size=NS(width=w, height=h))

    visible = rect(0, 70, 1512, 870)

    class Win:
        def __init__(self):
            self.f = rect(100, 200, 900, 600)

        def screen(self):
            return NS(visibleFrame=lambda: visible)

        def frame(self):
            return self.f

        def setFrame_display_animate_(self, r, display, animate):
            # AppKit은 크기를 조금 맞출 수 있다 (최소 크기·반올림): 채울 때 1pt 어긋나게
            self.f = rect(r.origin.x, r.origin.y + (1 if r is visible else 0), r.size.width, r.size.height)

    w = Win()
    titlebar._fill(w)
    assert _xywh(w.f) == (0, 71, 1512, 870)  # 채움 (1pt 어긋남)
    titlebar._fill(w)
    assert _xywh(w.f) == (100, 200, 900, 600)  # 되돌림
    titlebar._fill(w)
    assert _xywh(w.f) == (0, 71, 1512, 870)  # 다시 채움 (되돌린 뒤에는 앞 크기를 잊었다)
    titlebar._fill(w)
    assert _xywh(w.f) == (100, 200, 900, 600)


def _xywh(r):
    return (r.origin.x, r.origin.y, r.size.width, r.size.height)


def run_search_nav(tmp_path, body: str):
    """ui/src/searchNav.ts를 node로 그대로 불러 body를 돌린다."""
    import json
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("node 없음")
    script = tmp_path / "nav.mts"
    src = (ROOT / "ui" / "src" / "searchNav.ts").as_uri()
    script.write_text(f'import {{ searchOver }} from "{src}";\n{body}\n', encoding="utf-8")
    out = subprocess.run([node, "--experimental-strip-types", "--no-warnings", str(script)],
                         capture_output=True, text=True, timeout=30, check=True)
    return json.loads(out.stdout)


def test_searching_from_another_screen_covers_it_and_clearing_pops_back(tmp_path):
    got = run_search_nav(tmp_path, """
const steps = [];
for (const [kind, q] of [["viewer", "b"], ["viewer", "bj"], ["viewer", ""], ["library", "b"], ["library", ""], ["setup", "x"]]) {
  steps.push(searchOver(kind, q));
}
console.log(JSON.stringify(steps));""")
    # 결과 보기에서 검색 → 덮임(계속) → 지우면 걷힘 / 서재에서 검색하면 덮지 않음 / 설정에서도 덮임
    assert got == [True, True, False, False, False, True]


def test_the_screen_under_the_search_stays_alive_and_comes_back_as_it_was():
    # 밑 화면은 지우지 않고 숨기기만 한다: 편집 중·고른 영역·스크롤이 그대로 (내비게이션의 pop처럼)
    assert 'inert={over}' in APP and '${over ? " under-search" : ""}' in APP
    assert re.search(r'\{over && \(\n\s*<div ref=\{searchLayer\} className="content search-layer">', APP)
    assert "setOverNow(false);\n        setViewNow(v);" in APP  # 다른 화면으로 옮기면 덮개를 걷는다
    assert 'onClick={() => (over ? search("") : goBack())}' in APP  # 덮개에서 뒤로 = 지우기
    assert "const under = useScrolledUnder(over ? searchLayer : settingsOver ? settingsLayer : scroller" in APP
    assert "paused={over || settingsOver}" in APP
    viewer = (ROOT / "ui" / "src" / "Viewer.tsx").read_text(encoding="utf-8")
    assert 'if (paused || t.tagName === "INPUT"' in viewer and "}, [pages.length, editing, paused]);" in viewer
    assert re.search(r"(?m)^\.content\.under-search \{\n  visibility: hidden;\n\}", CSS)
    assert re.search(r"(?m)^\.search-layer \{\n  position: absolute;\n  inset: 0;\n\}", CSS)


def test_the_settings_button_closes_settings_when_pressed_again():
    assert 'onClick={() => (shown.kind === "setup" ? goBack() : openSetup())}' in APP


def test_first_run_cannot_be_left_until_it_is_finished():
    # 12-09: 「나중에 하기」 대신, 다 마치기 전에는 시작하기를 떠날 수 없다 (서재로는 꺼져 있고 남은 단계를 옆에 적는다)
    assert 'const locked = !!status && !status.setup_done && !finished;' in APP
    assert re.search(r'if \(locked && !\(view\.kind === "setup" && view\.first\)\) setView\(\{ kind: "setup", first: true \}\)', APP)
    for guard in ('(over || view.kind !== "library") && !locked &&', 'disabled={locked} />', "disabled={locked}\n",
                  "<ImportMenu onPick={pick} onBibleFile={importBible} disabled={locked} />",
                  'if (locked || document.querySelector(".scrim:not([hidden])")) return;', "if (paths.length && !locked) setImportPaths(paths);"):
        assert guard in APP, guard
    setup = (ROOT / "ui" / "src" / "Setup.tsx").read_text(encoding="utf-8")
    assert 'disabled={first && !allDone}' in setup and "later:" not in setup
    assert "m.remaining(left." in setup and 'json: { setup_done: true }' in setup


def test_presets_follow_one_rule_for_both_companies_and_empty_library_does_not_scroll():
    # QA 12-09: 연결되지 않은 회사의 조합은 Claude든 GPT든 꺼진다. 빈 서재는 알림 띠가 있어도 스크롤이 없다
    setup = (ROOT / "ui" / "src" / "Setup.tsx").read_text(encoding="utf-8")
    assert 'const usable = co === "gpt" ? c.openai.ready : c.claude_ready;' in setup
    # 검증 리뷰 12-09: 위 줄만 남고 동작이 깨져도 통과하지 않게, 쓰는 자리까지
    assert "disabled={!usable}" in setup
    assert "const allDone = baseReady && c.ready && c.notice_seen;" in setup
    assert "const anyAi = c.claude_ready || c.openai.ready;" in setup and "done={anyAi}" in setup
    assert "anyAi && !c.ready && m.presetTitle" in setup and "done={anyAi && c.ready}" in setup
    assert "if (base.first) setFinished(true);" in APP
    assert "{!s.ai_ready\n            ? m.noAnyAi" in APP
    css = (ROOT / "ui" / "src" / "styles.css").read_text(encoding="utf-8")
    assert ".content:has(> .empty) {\n  display: flex;\n  flex-direction: column;" in css and ".content > .empty {\n  flex: 1;\n  height: auto;" in css


def test_search_finds_an_original_title_by_its_names_in_other_languages(tmp_path):
    """원문 제목(ブラックジャックによろしく)을 번역 언어·영어 이름으로도 찾는다 (searchNav.ts matches)."""
    import json
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("node 없음")
    script = tmp_path / "match.mts"
    src = (ROOT / "ui" / "src" / "searchNav.ts").as_uri()
    script.write_text(f'''import {{ matches }} from "{src}";
const w = {{ title: "ブラックジャックによろしく", author: "佐藤秀峰",
  names: ["블랙잭에게 안부를", "사토 슈호", "Give My Regards to Black Jack", "Shuho Sato"] }};
const bare = {{ title: w.title, author: w.author }};
const qs = ["블랙잭", "블랙 잭", "black jack", "BLACKJACK", "regards", "사토", "shuho", "ブラ", "ﾌﾞﾗ", "佐藤", "", " - ", "슈퍼맨"];
const boys = {{ title: "20世紀少年", names: ["20th Century Boys"] }}, star = {{ title: "★★★" }};
const extra = [matches(boys, "20"), matches(boys, "21"), matches(boys, "21世紀"), matches(boys, "century boy"), matches(w, "!"), matches(w, "★"),
  matches(star, "★"), matches(star, " ★ "), matches(star, "!")];
console.log(JSON.stringify({{ w: qs.map((q) => matches(w, q)), bare: qs.map((q) => matches(bare, q)), extra }}));''', encoding="utf-8")
    out = subprocess.run([node, "--experimental-strip-types", "--no-warnings", str(script)],
                         capture_output=True, text=True, timeout=30, check=True)
    got = json.loads(out.stdout)
    assert got["w"] == [True] * 11 + [False, False]  # " - ": 기호만 친 검색어는 다 보이지 않는다
    # 다른 언어 이름이 없으면 원문(반각 가나도 NFKC로)과 빈 검색어만 맞는다
    assert got["bare"] == [False] * 7 + [True, True, True, True, False, False]
    # 숫자도 글자처럼 견주고, 기호만 친 검색어는 다 보이지 않고 기호 그대로 견준다
    assert got["extra"] == [True, False, False, True, False, False, True, True, False]


def test_dev_run_on_mac_uses_a_launcher_built_with_the_current_sdk():
    # 12-09: `uv run kotonoha`의 창은 옛 모양(작은 신호등)이었다 — uv의 python이 SDK 14로 빌드돼 있어서.
    # dev.sh는 지금 SDK로 빌드한 실행기로 Python을 띄우고, 빌드 도구가 없으면 그냥 uv run으로 띄운다
    mac = ROOT / "packaging" / "macos"
    assert "Py_BytesMain(argc, argv)" in (mac / "dev-launcher.c").read_text(encoding="utf-8")
    sh = (mac / "dev.sh").read_text(encoding="utf-8")
    if not (ROOT / ".git").exists():
        pytest.skip("git 저장소가 아니다 (소스 묶음)")
    # 실행할 수 있다: git에 기록된 모드로 본다 (Windows 파일 시스템에는 실행 비트가 없다)
    mode = subprocess.run(["git", "ls-files", "--stage", "packaging/macos/dev.sh"], cwd=ROOT,
                          capture_output=True, text=True, check=True).stdout
    assert mode.startswith("100755"), mode
    # 도구가 없거나(/usr/bin/xcrun은 늘 있어서 xcode-select로 본다) 빌드가 안 되면 uv run으로. 폴더는 옮기지 않는다
    assert 'fallback() { exec uv run --project "$root" kotonoha "$@"; }' in sh
    assert 'xcode-select -p >/dev/null 2>&1 || fallback "$@"' in sh and '-o "$stub" || fallback "$@"' in sh
    assert "\ncd " not in sh and 'exec "$stub" "$root/.venv/bin/kotonoha" "$@"' in sh
    assert "$stub -ot $src" in sh and "$stub -ot $cfg" in sh  # 실행기·Python이 바뀌면 다시 빌드
    assert "--inexact" in sh  # uv run처럼 손으로 넣은 패키지를 지우지 않는다


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS 개발 실행기")
def test_dev_launcher_builds_and_runs_python_from_the_venv(tmp_path):
    # dev.sh와 같은 플래그로 빌드한 실행기가 이 .venv의 Python을 띄운다 (링크·rpath·Py_BytesMain)
    if subprocess.run(["xcode-select", "-p"], capture_output=True, check=False).returncode != 0:
        pytest.skip("개발자 도구 없음")
    venv = Path(sys.prefix)
    cfg = (venv / "pyvenv.cfg").read_text(encoding="utf-8")
    home = Path(re.search(r"^home = (.+)$", cfg, re.MULTILINE).group(1)).parent
    ver = f"{sys.version_info[0]}.{sys.version_info[1]}"
    stub = venv / "bin" / "kotonoha-mac-test"  # .venv/bin에 둬야 그 .venv를 찾는다
    try:
        subprocess.run(["xcrun", "clang", "-O2", f"-I{home}/include/python{ver}",
                        str(ROOT / "packaging" / "macos" / "dev-launcher.c"), f"-L{home}/lib", f"-lpython{ver}",
                        f"-Wl,-rpath,{home}/lib", "-o", str(stub)], check=True, capture_output=True, timeout=60)
        out = subprocess.run([str(stub), "-c", "import sys, kotonoha; print(sys.prefix)"],
                             capture_output=True, text=True, timeout=60, check=True)
        assert Path(out.stdout.strip()) == venv
    finally:
        stub.unlink(missing_ok=True)
