# 배포 빌드

## 공통

```sh
npm --prefix ui ci && npm --prefix ui run build
uv sync
uv run pyinstaller packaging/kotonoha.spec --noconfirm --distpath dist --workpath build
```

빌드 결과 점검:

```sh
# 창 없이 엔진만
dist/Kotonoha.app/Contents/MacOS/Kotonoha --self-test               # macOS
dist\Kotonoha\Kotonoha.exe --self-test --self-test-out selftest.json # Windows (창 모드라 표준 출력이 없음)

# 실제 창을 띄워 화면이 엔진 /health 결과를 표시하는지 확인하고 닫는다 (M0 완료 기준)
dist/Kotonoha.app/Contents/MacOS/Kotonoha --self-test-ui
dist\Kotonoha\Kotonoha.exe --self-test-ui --self-test-out selftest-ui.json
```

### 앱 아이콘

- `packaging/icons/`의 파일을 spec, AppImage, 설치 프로그램이 쓴다.
  - `icon.icns`: macOS. Apple 아이콘 틀대로 824px 몸체와 그림자를 넣었다.
  - `icon.ico`: Windows. exe, 설치 프로그램, 창에 쓴다.
  - `icon-512.png`: Linux. AppImage와 GTK 창에 쓴다.
- 원본은 Figma 앱 아이콘(51:309)의 1024px 그림(`app-icon-1024.png`)이다.
  원본을 바꾸면 `uv run python packaging/icons/make.py`로 다시 만들어 함께 커밋한다
  (`ui/public/app-icon.png`도 함께 바뀐다. 로그인 확인 페이지의 아이콘이다).

## macOS

- 이 맥에서 직접 빌드한다(CI의 macOS 러너는 무료 한도를 10배로 차감한다). 지금은 Apple Silicon(arm64) 전용이다.
- 빌드 뒤 `packaging/macos/sign.sh`가 서명 → DMG → 공증 → 스테이플을 한 번에 한다. 결과는 `dist/Kotonoha-<버전>-macos-arm64.dmg`.
  - DMG를 열면 왼쪽에 Kotonoha, 오른쪽에 Applications, 가운데 배너 화살표가 있다(끌어다 놓아 설치).
    - `uv run dmgbuild`(개발 의존성)가 `packaging/macos/dmg/settings.py`대로 창 크기, 아이콘 자리, 배경을 넣는다. Finder를 조작하지 않는다.
    - 배경은 `packaging/macos/dmg/make_background.py`가 만든다(1배·2배). 자리를 바꾸면 두 파일을 함께 고치고 배경을 다시 만든다.
    - macOS 26 다크 모드에서 확인했다(2026-12-11). 그림 배경이면 Finder가 아이콘 이름을 검정으로 그렸다. 그보다 옛 macOS는 확인하지 못했다.
  - 모든 Mach-O를 안쪽부터 hardened runtime으로 서명하고, 서명된 앱으로 `--self-test`를 돌린 뒤 DMG를 만든다.
  - 추가 권한(entitlements)은 아직 없다. hardened runtime에서 창과 엔진이 뜨는 것을 확인했다(2026-11-29). onnxruntime 등을 넣어 깨지면 그때 `--entitlements`를 붙인다.
  - 첫 공증(2026-11-29)은 약 30분 걸렸고 문제 없이 통과했다. 보통은 몇 분이다.
  - 공증은 두 단계다: 앱을 먼저 공증하고 확인(티켓)을 붙인 뒤 DMG를 공증한다. DMG에서 꺼낸 앱을 오프라인에서 처음 열어도 Gatekeeper가 확인할 수 있다.
  - `--no-notarize`: 공증 없이 서명과 DMG만. Apple Development 인증서로 미리 점검할 때 쓴다.

    ```sh
    # 인증서가 여러 개면 이름이 겹치므로 `security find-identity -v -p codesigning`의 SHA-1을 쓴다
    KOTONOHA_SIGN_IDENTITY=<SHA-1> packaging/macos/sign.sh --no-notarize
    ```

### 처음 한 번 준비

