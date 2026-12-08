#!/bin/zsh
# 개발용 실행 (macOS): 배포 앱과 같은 창 모양으로 띄운다. 인자는 `uv run kotonoha`와 같다 (예: --dev, 원고.zip).
# 왜: 창 모양은 주 실행 파일이 빌드된 SDK를 따른다 (dev-launcher.c). 지금 SDK로 빌드한 작은 실행기를 .venv에 두고
# (처음 한 번, 1초 안), 그것으로 Python을 띄운다. 개발자 도구가 없거나 빌드가 안 되면 그냥 `uv run kotonoha`로 띄운다.
# 폴더를 옮기지 않는다: 상대 경로 인자(원고.zip 등)는 부른 자리에서 찾는다.
set -e
root=${0:A:h:h:h}
uv sync --project "$root" --inexact -q  # uv run처럼: 손으로 넣은 패키지는 지우지 않는다
fallback() { exec uv run --project "$root" kotonoha "$@"; }
# /usr/bin/xcrun은 개발자 도구가 없어도 늘 있다 → 도구 폴더가 잡혀 있는지로 본다 (-p는 설치 창을 띄우지 않는다)
xcode-select -p >/dev/null 2>&1 || fallback "$@"
src=$root/packaging/macos/dev-launcher.c
stub=$root/.venv/bin/kotonoha-mac
cfg=$root/.venv/pyvenv.cfg
home=$(sed -n 's/^home = //p' "$cfg")  # uv가 받은 Python의 bin
ver=$("$root/.venv/bin/python3" -c 'import sys; print("%d.%d" % sys.version_info[:2])')
if [[ ! -x $stub || $stub -ot $src || $stub -ot $cfg ]]; then
  xcrun clang -O2 -I"${home:h}/include/python$ver" "$src" -L"${home:h}/lib" "-lpython$ver" \
    -Wl,-rpath,"${home:h}/lib" -o "$stub" || fallback "$@"
fi
exec "$stub" "$root/.venv/bin/kotonoha" "$@"
