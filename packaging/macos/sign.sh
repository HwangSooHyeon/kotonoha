#!/usr/bin/env bash
# macOS 배포본 서명 → DMG → 공증 → 스테이플.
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

version="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$app/Contents/Info.plist")"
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

step "DMG 만들기: $(basename "$dmg")"
staging="$(mktemp -d)"
trap 'rm -rf "$staging"' EXIT
ditto "$app" "$staging/Kotonoha.app"
ln -s /Applications "$staging/Applications"
rm -f "$dmg"
hdiutil create -quiet -volname Kotonoha -srcfolder "$staging" -fs HFS+ -format UDZO "$dmg"
codesign --force --timestamp --sign "$identity" "$dmg"

if [[ $notarize == 0 ]]; then
  step "공증 건너뜀 (--no-notarize). 결과: $dmg"
  exit 0
fi

step "공증 (몇 분 걸립니다)"
xcrun notarytool submit "$dmg" --keychain-profile "$profile" --wait
xcrun stapler staple "$dmg"
spctl --assess --type open --context context:primary-signature --verbose "$dmg"
step "완료: $dmg"
