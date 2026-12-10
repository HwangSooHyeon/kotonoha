# Linux도 배포하고, Linux의 창 띄우기 부품에만 LGPL을 허용한다

macOS와 Windows에 더해 Linux용으로도 배포한다. 오픈소스 앱이면 Linux 판이 있어야 한다는 판단이다(2026-12-06 결정). 배포 형태는 **AppImage**(x86_64)다. 다른 두 운영체제처럼 PyInstaller로 묶고, GitHub Releases에 올린다.

Linux에서는 pywebview가 운영체제의 웹뷰를 쓰려면 GTK 연결 부품(PyGObject, GTK, WebKitGTK) 또는 Qt를 함께 실어야 한다. macOS(WKWebView)와 Windows(WebView2)에서는 운영체제에 들어 있어서 우리가 싣지 않던 부분이다. 이 부품들은 LGPL(WebKitGTK는 LGPL과 BSD 혼합)이라 [ADR-0003](./0003-apache-2-permissive-dependencies-only.md)의 "허용형 라이선스만" 원칙에 맞지 않는다. 그래서 다음 범위에서만 예외를 둔다.

- 대상: Linux 판에서 창을 띄우는 GTK 백엔드 부품(PyGObject, GTK, WebKitGTK와 이들이 끌어오는 시스템 라이브러리)
- 조건: 고치지 않고 그대로 쓴다. 실행할 때 불러오는 별도 라이브러리 파일로 두어 사용자가 갈아 끼울 수 있게 한다. 라이선스 원문을 `THIRD_PARTY_NOTICES.txt`에 넣고, 실은 버전의 소스를 릴리스에 함께 올리거나 소스 제공 서면 약속을 넣는다(LGPL 조건).
- 그 밖의 코드, 모델, 글꼴은 그대로 허용형만 쓴다. GPL과 AGPL은 Linux에서도 쓰지 않는다.

ADR-0003이 허용형만 고집한 이유 하나는 나중에 비공개·유료 배포로 바꿀 길을 남기는 것이었다. 앱은 무료로만 배포하기로 했고, LGPL은 위 조건을 지키면 우리 코드의 공개를 요구하지 않으므로 이 예외로 잃는 것은 없다.

## Considered Options

- **Flatpak(Flathub)**: GNOME 런타임에 GTK와 WebKitGTK가 들어 있어서 LGPL 부품을 우리가 싣지 않아도 된다. 하지만 앱이 격리된 상자 안에서 돈다. 사용자가 설치한 `claude` CLI를 부르려면 상자 밖 실행 권한(`flatpak-spawn --host`)이 필요해 [ADR-0002](./0002-standalone-app-drives-claude-code.md)의 구조와 맞지 않고, 밖으로 내보낸 실행 아이콘을 앱이 직접 고쳐 쓸 수 없다. 기각. 나중에 수요가 있으면 따로 검토한다.
- **Qt 백엔드**: PyQt는 GPL이라 쓸 수 없다. PySide6는 LGPL이라 예외가 필요한 것은 같은데 훨씬 무겁다. 기각.
- **Linux 미지원**: 기각.

## Consequences

- 이미 Linux 경로가 있는 곳: 폴더 열기(`server.py`, `xdg-open`), 데이터 위치(`assets.py`, `XDG_DATA_HOME`), Claude Code 설치(`connect.py`, 공식 설치 스크립트)
- 새로 더할 곳:
  - 업데이트(`updates.py`): Linux 파일 이름이 없다. 새 AppImage를 받아 체크섬을 확인하고 바꿔 끼운다.
  - 잠자기 막기(`power.py`): Linux에서는 아무것도 하지 않는다. `systemd-inhibit` 등으로 막는다.
  - 기본 글꼴(`typesetting.py`): Noto CJK 경로가 Debian 계열에만 맞다. 다른 배포판 경로도 찾게 한다.
  - 패키징: `packaging/kotonoha.spec`의 Linux 묶음과 AppImage 단계, Linux 릴리스 스크립트, `notices.py`의 GTK·WebKitGTK 고지
- API 키는 Secret Service(GNOME 키링, KWallet)에 둔다. `keyring`이 이미 지원한다. Secret Service가 없는 환경이면 API 키 저장을 막고 안내한다.
- 앱 아이콘은 `~/.local/share/applications`의 `.desktop` 파일과 아이콘 폴더에 써서 바꾼다. 꺼져 있어도 유지된다.
- 처리 장치는 CPU다. GPU 가속은 v1 범위가 아니다.
- CI에 Linux 빌드와 `--self-test-ui`(가상 화면 Xvfb)를 더한다.
- 코드 서명은 없다. 릴리스의 `SHA256SUMS.txt`로 확인한다.

