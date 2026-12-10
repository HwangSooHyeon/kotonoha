# PyInstaller spec — Kotonoha
# 사용(저장소 루트): npm --prefix ui run build && uv run pyinstaller packaging/kotonoha.spec --noconfirm
import re
import sys
from pathlib import Path

root = Path(SPECPATH).parent
sys.path.insert(0, str(root / "src"))
from kotonoha import __version__  # noqa: E402

# 제3자 고지: 묶는 패키지의 라이선스 원문과 받는 모델·글꼴의 출처 (packaging/notices.py)
sys.path.insert(0, str(root / "packaging"))
import notices  # noqa: E402

from PyInstaller.utils.hooks import collect_submodules  # noqa: E402

notice_file = root / "build" / "THIRD_PARTY_NOTICES.txt"
notice_file.parent.mkdir(exist_ok=True)
notice_file.write_text(notices.notices(), encoding="utf-8")

linux = sys.platform.startswith("linux")
icons = root / "packaging" / "icons"  # 앱 아이콘 (packaging/icons/make.py 가 만든다)
datas = [(str(root / "ui" / "dist"), "ui/dist"), (str(notice_file), "."), (str(root / "LICENSE"), ".")]
excludes = ["tkinter"]
if linux:
    datas.append((str(icons / "icon-512.png"), "icons"))  # 창 아이콘 (GTK는 실행 파일에서 읽지 않는다)
    # Linux (ADR-0009): GTK·WebKitGTK는 시스템 것을 쓴다. gi.repository.* 훅은 GTK 전체와 그 자료를 싣으므로 막는다
    # (실행할 때 gi가 시스템 typelib에서 불러온다). Qt 백엔드는 PyQt가 GPL이라 쓰지 않는다.
    excludes += [f"gi.repository.{m}" for m in ("Gtk", "Gdk", "GdkPixbuf", "Gio", "GLib", "GObject", "Pango", "PangoCairo",
                                                 "WebKit2", "JavaScriptCore", "Soup", "HarfBuzz", "Atk", "cairo")]
    excludes += ["PyQt5", "PyQt6", "PySide2", "PySide6", "qtpy", "webview.platforms.qt", "webview.platforms.cef"]
    # 시스템에 기본 typelib가 없을 때 쓸 것 (Arch는 xlib·cairo 등을 따로 나눈 패키지에 둔다). linux.py가 시스템 것
    # 다음에 둔다. gobject-introspection 소스 패키지에서 만든 것만 (그 소스를 릴리스에 함께 싣는다):
    # GLib·GObject·Gio와 xlib·cairo·freetype2 등. GTK·WebKit 등의 typelib는 싣지 않는다: 시스템 패키지가 준다
    import subprocess

    gir = Path("/usr/lib/x86_64-linux-gnu/girepository-1.0")
    picked = []
    for f in sorted(gir.glob("*.typelib")):
        pkg = subprocess.run(["dpkg-query", "-S", str(f)], capture_output=True, text=True, check=True).stdout.split(":")[0]
        src = subprocess.run(["dpkg-query", "-W", "-f=${source:Package}", pkg], capture_output=True, text=True,
                             check=True).stdout
        if src == "gobject-introspection":
            picked.append(f.stem)
            datas.append((str(f), "gi_typelibs_fallback"))
    print(f"[kotonoha] fallback typelibs: {picked}")
    if not {"GLib-2.0", "GObject-2.0", "Gio-2.0", "xlib-2.0", "cairo-1.0"} <= set(picked):
        raise SystemExit("[kotonoha] install gir1.2-glib-2.0 gir1.2-freedesktop gir1.2-girepository-2.0")

