"""앱 아이콘: 운영체제마다 Kotonoha 아이콘이 실제로 들어가는지 (rc4까지 macOS·Windows가 PyInstaller 기본 아이콘이었다)."""

import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
ICONS = ROOT / "packaging" / "icons"


def test_icon_files_cover_every_size_each_os_asks_for():
    assert Image.open(ICONS / "app-icon-1024.png").size == (1024, 1024)  # Figma 원본
    assert Image.open(ICONS / "icon.icns").size == (1024, 1024)
    data = (ICONS / "icon.icns").read_bytes()
    kinds, i = set(), 8
    while i < len(data):  # icns 안의 조각 종류: ic04·icp4=16, ic05·icp5=32, ic07=128, ic08=256, ic09=512, ic10=1024,
        kinds.add(data[i:i + 4].decode())  # ic11~14=2배
        i += int.from_bytes(data[i + 4:i + 8], "big")
    assert kinds & {"ic04", "icp4"} and kinds & {"ic05", "icp5"}  # Finder 목록의 작은 크기까지
    assert {"ic07", "ic08", "ic09", "ic10", "ic11", "ic12", "ic13", "ic14"} <= kinds
    win = Image.open(ICONS / "icon.ico")
    assert {(16, 16), (32, 32), (48, 48), (256, 256)} <= set(win.info["sizes"])
    assert Image.open(ICONS / "icon-512.png").size == (512, 512)
    assert Image.open(ROOT / "ui" / "public" / "app-icon.png").size == (168, 168)  # 로그인 확인 페이지


def test_macos_icon_keeps_apples_margin_and_windows_icon_fills_the_canvas():
    mac = Image.open(ICONS / "icon.icns").convert("RGBA")
    assert mac.getpixel((40, 512))[3] == 0 and mac.getpixel((512, 512))[3] >= 250  # 가장자리 100px는 비어 있다
    win = Image.open(ICONS / "icon-512.png").convert("RGBA")
    assert win.getpixel((4, 256))[3] >= 250 and win.getpixel((0, 0))[3] == 0  # 가득 차되 모서리는 둥글다


def test_every_package_uses_the_app_icon():
    spec = (ROOT / "packaging" / "kotonoha.spec").read_text(encoding="utf-8")
    assert 'icon=str(icons / "icon.icns")' in spec  # macOS 앱 꾸러미
    assert 'icon=str(icons / "icon.ico") if sys.platform == "win32"' in spec  # Windows exe
    assert '(str(icons / "icon-512.png"), "icons")' in spec  # Linux 창
    assert 'packaging/icons/icon-512.png" "$app/kotonoha.png"' in (ROOT / "packaging" / "linux" / "build-appimage.sh").read_text()
    assert "SetupIconFile=..\\icons\\icon.ico" in (ROOT / "packaging" / "windows" / "kotonoha.iss").read_text()


def test_linux_window_gets_the_icon(monkeypatch):
    from kotonoha import desktop

    monkeypatch.setattr(sys, "platform", "linux")
    assert desktop.window_icon() == str(ROOT / "packaging" / "icons" / "icon-512.png")  # 개발 실행: 저장소의 파일
    monkeypatch.setattr(sys, "platform", "darwin")
    assert desktop.window_icon() is None  # macOS·Windows는 앱 꾸러미·exe의 아이콘