1. **Developer ID Application 인증서** (Account Holder만 만들 수 있다). 이 맥의 로그인 키체인에 있다(2026-11-29 발급, 2027-12-29 만료).
   - Xcode 26은 개인 등록 팀의 Account Holder도 역할을 "Admin"으로 표시하고 Developer ID 생성을 막는다. 그래서 웹에서 만든다.
   - 웹으로 만들기: CSR을 만들고(`openssl req -new`), developer.apple.com → Certificates → `+` → Developer ID Application에 올린다. 받은 `.cer`와 비밀 키를 로그인 키체인에 넣는다. 비밀 키는 `security import`가 읽도록 PKCS#1(`openssl rsa -traditional`)로 바꾼다.
   - 비밀 키는 이 맥에만 있다. 키체인 접근 → 내 인증서에서 `.p12`로 내보내 안전한 곳에 보관한다.
   - 확인: `security find-identity -v -p codesigning`에 `Developer ID Application: …`이 보이면 된다.
2. **공증용 자격 증명**을 키체인에 저장한다.
   - [appleid.apple.com](https://appleid.apple.com) → 로그인 및 보안 → 앱 암호에서 앱 전용 암호를 만든다.
   - `xcrun notarytool store-credentials kotonoha-notary --apple-id <Apple ID> --team-id <팀 ID>` (암호는 물어볼 때 붙여 넣는다)
   - 팀 ID는 Developer ID 인증서 이름 끝 괄호 안의 10자리다. (Apple Development 인증서의 괄호 값은 팀 ID가 아니다.)

## Windows

- GitHub Actions의 `build` 워크플로가 `windows-latest`에서 빌드하고, 묶은 exe로 자체 점검(`--self-test`, 실제 WebView2 창을 띄우는 `--self-test-ui`)까지 한 뒤 `Kotonoha-windows-x64` 아티팩트로 올린다(7일 보관).
- 코드 서명은 SignPath Foundation(오픈소스 무료) 승인 뒤에 붙인다. 그 전까지는 서명 없이 배포하고, SmartScreen 경고를 넘기는 방법("추가 정보 → 실행")을 안내한다.

## Linux (AppImage)

- CI(`linux` 작업, Ubuntu 22.04)에서 빌드한다. 이 맥에서는 만들지 않는다. glibc 2.35 이상인 배포판에서 돈다.
- GTK 3·WebKitGTK 4.1은 싣지 않고 사용자 시스템의 것을 쓴다([ADR-0009](../docs/adr/0009-linux-appimage-lgpl-gui-exception.md)).
  - 싣는 것: Python·앱, PyGObject·pycairo(.py 파일 그대로), libgirepository-1.0, libffi, 그리고 gobject-introspection이 만든 기본 typelib
    (시스템에 없을 때만 쓴다). GTK·WebKit의 typelib는 싣지 않는다.
  - spec이 시스템 라이브러리를 이 둘 말고는 빼고, 다른 것이 섞이면 빌드를 멈춘다.
- `packaging/linux/build-appimage.sh <버전>`이 `dist/Kotonoha`를 AppImage로 싼다. appimagetool과 런타임은 고정한 판을 받아 체크섬을 확인한다.
- `linux-distros` 작업이 Ubuntu 24.04·Debian 12·Fedora·Arch·openSUSE 컨테이너에서 AppImage로 창을 띄운다(Xvfb, `--self-test-ui`).
  WebKitGTK가 없는 Ubuntu(아무것도 없는 것, GTK만 있는 것)에서는 창 대신 설치 명령을 알리고 끝나는지 본다.
  자체 시험 결과와, 그냥 켰을 때 터미널(stderr)에 나오는 안내를 둘 다 본다. 화면이 없을 때의 안내도 본다.
- 같은 작업이 LGPL 소스(`Kotonoha-<버전>-linux-lgpl-sources.tar.gz`: PyGObject·pycairo sdist, Ubuntu의 gobject-introspection 소스(설치된 판과 같은지 확인),
  AppImage 런타임과 그 안에 묶인 libfuse·squashfuse 소스(해시 확인))를 만든다. 태그를 올리면 `release` 작업이 Windows 파일과 함께 초안 릴리스에 올리고 체크섬을 합친다.

```sh
dist/Kotonoha/Kotonoha --self-test-ui                                   # 묶은 앱 (가상 화면이면 xvfb-run -a)
APPIMAGE_EXTRACT_AND_RUN=1 dist/Kotonoha-<버전>-linux-x86_64.AppImage --self-test-ui   # FUSE가 없는 곳
```
