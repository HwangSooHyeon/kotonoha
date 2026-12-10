"""Linux 판 (ADR-0009): 시스템 GTK·WebKitGTK를 쓰는 준비, 없을 때의 안내, AppImage 업데이트, 잠자기 막기, 키체인 없음.

Linux 기기가 없으므로 플랫폼과 상관없이 돌 수 있는 부분은 여기서, 실제 창은 CI의 linux·linux-distros 작업이 본다.
"""

import os
import subprocess
import sys
import time
import types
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


def test_prepare_gives_child_programs_the_users_library_path(tmp_path, monkeypatch):
    # 묶은 앱이 켜질 때 PyInstaller가 바꾼 LD_LIBRARY_PATH: 자식(WebKit 보조 프로그램, xdg-open, claude)에는 원래 값을
    bundle = tmp_path / "_internal"
    (bundle / linux.BUNDLED_TYPELIBS).mkdir(parents=True)
    system, absent = tmp_path / "usr-lib64-gir", tmp_path / "no-such-dir"
    system.mkdir()
    monkeypatch.setattr(linux, "SYSTEM_TYPELIBS", (str(absent), str(system)))
    env = {"LD_LIBRARY_PATH": str(bundle), "LD_LIBRARY_PATH_ORIG": "/opt/mine", "GI_TYPELIB_PATH": str(bundle / "gi_typelibs"),
           "GDK_PIXBUF_MODULE_FILE": str(bundle / "loaders.cache"), "GTK_PATH": "/usr/lib/gtk-3.0"}
    linux.prepare(env, bundle)
    assert env["LD_LIBRARY_PATH"] == "/opt/mine" and "LD_LIBRARY_PATH_ORIG" not in env
    assert "GDK_PIXBUF_MODULE_FILE" not in env and env["GTK_PATH"] == "/usr/lib/gtk-3.0"  # 앱 폴더를 가리킨 것만 지운다
    # typelib: 시스템 것이 먼저, 앱에 넣은 것(GLib 계열)은 맨 끝. 없는 시스템 폴더는 뺀다
    assert env["GI_TYPELIB_PATH"] == os.pathsep.join([str(system), str(bundle / linux.BUNDLED_TYPELIBS)])
    assert env["PYWEBVIEW_GUI"] == "gtk"
    env = {"LD_LIBRARY_PATH": str(bundle)}  # 원래 값이 없었다면 지운다
    (bundle / linux.BUNDLED_TYPELIBS).rmdir()  # 앱에 넣은 폴더가 없으면 시스템 것만
    linux.prepare(env, bundle)
    assert "LD_LIBRARY_PATH" not in env and env["GI_TYPELIB_PATH"] == str(system)


def test_prepare_finds_the_bundle_by_itself_in_the_packaged_app(tmp_path, monkeypatch):
    # 실제로는 desktop.main이 인자 없이 부른다: 묶은 앱이면 sys._MEIPASS가 앱 폴더다
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setattr(linux, "SYSTEM_TYPELIBS", ())
    (tmp_path / linux.BUNDLED_TYPELIBS).mkdir()
    env = {"LD_LIBRARY_PATH": str(tmp_path), "LD_LIBRARY_PATH_ORIG": "/opt/mine"}
    linux.prepare(env)
    assert env["LD_LIBRARY_PATH"] == "/opt/mine" and env["GI_TYPELIB_PATH"] == str(tmp_path / linux.BUNDLED_TYPELIBS)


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


def fake_gi(monkeypatch, *, require=None, webkit=None):
    """gi를 흉내 낸다. require: require_version이 낼 오류, webkit: WebKit2 함수를 처음 부를 때 낼 오류."""
    calls = []

    def require_version(ns, v):
        calls.append((ns, v))
        if require is not None and ns == "WebKit2":
            raise require

    def major():
        if webkit is not None:
            raise webkit
        return 2

    gi = types.ModuleType("gi")
    gi.require_version = require_version
    repo = types.ModuleType("gi.repository")
    repo.Gtk = types.SimpleNamespace(get_major_version=lambda: 3)
    repo.WebKit2 = types.SimpleNamespace(get_major_version=major)
    gi.repository = repo
    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", repo)
    return calls


