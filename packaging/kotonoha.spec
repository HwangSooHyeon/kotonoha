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
