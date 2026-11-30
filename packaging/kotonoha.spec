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

notice_file = root / "build" / "THIRD_PARTY_NOTICES.txt"
notice_file.parent.mkdir(exist_ok=True)
notice_file.write_text(notices.notices(), encoding="utf-8")

a = Analysis(
    [str(root / "packaging" / "entry.py")],
    pathex=[str(root / "src")],
    datas=[(str(root / "ui" / "dist"), "ui/dist"), (str(notice_file), "."), (str(root / "LICENSE"), ".")],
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
            # 짧은 버전은 숫자 셋만 (1.0.0rc1 → 1.0.0). 전체 버전(파일 이름, 업데이트 비교)은 CFBundleVersion
            "CFBundleShortVersionString": re.match(r"\d+(\.\d+)*", __version__).group(0),
            "CFBundleVersion": __version__,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "12.0",
        },
    )