def test_missing_webkit_typelib_is_reported(monkeypatch):
    calls = fake_gi(monkeypatch, require=ValueError("Namespace WebKit2 not available"))
    assert linux.missing() == "ValueError: Namespace WebKit2 not available"
    assert ("Gtk", "3.0") in calls and ("WebKit2", "4.1") in calls


def test_a_typelib_without_its_library_is_reported_too(monkeypatch):
    # typelib만 있고 libwebkit2gtk가 없으면 import는 되고, 처음 함수를 부를 때 GLib.Error(RuntimeError)가 난다
    class GError(RuntimeError):
        pass

    fake_gi(monkeypatch, webkit=GError("Could not locate webkit_get_major_version: libwebkit2gtk-4.1.so.0"))
    assert linux.missing().startswith("GError: Could not locate")
    fake_gi(monkeypatch, webkit=OSError("libwebkit2gtk-4.1.so.0: cannot open shared object file"))
    assert linux.missing().startswith("OSError")
    fake_gi(monkeypatch)
    assert linux.missing() is None


def test_without_a_screen_it_says_so_before_looking_for_webkit(monkeypatch):
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(linux, "missing", lambda: pytest.fail("화면이 없으면 GTK를 부르지 않는다"))
    assert "DISPLAY" in linux.check(FEDORA)
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setattr(linux, "missing", lambda: "ValueError: Namespace WebKit2 not available")
    assert "sudo dnf install webkit2gtk4.1" in linux.check(FEDORA)
    monkeypatch.setattr(linux, "missing", lambda: None)
    assert linux.check(FEDORA) is None


def test_desktop_stops_with_the_install_message_instead_of_a_window(monkeypatch, tmp_path):
    # WebKitGTK가 없으면 창을 만들지 않고, 자체 시험은 결과에 안내를 남긴다 (CI의 "none"·"gtk-only"와 같은 갈래)
    from kotonoha import desktop

    prepared = []
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(linux, "prepare", lambda: prepared.append(1))
    monkeypatch.setattr(linux, "check", lambda: linux.message("ValueError: Namespace WebKit2 not available", FEDORA))
    monkeypatch.setattr(linux, "tell", lambda msg: pytest.fail("자체 시험은 대화 상자를 띄우지 않는다"))
    out = tmp_path / "ui.json"
    assert desktop.main(["--self-test-ui", "--self-test-out", str(out), "--library", str(tmp_path / "lib")]) == 1
    assert '"ui": "error"' in out.read_text(encoding="utf-8") and "WebKitGTK 4.1" in out.read_text(encoding="utf-8")
    assert prepared == [1]  # 창 준비(prepare)를 실제로 불렀다


def test_a_plain_launch_tells_the_person_and_stops(monkeypatch, tmp_path):
    from kotonoha import desktop

    told = []
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(linux, "prepare", lambda: None)
    monkeypatch.setattr(linux, "check", lambda: "install it")
    monkeypatch.setattr(linux, "tell", told.append)
    assert desktop.main(["--library", str(tmp_path / "lib")]) == 1
    assert told == ["install it"]


