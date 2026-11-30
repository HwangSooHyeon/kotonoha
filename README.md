# Kotonoha (言の葉)

만화·웹툰 번역 데스크톱 앱 (개발 중). zip이나 폴더를 넣으면 작품 전체를 먼저 분석해 등장인물과 호칭 관계를 잡은 뒤, 말풍선과 효과음을 번역해서 **원본 이미지의 글자 부분만** 고쳐 넣는다.

- 원문: 일본어, 한국어 / 번역: 한국어, 일본어, 영어
- 페이지 만화와 웹툰(세로 스크롤)
- 번역은 사용자 본인의 Claude Code 로그인(구독) 또는 API 키로 Claude를 호출한다. Claude Code는 Anthropic 제품이며, 이 앱은 Anthropic과 관계가 없다.
- 감지, 인식, 지우기, 식자는 PC 안에서 로컬 모델로 처리한다.

> 원작의 저작권은 권리자에게 있다. 권리를 가진 원고나 개인적인 감상 용도로만 쓰고, 저작권법 준수는 사용자 책임이다.

## 문서

- [제품 결정 요약](docs/product-decisions.md), [v1 개발 계획](docs/v1-plan.md), [용어집](GLOSSARY.md), [ADR](docs/adr/)
- 검증 기록: [0단계](docs/research/2026-11-29-phase0-results.md), [M1](docs/research/2026-11-30-m1-results.md), [M2](docs/research/2026-11-30-m2-results.md), [M3](docs/research/2026-11-30-m3-results.md), [M4](docs/research/2026-11-30-m4-results.md), [M5](docs/research/2026-11-30-m5-results.md), [M6](docs/research/2026-11-30-m6-results.md), [M7](docs/research/2026-11-30-m7-results.md)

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
```

처음 실행하면 시작하기 화면에서 터미널 없이 준비한다: 모델·글꼴 받기(약 700MB) → Claude 연결(Claude Code가 없으면 동의를 받고 공식 설치 프로그램으로 설치하고 브라우저로 로그인, 또는 API 키) → 보내는 데이터 안내 → 기본 모델 조합(요금제를 보고 추천). 나중에는 도구 막대의 연결 단추로 연다.

서재(작품 목록) → 가져오기 미리보기(작품별·권수 순서, 고칠 수 있음) → 작업 진행 → 결과 보기(원문과 번역 나란히·겹쳐 보기, 검토 필요 표시)로 이어진다. 작품 저장소는 명령줄과 같은 곳을 쓴다.

- 새 작품은 이야기마다 앞 10쪽만 먼저 번역하고 멈춘다(시험 번역). 결과 보기와 설정집 화면에서 확인한 뒤 계속 번역을 누르면 나머지를 번역한다.
- 설정집 화면에서는 등장인물(얼굴과 근거 장면), 호칭과 말투, 용어, 번역 방침 메모를 보고 고친다. 적용하면 고친 항목이 들어간 대사만 다시 번역하고 그 페이지만 다시 그린다.
- 가져오기 미리보기에서 형식(페이지 만화 | 웹툰), 원문 언어(일본어 | 한국어), 번역 언어(한국어·영어·일본어, 여럿 가능)를 고른다. 번역 언어를 여럿 골라도 작품 분석은 한 번만 한다. 웹툰은 화마다 조각을 이어 붙여 처리하고 원래 조각으로 내보낸다.
- 가져오기 미리보기에서 모델 조합(품질 우선, 균형, 절약, 직접)을 고른다. 조합 비교를 누르면 글자가 많은 샘플 3쪽을 조합마다 번역해서 결과, 걸린 시간, 상대 사용량, 묶음 전체 예상치를 나란히 보여 준다.
- 결과 보기의 편집에서 번역문(줄바꿈), 처리 방식, 화자, 글자 크기·글꼴·상자를 고친다. 놓친 말풍선은 둘러 그려 넣고, 남은 글자는 마스크 붓으로 지운다. 고친 영역만 다시 번역하고 그 페이지만 다시 그린다.

명령줄 번역 (화면 없음):

```sh
uv run kotonoha-cli assets fetch          # 모델·글꼴 받기 (약 700MB, 체크섬 확인)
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

Apache-2.0. 함께 배포하는 모델과 글꼴은 각자의 허용형 라이선스(MIT, Apache-2.0, OFL)를 따른다.
