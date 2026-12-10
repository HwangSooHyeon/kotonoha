"""macOS DMG 창: 왼쪽 Kotonoha → 오른쪽 Applications, 가운데 배너 화살표 (packaging/macos/dmg)."""

import os
import re
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DMG = ROOT / "packaging" / "macos" / "dmg"
SIGN = (ROOT / "packaging" / "macos" / "sign.sh").read_text(encoding="utf-8")


def settings() -> dict:
    """dmgbuild처럼 settings.py를 실행한다 (defines 는 sign.sh가 -D 로 넘기는 값)."""
    defines = {
        "app": str(ROOT / "dist" / "Kotonoha.app"),
        "icon": str(ROOT / "packaging" / "icons" / "icon.icns"),
        "here": str(DMG),
    }
    ns = {"defines": defines}
    exec(compile((DMG / "settings.py").read_text(encoding="utf-8"), "settings.py", "exec"), ns, ns)  # noqa: S102 (우리 저장소의 설정 파일)
    return ns


def test_sign_script_passes_exactly_the_defines_settings_reads():
    passed = set(re.findall(r"-D (\w+)=", SIGN))
    read = set(re.findall(r'defines\["(\w+)"\]', (DMG / "settings.py").read_text(encoding="utf-8")))
    assert passed == read == {"app", "icon", "here"}
    assert 'uv run --project "$root" --frozen dmgbuild -s "$root/packaging/macos/dmg/settings.py"' in SIGN  # 어느 폴더에서 돌려도
    assert "hdiutil create" not in SIGN


def test_settings_point_at_real_files():
    s = settings()
    assert os.path.isfile(s["background"]) and os.path.isfile(s["background"].replace(".png", "@2x.png"))
    assert os.path.isfile(s["icon"])  # 디스크 아이콘
    assert [os.path.basename(f) for f in s["files"]] == ["Kotonoha.app"]
    assert set(s["icon_locations"]) == {"Kotonoha.app", "Applications"}
    assert s["symlinks"] == {"Applications": "/Applications"}
    assert s["format"] == "UDZO" and s["icon_size"] == 128


def test_backgrounds_fit_the_window_at_1x_and_2x():
    w, h = settings()["window_rect"][1]
    # 창 크기는 제목 막대 32pt를 포함한다 (macOS 26에서 잰 값)
    assert Image.open(DMG / "background.png").size == (w, h - 32)
    assert Image.open(DMG / "background@2x.png").size == (2 * w, 2 * (h - 32))


@pytest.mark.parametrize(("name", "k"), [("background.png", 1), ("background@2x.png", 2)])
def test_arrow_sits_between_the_icons_at_their_height(name, k):
    s = settings()
    (ax, ay), (bx, by) = s["icon_locations"]["Kotonoha.app"], s["icon_locations"]["Applications"]
    assert ay == by and ax < bx
    cx = (ax + bx) / 2
    im = Image.open(DMG / name).convert("RGB")
    def white(p):  # 흰 원
        return min(p) > 245

    xs = [x for x in range(ax * k, bx * k) if white(im.getpixel((x, ay * k)))]
    ys = [y for y in range((ay - 60) * k, (ay + 60) * k) if white(im.getpixel((round((cx - 15) * k), y)))]
    assert xs and abs((min(xs) + max(xs)) / 2 - cx * k) <= k
    assert ys and abs((min(ys) + max(ys)) / 2 - ay * k) <= k
