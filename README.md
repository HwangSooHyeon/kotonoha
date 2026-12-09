# Kotonoha (言の葉)

만화·웹툰 번역 데스크톱 앱 (v1 릴리스 후보). zip이나 폴더를 넣으면 작품 전체를 먼저 분석해 등장인물과 호칭 관계를 잡은 뒤, 말풍선과 효과음을 번역해서 **원본 이미지의 글자 부분만** 고쳐 넣는다.

- 원문: 일본어, 한국어 / 번역: 한국어, 일본어, 영어
- 페이지 만화와 웹툰(세로 스크롤)
- 번역은 사용자 본인의 Claude Code 로그인(구독) 또는 API 키로 Claude를 호출한다. Claude Code는 Anthropic 제품이며, 이 앱은 Anthropic과 관계가 없다.
- 감지, 인식, 지우기, 식자는 PC 안에서 로컬 모델로 처리한다.
- 화면 언어: 한국어, 영어, 일본어 (처음에는 운영체제 언어)

## 왜 만드는가

일본 서점에 가 보면 좋은 작품이 많은데, 그중 많은 작품이 한국에 정식으로 들어오지 않는다. 공식 번역이 없으니 누군가 자발적으로
번역해 주기 전에는 읽을 길이 없다. 다른 나라 독자가 한국 작품을 볼 때도 마찬가지다.

Kotonoha는 누구나 외국 작품을 쉽게 읽을 수 있게 하는 것이 목표다. 창작자는 외국 독자에게 작품을 선보이기 쉬워지고, 독자는 더 많은
창작자의 작품을 찾아서 살 수 있다. 창작자와 독자가 함께 이득을 보는 쪽을 바란다. 그래서 Kotonoha는 산 작품을 직접 번역해 읽는
도구이고, 번역본을 퍼뜨리는 도구가 아니다.

## 저작권과 보내는 데이터

- **저작권**: Kotonoha는 가지고 있는 만화를 직접 읽으려고 번역하는 도구다. 번역한 결과물을 저작권자의 허락 없이 공유하거나 올리면
  저작권 침해가 될 수 있다. 무엇을 번역하고 어떻게 쓰는지에 대한 책임은 사용하는 사람에게 있다.
