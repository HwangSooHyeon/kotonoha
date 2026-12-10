#!/usr/bin/env bash
# PyInstaller로 묶은 dist/Kotonoha 를 AppImage 하나로 싼다 (ADR-0009). CI(Ubuntu 22.04, x86_64)에서 돈다.
#
# 사용(저장소 루트, pyinstaller 뒤): packaging/linux/build-appimage.sh <버전>
#   → dist/Kotonoha-<버전>-linux-x86_64.AppImage
#
# appimagetool과 AppImage 런타임(파일 맨 앞에 붙는 실행부)은 고정한 판을 받아 체크섬을 확인한다.
set -euo pipefail

version="${1:?버전을 주세요 (예: 1.0.0rc4)}"
root="$(cd "$(dirname "$0")/../.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

TOOL_URL="https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage"
TOOL_SHA="ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0"
RUNTIME_URL="https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64"
RUNTIME_SHA="2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d"

fetch() {  # url sha dest
  curl -fsSL --retry 3 -o "$3" "$1"
  echo "$2  $3" | sha256sum -c - >/dev/null || { echo "error: checksum mismatch for $1" >&2; exit 1; }
}
fetch "$TOOL_URL" "$TOOL_SHA" "$work/appimagetool"
fetch "$RUNTIME_URL" "$RUNTIME_SHA" "$work/runtime"
chmod +x "$work/appimagetool"

app="$work/Kotonoha.AppDir"
mkdir -p "$app/usr/lib"
cp -a "$root/dist/Kotonoha" "$app/usr/lib/kotonoha"
cp "$root/packaging/icons/icon-512.png" "$app/kotonoha.png"
ln -s kotonoha.png "$app/.DirIcon"
cat > "$app/kotonoha.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Kotonoha
Comment=Manga and webtoon translator
Comment[ko]=만화·웹툰 번역기
Comment[ja]=漫画・ウェブトゥーン翻訳
Exec=Kotonoha %F
Icon=kotonoha
Categories=Graphics;Viewer;
Terminal=false
StartupWMClass=Kotonoha
X-AppImage-Version=$version
DESKTOP
cat > "$app/AppRun" <<'APPRUN'
#!/bin/sh
# 묶은 앱을 그대로 켠다. 라이브러리 경로는 건드리지 않는다: GTK·WebKitGTK는 시스템 것을 쓴다 (kotonoha/linux.py)
here="$(dirname "$(readlink -f "$0")")"
exec "$here/usr/lib/kotonoha/Kotonoha" "$@"
APPRUN
chmod +x "$app/AppRun"

out="$root/dist/Kotonoha-$version-linux-x86_64.AppImage"
# 러너에 FUSE가 없어도 되게 풀어서 돌린다
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$work/appimagetool" --no-appstream --runtime-file "$work/runtime" "$app" "$out"
chmod +x "$out"
echo "built $out ($(du -h "$out" | cut -f1))"
