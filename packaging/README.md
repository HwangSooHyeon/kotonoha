# 배포 빌드

## 공통

```sh
npm --prefix ui ci && npm --prefix ui run build
uv sync
uv run pyinstaller packaging/kotonoha.spec --noconfirm --distpath dist --workpath build
```

빌드 결과를 창 없이 점검:

```sh
dist/Kotonoha.app/Contents/MacOS/Kotonoha --self-test               # macOS
dist\Kotonoha\Kotonoha.exe --self-test --self-test-out selftest.json # Windows (창 모드라 표준 출력이 없음)
```

## macOS

- 이 맥에서 직접 빌드한다(CI의 macOS 러너는 무료 한도를 10배로 차감한다).
- 서명과 공증을 하려면 **Developer ID Application** 인증서가 키체인에 있어야 한다. 지금 키체인에는 *Apple Development* 인증서만 있다(2026-11-29 확인). Developer ID 인증서는 Apple Developer 계정에서 Account Holder가 만든다.
- 공증용 자격 증명은 `xcrun notarytool store-credentials kotonoha-notary`로 키체인에 한 번 저장한다.
- 서명과 공증 스크립트는 M0 마무리 때 추가한다(`packaging/macos/sign.sh`).

## Windows

- GitHub Actions의 `build` 워크플로가 `windows-latest`에서 빌드하고, 묶은 exe로 자체 점검(`--self-test`)까지 한 뒤 `Kotonoha-windows-x64` 아티팩트로 올린다(7일 보관).
- 코드 서명은 SignPath Foundation(오픈소스 무료) 승인 뒤에 붙인다. 그 전까지는 서명 없이 배포하고, SmartScreen 경고를 넘기는 방법("추가 정보 → 실행")을 안내한다.
