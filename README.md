<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme-ko-dark.webp">
  <img alt="Kotonoha: 일본어 만화 페이지의 말풍선이 한국어로 바뀌는 모습" src="docs/images/readme-ko-light.webp">
</picture>

# Kotonoha (言の葉)

**한국어** · [English](README.en.md) · [日本語](README.ja.md)

만화·웹툰 번역 데스크톱 앱입니다 (v1 릴리스 후보).

zip이나 폴더를 넣으면 작품 전체를 먼저 분석해 등장인물과 호칭 관계를 잡습니다.
그다음 말풍선과 효과음을 번역해서 **원본 이미지의 글자 부분만** 고쳐 넣습니다.

- 원문: 일본어, 한국어 / 번역: 한국어, 일본어, 영어
- 페이지 만화와 웹툰(세로 스크롤)
- 번역은 사용자 본인의 계정으로 AI를 호출합니다. 회사마다 따로 연결하고, 작품 분석과 번역에 서로 다른 회사의 모델을 고를 수도 있습니다.
  - Claude: Claude Code 로그인(구독) 또는 Anthropic API 키
  - GPT: ChatGPT 로그인(Plus, Pro 등 유료 요금제) 또는 OpenAI API 키
  - Claude Code는 Anthropic, ChatGPT는 OpenAI의 제품입니다. 이 앱은 두 회사와 관계가 없습니다.
- 감지, 인식, 지우기, 식자는 PC 안에서 로컬 모델로 처리합니다.
- 화면 언어: 한국어, 영어, 일본어 (처음에는 운영체제 언어)

## 왜 만드는가

일본 서점에 가 보면 좋은 작품이 많은데, 그중 많은 작품이 한국에 정식으로 들어오지 않습니다.
공식 번역이 없으니 누군가 자발적으로 번역해 주기 전에는 읽을 방법이 없습니다.
이건 모든 나라가 가지고 있는 공통의 문제입니다.

Kotonoha는 누구나 외국 작품을 쉽게 읽을 수 있게 하는 것이 목표입니다.
창작자는 외국 독자에게 작품을 선보이기 쉬워지고, 독자는 이미 구매한 원서를 볼 수 있으며, 이는 시장의 확장으로 이어질 것입니다.
창작자와 독자가 함께 이득을 보는 방향이 되었으면 하는 바람에 구상 및 개발하였습니다.

따라서 Kotonoha는 정식으로 구매한 원서를 번역할 수 있도록 돕는 도구이며, 불법 번역을 조장하지 않습니다.

## 저작권과 전송하는 데이터

### 저작권

Kotonoha는 가지고 있는 만화를 직접 읽기 위해 번역하는 앱입니다.
결과물을 저작권자의 허락 없이 공유하거나 올리면 저작권 침해가 될 수 있습니다.
무엇을 번역하고 어떻게 쓰는지에 대한 책임은 사용자에게 있습니다.

### 전송하는 데이터

- 번역할 때 다음을 선택한 모델의 회사로 전송합니다(Claude는 Anthropic, GPT는 OpenAI).
  - 줄인 페이지 이미지
  - 인식한 글자
  - 작품 제목과 작가 이름(파일 이름이나 ComicInfo.xml에서 읽은 것. 가져올 때 고칠 수 있습니다)
  - 설정집 내용(인물, 호칭, 용어, 번역 방침. 직접 고친 것 포함)
  - 지금까지의 번역(직접 고친 것 포함). 말투와 흐름을 맞추고, 다시 번역할 때 고칠 곳을 찾는 데 씁니다
