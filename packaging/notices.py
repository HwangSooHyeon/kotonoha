"""배포본에 넣는 제3자 고지 (THIRD_PARTY_NOTICES.txt).

묶어서 배포하는 Python 패키지와 화면(npm) 패키지의 라이선스 원문을 모으고, 처음 실행할 때 받는 모델·글꼴의
출처와 라이선스를 적는다. PyInstaller spec이 빌드할 때 부른다.

    uv run python packaging/notices.py > THIRD_PARTY_NOTICES.txt
"""

from __future__ import annotations

import importlib.metadata as md
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEV_ONLY = {"pyinstaller", "pyinstaller-hooks-contrib", "pytest", "ruff", "pluggy", "iniconfig", "altgraph",
            "macholib", "pefile", "setuptools", "packaging", "kotonoha"}
UI_PACKAGES = ["react", "react-dom", "scheduler", "@tanstack/react-query", "@tanstack/query-core"]
LICENSE_NAMES = ("license", "licence", "copying", "notice")


def _license_texts(dist: md.Distribution) -> list[tuple[str, str]]:
    out = []
    for f in dist.files or []:
        name = f.name.lower()
        if any(name.startswith(n) for n in LICENSE_NAMES) and ".dist-info" in str(f):
            try:
                out.append((f.name, Path(f.locate()).read_text(encoding="utf-8", errors="replace")))
            except OSError:
                continue
    return out


def python_section() -> list[str]:
    lines = []
    for dist in sorted(md.distributions(), key=lambda d: d.metadata["Name"].lower()):
        name = dist.metadata["Name"]
        if name.lower() in DEV_ONLY:
            continue
        lic = dist.metadata.get("License-Expression") or (dist.metadata.get("License") or "").splitlines()[0:1]
        lic = lic if isinstance(lic, str) else (lic[0] if lic else "")
        lines.append(f"=== {name} {dist.version} ({lic.strip() or 'see below'}) ===")
        url = dist.metadata.get("Home-page") or next(
            (u.split(",", 1)[1].strip() for u in dist.metadata.get_all("Project-URL") or []), "")
        if url:
            lines.append(url)
        for fname, text in _license_texts(dist):
            lines += [f"--- {fname} ---", text.strip(), ""]
        lines.append("")
    return lines


def ui_section() -> list[str]:
    lines = []
    for pkg in UI_PACKAGES:
        d = ROOT / "ui" / "node_modules" / pkg
        try:
            meta = json.loads((d / "package.json").read_text(encoding="utf-8"))
        except OSError:
            continue
        lines.append(f"=== {pkg} {meta.get('version', '')} ({meta.get('license', '')}) ===")
        for f in sorted(d.iterdir()):
            if f.is_file() and f.name.lower().startswith(LICENSE_NAMES):
                lines += [f.read_text(encoding="utf-8", errors="replace").strip(), ""]
        lines.append("")
    return lines


def assets_section() -> list[str]:
    sys.path.insert(0, str(ROOT / "src"))
    from kotonoha import assets

    lines = ["처음 실행할 때나 그 언어를 처음 번역할 때 받는 파일 (앱에 들어 있지 않다):",
             "Files downloaded on first run or when a language is first used (not bundled):", ""]
    for a in assets.ALL:
        lines.append(f"- {a.name}  [{a.license}]  {a.url}" + (f"  ({a.member})" if a.member else ""))
    return lines + [""]


# LGPL 라이브러리: opencv-python-headless가 cv2와 함께 묶어 오는 것. 수정하지 않고 동적으로 연결해 쓴다
# (product-decisions "사용 범위와 배포", 2026-12-10). 원문은 아래 opencv-python-headless의 LICENSE-3RD-PARTY.txt에 있다.
LGPL_NOTE = [
    "##### LGPL libraries",
    "",
    "opencv-python-headless ships FFmpeg (libavcodec, libavformat, libavutil, libavfilter, libavdevice, libswscale,",
    "libswresample) as separate shared libraries next to cv2. Kotonoha does not modify them and links to them",
    "dynamically; you may replace them with your own builds. Their license (GNU LGPL 2.1) is included below with",
    "opencv-python-headless (LICENSE-3RD-PARTY.txt, which also covers the other libraries that package bundles).",
    "Source code: FFmpeg https://ffmpeg.org/download.html ; how opencv-python builds and bundles these libraries",
    "https://github.com/opencv/opencv-python",
    "",
]


def notices() -> str:
    head = ["Kotonoha — third-party notices", "",
            "Kotonoha is licensed under the Apache License 2.0 (LICENSE).",
            "This distribution includes the following third-party software.", ""]
    return "\n".join(head + LGPL_NOTE + ["##### Python packages", ""] + python_section() + ["##### UI packages", ""]
                     + ui_section() + ["##### Models and fonts", ""] + assets_section())


if __name__ == "__main__":
    sys.stdout.write(notices())
