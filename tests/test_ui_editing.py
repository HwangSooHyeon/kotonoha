"""편집 화면이 사람이 쓰던 글과 실패를 다루는 방식 (소스 검사: UI 테스트 도구 없이 지키는 약속)."""

import re
from pathlib import Path

EDITOR = (Path(__file__).parents[1] / "ui" / "src" / "Editor.tsx").read_text(encoding="utf-8")
# 주석은 빼고 본다 (주석 처리한 코드를 살아 있는 것으로 읽지 않게). 문자열 속 // 은 이 파일에서 URL 정도라 상관없다
CODE = re.sub(r"/\*.*?\*/", "", re.sub(r"(?<![:\"'])//[^\n]*", "", EDITOR), flags=re.DOTALL)


def region_form() -> str:
    src = CODE[CODE.index("function RegionForm"):]
    return src[: src.index("\nfunction ") if "\nfunction " in src else len(src)]


def test_a_background_translation_change_does_not_replace_what_the_user_is_typing():
    # 서버 번역이 바뀌면 글상자를 따라 바꾸되, 사람이 고치기 시작한 글이면 그대로 둔다.
    # UI 실행 테스트 도구가 없어 소스로 본다 (v1.0 전에 renderHook 테스트로 바꿀 것)
    form = region_form()
    # 서버 값으로 무조건 덮는 곳은 사람이 누르는 '되돌리기'뿐이다
    assert not re.findall(r"(?<!onClick=\{\(\) => )setText\(\s*r\.translation\s*\)", form)
    assert re.search(r"const (\w+) = (\w+)\.current;\s*\2\.current = r\.translation;", form)  # 바뀌기 전 값을 기억하고 갱신
    assert re.search(r"setText\(\((\w+)\) => \(\1 === \w+ \|\| cleanText\(\1\) === r\.translation \? r\.translation : \1\)\)",
                     form)
    assert re.search(r"\}, \[r\.translation\]\);", form)  # 서버 번역이 바뀔 때마다


def test_the_editor_cleans_text_like_the_server_does():
    # 저장하면 서버가 공백을 정리한다. 화면이 같은 규칙으로 견줘야 저장한 뒤에도 글상자가 서버를 따라간다
    import json
    import shutil
    import subprocess

    import pytest

    from kotonoha.editing import _clean_text

    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    fn = EDITOR[EDITOR.index("export function cleanText"):]
    fn = fn[: fn.index("\n}\n") + 2].replace("export function", "function").replace("(text: string): string", "(text)")
    samples = ["abc\n", " abc ", "안녕  하세요", "a\n\nb", "a\r\nb", "\u3000가\u3000나 ", "\t줄\n  \n끝  "]
    out = subprocess.run([node, "-e", fn + f"\nprocess.stdout.write(JSON.stringify({json.dumps(samples)}.map(cleanText)))"],
                         capture_output=True, encoding="utf-8", timeout=30, check=True).stdout
    assert json.loads(out) == [_clean_text(x) for x in samples]


def test_every_failed_page_edit_shows_why():
    # 그리기·붓·지우기는 영역 창 밖에서 고치므로, 실패 알림을 고치기 요청 하나에 둔다
    hook = EDITOR[EDITOR.index("export function useEdit"):]
    hook = hook[: hook.index("\n}\n")]
    hook = re.sub(r"(?<![:\"'])//[^\n]*", "", hook)
    assert re.search(r"onError: \((\w+)\) => notify\(errText\(\1\), \"err\"\)", hook)