- 앱은 그 밖에 아무것도 수집하지 않고, 오류 기록도 PC에만 남깁니다.
- 보낸 데이터를 모델 학습에 쓸지는 각 계정의 설정을 따릅니다.
  - Claude: [Claude 개인정보 설정](https://claude.ai/settings/data-privacy-controls)
  - ChatGPT: [ChatGPT 데이터 설정](https://chatgpt.com/#settings/DataControls)
  - API 키: 그 API 조직의 설정
- 회사별 처리방침: [Anthropic 개인정보 센터](https://privacy.claude.com/), [OpenAI 개인정보 처리방침](https://openai.com/policies/privacy-policy/)

### 로그인과 키

- 앱은 비밀번호를 받지 않습니다. 로그인은 각 회사의 브라우저 화면에서 합니다.
- API 키와 ChatGPT 로그인 토큰은 운영체제의 안전한 저장소(macOS 키체인, Windows 자격 증명 관리자, Linux는 GNOME 키링 같은 Secret Service 키체인)에만 저장합니다.
- ChatGPT 로그인 때 OpenAI에 이 PC를 가리키는 무작위 값(`ext_agent_host_id`)을 함께 전송합니다.
  처음 로그인할 때 한 번 만들어 계속 같은 값을 쓰고, 이메일이나 계정 정보로 만들지 않습니다.
- ChatGPT 「연결 끊기」는 OpenAI에 토큰 폐기를 요청하고 PC에 저장한 토큰을 지웁니다.
  폐기를 확인받지 못하면 앱이 알려 드리니, ChatGPT 설정에서 직접 지워 주세요.

### 그 밖의 네트워크

- 모델·글꼴을 처음 받을 때 (고정한 버전, 체크섬 확인)
- 켤 때 새 버전 확인 (GitHub, 설정에서 끌 수 있음)
- Claude Code 설치 (동의한 때만)
- 연결한 계정에서 쓸 수 있는 GPT 모델 목록 받기

## 설치

[Releases](https://github.com/HwangSooHyeon/kotonoha/releases)에서 받습니다.

| | 파일 | 요구 사항 |
|---|---|---|
| macOS | `Kotonoha-<버전>-macos-arm64.dmg` (서명·공증) | Apple Silicon, macOS 12 이상 |
| Windows | `…-windows-x64-setup.exe` (설치, 관리자 권한 없음) 또는 `…-portable.zip` | Windows 10·11 64비트, WebView2(Windows 11은 기본 포함) |
| Linux | `…-linux-x86_64.AppImage` | x86_64, glibc 2.35 이상(Ubuntu 22.04 이후 등), WebKitGTK 4.1 |

- **공통**: 메모리 8GB 이상, 디스크 약 1GB. GPU는 필요 없습니다(CPU로 동작).
  - 디스크: 모델·글꼴 약 820MB, 작품 한 권의 번역 기록 20~50MB
- **Windows**: 아직 코드 서명이 없습니다(SignPath Foundation 신청 예정). SmartScreen 경고가 뜨면 "추가 정보 → 실행"을 누릅니다.
- **Linux**: 받은 파일에 실행 권한을 주고(`chmod +x`) 엽니다.
  - 창은 시스템의 WebKitGTK 4.1로 띄웁니다. 없으면 앱이 배포판에 맞는 설치 명령을 알려 드립니다.
    - Ubuntu·Debian: `sudo apt install libwebkit2gtk-4.1-0 gir1.2-webkit2-4.1`
    - Fedora: `sudo dnf install webkit2gtk4.1`
    - Arch: `sudo pacman -S webkit2gtk-4.1`
    - openSUSE: `sudo zypper install libwebkit2gtk-4_1-0 typelib-1_0-WebKit2-4_1`
  - API 키·ChatGPT 로그인을 저장하려면 Secret Service를 지원하는 키체인이 있어야 합니다.
    - GNOME 키링이 대표적입니다. KDE는 KWallet의 Secret Service를 켜야 합니다.
  - 코드 서명이 없습니다. `SHA256SUMS.txt`로 확인합니다.
  - Linux 기기로 직접 확인하지 못했습니다(CI에서 Ubuntu·Debian·Fedora·Arch·openSUSE로 창이 뜨는지만 확인합니다).
    문제가 있으면 [Issues](https://github.com/HwangSooHyeon/kotonoha/issues)로 알려 주세요.
- **업데이트**: 켤 때 새 버전을 알려 드립니다. 누르면 설치 파일을 받아(체크섬 확인) 엽니다.
  - 번역 중이면 끝난 뒤에 설치합니다.
  - 포터블 판은 릴리스 페이지를 엽니다.
  - Linux는 지금 쓰는 AppImage 파일을 새것으로 바꾸고 다시 켭니다. 파일이 있는 폴더에 쓸 수 없으면 릴리스 페이지를 엽니다.

### 속도와 사용량

Apple Silicon(CPU), Claude 균형 조합 기준입니다.

- 페이지당 약 20~30초: 감지·인식 약 2초, 지우기 6~14초(LaMa), Claude 번역 호출 약 10초
- 200쪽 한 권이면 1~1.5시간쯤 걸립니다.
- 사용량은 Claude API 환산으로 쪽당 균형 약 $0.05, 절약 약 $0.02입니다([M7 결과](docs/research/2026-11-30-m7-results.md)).
- 구독이면 사용 한도에서 빠지고, 한도에 걸리면 풀릴 때 이어서 합니다.

## 사용법

### 처음 실행

시작하기 화면에서 터미널 없이 차례대로 준비합니다. 화면 언어는 맨 위에서 고릅니다.

1. **모델·글꼴 받기**: 공통 약 500MB와 고른 원문·번역 언어만 받습니다. 나머지 언어는 처음 번역할 때 받습니다.
2. **AI 연결**: 하나만 연결해도 됩니다.
   - Claude: Claude Code 로그인 또는 API 키. Claude Code가 없으면 동의를 받고 공식 설치 프로그램으로 설치한 뒤 브라우저로 로그인합니다.
   - GPT: 브라우저로 ChatGPT 로그인 또는 API 키
3. **전송하는 데이터와 저작권 안내**
4. **기본 모델 조합**: 연결한 회사의 조합 중에서 요금제를 보고 추천합니다.

모델 받기, AI 연결, 안내 확인을 마쳐야 서재로 넘어갑니다.

나중에는 도구 막대의 설정(톱니바퀴)에서 바꿀 수 있습니다: 화면 언어, 배경, 투명도 줄이기, 업데이트, 연결, 기본 조합,
모델과 글꼴(받기·확인·지우기), 보관한 설정집, 정보(제3자 고지).

### 화면 흐름

1. **서재**: 작품 목록
2. **가져오기 미리보기**: 작품별로 묶고 권수 순서로 늘어놓습니다. 고칠 수 있습니다.
3. **작업 진행**
4. **결과 보기**: 원문과 번역을 나란히 또는 겹쳐 보고, 검토가 필요한 곳을 표시합니다.

작품 저장소는 명령줄과 같은 곳을 씁니다.

### 주요 기능

- **시험 번역**: 새 작품은 이야기마다 앞부분(페이지 만화 10쪽, 웹툰 첫 화)만 먼저 번역하고 멈춥니다.
  결과 보기와 설정집 화면에서 확인한 뒤 「계속 번역」을 누르면 나머지를 번역합니다.
- **설정집**: 등장인물(얼굴과 근거 장면), 호칭과 말투, 용어, 번역 방침 메모를 보고 고칩니다.
  적용하면 고친 항목이 들어간 대사만 다시 번역하고 그 페이지만 다시 그립니다.
- **형식과 언어**: 가져오기 미리보기에서 고릅니다.
  - 형식: 페이지 만화, 웹툰
  - 원문 언어: 일본어, 한국어
  - 번역 언어: 한국어, 영어, 일본어(여럿 가능). 여럿 골라도 작품 분석은 한 번만 합니다.
  - 웹툰은 화마다 조각을 이어 붙여 처리하고, 원래 조각으로 내보냅니다.
- **모델 조합**: 가져오기 미리보기에서 품질 우선, 균형, 절약, 직접 중에 고릅니다.
  「조합 비교」를 누르면 글자가 많은 샘플 3쪽을 조합마다 번역해서 결과, 걸린 시간, 상대 사용량, 묶음 전체 예상치를 나란히 보여 줍니다.
- **편집**: 결과 보기에서 번역문(줄바꿈), 처리 방식, 화자, 글자 크기·글꼴·상자를 고칩니다.
  - 놓친 말풍선은 둘러 그려 넣고, 남은 글자는 마스크 붓으로 지웁니다.
  - 고친 영역만 다시 번역하고 그 페이지만 다시 그립니다.
- **내보내기**: 작업의 내보내기 단추에서 고릅니다.
  - 내보낼 파일 형식: 원본과 같게, 폴더, zip, CBZ, PDF
  - 이미지 포맷: 원본과 같게, PNG, JPEG, WebP
  - 품질, 처리 범위(바뀐 페이지만·전체), 위치
  - 작품마다 기억하고, 끝난 작업이면 바로 다시 내보냅니다. CBZ는 ComicInfo.xml의 언어를 번역 언어로 바꿉니다.

## 문서

- [제품 결정 요약](docs/product-decisions.md), [v1 개발 계획](docs/v1-plan.md), [용어집](GLOSSARY.md), [ADR](docs/adr/)
- 검증 기록: [0단계](docs/research/2026-11-29-phase0-results.md), [M1](docs/research/2026-11-30-m1-results.md), [M2](docs/research/2026-11-30-m2-results.md), [M3](docs/research/2026-11-30-m3-results.md), [M4](docs/research/2026-11-30-m4-results.md), [M5](docs/research/2026-11-30-m5-results.md), [M6](docs/research/2026-11-30-m6-results.md), [M7](docs/research/2026-11-30-m7-results.md), [M8](docs/research/2026-12-01-m8-results.md)

## 개발

필요한 것: [uv](https://docs.astral.sh/uv/)(Python 3.13은 uv가 알아서 받습니다), Node 22 이상

```sh
uv sync                      # 엔진 의존성
npm --prefix ui install      # 화면 의존성

# 개발 모드: 터미널 두 개
npm --prefix ui run dev      # 화면 (Vite, http://localhost:5173)
uv run kotonoha --dev        # 엔진(8765) + 앱 창

uv run pytest                # 테스트
uv run kotonoha --self-test  # 창 없이 엔진만 확인
uv run kotonoha --self-test-ui  # 창을 띄워 화면까지 확인하고 닫음
uv run kotonoha --self-test-drop 원고.zip  # 창에 놓은 것처럼 해서 가져오기 미리보기가 뜨는지 확인
```

앱 (페이지 만화 일→한):

```sh
npm --prefix ui run build && uv run kotonoha          # 처음 실행하면 시작하기 화면, 그다음 창에 zip·CBZ·폴더를 끌어다 놓으면 가져오기 미리보기
uv run kotonoha 원고.zip                               # 열면서 바로 가져오기 미리보기
packaging/macos/dev.sh                                 # macOS: 배포 앱과 같은 창 모양(macOS 26의 큰 신호등)으로 띄움. 인자는 kotonoha와 같음
```

### 명령줄 번역 (화면 없음)

```sh
uv run kotonoha-cli assets fetch          # 모델·글꼴 받기 (약 820MB, 체크섬 확인)
uv run kotonoha-cli translate 원고.zip     # → 원본 옆 "원고 [ko].zip" + 보고서 JSON (--pilot 0: 시험 번역 없이)
uv run kotonoha-cli translate 웹툰폴더 --source ko --target ja   # 한→일 웹툰 (--format auto|paged|webtoon, --target ko|ja|en)
uv run kotonoha-cli jobs                  # 작업 목록과 진행 상황
uv run kotonoha-cli run                   # 꺼졌던 작업, 한도로 멈춘 작업을 이어서
uv run kotonoha-cli pause|resume|cancel 번호
uv run kotonoha-cli approve 번호           # 시험 번역을 승인하고 나머지를 대기열로
uv run kotonoha-cli bible 작품번호          # 설정집 (JSON)
```

- 앱에서 연결한 계정을 그대로 씁니다: Claude Code 로그인, ChatGPT 로그인, 또는 저장한 API 키.
- 진행 상황은 AI 호출이 하나 끝날 때마다 작품 저장소에 남습니다(앱 데이터 폴더의 `library`, `--library`로 바꿈).
  중간에 꺼져도 같은 `translate`나 `run`을 다시 실행하면 이어서 합니다.
- 사용 한도에 걸리면 풀리는 시각까지 기다렸다가 자동으로 이어서 합니다.
  회사가 시각을 알려 주지 않으면 30분 뒤에 다시 해 봅니다(`--no-wait`면 기다리지 않고 끝냄).
- 새 이야기는 앞부분(페이지 만화 10쪽(`--pilot`), 웹툰 첫 화)을 번역하고 멈춥니다. `approve`로 승인하면 나머지를 번역합니다.
- 결과는 [M1 결과](docs/research/2026-11-30-m1-results.md), [M2 결과](docs/research/2026-11-30-m2-results.md)를 참고하세요.

배포 빌드는 [packaging/README.md](packaging/README.md)를 보세요.

## 라이선스

Apache-2.0입니다.

- 받아 쓰는 모델과 글꼴은 각자의 허용형 라이선스(MIT, Apache-2.0, OFL)를 따릅니다.
- 배포본에는 함께 묶은 패키지의 라이선스 원문을 모은 `THIRD_PARTY_NOTICES.txt`가 들어 있고, 앱의 설정 → 정보에서도 볼 수 있습니다
  (`packaging/notices.py`).
