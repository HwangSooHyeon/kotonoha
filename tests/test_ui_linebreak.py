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


def _run_phrase(cases: list[str], fn: str = "phrase") -> list[str]:
    # node 22.6+는 타입만 지우고 .ts를 바로 읽는다 (CI는 node 22)
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    code = (f"const m = await import({json.dumps((UI / 'phrase.ts').as_uri())});"
            f"process.stdout.write(JSON.stringify({json.dumps(cases, ensure_ascii=False)}"
            f".map((s) => m.{fn}(s).replace(/\\u200b/g, '|'))));")
    out = subprocess.run([node, "--experimental-strip-types", "--no-warnings", "--input-type=module", "-e", code],
                         capture_output=True, encoding="utf-8", timeout=60, check=True)
    return json.loads(out.stdout)


def test_japanese_breaks_only_between_phrases():
    got = _run_phrase([
        "サイズ", "フォント",  # 편집 화면 이름 칸 (꺾이던 것)
        "先に組み合わせ比較で品質を確認してください。",
        "見落とされた吹き出しを囲んでください。その吹き出しだけを読み取って翻訳します。",
        "Claude のサブスクリプション (Pro 以上) か Anthropic の APIキーで接続します。",
        "元ファイルは上書きしません。",
        "2巻・1巻完了",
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
    assert got[7:] == ["사이토 에이지로가 말했다", "Side by side", ""]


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
    # 경로: 글자 단위가 아니라 구분자 뒤에서
    path = block(".export-path")
    assert "break-all" not in path and "keep-all" in path
    # 설정집 줄거리·안내: 칸이 넓은데 760·720px에서 꺾여 오른쪽이 비었다 (12-10 기기 확인) → 칸을 다 쓴다
    assert "max-width" not in block(".prose") and "max-width" not in block(".bible-lede")
    assert "max-width: 1080px" in block(".bible")
