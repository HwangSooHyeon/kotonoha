"""화면 글자가 낱말 가운데서 꺾이지 않게 (12-10 기기 확인: 일본어 편집 화면의 サイ|ズ).

화면 실행 도구가 없어 phrase.ts는 node로 돌려 보고, 나머지는 소스·CSS를 읽어 확인한다.
전수조사(세 언어 × 960·1280·1680 폭 × 서재·작업·설정·설정집·결과·편집·가져오기·내보내기 등)는 브라우저에서 했다."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

UI = Path(__file__).parents[1] / "ui" / "src"
CSS = (UI / "styles.css").read_text(encoding="utf-8")


def block(selector: str) -> str:
    found = re.findall(r"(?m)^" + re.escape(selector) + r"\s*\{([^}]*)\}", CSS)
    assert len(found) == 1, (selector, len(found))
    return found[0]


def _node(code: str) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    ver = subprocess.run([node, "-p", "process.versions.node"], capture_output=True, encoding="utf-8", check=True).stdout
    if tuple(map(int, ver.strip().split(".")[:2])) < (22, 6):
        pytest.skip("node 22.6 이상이 .ts를 바로 읽는다")
    head = f"const m = await import({json.dumps((UI / 'phrase.ts').as_uri())});"
    return subprocess.run([node, "--experimental-strip-types", "--no-warnings", "--input-type=module", "-e", head + code],
                          capture_output=True, encoding="utf-8", timeout=60, check=True).stdout


def _run_phrase(cases: list[str], fn: str = "phrase") -> list[str]:
    return json.loads(_node(f"process.stdout.write(JSON.stringify({json.dumps(cases, ensure_ascii=False)}"
                            f".map((s) => m.{fn}(s).replace(/\\u200b/g, '|'))));"))


def test_japanese_breaks_only_between_phrases():
    got = _run_phrase([
        "サイズ", "フォント",  # 편집 화면 이름 칸 (꺾이던 것)
        "先に組み合わせ比較で品質を確認してください。",
        "見落とされた吹き出しを囲んでください。その吹き出しだけを読み取って翻訳します。",
        "Claude のサブスクリプション (Pro 以上) か Anthropic の APIキーで接続します。",
        "元ファイルは上書きしません。",
        "2巻・1巻完了",
        "彼は「先輩」と言った。",  # 여는 괄호는 뒤 구절에 붙는다
        "사이토 에이지로가 말했다",  # 한국어는 띄어쓰기로 꺾는다: 그대로
        "Side by side",
        "",
    ])
    assert got[0] == "サイズ" and got[1] == "フォント"
    assert got[2] == "先に|組み合わせ|比較で|品質を|確認してください。"
    assert got[3] == "見落とされた|吹き出しを|囲んでください。|その|吹き出しだけを|読み取って|翻訳します。"
    assert "APIキーで|" in got[4] and "|サブスクリプション" in got[4]
    assert got[5] == "元ファイルは|上書きしません。"
    assert got[6] == "2巻・|1巻完了"
    assert got[7] == "彼は|「先輩」と|言った。"
    assert got[8:] == ["사이토 에이지로가 말했다", "Side by side", ""]


def test_phrasing_twice_or_inside_another_message_adds_no_extra_breaks():
    # 오류 문구(errText)가 다른 문구 안에 들어가 한 번 더 지나도 기회가 겹치지 않는다. 第3版·1/2는 한 덩어리
    once, again, inner, dai, frac = _run_phrase(
        ["作品分析を始めます", "作品分析を\u200b始めます", "失敗: 作品分析を\u200b始めます", "第3版と第1話", "1/2ページ"])
    assert once == again == "作品分析を|始めます"
    assert inner == "失敗: 作品分析を|始めます"
    assert dai == "第3版と|第1話" and frac == "1/2ページ"


def test_copied_text_leaves_the_invisible_breaks_behind():
    # 줄바꿈 기회는 화면에만: 복사한 경로·주소·원문에 섞이면 붙여 넣어도 맞지 않는다 (12-10 리뷰)
    # pywebview는 화면 글자 고르기를 꺼 둔다(text_select=False → body user-select: none). 경로만 골라 복사할 수 있다 (12-10 기기 확인)
    assert "user-select: text" in block(".export-path")
    main = (UI / "main.tsx").read_text(encoding="utf-8")
    assert 'document.addEventListener("copy"' in main
    assert 'e.clipboardData.setData("text/plain", text.split("\\u200b").join(""));' in main and "e.preventDefault();" in main


def test_catalog_functions_and_lists_and_repeated_calls_are_phrased():
    # 화면 문구 묶음: 글자, 글을 돌려주는 함수(m.volumes(n)), 배열, 안쪽 객체까지. 같은 글을 다시 그려도(캐시) 같다
    out = json.loads(_node(
        "const c = m.phraseDeep({ s: '作品分析を始めます', f: (n) => n + '巻を開いています', a: ['吹き出しを囲んでください'],"
        " o: { t: '元ファイルは上書きしません' }, n: 3 });"
        "const twice = [m.phrase('組み合わせ比較で確認'), m.phrase('組み合わせ比較で確認')];"
        "process.stdout.write(JSON.stringify([c.s, c.f(3), c.a[0], c.o.t, c.n, ...twice]).replace(/\\u200b/g, '|'));"))
    assert out[:5] == ["作品分析を|始めます", "3巻を|開いています", "吹き出しを|囲んでください", "元ファイルは|上書きしません", 3]
    assert out[5] == out[6] == "組み合わせ|比較で|確認"


def test_paths_break_after_separators_only():
    got = _run_phrase(["/Users/a/번역/2권 [ko]", "C:\\x\\y"], "pathBreaks")
    assert got == ["/|Users/|a/|번역/|2권 [ko]", "C:\\|x\\|y"]


def test_every_ui_string_and_server_text_is_phrased():
    i18n = (UI / "i18n.ts").read_text(encoding="utf-8")
    assert "return { ...c, ja: phraseDeep(c.ja) };" in i18n and "const c = msgs(cat);" in i18n
    api = (UI / "api.ts").read_text(encoding="utf-8")
    assert "export const errText = (e: unknown): string => phrase(" in api  # 엔진 오류 문구
    assert "text: phrase(text)" in (UI / "components.tsx").read_text(encoding="utf-8")  # 알림
    # 엔진이 보낸 조합 설명, AI·OCR이 쓴 글(번역·원문·메모·설명·줄거리)과 작품 제목
    for name, needles in {
        "Setup.tsx": ["{phrase(p.help)}"],
        "ImportSheet.tsx": ["phrase(presets.find("],
        "Viewer.tsx": ["{phrase(r.translation)", "{phrase(r.source_text)}", "{phrase(r.memo)}"],
        "Editor.tsx": ["{phrase(r.memo)}", "phrase(r.source_text || r.ocr_text)"],
        "Bible.tsx": ["{phrase(c.description)}", "{phrase(draft.summary)}", "{phrase(st.summary)}", "{phrase(t.note)}"],
        "Library.tsx": ["{phrase(work.title)}"],
        "WorkView.tsx": ["{phrase(w.title)}"],
        "ExportSheet.tsx": ["{pathBreaks(preview(job, o))}"],
    }.items():
        src = (UI / name).read_text(encoding="utf-8")
        for n in needles:
            assert n in src, (name, n)


def test_labels_that_wrapped_or_were_cut_now_fit():
    # 편집 화면 이름 칸: 일본어 サイズ·フォント가 32px 칸에서 두 줄로 꺾였다
    key = block(".insp-key")
    assert "white-space: nowrap" in key and not re.search(r"(?m)^  width: 32px", key)
    # 내보내기 이름 칸: 영어 Pages to re-save가 92px 칸에서 꺾였다
    assert "minmax(92px, max-content)" in block(".export-grid")
    # 편집 안내: 한 줄 말줄임이면 읽을 수 없었다 → 두 줄까지
    hint = block(".edit-hint")
    assert "-webkit-line-clamp: 2" in hint and "nowrap" not in hint
    # 왼쪽 「要確認 3ページ」: 스크롤 막대가 생기면 말줄임으로 잘렸다 → 두 줄까지
    rail = block(".rail-filter")
    assert "ellipsis" not in rail and "nowrap" not in rail
    assert "display: -webkit-box" in hint and "-webkit-box-orient: vertical" in hint  # 없으면 line-clamp가 듣지 않는다
    assert not re.search(r"(?m)^\s*height:|overflow: hidden", rail)
    # 경로: 글자 단위가 아니라 구분자 뒤에서
    path = block(".export-path")
    assert "break-all" not in path and "keep-all" in path
    # 설정집 줄거리·안내: 칸이 넓은데 760·720px에서 꺾여 오른쪽이 비었다 (12-10 기기 확인) → 칸을 다 쓴다
    assert "max-width" not in block(".prose") and "max-width" not in block(".bible-lede")
    assert "max-width: 1080px" in block(".bible")


def test_export_sheet_width_follows_its_choices_not_a_fixed_width():
    # 12-11 기기 확인: 영어 「Package」 줄이 560px 시트에서 PDF만 둘째 줄로 내려갔다. 폭을 고정하지 않고 선택지에 맞춘다
    # (언어마다 달라도 된다). 설명·경로 글은 폭을 늘리지 않고 그 안에서 꺾는다
    sheet = block(".sheet-fit")
    assert "width: fit-content" in sheet and "min-width: min(560px, 94vw)" in sheet and "max-width: 94vw" in sheet
    # 짝으로만 듣는다: width 0만 두면 글이 한 글자 폭으로 찌그러진다 → 넓이는 칸 폭(min-width 100%)이나 남는 폭(flex 1 1 0)에서
    notes = block(".sheet-fit .sheet-head .small,\n.sheet-fit .setup-col .small,\n.sheet-fit .export-err")
    assert "width: 0;" in notes and "min-width: 100%;" in notes
    inline = block(".sheet-fit .row > .small,\n.sheet-fit .export-out .export-path")
    assert "flex: 1 1 0;" in inline and "width: 0;" in inline and "min-width: 0;" in inline
    head = block(".sheet-fit .sheet-head > div")
    assert "flex: 1;" in head and "min-width: 0;" in head
    assert "<Sheet onClose={onClose} fit>" in (UI / "ExportSheet.tsx").read_text(encoding="utf-8")
    comp = (UI / "components.tsx").read_text(encoding="utf-8")
    assert '${fit ? " sheet-fit" : ""}' in comp


def test_beside_the_original_means_the_source_folder():
    # 12-11 리뷰: 사용자 지정 폴더로 내보낸 뒤 「원본 옆」으로 되돌리면 미리보기가 지난 출력의 폴더를 보였다
    sheet = (UI / "ExportSheet.tsx").read_text(encoding="utf-8")
    assert "const raw = o.folder || job.source_dir;" in sheet and "o.folder || dirname(job.output);" not in sheet
    assert "source_dir: string;" in (UI / "api.ts").read_text(encoding="utf-8")


def test_visible_button_text_is_inside_its_spoken_name():
    # Button은 title을 aria-label로 쓴다: 보이는 글이 그 안에 있어야 음성 제어로 누를 수 있다 (WCAG 2.5.3, 12-11 리뷰)
    work = (UI / "WorkView.tsx").read_text(encoding="utf-8")
    for short, long_ in (("revealShort", "reveal"), ("exportShort", "exportTitle")):
        shorts = re.findall(short + r': "([^"]+)"', work)
        longs = re.findall(r"\n    " + long_ + r': "([^"]+)"', work)
        assert len(shorts) == len(longs) == 3, (short, shorts, longs)
        for s, t in zip(shorts, longs, strict=True):
            assert s.lower() in t.lower(), (s, t)


def test_pdf_note_is_always_there_so_the_sheet_does_not_jump():
    # 12-11 기기 확인: PDF를 고르면 안내가 생기며 시트가 툭 늘어났고, 펼치는 애니메이션은 끝이 끊겼다 → 늘 보인다
    sheet = (UI / "ExportSheet.tsx").read_text(encoding="utf-8")
    assert '<div className="small muted">{m.pdfNote}</div>' in sheet and 'o.form === "pdf" && <div' not in sheet
    assert "expand" not in sheet and not re.search(r"(?m)^\.expand", CSS)
    assert all(x in sheet for x in ("PDF로 내보낼 때는", "When exporting as PDF", "PDFで書き出すときは"))  # PDF일 때의 이야기임을 밝힌다
    # 안내가 시트를 넓히지 않는다, 스크롤 막대가 생겨도 폭이 튀지 않는다
    assert "width: 0;" in block(".sheet-fit .sheet-head .small,\n.sheet-fit .setup-col .small,\n.sheet-fit .export-err")
    assert re.search(r"@supports \(scrollbar-gutter: stable\) \{\s*\.sheet-fit \.sheet-body \{\s*scrollbar-gutter: stable;"
                     r"\s*padding-right: 13px;", CSS)
    # 이름: 묶음 형태 → 내보낼 파일 형식 (12-11 기기 확인)
    assert all(f'form: "{x}",' in sheet for x in ("내보낼 파일 형식", "Export as", "書き出す形式"))


def test_reveal_stays_but_cannot_be_pressed_while_the_output_file_is_missing():
    # 12-11 기기 확인: 다시 내보내는 동안 「위치 열기」가 사라졌다 → 두고, 결과 파일이 아직·이제 없을 때만 누를 수 없게
    work = (UI / "WorkView.tsx").read_text(encoding="utf-8")
    assert '{job.status === "done" && (\n        <Button size={size} icon="reveal"' in work
    assert "disabled={!job.output_exists}" in work  # 지난 결과가 그 자리에 있으면 누를 수 있다 (고치기를 그만둔 뒤 등)
    assert 'job.status === "done" && job.output_exists && (' not in work


def test_export_sheet_shows_the_works_settings_and_says_so():
    # 12-11 결정: 내보내기 설정은 작품 전체에 같다 → 어느 권에서 열어도 작품의 설정을 보인다
    sheet = (UI / "ExportSheet.tsx").read_text(encoding="utf-8")
    assert "useState<ExportOptions>(job.work_export)" in sheet and "useState<ExportOptions>(job.export)" not in sheet
    # 다시 그린다는 안내는 이 권을 만든 설정과 견준다 (작품 설정이 아니라): 다른 권에서 바꿨으면 바로 보인다
    assert "const redraw = o.image !== job.export.image || o.quality !== job.export.quality;" in sheet
    assert "내보내기 설정은 이 작품 전체에 동일하게 적용돼요." in sheet
    assert "Export settings apply to this whole work." in sheet and "書き出し設定はこの作品全体に同じように適用されます。" in sheet


def test_same_output_ignores_the_engines_numbering_and_trailing_slash():
    got = json.loads(_node("process.stdout.write(JSON.stringify(["
                           "m.sameOutput('/a/번역/2권 [ko]', '/a/번역/2권 [ko]'),"
                           "m.sameOutput('/a/번역/2권 [ko] (2).pdf', '/a/번역/2권 [ko].pdf'),"
                           "m.sameOutput('/a/번역/2권 [ko] (2)', '/a/번역/2권 [ko]/'),"
                           "m.sameOutput('C:\\\\x\\\\2권 [ko] (3).zip', 'C:\\\\x\\\\2권 [ko].zip'),"
                           "m.sameOutput('/a/번역/2권 [ko]', '/a/원본/2권 [ko]'),"
                           "m.sameOutput('/a/번역/2권 [ko].zip', '/a/번역/2권 [ko].pdf'),"
                           "m.sameOutput('/a/(2)/2권 [ko]', '/a/(3)/2권 [ko]'),"
                           # 12-11 리뷰: 적어 넣은 폴더 끝의 / (미리보기 「out//이름」), 섞인 구분자, 끝이 아닌 " (2)"
                           "m.sameOutput('/Users/x/out/Foo [ko].zip', '/Users/x/out//Foo [ko].zip'),"
                           "m.sameOutput('C:\\\\x\\\\out\\\\Foo [ko].zip', 'C:/x/out\\\\Foo [ko].zip'),"
                           "m.sameOutput('/a/x (2)/2권 [ko]', '/a/x/2권 [ko]')]));"))
    assert got == [True, True, True, True, False, False, False, True, True, False]
    sheet = (UI / "ExportSheet.tsx").read_text(encoding="utf-8")
    assert 'const folder = raw.replace(/[/\\\\]+$/, "");' in sheet  # 미리보기도 폴더 끝의 / 를 뺀다


def test_export_sheet_says_where_the_current_file_is_when_it_differs():
    # 12-11 기기 확인: 시트의 결과 경로(다음에 내보낼 곳)는 원본 옆인데 「위치 열기」는 번역 폴더를 열었다 → 다르면 한 줄로 알린다
    sheet = (UI / "ExportSheet.tsx").read_text(encoding="utf-8")
    assert "{job.output_exists && !sameOutput(job.output, preview(job, o)) && (" in sheet
    assert "{m.nowAt[0]}\n              {pathBreaks(job.output)}\n              {m.nowAt[1]}" in sheet
    for a, b in (("지금 파일은 「", "」에 있어요. 이 설정으로 내보내면 위 경로에 새로 만들어요."),
                 ("The current file is at “", "”. Exporting with these settings makes a new one at the path above."),
                 ("今のファイルは「", "」にあります。この設定で書き出すと、上のパスに新しく作ります。")):
        assert f'nowAt: ["{a}", "{b}"],' in sheet
