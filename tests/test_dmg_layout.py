"""macOS DMG 창: 왼쪽 Kotonoha → 오른쪽 Applications, 가운데 배너 화살표 (packaging/macos/dmg)."""

import ast
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DMG = ROOT / "packaging" / "macos" / "dmg"


def settings() -> dict:
    tree = ast.parse((DMG / "settings.py").read_text(encoding="utf-8"))
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            try:
                out[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                pass
    return out


def test_backgrounds_fit_the_window_at_1x_and_2x():
    s = settings()
    w, h = s["window_rect"][1]
    assert Image.open(DMG / "background.png").size == (w, h - 32)  # 창 크기는 제목 막대 32pt를 포함한다
    assert Image.open(DMG / "background@2x.png").size == (2 * w, 2 * (h - 32))


def test_arrow_sits_between_the_icons_at_their_height():
    s = settings()
    (ax, ay), (bx, by) = s["icon_locations"]["Kotonoha.app"], s["icon_locations"]["Applications"]
    assert ay == by and ax < bx
    src = (DMG / "make_background.py").read_text(encoding="utf-8")
    assert f"ARROW_CENTER = ({(ax + bx) // 2}, {ay})" in src
    # 그려진 배경에서도: 원(흰색)의 중심이 그 자리에 있다
    im = Image.open(DMG / "background@2x.png").convert("RGB")
    xs = [x for x in range(2 * ax, 2 * bx) if min(im.getpixel((x, 2 * ay))) > 245]
    assert xs and abs((min(xs) + max(xs)) / 2 - (ax + bx)) <= 2
    ys = [y for y in range(2 * (ay - 60), 2 * (ay + 60)) if min(im.getpixel((ax + bx - 30, y))) > 245]
    assert ys and abs((min(ys) + max(ys)) / 2 - 2 * ay) <= 2


def test_sign_script_builds_the_dmg_with_this_layout():
    sh = (ROOT / "packaging" / "macos" / "sign.sh").read_text(encoding="utf-8")
    assert 'dmgbuild -s "$root/packaging/macos/dmg/settings.py"' in sh
    assert "hdiutil create" not in sh
    s = settings()
    assert s["symlinks"] == {"Applications": "/Applications"}
    assert s["format"] == "UDZO" and s["icon_size"] == 128
