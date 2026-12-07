"""화면 움직임·좁은 창 규칙이 스타일에 남아 있는지 (제품 결정 "좁은 창"·"움직임").

브라우저 없이 읽는 검사라 실제로 움직이는지까지는 못 본다. 지워지거나 이름이 바뀌어 조용히 사라지는 것을 막는다.
"""

import re
from pathlib import Path

CSS = (Path(__file__).parents[1] / "ui" / "src" / "styles.css").read_text(encoding="utf-8")


def block(selector: str) -> str:
    """그 선택자로 시작하는 첫 규칙의 본문."""
    m = re.search(r"(?m)^" + re.escape(selector) + r"\s*\{([^}]*)\}", CSS)
    assert m, selector
    return m.group(1)


def test_one_apple_curve_and_three_durations():
    root = block(":root")
    assert "--ease: linear(0," in root
    for name in ("--dur-fast", "--dur:", "--dur-slow"):
        assert name in root


def test_side_panel_width_animates_only_through_the_panel_number():
    prop = block("@property --panel")
    assert 'syntax: "<number>"' in prop and "inherits: true" in prop
    viewer = block(".viewer")
    assert "transition: --panel var(--dur) var(--ease)" in viewer
    assert "calc(var(--panel) *" in viewer
    assert "--panel: 1" in block(".viewer.with-panel")


def test_segmented_pill_slides_only_when_the_value_changes():
    # 평소(창 크기가 바뀌어 칸이 넓어지고 좁아질 때)는 바로 따라가고, 고른 값이 바뀔 때만 미끄러진다
    assert "transition" not in block(".seg-pill")
    assert re.search(r"transition:[^;]*transform var\(--dur\) var\(--ease\)", block(".seg-pill.anim"))


def test_labels_fold_to_icons_in_a_narrow_result_view():
    assert "container: vmain / inline-size" in block(".viewer-main")
    assert "@container vmain (max-width: 760px)" in CSS


def test_reduced_motion_keeps_the_sheet_fade_until_it_ends():
    reduced = CSS[CSS.index("@media (prefers-reduced-motion: reduce)") :]
    # 시트의 잔상은 바깥 막의 애니메이션이 끝날 때 지운다: 막이 0.01초면 시트 페이드가 잘린다
    assert re.search(r"\.scrim\.leaving \{\s*animation: scrim-out var\(--dur-fast\)", reduced)


def keyframes(name: str) -> str:
    m = re.search(r"@keyframes " + re.escape(name) + r" \{(.*?)\n\}", CSS, re.DOTALL)
    assert m, name
    return m.group(1)


def test_glass_is_never_inside_an_element_whose_opacity_animates():
    # 유리(backdrop-filter)를 감싼 요소의 투명도를 바꾸면 흐림이 끊긴다 (제품 결정 "움직임")
    for sel in (".scrim", ".scrim.leaving"):
        name = re.search(r"animation: ([\w-]+)", block(sel)).group(1)
        assert "opacity" not in keyframes(name), sel  # 시트를 감싼 막: 바탕색만
    assert "animation" not in block(".stage")  # 무대는 유리 이름표를 감싼다: 그림·이름표가 각자 흐려진다


def test_glass_moves_by_position_and_opacity_not_size():
    for name in ("rise", "sink", "lift-out"):
        assert "scale" not in keyframes(name), name


def test_glass_blur_is_written_once_so_the_build_keeps_both_forms():
    # 손으로 쓴 -webkit- 접두사가 있으면 빌드(lightningcss)가 접두사 쪽만 남겨 WebView2(Windows)에서 흐림이 사라진다.
    # 접두사 없는 것만 쓰면 빌드가 둘 다 넣는다.
    assert "-webkit-backdrop-filter" not in CSS


def test_only_spinners_move_at_constant_speed():
    # 곡선은 --ease 하나. 일정한 속도(linear)는 도는 표시(spin·march)에만
    for m in re.finditer(r"(transition|animation):([^;]*)\blinear\b(?!\()", CSS):
        assert m.group(1) == "animation" and re.search(r"\b(spin|march)\b", m.group(2)), m.group(0)


def test_menus_and_notices_also_move_when_they_close():
    ui = Path(__file__).parents[1] / "ui" / "src"
    lib = (ui / "Library.tsx").read_text(encoding="utf-8")
    assert "const ref = useExit<HTMLDivElement>(); // 닫힐 때도 움직인다" in lib  # 카드의 오른쪽 클릭 메뉴
    comp = (ui / "components.tsx").read_text(encoding="utf-8")
    assert "const ref = useExit<HTMLButtonElement>(); // 사라질 때도 움직인다" in comp
    assert re.search(r"<button\n\s*ref=\{ref\}\n\s*type=\"button\"\n\s*className=\{`glass notice", comp)
    assert "if (!notices.length) return null;" not in comp  # 틀이 남아야 마지막 안내의 잔상이 붙는다
    leaving = re.search(r"\.popover\.leaving,\n\.menu\.leaving,\n\.notice\.leaving \{\n  animation: lift-out", CSS)
    assert leaving
    reduced = CSS[CSS.index("@media (prefers-reduced-motion: reduce)") :]
    assert re.search(r"  \.notice,\n(?:  [^\n]*,\n)*  [^\n]*\{\n    animation: fade var\(--dur-fast\)", reduced)
    assert re.search(r"  \.notice\.leaving \{\n    animation: fade-out", reduced)