def test_character_names_follow_the_screen_language():
    # 화면이 원문 언어(일본어)면 원문 이름, 아니면 번역 이름. 없으면 다른 쪽, 둘 다 없으면 id
    import json
    import shutil
    import subprocess

    import pytest

    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    fmt = (Path(__file__).parents[1] / "ui" / "src" / "format.ts").read_text(encoding="utf-8")
    fn = fmt[fmt.index("export function characterName"):]
    fn = fn[: fn.index("\n}\n") + 2].replace("export function", "function")
    fn = re.sub(r"\(c: Pick<[^>]*>, ui: string, source\?: string, target\?: string\): string", "(c, ui, source, target)", fn)
    fn = fn.replace(" as keyof typeof c.names", "")
    c = {"id": "patient", "name_source": "急患", "name_target": "응급 환자"}  # 예전 설정집: names 없음
    n = {**c, "name_target": "구급 환자", "names": {"ko": "응급 환자", "en": "Emergency patient", "ja": "急患"}}
    cases = [(c, "ko", "ja"), (c, "ja", "ja"), (c, "en", "ja"), ({**c, "name_target": ""}, "ko", "ja"),
             ({**c, "name_source": ""}, "ja", "ja"), ({**c, "name_source": "", "name_target": ""}, "ko", "ja"),
             (n, "en", "ja"), (n, "ko", "ja"), (n, "ja", "ja"), ({**n, "names": {**n["names"], "en": ""}}, "en", "ja")]
    js = fn + f"\nprocess.stdout.write(JSON.stringify({json.dumps(cases)}.map(([c, u, s]) => characterName(c, u, s, \"ko\"))))"
    out = subprocess.run([node, "-e", js], capture_output=True, encoding="utf-8", timeout=30, check=True).stdout
    assert json.loads(out) == ["응급 환자", "急患", "응급 환자", "急患", "응급 환자", "patient",
                               # 영어 화면은 받아 둔 영어 이름, 번역 언어 화면은 사람이 고친 번역 이름이 먼저
                               "Emergency patient", "구급 환자", "急患", "구급 환자"]


def test_a_line_once_selected_does_not_stay_highlighted():
    # 목록에서 대사를 누르면 목록이 고치기 창으로 바뀌어 마우스가 떠난 신호가 오지 않는다: 목록이 사라질 때 강조를 지운다
    viewer = re.sub(r"(?<![:\"'])//[^\n]*", "", (Path(__file__).parents[1] / "ui" / "src" / "Viewer.tsx").read_text(encoding="utf-8"))
    panel = viewer[viewer.index("function ReviewPanel"):]
    panel = panel[: panel.index("\nfunction ")]
    assert re.search(r"useEffect\(\(\) => \(\) => setHover\(null\), \[setHover\]\)", panel)
    # 페이지 밖 빈 곳을 누르면 고른 것을 푼다 (스크롤 막대는 빼고)
    stage = CODE[CODE.index('className={`edit-scroll'):]
    stage = stage[: stage.index("ref={stage}") + 400]
    assert 'if (e.target === el && e.button === 0 && tool === "select" && !onBar) setSelected([]);' in stage
    assert "const onBar = e.nativeEvent.offsetX >= el.clientWidth || e.nativeEvent.offsetY >= el.clientHeight;" in stage
    # 페이지를 넘기면 지난 페이지의 강조를 지운다 (고정하던 것을 없앤 자리)
    turn = viewer[viewer.index("const resetEdit = edit.reset;"):]
    turn = turn[: turn.index("}, [")]
    assert "setHover(null);" in turn and "setSelected([]);" in turn
    # 화자 이름은 화면 언어로: 결과 보기의 이름표와 편집의 화자 고르기가 같은 표를 쓴다
    assert "const source = data?.job.source_lang;" in viewer and "const target = data?.job.target;" in viewer
    assert "[c.id, characterName(c, lang, source, target)]" in viewer
    assert "name: names.get(c.id) || c.id" in CODE


def _ui(name: str) -> str:
    text = (Path(__file__).parents[1] / "ui" / "src" / name).read_text(encoding="utf-8")
    return re.sub(r"/\*.*?\*/", "", re.sub(r"(?<![:\"'])//[^\n]*", "", text), flags=re.DOTALL)


