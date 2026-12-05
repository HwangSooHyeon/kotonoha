# Linux도 배포하고, Linux의 창 띄우기 부품에만 LGPL을 허용한다

macOS와 Windows에 더해 Linux용으로도 배포한다. 오픈소스 앱이면 Linux 판이 있어야 한다는 판단이다(2026-12-06 결정). 배포 형태는 **AppImage**(x86_64)다. 다른 두 운영체제처럼 PyInstaller로 묶고, GitHub Releases에 올린다.

Linux에서는 pywebview가 운영체제의 웹뷰를 쓰려면 GTK 연결 부품(PyGObject, GTK, WebKitGTK) 또는 Qt를 함께 실어야 한다. macOS(WKWebView)와 Windows(WebView2)에서는 운영체제에 들어 있어서 우리가 싣지 않던 부분이다. 이 부품들은 LGPL이라 [ADR-0003](./0003-apache-2-permissive-dependencies-only.md)의 "허용형 라이선스만" 원칙에 맞지 않는다. 그래서 다음 범위에서만 예외를 둔다.

- 대상: Linux 판에서 창을 띄우는 GTK 백엔드 부품(PyGObject, GTK, WebKitGTK와 이들이 끌어오는 시스템 라이브러리)
- 조건: 고치지 않고 그대로 쓴다. 실행할 때 불러오는 별도 라이브러리 파일로 두어 사용자가 갈아 끼울 수 있게 한다. 라이선스 원문과 소스 위치를 `THIRD_PARTY_NOTICES.txt`에 넣는다.
- 그 밖의 코드, 모델, 글꼴은 그대로 허용형만 쓴다. GPL과 AGPL은 Linux에서도 쓰지 않는다.

ADR-0003이 허용형만 고집한 이유 하나는 나중에 비공개·유료 배포로 바꿀 길을 남기는 것이었다. 앱은 무료로만 배포하기로 했고, LGPL은 위 조건을 지키면 우리 코드의 공개를 요구하지 않으므로 이 예외로 잃는 것은 없다.

## Considered Options

- **Flatpak(Flathub)**: GNOME 런타임에 GTK와 WebKitGTK가 들어 있어서 LGPL 부품을 우리가 싣지 않아도 된다. 하지만 앱이 격리된 상자 안에서 돈다. 사용자가 설치한 `claude` CLI를 부르려면 상자 밖 실행 권한(`flatpak-spawn --host`)이 필요해 [ADR-0002](./0002-standalone-app-drives-claude-code.md)의 구조와 맞지 않고, 앱 아이콘 바꾸기도 할 수 없다. 기각. 나중에 수요가 있으면 따로 검토한다.
- **Qt 백엔드**: PyQt는 GPL이라 쓸 수 없다. PySide6는 LGPL이라 예외가 필요한 것은 같은데 훨씬 무겁다. 기각.
- **Linux 미지원**: 기각.

## Consequences

- 운영체제별로 갈리는 곳에 Linux 경로를 더한다.
  - 파일 관리자에서 보기(`server.py`): `xdg-open`으로 폴더를 연다.
  - 업데이트(`updates.py`): 새 AppImage를 받아 체크섬을 확인하고 바꿔 끼운다.
  - 잠자기 막기(`power.py`), 모델·데이터 위치(`assets.py`), 기본 글꼴(`typesetting.py`)
  - Claude Code 설치(`connect.py`): macOS와 같은 공식 설치 스크립트를 쓴다.
- API 키는 Secret Service(GNOME 키링, KWallet)에 둔다. `keyring`이 이미 지원한다. Secret Service가 없는 환경이면 API 키 저장을 막고 안내한다.
- 앱 아이콘은 `~/.local/share/applications`의 `.desktop` 파일과 아이콘 폴더에 써서 바꾼다. 꺼져 있어도 유지된다.
- 처리 장치는 CPU다. GPU 가속은 v1 범위가 아니다.
- CI에 Linux 빌드와 `--self-test-ui`(가상 화면 Xvfb)를 더한다.
- 코드 서명은 없다. 릴리스의 `SHA256SUMS.txt`로 확인한다.
