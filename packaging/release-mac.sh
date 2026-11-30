#!/usr/bin/env bash
# macOS DMG를 같은 태그의 GitHub 릴리스(CI가 만든 초안)에 더하고 SHA256SUMS.txt에 그 줄을 더한다.
#
# 사용(저장소 루트, packaging/macos/sign.sh 로 서명·공증한 뒤):
#   packaging/release-mac.sh v1.0.0rc1
set -euo pipefail

tag="${1:?태그를 주세요 (예: v1.0.0rc1)}"
root="$(cd "$(dirname "$0")/.." && pwd)"
version="${tag#v}"
dmg="$root/dist/Kotonoha-$version-macos-arm64.dmg"
[[ -f "$dmg" && -f "$dmg.sha256" ]] || { echo "error: $dmg(.sha256)이 없습니다. 먼저 sign.sh를 실행하세요." >&2; exit 1; }

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
gh release download "$tag" --pattern SHA256SUMS.txt --dir "$work"
grep -v -- "-macos-" "$work/SHA256SUMS.txt" > "$work/sums" || true
cat "$dmg.sha256" >> "$work/sums"
mv "$work/sums" "$work/SHA256SUMS.txt"
cat "$work/SHA256SUMS.txt"
gh release upload "$tag" "$dmg" "$work/SHA256SUMS.txt" --clobber
echo "올렸습니다. 릴리스 페이지에서 내용을 확인하고 게시하세요: $(gh release view "$tag" --json url -q .url)"