def test_result_view_lines_are_not_clickable():
    # 결과 보기에서 대사를 눌러 고정하던 것은 뜻이 없고, 편집으로 넘어가도 강조가 남았다: 누르기는 편집 중에만
    viewer = _ui("Viewer.tsx")
    assert "pinned" not in viewer and "setPinned" not in viewer
    assert "onPick={inEdit ? (id) => setSelected([id]) : undefined}" in viewer
    css = _ui("styles.css")
    item = css[css.index(".review-item {"):]
    assert "cursor: pointer" not in item[: item.index("}")]  # 누를 수 없는 줄은 손가락 모양이 아니다


def test_settings_stack_on_top_of_the_screen_below():
    # 설정은 보던 화면 위에 쌓인다: 밑 화면을 그대로 두고(편집 중·쪽·스크롤) 닫으면 그 상태로 돌아간다
    app = _ui("App.tsx")
    assert 'const base: View = view.kind === "setup" && view.from ? view.from : view;' in app
    body = app[app.index("ref={scroller}"): app.index('{view.kind === "setup" && view.from && (')]
    assert "view.kind ===" not in body  # 밑 화면은 base로만 그린다 (설정을 열어도 바뀌지 않는다)
    assert "paused={over || settingsOver}" in body
    # 설정 밑의 화면은 보이지 않고(under-search), 눌리지 않고(inert), 화면 읽기에서도 빠진다
    start = app.index("ref={scroller}")
    head = app[start: app.index(">", app.index("aria-hidden=", start))]
    for attr in ('${over || settingsOver ? " under-search" : ""}', "inert={over || settingsOver}",
                 "aria-hidden={over || settingsOver || undefined}"):
        assert attr in head, attr
    # 뒤로(왼쪽 위 단추)도 쌓기 전 화면으로: 편집 중·쪽·스크롤이 그대로
    assert re.search(r'const back = \(\): View =>\s*view\.kind === "setup" && view\.from\s*\?\s*view\.from\s*:', app)
    assert "<Setup first={false} onDone={() => setView(view.from!)} />" in app
    # 밑 화면의 시트(body에 붙는다)가 떠 있으면 ⌘,로도 열지 않는다: 시트가 설정 위에 남는다 (12-10 리뷰)
    opener = app[app.index("const openSetup = () => {"):]
    opener = opener[: opener.index("\n  };")]
    assert 'if (locked || document.querySelector(".scrim:not([hidden])")) return;' in opener
    # 닫으면 열었던 단추로 초점이 돌아간다 (밑 화면이 살아 있으므로)
    assert "opener.current = document.activeElement" in opener
    assert "if (opener.current.isConnected) opener.current.focus({ preventScroll: true });" in app
    # Esc로 닫는다 (창 안에 겹친 설정). 시트·작업 목록·메뉴가 먼저, 입력기 조합·검색 칸은 건드리지 않는다 (12-10 기기 확인)
    esc = app[app.index("const closeSettings = useRef"):]
    esc = esc[: esc.index("}, [settingsOver, over]);")]
    assert "closeSettings.current = goBack;" in esc and "if (!settingsOver || over) return;" in esc
    # 실제로 닫고(가드 뒤 마지막 줄), 누를 때 받고, 설정이 닫히면 듣기를 거둔다 (남으면 다음 화면에서 Esc가 뒤로 간다)
    assert esc.rstrip().endswith("""closeSettings.current();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);""")
    # 닫히는 중인 잔상(.leaving)은 세지 않는다: 시트를 Esc로 닫고 곧바로 한 번 더 누르면 설정이 닫힌다 (12-11 리뷰)
    for guard in ('e.key !== "Escape" || e.isComposing || e.keyCode === 229 || e.defaultPrevented',
                  'e.target instanceof HTMLInputElement && e.target.type === "search"',
                  '".scrim:not([hidden]):not(.leaving), .popover:not(.leaving), .menu:not(.leaving)"'):
        assert guard in esc, guard
    # 그래서 메뉴는 저마다 Esc로 닫혀야 한다: 가져오기(+) 메뉴는 설정 위에서도 살아 있다 (12-11 리뷰: 막혀 있었다)
    menu = app[app.index("function ImportMenu("):]
    menu = menu[: menu.index('<div className="menu-wrap"')]
    assert 'const onKey = (e: KeyboardEvent) => e.key === "Escape" && (e.preventDefault(), setOpen(false));' in menu
    assert 'window.addEventListener("keydown", onKey);' in menu and 'window.removeEventListener("keydown", onKey);' in menu
    # 맨 위 하나만 닫는다: 메뉴·목록·시트·검색 칸이 받은 Esc는 표시(defaultPrevented)를 남겨 설정이 같이 닫히지 않는다.
    # 열린 순서와 상관없이 (⌘,로 메뉴 위에 설정을 연 경우도) (12-11 리뷰)
    for name, needle in (("Activity.tsx", 'e.key === "Escape" && (e.preventDefault(), setOpen(false))'),
                         ("components.tsx", 'e.key === "Escape" && (e.preventDefault(), onClose())'),
                         ("Library.tsx", 'e.key === "Escape" && (e.preventDefault(), onClose())')):
        assert needle in _ui(name), (name, needle)
    assert re.search(r'if \(e\.key === "Escape"\) \{\s*e\.preventDefault\(\);\s*onChange\(""\);', _ui("components.tsx"))  # 검색 칸


