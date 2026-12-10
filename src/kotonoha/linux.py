"""Linux 판의 창 준비 (ADR-0009, 2026-12-11 개정: 시스템의 WebKitGTK를 쓴다).

AppImage에는 Python·앱·PyGObject(파이썬 연결 부품)만 싣고, GTK와 WebKitGTK는 사용자 시스템의 것을 쓴다.
WebKitGTK가 보조 프로그램(WebKitWebProcess)을 빌드 때 정해진 경로에서만 찾아서, 함께 싣는 방식은 배포판마다 깨진다.

- prepare(): 창을 띄우기 전에 부른다.
  - 묶은 앱(PyInstaller)은 LD_LIBRARY_PATH를 앱 폴더로 바꿔 켜진다. 이 프로세스는 켜질 때 이미 읽었으므로,
    환경에는 원래 값을 돌려놓는다: 그래야 시스템 프로그램(WebKit 보조 프로그램, xdg-open, claude, 브라우저)이
    우리가 묶은 라이브러리 대신 시스템 것을 쓴다.
  - 타입 정보(typelib)는 시스템 것을 먼저, 없으면 앱에 넣어 둔 것을 쓴다 (Debian·Ubuntu는 gir1.2-* 를 따로 깐다).
- missing(): GTK 3·WebKitGTK 4.1을 불러올 수 없으면 그 까닭. 있으면 None.
- install_hint(): 배포판에 맞는 설치 명령.
- tell(msg): 창이 없으니 터미널과 (있으면) zenity·kdialog·notify-send로 알린다.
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
BUNDLED_TYPELIBS = "gi_typelibs_fallback"  # packaging/kotonoha.spec 이 넣는다

# /etc/os-release 의 ID·ID_LIKE → 설치 명령. libwebkit2gtk-4.1 이 GTK 3까지 끌어온다
COMMANDS = {
    "debian": "sudo apt install libwebkit2gtk-4.1-0 gir1.2-webkit2-4.1",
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


def missing() -> str | None:
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("WebKit2", "4.1")
        from gi.repository import Gtk, WebKit2  # noqa: F401 — 라이브러리 파일까지 불러 본다
    except (ImportError, ValueError, OSError) as e:  # ValueError: Namespace WebKit2 not available
        return f"{type(e).__name__}: {e}"
    return None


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
    print(msg, file=sys.stderr)
    for args in (["zenity", "--error", "--no-markup", "--title=Kotonoha", f"--text={msg}"],
                 ["kdialog", "--title", "Kotonoha", "--error", msg],
                 ["notify-send", "--app-name=Kotonoha", "Kotonoha", msg]):
        if exe := shutil.which(args[0]):
            try:
                subprocess.run([exe, *args[1:]], check=False, timeout=600)
            except (OSError, subprocess.SubprocessError):
                continue
            return
