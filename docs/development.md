# 개발 문서

빌드, 테스트, 명령줄 번역과 앱의 자세한 동작을 정리합니다. 사용자용 안내는 [README](../README.md)에 있습니다.

## 빌드와 실행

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
- 진행 상황은 AI 호출이 하나 끝날 때마다 작품 저장소에 남습니다(앱 데이터 폴더의 `library`, `--library`로 바꿈).\
  중간에 꺼져도 같은 `translate`나 `run`을 다시 실행하면 이어서 합니다.
- 사용 한도에 걸리면 풀리는 시각까지 기다렸다가 자동으로 이어서 합니다.\
  회사가 시각을 알려 주지 않으면 30분 뒤에 다시 해 봅니다(`--no-wait`면 기다리지 않고 끝냄).
- 새 이야기는 앞부분(페이지 만화 10쪽(`--pilot`), 웹툰 첫 화)을 번역하고 멈춥니다. `approve`로 승인하면 나머지를 번역합니다.
- 결과는 [M1 결과](research/2026-11-30-m1-results.md), [M2 결과](research/2026-11-30-m2-results.md)를 참고하세요.

배포 빌드는 [packaging/README.md](../packaging/README.md)를 보세요.

## 앱의 자세한 동작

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

### 기능 상세

- **시험 번역**: 새 작품은 이야기마다 앞부분(페이지 만화 10쪽, 웹툰 첫 화)만 먼저 번역하고 멈춥니다.\
  결과 보기와 설정집 화면에서 확인한 뒤 「계속 번역」을 누르면 나머지를 번역합니다.
- **설정집**: 등장인물(얼굴과 근거 장면), 호칭과 말투, 용어, 번역 방침 메모를 보고 고칩니다.\
  적용하면 고친 항목이 들어간 대사만 다시 번역하고 그 페이지만 다시 그립니다.
- **형식과 언어**: 가져오기 미리보기에서 고릅니다.
  - 형식: 페이지 만화, 웹툰
  - 원문 언어: 일본어, 한국어
  - 번역 언어: 한국어, 영어, 일본어(여럿 가능). 여럿 골라도 작품 분석은 한 번만 합니다.
  - 웹툰은 화마다 조각을 이어 붙여 처리하고, 원래 조각으로 내보냅니다.
- **모델 조합**: 가져오기 미리보기에서 품질 우선, 균형, 절약, 직접 중에 고릅니다.\
  「조합 비교」를 누르면 글자가 많은 샘플 3쪽을 조합마다 번역해서 결과, 걸린 시간, 상대 사용량, 묶음 전체 예상치를 나란히 보여 줍니다.
- **편집**: 결과 보기에서 번역문(줄바꿈), 처리 방식, 화자, 글자 크기·글꼴·상자를 고칩니다.
  - 놓친 말풍선은 둘러 그려 넣고, 남은 글자는 마스크 붓으로 지웁니다.
  - 고친 영역만 다시 번역하고 그 페이지만 다시 그립니다.
- **내보내기**: 작업의 내보내기 단추에서 고릅니다.
  - 내보낼 파일 형식: 원본과 같게, 폴더, zip, CBZ, PDF
  - 이미지 포맷: 원본과 같게, PNG, JPEG, WebP
  - 품질, 처리 범위(바뀐 페이지만·전체), 위치
  - 작품마다 기억하고, 끝난 작업이면 바로 다시 내보냅니다. CBZ는 ComicInfo.xml의 언어를 번역 언어로 바꿉니다.

### 속도와 사용량

Apple Silicon(CPU), Claude 균형 조합 기준입니다.

- 페이지당 약 20\~30초: 감지·인식 약 2초, 지우기 6\~14초(LaMa), Claude 번역 호출 약 10초
- 200쪽 한 권이면 1\~1.5시간쯤 걸립니다.
- 사용량은 Claude API 환산으로 쪽당 균형 약 $0.05, 절약 약 $0.02입니다([M7 결과](research/2026-11-30-m7-results.md)).
- 구독이면 사용 한도에서 빠지고, 한도에 걸리면 풀릴 때 이어서 합니다.

## 설계 기록

- [제품 결정 요약](product-decisions.md), [v1 개발 계획](v1-plan.md), [용어집](../GLOSSARY.md), [ADR](adr/)
- 검증 기록: [0단계](research/2026-11-29-phase0-results.md), [M1](research/2026-11-30-m1-results.md), [M2](research/2026-11-30-m2-results.md), [M3](research/2026-11-30-m3-results.md), [M4](research/2026-11-30-m4-results.md), [M5](research/2026-11-30-m5-results.md), [M6](research/2026-11-30-m6-results.md), [M7](research/2026-11-30-m7-results.md), [M8](research/2026-12-01-m8-results.md)

