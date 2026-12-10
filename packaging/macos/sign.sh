#!/usr/bin/env bash
# macOS 배포본 서명 → 앱 공증·스테이플 → DMG → DMG 공증·스테이플.
# 앱과 DMG 모두에 공증 확인(티켓)을 붙인다: DMG에서 꺼낸 앱을 오프라인에서 처음 열어도 Gatekeeper가 확인할 수 있게.
#
# 사용(저장소 루트, PyInstaller 빌드 뒤):
#   packaging/macos/sign.sh                 # Developer ID로 서명하고 공증까지
#   packaging/macos/sign.sh --no-notarize   # 서명과 DMG만 (Apple Development 인증서로 미리 점검할 때)
#
# 환경 변수:
#   KOTONOHA_SIGN_IDENTITY   서명 인증서 이름이나 SHA-1. 없으면 키체인의 첫 "Developer ID Application"
#   KOTONOHA_NOTARY_PROFILE  notarytool 키체인 프로필 이름 (기본 kotonoha-notary)
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
app="$root/dist/Kotonoha.app"
profile="${KOTONOHA_NOTARY_PROFILE:-kotonoha-notary}"
notarize=1
[[ "${1:-}" == "--no-notarize" ]] && notarize=0

die() { echo "error: $*" >&2; exit 1; }
step() { echo "==> $*"; }

[[ -d "$app" ]] || die "$app 이 없습니다. 먼저 PyInstaller로 빌드하세요 (packaging/README.md)."

identity="${KOTONOHA_SIGN_IDENTITY:-}"
if [[ -z "$identity" ]]; then
  identity="$(security find-identity -v -p codesigning | sed -n 's/.*"\(Developer ID Application: .*\)"/\1/p' | head -1)"
  [[ -n "$identity" ]] || die "키체인에 Developer ID Application 인증서가 없습니다 (packaging/README.md 참고)."
fi
identity_line="$(security find-identity -v -p codesigning | grep -F -- "$identity" | head -1 || true)"
[[ -n "$identity_line" ]] || die "서명 인증서를 찾을 수 없습니다: $identity"
if [[ $notarize == 1 && "$identity_line" != *"Developer ID Application"* ]]; then
  die "공증에는 Developer ID Application 인증서가 필요합니다. 점검만 하려면 --no-notarize 를 붙이세요."
fi

version="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleVersion' "$app/Contents/Info.plist")"  # 전체 버전 (1.0.0rc1)
dmg="$root/dist/Kotonoha-$version-macos-$(uname -m).dmg"
sign=(codesign --force --timestamp --options runtime --sign "$identity")

step "서명: $identity"
# 안쪽부터: 번들 안의 모든 Mach-O(동적 라이브러리, 확장 모듈)를 먼저, 앱 번들은 마지막에
while IFS= read -r -d '' f; do
  if file -b "$f" | grep -q 'Mach-O'; then "${sign[@]}" "$f"; fi
done < <(find "$app/Contents" -type f ! -path "$app/Contents/MacOS/Kotonoha" -print0)
# 추가 권한(entitlements)은 아직 필요 없다: hardened runtime에서 창과 엔진이 뜨는 것을 확인함 (2026-11-29)
"${sign[@]}" "$app"
codesign --verify --deep --strict "$app"

step "서명된 앱 점검 (hardened runtime에서 엔진이 뜨는지)"
"$app/Contents/MacOS/Kotonoha" --self-test >/dev/null

staging="$(mktemp -d)"
trap 'rm -rf "$staging"' EXIT
if [[ $notarize == 1 ]]; then
  step "앱 공증 (몇 분 걸립니다)"
  ditto -c -k --keepParent "$app" "$staging/Kotonoha.zip"
  xcrun notarytool submit "$staging/Kotonoha.zip" --keychain-profile "$profile" --wait
  xcrun stapler staple "$app"
  rm "$staging/Kotonoha.zip"
fi

step "DMG 만들기: $(basename "$dmg")"
# 창 배치: 왼쪽 Kotonoha → 오른쪽 Applications, 가운데 배너 화살표 (packaging/macos/dmg/settings.py)
# dmgbuild는 이미지를 잠깐 마운트해 배경을 가리키는 별칭을 기록한다. 같은 이름의 디스크가 이미 있으면
# "Kotonoha 2"로 붙어 별칭이 엇나갈 수 있으니 먼저 꺼내게 한다.
compgen -G "/Volumes/Kotonoha*" >/dev/null && die "Kotonoha 디스크가 마운트돼 있습니다. Finder에서 꺼낸 뒤 다시 실행하세요: $(ls -d /Volumes/Kotonoha* | tr '\n' ' ')"
rm -f "$dmg"
uv run --project "$root" --frozen dmgbuild -s "$root/packaging/macos/dmg/settings.py" \
  -D app="$app" -D icon="$root/packaging/icons/icon.icns" -D here="$root/packaging/macos/dmg" \
  Kotonoha "$dmg"
codesign --force --timestamp --sign "$identity" "$dmg"

if [[ $notarize == 0 ]]; then
  step "공증 건너뜀 (--no-notarize). 결과: $dmg"
  exit 0
fi

step "DMG 공증"
xcrun notarytool submit "$dmg" --keychain-profile "$profile" --wait
xcrun stapler staple "$dmg"
spctl --assess --type open --context context:primary-signature --verbose "$dmg"
spctl --assess --type execute --verbose "$app"
shasum -a 256 "$dmg" | sed 's|  .*/|  |' > "$dmg.sha256"  # 릴리스의 SHA256SUMS.txt에 더할 줄
step "완료: $dmg"