a = Analysis(
    [str(root / "packaging" / "entry.py")],
    pathex=[str(root / "src")],
    datas=datas,
    hiddenimports=["uvicorn.logging", "uvicorn.loops.auto", "uvicorn.protocols.http.auto", "uvicorn.lifespan.on"]
    # gi.overrides.*: 위에서 막은 훅이 대신 넣던 것. 없으면 Gtk 등이 덧붙인 파이썬 API 없이 불려 pywebview가 깨진다
    + (["webview.platforms.gtk", "gi", "gi._gi", "gi._gi_cairo", "cairo", *collect_submodules("gi.overrides")] if linux else []),
    excludes=excludes,
    # PyGObject·pycairo(LGPL)는 실행 파일 안(PYZ)이 아니라 _internal/gi·cairo에 .py 파일로 둔다: 사용자가 바꿔 끼울 수 있게
    module_collection_mode={"gi": "py", "cairo": "py"} if linux else {},
)
if linux:
    # 시스템 라이브러리는 싣지 않는다 (manylinux처럼): 사용자의 GTK·WebKitGTK·glib·cairo·libstdc++와 섞이면 깨진다.
    # 예외는 시스템에 없을 수 있는 둘: PyGObject의 libgirepository-1.0(LGPL, 소스를 릴리스에 함께), libffi(MIT).
    KEEP = ("libgirepository-1.0.so", "libffi.so")
    kept, dropped = [], []

    def ours(entry):
        src, name = entry[1], Path(entry[1]).name
        if not src.startswith(("/usr/", "/lib/", "/lib64/")) or name.startswith(KEEP):
            if src.startswith(("/usr/", "/lib/", "/lib64/")):
                kept.append(name)
            return True
        dropped.append(name)
        return False

    a.binaries = [b for b in a.binaries if ours(b)]
    print(f"[kotonoha] system libs kept: {sorted(kept)}")
    print(f"[kotonoha] system libs left to the user's system: {sorted(dropped)}")
    if sorted({k.split(".so")[0] for k in kept}) != ["libffi", "libgirepository-1.0"]:
        raise SystemExit(f"[kotonoha] expected exactly libgirepository-1.0 and libffi from the system, got {kept}")
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Kotonoha",
    console=False,
    icon=str(icons / "icon.ico") if sys.platform == "win32" else None,  # Windows: exe·작업 표시줄·창 아이콘
    codesign_identity=None,  # 서명은 빌드 뒤 packaging/macos/sign.sh 에서
)
if sys.platform == "darwin":
    # 창 버튼(신호등) 크기 (2026-12-09): PyInstaller는 실행 파일의 macOS SDK 표시를 Python 라이브러리의 것(14.2)으로
    # 낮춘다 (Tk 다크 모드 문제 때문인데, 이 앱은 Tk를 쓰지 않는다). 그러면 macOS 26이 옛 모양의 작은 신호등과
    # 좁은 간격으로 창을 그린다. 실행 파일(부트로더)이 실제로 빌드된 SDK로 되돌리고 다시 서명한다(ad-hoc, 진짜 서명은 sign.sh).
    import PyInstaller
    from PyInstaller.utils import osx

    boot_sdk = osx.get_macos_sdk_version(str(Path(PyInstaller.__file__).parent / "bootloader" / "Darwin-64bit" / "runw"))
    if osx.get_macos_sdk_version(exe.name) < boot_sdk:
        osx.set_macos_sdk_version(exe.name, *boot_sdk)
        osx.sign_binary(exe.name, None)
coll = COLLECT(exe, a.binaries, a.datas, name="Kotonoha")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Kotonoha.app",
        icon=str(icons / "icon.icns"),
        bundle_identifier="io.github.hwangsoohyeon.kotonoha",
        version=__version__,
        info_plist={
            "CFBundleDisplayName": "Kotonoha",
            # 짧은 버전은 숫자 셋만 (1.0.0rc1 → 1.0.0). 전체 버전(파일 이름, 업데이트 비교)은 CFBundleVersion
            "CFBundleShortVersionString": re.match(r"\d+(\.\d+)*", __version__).group(0),
            "CFBundleVersion": __version__,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "12.0",
        },
    )
