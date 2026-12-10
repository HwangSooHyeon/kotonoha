"""Linux 판 (ADR-0009): 시스템 GTK·WebKitGTK를 쓰는 준비, 없을 때의 안내, AppImage 업데이트, 잠자기 막기, 키체인 없음.

Linux 기기가 없으므로 플랫폼과 상관없이 돌 수 있는 부분은 여기서, 실제 창은 CI의 linux·linux-distros 작업이 본다.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from kotonoha import linux
from kotonoha.i18n import set_lang

UBUNTU = 'NAME="Ubuntu"\nID=ubuntu\nID_LIKE=debian\n'
MINT = 'ID=linuxmint\nID_LIKE="ubuntu debian"\n'
FEDORA = "ID=fedora\n"
MANJARO = "ID=manjaro\nID_LIKE=arch\n"
TUMBLEWEED = 'ID="opensuse-tumbleweed"\nID_LIKE="opensuse suse"\n'
ALPINE = "ID=alpine\n"


@pytest.mark.parametrize(("release", "want"), [
    (UBUNTU, "sudo apt install libwebkit2gtk-4.1-0"), (MINT, "sudo apt install"), (FEDORA, "sudo dnf install webkit2gtk4.1"),
    (MANJARO, "sudo pacman -S webkit2gtk-4.1"), (TUMBLEWEED, "sudo zypper install libwebkit2gtk-4_1-0"),
])
def test_install_hint_follows_the_distribution(release, want):
    assert linux.install_hint(release).startswith(want)


def test_unknown_distribution_gets_a_general_hint_in_the_screen_language():
    set_lang("en")
    try:
        assert "WebKitGTK 4.1" in linux.install_hint(ALPINE) and "package manager" in linux.install_hint(ALPINE)
        msg = linux.message("ValueError: Namespace WebKit2 not available", FEDORA)
        assert msg.startswith("Kotonoha needs WebKitGTK 4.1") and "sudo dnf install webkit2gtk4.1" in msg
        assert "Namespace WebKit2 not available" in msg
    finally:
        set_lang("ko")
    assert linux.message("x", FEDORA).startswith("Kotonoha 창을 띄우려면")


def test_prepare_gives_child_programs_the_users_library_path(tmp_path):
    # 묶은 앱이 켜질 때 PyInstaller가 바꾼 LD_LIBRARY_PATH: 자식(WebKit 보조 프로그램, xdg-open, claude)에는 원래 값을
    bundle = tmp_path / "_internal"
    (bundle / linux.BUNDLED_TYPELIBS).mkdir(parents=True)
    env = {"LD_LIBRARY_PATH": str(bundle), "LD_LIBRARY_PATH_ORIG": "/opt/mine", "GI_TYPELIB_PATH": str(bundle / "gi_typelibs"),
           "GDK_PIXBUF_MODULE_FILE": str(bundle / "loaders.cache"), "GTK_PATH": "/usr/lib/gtk-3.0"}
    linux.prepare(env, bundle)
    assert env["LD_LIBRARY_PATH"] == "/opt/mine" and "LD_LIBRARY_PATH_ORIG" not in env
    assert "GDK_PIXBUF_MODULE_FILE" not in env and env["GTK_PATH"] == "/usr/lib/gtk-3.0"  # 앱 폴더를 가리킨 것만 지운다
    # typelib: 시스템 것이 먼저, 앱에 넣은 것은 맨 끝 (없는 시스템 폴더는 빼고)
    dirs = env["GI_TYPELIB_PATH"].split(os.pathsep)
    assert dirs[-1] == str(bundle / linux.BUNDLED_TYPELIBS)
    assert all(d in linux.SYSTEM_TYPELIBS for d in dirs[:-1])
    assert env["PYWEBVIEW_GUI"] == "gtk"
    env = {"LD_LIBRARY_PATH": str(bundle)}  # 원래 값이 없었다면 지운다
    linux.prepare(env, bundle)
    assert "LD_LIBRARY_PATH" not in env


def test_prepare_leaves_a_development_run_alone():
    env = {"LD_LIBRARY_PATH": "/opt/dev", "PYWEBVIEW_GUI": "qt"}
    linux.prepare(env, None)
    assert env["LD_LIBRARY_PATH"] == "/opt/dev" and env["PYWEBVIEW_GUI"] == "qt"


def test_missing_webkit_is_reported_not_raised(monkeypatch):
    import builtins

    real = builtins.__import__

    def no_gi(name, *a, **k):
        if name == "gi" or name.startswith("gi."):
            raise ImportError("libgirepository-1.0.so.1: cannot open shared object file")
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_gi)
    assert linux.missing().startswith("ImportError: libgirepository")


def test_desktop_stops_with_the_install_message_instead_of_a_window(monkeypatch, tmp_path, capsys):
    # WebKitGTK가 없으면 창을 만들지 않고, 자체 시험은 결과에 안내를 남긴다 (CI의 "none" 배포판과 같은 갈래)
    from kotonoha import desktop

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(linux, "prepare", lambda: None)
    monkeypatch.setattr(linux, "missing", lambda: "ValueError: Namespace WebKit2 not available")
    out = tmp_path / "ui.json"
    assert desktop.main(["--self-test-ui", "--self-test-out", str(out), "--library", str(tmp_path / "lib")]) == 1
    assert '"ui": "error"' in out.read_text(encoding="utf-8") and "WebKitGTK 4.1" in out.read_text(encoding="utf-8")


# ---------- 업데이트: AppImage 바꿔 끼우기 ----------
def test_linux_asset_is_the_appimage():
    from kotonoha.updates import asset_name

    assert asset_name("v1.0.0rc4", "linux") == "Kotonoha-1.0.0rc4-linux-x86_64.AppImage"


def test_only_a_writable_appimage_counts_as_installed(monkeypatch, tmp_path):
    from kotonoha import updates

    img = tmp_path / "Kotonoha.AppImage"
    img.write_bytes(b"old")
    monkeypatch.delenv("APPIMAGE", raising=False)
    assert updates.appimage() is None  # 개발 실행·압축을 푼 실행: 릴리스 페이지를 연다
    monkeypatch.setenv("APPIMAGE", str(img))
    assert updates.appimage() == img
    monkeypatch.setattr(os, "access", lambda p, mode: False)  # 쓸 수 없는 폴더 (/opt 등)
    assert updates.appimage() is None


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX 셸과 실행 권한")
def test_appimage_is_replaced_in_place_and_starts_after_the_old_app_exits(tmp_path):
    from kotonoha.updates import replace_appimage

    marker = tmp_path / "started"
    target = tmp_path / "Kotonoha-1.0.0rc3-linux-x86_64.AppImage"
    target.write_text("#!/bin/sh\necho old > " + str(marker) + "\n")
    new = tmp_path / "download.AppImage"
    new.write_text("#!/bin/sh\necho new > " + str(marker) + "\n")
    old_app = subprocess.Popen(["sleep", "1"])  # 아직 켜져 있는 옛 앱
    replace_appimage(new, target, pid=old_app.pid)
    assert "echo new" in target.read_text() and os.access(target, os.X_OK)  # 같은 경로(이름 그대로)를 바꿨다
    assert not list(tmp_path.glob(".*.new"))
    time.sleep(0.3)
    assert not marker.exists()  # 옛 앱이 닫히기 전에는 켜지 않는다
    old_app.wait()
    for _ in range(50):
        if marker.exists():
            break
        time.sleep(0.1)
    assert marker.read_text().strip() == "new"


# ---------- 잠자기 막기 ----------
def test_linux_inhibits_idle_and_sleep_until_our_process_ends():
    from kotonoha.power import linux_inhibit_args

    args = linux_inhibit_args("/usr/bin/systemd-inhibit")
    assert args[0] == "/usr/bin/systemd-inhibit" and "--what=idle:sleep" in args and "--mode=block" in args
    i = args.index("/bin/sh")
    assert args[i + 1] == "-c" and 'kill -0 "$1"' in args[i + 2]  # 감싼 셸은 우리 pid(뒤에 붙는다)가 끝나면 끝난다


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX 셸")
def test_inhibit_wrapper_exits_when_the_watched_process_is_gone():
    from kotonoha.power import linux_inhibit_args

    gone = subprocess.Popen(["true"])
    gone.wait()
    args = linux_inhibit_args("x")
    p = subprocess.run([*args[args.index("/bin/sh"):], str(gone.pid)], timeout=10, check=False)
    assert p.returncode == 0


# ---------- 키체인이 없을 때 ----------
def test_saving_a_key_without_a_keychain_says_what_to_do(monkeypatch):
    import keyring
    from keyring.errors import NoKeyringError

    from kotonoha.connect import KeyStore

    def none(*a):
        raise NoKeyringError("No recommended backend was available.")

    monkeypatch.setattr(keyring, "set_password", none)
    with pytest.raises(ValueError, match="GNOME 키링이나 KWallet"):
        KeyStore().save("sk-ant-test")


def test_chatgpt_sign_in_without_a_keychain_says_what_to_do(monkeypatch, tmp_path):
    import keyring
    from keyring.errors import NoKeyringError

    from kotonoha import chatgpt as G

    def none(*a):
        raise NoKeyringError("No recommended backend was available.")

    monkeypatch.setattr(keyring, "set_password", none)
    with pytest.raises(ValueError, match="GNOME 키링이나 KWallet"):
        G.ChatGPTStore(tmp_path / "c.json").save_refresh_token("rt-" + "x" * 3000)


def test_linux_fallback_fonts_cover_the_major_distributions():
    from kotonoha.typesetting import LINUX_CJK

    paths = [p for p, _ in LINUX_CJK]
    assert any("opentype/noto" in p for p in paths) and any("google-noto" in p for p in paths)
    assert any("noto-cjk" in p for p in paths) and all(i == 1 for _, i in LINUX_CJK)  # TTC의 1번이 한국어
    assert Path(paths[0]).suffix == ".ttc"