- **보내는 데이터**: 번역할 때 줄인 페이지 이미지와 인식한 글자가 Anthropic으로 간다. 앱은 그 밖에 아무것도 수집하지 않고, 오류 기록도
  PC에만 남긴다. 학습 사용 여부는 [Claude 개인정보 설정](https://claude.ai/settings/data-privacy-controls)이나 API 조직 설정을 따른다.
- **그 밖의 네트워크**: 모델·글꼴을 처음 받을 때(고정한 버전, 체크섬 확인), 켤 때 새 버전 확인(GitHub, 설정에서 끌 수 있음),
  Claude Code 설치(동의한 때만).

## 설치

[Releases](https://github.com/HwangSooHyeon/kotonoha/releases)에서 받는다.

| | 파일 | 요구 사항 |
|---|---|---|
| macOS | `Kotonoha-<버전>-macos-arm64.dmg` (서명·공증) | Apple Silicon, macOS 12 이상 |
| Windows | `…-windows-x64-setup.exe` (설치, 관리자 권한 없음) 또는 `…-portable.zip` | Windows 10·11 64비트, WebView2(Windows 11은 기본 포함) |

- 공통: 메모리 8GB 이상, 디스크 약 1GB(모델·글꼴 약 820MB, 작품 한 권의 번역 기록 20~50MB). GPU는 필요 없다(CPU로 동작).
- Windows 판은 아직 코드 서명이 없다(SignPath Foundation 신청 예정). SmartScreen 경고가 뜨면 "추가 정보 → 실행"을 누른다.
- 업데이트: 켤 때 새 버전을 알리고, 누르면 설치 파일을 받아(체크섬 확인) 연다. 번역 중이면 끝난 뒤에 설치한다. 포터블 판은 릴리스 페이지를 연다.

예상 속도 (Apple Silicon, CPU, 균형 조합): 페이지당 약 20~30초. 감지·인식 약 2초, 지우기 6~14초(LaMa), Claude 번역 호출 약 10초다.
200쪽 한 권이면 1~1.5시간쯤 걸린다. 사용량은 API 환산으로 균형 쪽당 약 $0.05, 절약 약 $0.02이다
([M7 결과](docs/research/2026-11-30-m7-results.md)). 구독이면 사용 한도에서 빠지고, 한도에 걸리면 풀릴 때 이어서 한다.

## 문서

- [제품 결정 요약](docs/product-decisions.md), [v1 개발 계획](docs/v1-plan.md), [용어집](GLOSSARY.md), [ADR](docs/adr/)
- 검증 기록: [0단계](docs/research/2026-11-29-phase0-results.md), [M1](docs/research/2026-11-30-m1-results.md), [M2](docs/research/2026-11-30-m2-results.md), [M3](docs/research/2026-11-30-m3-results.md), [M4](docs/research/2026-11-30-m4-results.md), [M5](docs/research/2026-11-30-m5-results.md), [M6](docs/research/2026-11-30-m6-results.md), [M7](docs/research/2026-11-30-m7-results.md), [M8](docs/research/2026-12-01-m8-results.md)

## 개발

필요한 것: [uv](https://docs.astral.sh/uv/)(Python 3.13은 uv가 알아서 받는다), Node 22 이상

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
packaging/macos/dev.sh                                 # macOS: 배포 앱과 같은 창 모양(macOS 26의 큰 신호등)으로 띄운다. 인자는 kotonoha와 같다
```

처음 실행하면 시작하기 화면에서 터미널 없이 준비한다: 화면 언어 → 모델·글꼴 받기(공통 약 500MB + 고른 원문·번역 언어만. 나머지 언어는 처음 번역할 때 받는다) → Claude 연결(Claude Code가 없으면 동의를 받고 공식 설치 프로그램으로 설치하고 브라우저로 로그인, 또는 API 키) → 보내는 데이터와 저작권 안내 → 기본 모델 조합(요금제를 보고 추천). 나중에는 도구 막대의 설정(톱니바퀴)에서 화면 언어, 투명도 줄이기, 업데이트, 연결, 기본 조합, 모델과 글꼴(받기·확인·지우기), 정보(제3자 고지)를 바꾼다.

서재(작품 목록) → 가져오기 미리보기(작품별·권수 순서, 고칠 수 있음) → 작업 진행 → 결과 보기(원문과 번역 나란히·겹쳐 보기, 검토 필요 표시)로 이어진다. 작품 저장소는 명령줄과 같은 곳을 쓴다.

- 새 작품은 이야기마다 앞 10쪽만 먼저 번역하고 멈춘다(시험 번역). 결과 보기와 설정집 화면에서 확인한 뒤 계속 번역을 누르면 나머지를 번역한다.
- 설정집 화면에서는 등장인물(얼굴과 근거 장면), 호칭과 말투, 용어, 번역 방침 메모를 보고 고친다. 적용하면 고친 항목이 들어간 대사만 다시 번역하고 그 페이지만 다시 그린다.
- 가져오기 미리보기에서 형식(페이지 만화 | 웹툰), 원문 언어(일본어 | 한국어), 번역 언어(한국어·영어·일본어, 여럿 가능)를 고른다. 번역 언어를 여럿 골라도 작품 분석은 한 번만 한다. 웹툰은 화마다 조각을 이어 붙여 처리하고 원래 조각으로 내보낸다.
- 가져오기 미리보기에서 모델 조합(품질 우선, 균형, 절약, 직접)을 고른다. 조합 비교를 누르면 글자가 많은 샘플 3쪽을 조합마다 번역해서 결과, 걸린 시간, 상대 사용량, 묶음 전체 예상치를 나란히 보여 준다.
- 결과 보기의 편집에서 번역문(줄바꿈), 처리 방식, 화자, 글자 크기·글꼴·상자를 고친다. 놓친 말풍선은 둘러 그려 넣고, 남은 글자는 마스크 붓으로 지운다. 고친 영역만 다시 번역하고 그 페이지만 다시 그린다.
- 작업의 내보내기 단추에서 묶음 형태(원본과 같게·폴더·zip·CBZ·PDF), 이미지 포맷(원본과 같게·PNG·JPEG·WebP), 품질, 처리 범위(바뀐 페이지만·전체), 위치를 고른다. 작품마다 기억하고, 끝난 작업이면 바로 다시 내보낸다. CBZ는 ComicInfo.xml의 언어를 번역 언어로 바꾼다.

명령줄 번역 (화면 없음):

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

- 앱에서 고른 연결을 따른다: Claude Code 로그인, 또는 키체인에 저장한 API 키.
- 진행 상황은 Claude 호출이 하나 끝날 때마다 작품 저장소(앱 데이터 폴더의 `library`, `--library`로 바꿈)에 남는다. 중간에 꺼져도 같은 `translate`나 `run`을 다시 실행하면 이어서 한다.
- 사용 한도에 걸리면 풀리는 시각까지 기다렸다가 자동으로 이어서 한다(`--no-wait`면 기다리지 않고 끝냄).
- 새 이야기는 앞 10쪽(`--pilot`)을 번역하고 멈춘다. `approve`로 승인하면 나머지를 번역한다.
- 결과는 [M1 결과](docs/research/2026-11-30-m1-results.md), [M2 결과](docs/research/2026-11-30-m2-results.md) 참고.

배포 빌드는 [packaging/README.md](packaging/README.md)를 본다.

## 라이선스

Apache-2.0. 받아 쓰는 모델과 글꼴은 각자의 허용형 라이선스(MIT, Apache-2.0, OFL)를 따른다. 배포본에는 함께 묶은 패키지의
라이선스 원문을 모은 `THIRD_PARTY_NOTICES.txt`가 들어 있고, 앱의 설정 → 정보에서 볼 수 있다(`packaging/notices.py`).