## 개정 (2026-12-11): GTK·WebKitGTK는 시스템 것을 쓴다

처음 결정은 GTK·WebKitGTK까지 AppImage에 싣는 것이었다. 만들기 전에 알아보니 WebKitGTK는 화면을 그리는 보조 프로그램
(WebKitWebProcess 등)을 빌드 때 정해진 경로에서만 찾고, 이를 바꾸는 환경 변수는 개발용 빌드에서만 듣는다. 다른 앱은 라이브러리
파일 안의 경로 글자를 바꿔 끼워 피하는데, 그렇게 만든 AppImage가 Ubuntu 밖의 배포판(Arch 등)이나 Wayland에서 깨진다는
보고가 많다. 우리에게는 Linux 기기가 없어 그런 문제를 직접 찾을 수 없다. 그래서 바꿨다(사람이 결정).

- AppImage에는 Python·앱 코드와 창을 잇는 Python 부품(PyGObject, pycairo)만 싣는다. GTK 3·WebKitGTK 4.1·glib·cairo는 사용자
  시스템의 것을 쓴다. 보조 프로그램 경로 문제가 없고, 그래픽 드라이버·Wayland와도 시스템이 맞춘 그대로 쓴다.
- 시스템에 없을 수 있는 두 라이브러리만 함께 싣는다: libgirepository-1.0(LGPL, PyGObject가 쓴다), libffi(MIT).
- typelib(타입 정보)도 시스템 것을 쓴다. GTK·WebKit의 typelib는 싣지 않는다(Debian·Ubuntu는 `gir1.2-webkit2-4.1`을 따로 깐다).
  시스템에 없을 때를 위해 libgirepository와 같은 gobject-introspection 소스에서 만든 기본 typelib만 싣는다(GLib·GObject·Gio와
  xlib·cairo·freetype2 같은 바탕 타입 정보). Arch는 이것을 따로 나눈 패키지에 두어 없을 때가 있다(CI에서 확인).
- PyGObject·pycairo는 실행 파일 안이 아니라 `_internal/gi`·`_internal/cairo`에 .py 파일 그대로 둔다(바꿔 끼울 수 있게).
- WebKitGTK 4.1이 없으면 창 대신 배포판에 맞는 설치 명령을 알리고 끝낸다(`kotonoha/linux.py`). typelib만 보지 않고 실제
  라이브러리 함수를 한 번 불러 확인한다. 화면(DISPLAY·WAYLAND_DISPLAY)이 없으면 그것을 알린다.
- 빌드는 Ubuntu 22.04(glibc 2.35)에서 한다. PyGObject는 3.50까지만 쓸 수 있다(3.51부터 glib 2.80이 필요하다).
- 묶은 앱이 켜질 때 바꾼 `LD_LIBRARY_PATH`는 자식 프로그램에게 원래 값으로 돌려준다(WebKit 보조 프로그램, xdg-open, claude).
- LGPL 예외의 대상은 그대로 "창을 띄우는 부품"이다. 싣는 것은 PyGObject·pycairo와 gobject-introspection의
  libgirepository-1.0·기본 typelib이고, 소스는 릴리스마다 `Kotonoha-<버전>-linux-lgpl-sources.tar.gz`로 함께 올린다.
- AppImage 런타임(type2-runtime, MIT)은 AppImage 프로젝트가 Alpine에서 빌드한 것이다. 그 안에 libfuse 3.15.0(LGPL 2.1, 런타임
  빌드가 패치한다), squashfuse 0.5.2(BSD), zstd(BSD), zlib, musl(MIT), mimalloc(MIT)이 정적으로 들어 있다. 파일 맨 앞에 붙는
  별도 실행부이고 우리 코드와 연결되지 않는다. 런타임·libfuse·squashfuse 소스를 같은 묶음에 넣고, 각 라이선스 원문을 고지에
  싣는다(`packaging/linux/runtime-licenses.txt`). `--appimage-extract`로 런타임 없이 실행할 수 있음도 고지에 적는다.
- 검증: CI가 Ubuntu 24.04·Debian 12·Fedora·Arch·openSUSE 컨테이너에서 AppImage로 실제 창을 띄우고(Xvfb), WebKitGTK가 없는
  시스템(아무것도 없는 것, GTK만 있는 것)에서 설치 안내가, 화면이 없을 때 그 안내가 나오는지 본다. 실제 사용 문제는 Linux 사용자의 피드백(Issues)으로 받는다.
- 앞의 "새로 더할 곳" 가운데 업데이트(AppImage 바꿔 끼우기), 잠자기 막기(`systemd-inhibit`), 기본 글꼴 경로, 키체인이 없을 때의
  안내를 이 개정과 함께 넣었다. 앱 아이콘 바꾸기는 다른 운영체제에도 아직 없어 따로 한다.