def test_tell_tries_each_dialog_tool_once_and_writes_to_the_real_terminal(monkeypatch):
    import io

    runs = []

    def run(args, **k):
        runs.append(Path(args[0]).name)
        if args[0].endswith("zenity"):
            raise OSError("broken zenity")
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(linux.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(linux.subprocess, "run", run)
    terminal, log_file = io.StringIO(), io.StringIO()
    monkeypatch.setattr(sys, "__stderr__", terminal)
    monkeypatch.setattr(sys, "stderr", log_file)  # 묶은 앱은 stderr를 로그 파일로 돌린다 (desktop.log_to_file)
    linux.tell("install webkit")
    assert runs == ["zenity", "kdialog"]  # 망가진 것은 건너뛰고, 하나가 되면 멈춘다
    assert "install webkit" in terminal.getvalue() and not log_file.getvalue()

    def slow(args, **k):
        runs.append(Path(args[0]).name)
        raise subprocess.TimeoutExpired(args, 600)

    runs.clear()
    monkeypatch.setattr(linux.subprocess, "run", slow)
    linux.tell("x")
    assert runs == ["zenity"]  # 오래 열어 둔 창 뒤에 같은 안내를 또 띄우지 않는다


# ---------- 업데이트: AppImage 바꿔 끼우기 ----------
def test_linux_asset_is_the_appimage():
    from kotonoha.updates import asset_name

    assert asset_name("v1.0.0rc4", "linux") == "Kotonoha-1.0.0rc4-linux-x86_64.AppImage"


def test_only_a_writable_appimage_counts_as_installed(monkeypatch, tmp_path):
    from kotonoha import updates

    img = tmp_path / "Kotonoha.AppImage"
    img.write_bytes(b"old")
    appdir = tmp_path / "mnt" / ".mount_Kotonoha"
    (appdir / "usr" / "lib" / "kotonoha").mkdir(parents=True)
    exe = appdir / "usr" / "lib" / "kotonoha" / "Kotonoha"
    exe.write_bytes(b"")
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.delenv("APPIMAGE", raising=False)
    monkeypatch.setenv("APPDIR", str(appdir))
    assert updates.appimage() is None  # 개발 실행·압축을 푼 실행: 릴리스 페이지를 연다
    monkeypatch.setenv("APPIMAGE", str(img))
    assert updates.appimage() == img
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert updates.installed()
    replaced = []
    monkeypatch.setattr(updates, "replace_appimage", lambda new, target: replaced.append((new, target)))
    updates._open(tmp_path / "new.AppImage")
    assert replaced == [(tmp_path / "new.AppImage", img)]
    # 다른 AppImage 앱(의 터미널)에서 물려받은 APPIMAGE: 이 앱은 그 안에서 돌지 않는다 → 남의 파일을 덮지 않는다
    monkeypatch.setenv("APPDIR", str(tmp_path / "mnt" / ".mount_OtherApp"))
    assert updates.appimage() is None
    monkeypatch.delenv("APPDIR")
    assert updates.appimage() is None
    monkeypatch.setenv("APPDIR", str(appdir))
    monkeypatch.setenv("APPIMAGE", str(tmp_path))  # 파일이 아니다
    assert updates.appimage() is None
    monkeypatch.setenv("APPIMAGE", str(img))
    seen = []
    monkeypatch.setattr(os, "access", lambda p, mode: seen.append(Path(p)) or False)  # 쓸 수 없는 폴더 (/opt 등)
    assert updates.appimage() is None and seen == [tmp_path]  # 파일이 아니라 그 폴더를 본다


def test_a_failed_replacement_leaves_no_half_written_file(monkeypatch, tmp_path):
    from kotonoha import updates

    target = tmp_path / "Kotonoha.AppImage"
    target.write_text("old")
    (tmp_path / "new").write_text("new")

    def full(*a):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(updates.os, "replace", full)
    with pytest.raises(OSError):
        updates.replace_appimage(tmp_path / "new", target, pid=1)
    assert target.read_text() == "old" and sorted(p.name for p in tmp_path.iterdir()) == ["Kotonoha.AppImage", "new"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX 셸과 실행 권한")
def test_appimage_is_replaced_in_place_and_starts_after_the_old_app_exits(tmp_path):
    from kotonoha.updates import replace_appimage

    marker = tmp_path / "started"
    target = tmp_path / "Kotonoha-1.0.0rc3-linux-x86_64.AppImage"
    target.write_text("#!/bin/sh\necho old > " + str(marker) + "\n")
    new = tmp_path / "download.AppImage"
    new.write_text("#!/bin/sh\necho new > " + str(marker) + "\n")
    old_app = subprocess.Popen(["sleep", "60"])  # 아직 켜져 있는 옛 앱
    try:
        replace_appimage(new, target, pid=old_app.pid)
        assert "echo new" in target.read_text() and os.access(target, os.X_OK)  # 같은 경로(이름 그대로)를 바꿨다
        assert not list(tmp_path.glob(".*.new"))
        for _ in range(20):  # 옛 앱이 닫히기 전에는 켜지 않는다 (2초 동안 지켜본다)
            assert not marker.exists()
            time.sleep(0.1)
    finally:
        old_app.kill()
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


def test_keep_awake_on_linux_watches_our_own_process(monkeypatch):
    from kotonoha import power

    started = []
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(power.shutil, "which", lambda name: "/usr/bin/systemd-inhibit" if name == "systemd-inhibit" else None)
    monkeypatch.setattr(power.subprocess, "Popen", lambda args, **k: started.append(args) or types.SimpleNamespace(
        poll=lambda: None, terminate=lambda: None, wait=lambda timeout=None: 0))
    k = power.KeepAwake()
    k.hold()
    assert started == [[*power.linux_inhibit_args("/usr/bin/systemd-inhibit"), str(os.getpid())]]
    k.release()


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
    with pytest.raises(ValueError, match="Secret Service를 지원하는"):
        KeyStore().save("sk-ant-test")

    class DBusErrorResponse(Exception):  # jeepney: keyring이 감싸지 않는 D-Bus 오류
        pass

    def dbus(*a):
        raise DBusErrorResponse("org.freedesktop.DBus.Error.ServiceUnknown")

    monkeypatch.setattr(keyring, "set_password", dbus)
    with pytest.raises(ValueError, match="Secret Service를 지원하는"):
        KeyStore().save("sk-ant-test")


def test_a_locked_keychain_says_to_unlock_it(monkeypatch):
    import keyring
    from keyring.errors import KeyringLocked

    from kotonoha.connect import KeyStore

    def locked(*a):
        raise KeyringLocked("Failed to unlock the collection!")

    monkeypatch.setattr(keyring, "set_password", locked)
    with pytest.raises(ValueError, match="키체인이 잠겨 있어"):
        KeyStore().save("sk-ant-test")


def test_chatgpt_sign_in_without_a_keychain_says_what_to_do(monkeypatch, tmp_path):
    import keyring
    from keyring.errors import NoKeyringError

    from kotonoha import chatgpt as G

    def none(*a):
        raise NoKeyringError("No recommended backend was available.")

    monkeypatch.setattr(keyring, "get_password", none)  # Secret Service가 없으면 읽기부터 실패한다
    monkeypatch.setattr(keyring, "set_password", none)
    with pytest.raises(ValueError, match="Secret Service를 지원하는"):
        G.ChatGPTStore(tmp_path / "c.json").save_refresh_token("rt-" + "x" * 3000)


def test_linux_fallback_fonts_cover_the_major_distributions():
    from kotonoha.typesetting import LINUX_CJK

    paths = [p for p, _ in LINUX_CJK]
    assert any("opentype/noto" in p for p in paths) and any("google-noto" in p for p in paths)
    assert any("noto-cjk" in p for p in paths) and all(i == 1 for _, i in LINUX_CJK)  # TTC의 1번이 한국어
    assert Path(paths[0]).suffix == ".ttc"


def test_linux_uses_those_fonts(monkeypatch):
    from kotonoha import typesetting

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(typesetting.Path, "exists", lambda self: True)
    assert [(f.path, f.index) for f in typesetting.system_fallbacks()] == [(Path(p), i) for p, i in typesetting.LINUX_CJK]
