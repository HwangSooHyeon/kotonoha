"""가져오기 화면 아래 줄: 시작 단추가 시트 밖으로 밀리지 않게 (2026-12-11 사용자 보고).

영어 화면에서 'Translate 1 volume' 단추가 시트 오른쪽 가장자리 밖으로 삐져나갔고, 번역 언어를 다 끄면 단추 글자가
'Choose a target language'로 길어져 더 밀렸다. 고친 뒤 브라우저에서 세 언어 × 960·1280·1680 폭 × 언어 0·1·3개를 쟀다.
화면 실행 도구가 없어 소스와 CSS를 읽어 확인한다."""

import re
from pathlib import Path

UI = Path(__file__).parents[1] / "ui" / "src"
CSS = (UI / "styles.css").read_text(encoding="utf-8")
SHEET = (UI / "ImportSheet.tsx").read_text(encoding="utf-8")
FOOT = re.search(r'<footer className="sheet-foot">(.*?)</footer>', SHEET, re.DOTALL).group(1)


def rules(pred) -> list[str]:
    return [body for sel, body in re.findall(r"(?m)^([^{}\n/][^{}\n]*?)\s*\{([^}]*)\}", CSS) if pred(sel)]


def test_action_row_does_not_shrink_and_the_footer_does_not_wrap():
    assert any("flex-shrink: 0" in b for b in rules(lambda s: "sheet-foot" in s and ".row" in s))
    preset = rules(lambda s: s.strip() == ".preset")
    assert preset and all("min-width: 0" in b for b in preset)  # 설정 칸이 줄어들 수 있어야 단추 자리가 난다
    assert not any("flex-wrap" in b for b in rules(lambda s: "sheet-foot" in s))  # 단추가 늘 아랫줄로 떨어지지 않게


def test_action_row_holds_only_the_two_buttons():
    # 줄지 않는 줄에 긴 글(오류 등)이 들어가면 그 폭만큼 단추가 시트 밖으로 밀린다 (리뷰 2026-12-11)
    preset_end = FOOT.rindex('<div className="row gap-sm">')
    actions = FOOT[preset_end:]
    assert actions.count("<Button") == 2
    assert "<span" not in actions and "commit.error" not in actions
    assert "commit.error" in FOOT[:preset_end]


def test_start_label_stays_put_and_the_language_hint_moves_to_the_language_row():
    start = re.search(r'<Button kind="primary".*?</Button>', FOOT, re.DOTALL).group(0)
    assert "m.pickTarget" not in start
    targets = FOOT[FOOT.index('<div className="targets">'):FOOT.index('className="check-line')]
    assert "!targets.length && <span" in targets and "m.pickTarget" in targets
