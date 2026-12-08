#!/bin/zsh
# 개발용 실행 (macOS): 배포 앱과 같은 창 모양으로 띄운다. 인자는 `uv run kotonoha`와 같다 (예: --dev, 원고.zip).
# 왜: 창 모양은 주 실행 파일이 빌드된 SDK를 따른다 (dev-launcher.c). 지금 SDK로 빌드한 작은 실행기를 .venv에 두고
# (처음 한 번, 1초 안), 그것으로 Python을 띄운다. 빌드 도구(xcrun)가 없으면 그냥 `uv run kotonoha`로 띄운다.
set -e
root=${0:A:h:h:h}
cd "$root"
uv sync -q
src=packaging/macos/dev-launcher.c
stub=.venv/bin/kotonoha-mac
if ! command -v xcrun >/dev/null; then
  exec uv run kotonoha "$@"
fi
home=$(sed -n 's/^home = //p' .venv/pyvenv.cfg)  # uv가 받은 Python의 bin
ver=$(.venv/bin/python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')
if [[ ! -x $stub || $stub -ot $src || $stub -ot .venv/pyvenv.cfg ]]; then
  xcrun clang -O2 -I"${home:h}/include/python$ver" "$src" -L"${home:h}/lib" "-lpython$ver" \
    -Wl,-rpath,"${home:h}/lib" -o "$stub"
fi
exec "$stub" .venv/bin/kotonoha "$@"