def test_round_boxes_keep_the_scrollbar_off_their_corners():
    css = _ui("styles.css")
    for sel in (".rail::-webkit-scrollbar-track", ".review::-webkit-scrollbar-track", ".popover::-webkit-scrollbar-track"):
        assert sel in css
    # 패널 칸이 패널 그림자를 사각형으로 자르지 않는다
    slot = css[css.index(".side-slot {"):]
    slot = slot[: slot.index("}")]
    assert "overflow: hidden" not in slot and "clip-path: inset(-64px -64px -64px " in slot
    # 굴곡 안쪽에서만: 막대 길이가 상자보다 짧다
    for sel, margin in ((".rail::-webkit-scrollbar-track", "16px;"), (".review::-webkit-scrollbar-track", "16px;"),
                        (".popover::-webkit-scrollbar-track", "var(--radius);")):
        rule = css[css.index(sel):]
        assert f"margin: {margin}" in rule[: rule.index("}")], sel
    pick = css[css.index(".review-item.pick {"):]
    assert "cursor: pointer" in pick[: pick.index("}")]


def test_export_sheet_opens_the_chosen_folder_and_work_actions_have_names():
    # 12-11 기기 확인: 내보내기 설정에서 지금 고른 저장 폴더를 바로 연다. 폴더 바꾸기 단추는 「변경」
    sheet = _ui("ExportSheet.tsx")
    assert 'api(`/jobs/${job.id}/open-folder`, { json: { folder: o.folder } })' in sheet
    assert "onClick={() => openFolder.mutate()}" in sheet and "{m.openFolder}" in sheet
    assert "isStatus(e, 404) ? m.folderMissing : errText(e)" in sheet
    assert 'choose: "변경",' in sheet and 'choose: "Change",' in sheet and 'choose: "変更",' in sheet
    # 작품 화면: 결과 보기 옆의 위치 열기·내보내기에 이름을 단다. 멈춤·재개·다시 시도·취소는 아이콘만. 작업 목록(좁다)은 아이콘만
    work = _ui("WorkView.tsx")
    assert "<JobActions job={job} onView={() => onView(job)} labeled />" in work
    assert "{labeled && m.revealShort}" in work and "{labeled && m.exportShort}" in work
    for icon_only in ('icon="pause" onClick={() => run("pause")} title={m.pause} />',
                      'icon="play" onClick={() => run("resume")} title={m.resume} />',
                      'icon="close" onClick={() => run("cancel")}'):
        assert icon_only in work, icon_only
    activity = _ui("Activity.tsx")
    assert "<JobActions job={j} onView={() => (setOpen(false), onView(j))} />" in activity
