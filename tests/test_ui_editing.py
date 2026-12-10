"""편집 화면이 사람이 쓰던 글과 실패를 다루는 방식 (소스 검사: UI 테스트 도구 없이 지키는 약속)."""

import re
from pathlib import Path

EDITOR = (Path(__file__).parents[1] / "ui" / "src" / "Editor.tsx").read_text(encoding="utf-8")


def test_a_background_translation_change_does_not_replace_what_the_user_is_typing():
    # 서버 번역이 바뀌면 글상자를 따라 바꾸되, 사람이 고치기 시작한 글이면 그대로 둔다
    assert "useEffect(() => setText(r.translation)" not in EDITOR
    assert re.search(r"setText\(\(t\) => \(t === \w+ \? r\.translation : t\)\)", EDITOR)


def test_every_failed_page_edit_shows_why():
    # 그리기·붓·지우기는 영역 창 밖에서 고치므로, 실패 알림을 고치기 요청 하나에 둔다
    hook = EDITOR[EDITOR.index("export function useEdit"):]
    hook = hook[: hook.index("\n}\n")]
    assert 'onError: (e) => notify(errText(e), "err")' in hook
