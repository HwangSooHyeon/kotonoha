# PyInstaller spec — Kotonoha
# 사용(저장소 루트): npm --prefix ui run build && uv run pyinstaller packaging/kotonoha.spec --noconfirm
import sys
from pathlib import Path

root = Path(SPECPATH).parent
sys.path.insert(0, str(root / "src"))
from kotonoha import __version__  # noqa: E402

a = Analysis(
    [str(root / "packaging" / "entry.py")],
    pathex=[str(root / "src")],
    datas=[(str(root / "ui" / "dist"), "ui/dist")],
    hiddenimports=["uvicorn.logging", "uvicorn.loops.auto", "uvicorn.protocols.http.auto", "uvicorn.lifespan.on"],
    excludes=["tkinter"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Kotonoha",
    console=False,
    codesign_identity=None,  # 서명은 빌드 뒤 packaging/macos/sign.sh 에서
)
coll = COLLECT(exe, a.binaries, a.datas, name="Kotonoha")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Kotonoha.app",
        bundle_identifier="io.github.hwangsoohyeon.kotonoha",
        version=__version__,
        info_plist={
            "CFBundleDisplayName": "Kotonoha",
            "CFBundleShortVersionString": __version__,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "12.0",
        },
    )
