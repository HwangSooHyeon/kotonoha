"""가져오기 화면 아래 줄: 시작 단추가 창 밖으로 밀리지 않게 (2026-12-11 사용자 보고).

영어 화면에서 'Translate 1 volume' 단추가 창 오른쪽 가장자리 밖으로 삐져나갔고, 번역 언어를 다 끄면 단추 글자가
'Choose a target language'로 길어져 더 밀렸다. 고친 뒤 브라우저에서 세 언어 × 960·1280·1680 폭 × 언어 0·1·3개를 쟀다.
화면 실행 도구가 없어 소스와 CSS를 읽어 확인한다."""

import re
from pathlib import Path

UI = Path(__file__).parents[1] / "ui" / "src"
CSS = (UI / "styles.css").read_text(encoding="utf-8")
SHEET = (UI / "ImportSheet.tsx").read_text(encoding="utf-8")


def block(selector: str) -> str:
    found = re.findall(r"(?m)^" + re.escape(selector) + r"\s*\{([^}]*)\}", CSS)
    assert len(found) == 1, (selector, len(found))
    return found[0]


def test_action_buttons_do_not_shrink_and_the_settings_column_gives_way():
    assert "flex-shrink: 0" in block(".sheet-foot > .row")
    assert "flex: 1 1 0" in block(".preset")
    assert "min-width: 0" in block(".preset")
    assert "flex-wrap" not in block(".sheet-foot")  # 단추가 늘 아랫줄로 떨어지지 않게


def test_start_label_stays_put_and_the_language_hint_moves_to_the_language_row():
    start = re.search(r'<Button kind="primary" onClick=\{\(\) => commit\.mutate\(\)\}.*?</Button>', SHEET, re.DOTALL)
    assert start and "m.pickTarget" not in start.group(0)
    targets = re.search(r'<div className="targets">.*?</div>', SHEET, re.DOTALL)
    assert targets and "!targets.length && <span" in targets.group(0) and "m.pickTarget" in targets.group(0)
