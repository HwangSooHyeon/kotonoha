"""Linux 판의 창 준비 (ADR-0009, 2026-12-11 개정: 시스템의 WebKitGTK를 쓴다).

AppImage에는 Python·앱·PyGObject(파이썬 연결 부품)만 싣고, GTK와 WebKitGTK는 사용자 시스템의 것을 쓴다.
WebKitGTK가 보조 프로그램(WebKitWebProcess)을 빌드 때 정해진 경로에서만 찾아서, 함께 싣는 방식은 배포판마다 깨진다.

- prepare(): 창을 띄우기 전에 부른다.
  - 묶은 앱(PyInstaller)은 LD_LIBRARY_PATH를 앱 폴더로 바꿔 켜진다. 이 프로세스는 켜질 때 이미 읽었으므로,
    환경에는 원래 값을 돌려놓는다: 그래야 시스템 프로그램(WebKit 보조 프로그램, xdg-open, claude, 브라우저)이
    우리가 묶은 라이브러리 대신 시스템 것을 쓴다.
  - 타입 정보(typelib)도 시스템 것을 쓴다. 묶은 libgirepository는 Debian 경로만 알므로 배포판마다 다른 폴더를 알려 준다.
    시스템에 없을 때를 위해 앱에는 gobject-introspection 소스에서 만든 기본 typelib(GLib·GObject·Gio와 xlib·cairo·
    freetype2 같은 바탕 타입 정보)만 넣어 맨 끝에 둔다. Arch 등은 이것을 따로 나눈 패키지에 두어 없을 때가 있다.
    그 소스를 릴리스에 함께 싣는다. GTK·WebKit의 typelib는 싣지 않는다.
- check(): 창을 띄울 수 없으면 사람에게 보일 안내(화면 언어), 띄울 수 있으면 None.
  - 화면(DISPLAY·WAYLAND_DISPLAY)이 없으면 그것을, GTK 3·WebKitGTK 4.1이 없으면 배포판에 맞는 설치 명령을.
- missing(): GTK 3·WebKitGTK 4.1을 불러올 수 없으면 그 까닭. 있으면 None.
- install_hint(): 배포판에 맞는 설치 명령.
- tell(msg): 창이 없으니 터미널(로그 파일이 아닌 원래 stderr)과 (있으면) zenity·kdialog·notify-send로 알린다.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from .i18n import tr

# 배포판마다 typelib 폴더 (Debian·Ubuntu는 다중 아키텍처 경로)
SYSTEM_TYPELIBS = ("/usr/lib/x86_64-linux-gnu/girepository-1.0", "/usr/lib64/girepository-1.0", "/usr/lib/girepository-1.0")
BUNDLED_TYPELIBS = "gi_typelibs_fallback"  # packaging/kotonoha.spec 이 넣는다 (gobject-introspection의 기본 typelib)

# /etc/os-release 의 ID·ID_LIKE → 설치 명령. libwebkit2gtk-4.1 이 GTK 3까지 끌어온다
COMMANDS = {
    "debian": "sudo apt install libwebkit2gtk-4.1-0 gir1.2-webkit2-4.1",  # 타입 정보(gir1.2)가 따로다
    "ubuntu": "sudo apt install libwebkit2gtk-4.1-0 gir1.2-webkit2-4.1",
    "fedora": "sudo dnf install webkit2gtk4.1",
    "rhel": "sudo dnf install webkit2gtk4.1",
    "arch": "sudo pacman -S webkit2gtk-4.1",
    "opensuse": "sudo zypper install libwebkit2gtk-4_1-0 typelib-1_0-WebKit2-4_1",
    "suse": "sudo zypper install libwebkit2gtk-4_1-0 typelib-1_0-WebKit2-4_1",
}


def prepare(env: dict[str, str] | None = None, bundle: Path | None = None) -> None:
    """env(기본 os.environ)를 고친다. bundle: 묶은 앱의 자료 폴더 (sys._MEIPASS)."""
    env = os.environ if env is None else env
    if bundle is None and getattr(sys, "frozen", False):
        bundle = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    if bundle is not None:
        orig = env.pop("LD_LIBRARY_PATH_ORIG", None)  # PyInstaller가 남긴 원래 값
        if orig:
            env["LD_LIBRARY_PATH"] = orig
        else:
            env.pop("LD_LIBRARY_PATH", None)
        # GTK 자료(아이콘·설정 스키마·그림 읽기 모듈)도 시스템 것을 쓴다: 앱 폴더를 가리키는 값은 지운다
        for k in ("GTK_DATA_PREFIX", "GTK_EXE_PREFIX", "GTK_PATH", "GSETTINGS_SCHEMA_DIR", "GDK_PIXBUF_MODULE_FILE",
                  "GDK_PIXBUF_MODULEDIR", "GIO_MODULE_DIR", "GI_TYPELIB_PATH"):
            if env.get(k, "").startswith(str(bundle)):
                del env[k]
    dirs = [d for d in SYSTEM_TYPELIBS if Path(d).is_dir()]
    if bundle is not None and (bundle / BUNDLED_TYPELIBS).is_dir():
        dirs.append(str(bundle / BUNDLED_TYPELIBS))
    if dirs:
        env["GI_TYPELIB_PATH"] = os.pathsep.join(dirs)
    env.setdefault("PYWEBVIEW_GUI", "gtk")  # Qt를 찾지 않게 (PyQt는 GPL이라 싣지 않는다)


def headless(env: dict[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    return not (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"))


def missing() -> str | None:
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("WebKit2", "4.1")
        from gi.repository import Gtk, WebKit2

        # typelib를 불러도 라이브러리 파일(.so)은 처음 함수를 부를 때 연다: 하나씩 불러 실제로 있는지 본다
        Gtk.get_major_version()
        WebKit2.get_major_version()
    except (ImportError, ValueError, OSError, RuntimeError) as e:  # ValueError: Namespace … not available,
        return f"{type(e).__name__}: {e}"                          # RuntimeError: GLib.Error (Could not locate …)
    return None


def check(os_release: str | None = None) -> str | None:
    if headless():
        return tr("화면(그래픽 데스크톱)이 없어 Kotonoha 창을 띄울 수 없습니다. 데스크톱 세션에서 켜 주세요. "
                  "(DISPLAY·WAYLAND_DISPLAY가 비어 있습니다)",
                  "There's no screen (graphical desktop) to open the Kotonoha window on. Start it from a desktop session. "
                  "(DISPLAY and WAYLAND_DISPLAY are empty)",
                  "画面 (グラフィカルなデスクトップ) がないため、Kotonoha のウィンドウを開けません。デスクトップのセッションから"
                  "起動してください。(DISPLAY・WAYLAND_DISPLAY が空です)")
    why = missing()
    return None if why is None else message(why, os_release)


def distro(os_release: str | None = None) -> list[str]:
    if os_release is None:
        try:
            os_release = Path("/etc/os-release").read_text(encoding="utf-8")
        except OSError:
            return []
    ids: list[str] = []
    for line in os_release.splitlines():
        k, _, v = line.partition("=")
        if k in ("ID", "ID_LIKE"):
            ids += v.strip().strip('"').lower().split()
    return ids


def install_hint(os_release: str | None = None) -> str:
    for i in distro(os_release):
        for key, cmd in COMMANDS.items():
            if i == key or i.startswith(key):  # opensuse-tumbleweed 등
                return cmd
    return tr("배포판의 패키지 관리자로 WebKitGTK 4.1 (webkit2gtk-4.1)을 설치하세요",
              "Install WebKitGTK 4.1 (webkit2gtk-4.1) with your distribution's package manager",
              "ディストリビューションのパッケージマネージャーで WebKitGTK 4.1 (webkit2gtk-4.1) をインストールしてください")


def message(reason: str, os_release: str | None = None) -> str:
    return tr("Kotonoha 창을 띄우려면 WebKitGTK 4.1이 필요합니다. 터미널에서 설치한 뒤 다시 켜 주세요:\n\n{cmd}\n\n({why})",
              "Kotonoha needs WebKitGTK 4.1 to open its window. Install it in a terminal, then start the app again:\n\n"
              "{cmd}\n\n({why})",
              "Kotonoha のウィンドウを開くには WebKitGTK 4.1 が必要です。ターミナルでインストールしてから、もう一度起動して"
              "ください:\n\n{cmd}\n\n({why})", cmd=install_hint(os_release), why=reason)


def tell(msg: str) -> None:
    # 묶은 앱은 sys.stderr를 로그 파일로 돌려 둔다 (desktop.log_to_file): 터미널에 보이게 원래 stderr로
    err = sys.__stderr__ or sys.stderr
    if err is not None:
        print(msg, file=err, flush=True)
    for args in (["zenity", "--error", "--no-markup", "--title=Kotonoha", f"--text={msg}"],
                 ["kdialog", "--title", "Kotonoha", "--error", msg],
                 ["notify-send", "--app-name=Kotonoha", "Kotonoha", msg]):
        if exe := shutil.which(args[0]):
            try:
                subprocess.run([exe, *args[1:]], check=False, timeout=600)
            except subprocess.TimeoutExpired:
                return  # 띄운 창을 오래 두었다: 같은 안내를 또 띄우지 않는다
            except (OSError, subprocess.SubprocessError):
                continue
            return
