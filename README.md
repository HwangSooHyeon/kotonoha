# Kotonoha (言の葉)

만화·웹툰 번역 데스크톱 앱 (개발 중). zip이나 폴더를 넣으면 작품 전체를 먼저 분석해 등장인물과 호칭 관계를 잡은 뒤, 말풍선과 효과음을 번역해서 **원본 이미지의 글자 부분만** 고쳐 넣는다.

- 원문: 일본어, 한국어 / 번역: 한국어, 일본어, 영어
- 페이지 만화와 웹툰(세로 스크롤)
- 번역은 사용자 본인의 Claude Code 로그인(구독) 또는 API 키로 Claude를 호출한다. Claude Code는 Anthropic 제품이며, 이 앱은 Anthropic과 관계가 없다.
- 감지, 인식, 지우기, 식자는 PC 안에서 로컬 모델로 처리한다.

> 원작의 저작권은 권리자에게 있다. 권리를 가진 원고나 개인적인 감상 용도로만 쓰고, 저작권법 준수는 사용자 책임이다.

## 문서

- [제품 결정 요약](docs/product-decisions.md), [v1 개발 계획](docs/v1-plan.md), [용어집](GLOSSARY.md), [ADR](docs/adr/)
- 검증 기록: [0단계](docs/research/2026-11-29-phase0-results.md), [M1](docs/research/2026-11-30-m1-results.md), [M2](docs/research/2026-11-30-m2-results.md)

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
```

명령줄 번역 (페이지 만화 일→한, 화면 없음):

```sh
uv run kotonoha-cli assets fetch          # 모델·글꼴 받기 (약 670MB, 체크섬 확인)
uv run kotonoha-cli translate 원고.zip     # → 원본 옆 "원고 [ko].zip" + 보고서 JSON
uv run kotonoha-cli jobs                  # 작업 목록과 진행 상황
uv run kotonoha-cli run                   # 꺼졌던 작업, 한도로 멈춘 작업을 이어서
uv run kotonoha-cli pause|resume|cancel 번호
```

- Claude Code에 로그인되어 있어야 한다.
- 진행 상황은 Claude 호출이 하나 끝날 때마다 작품 저장소(앱 데이터 폴더의 `library`, `--library`로 바꿈)에 남는다. 중간에 꺼져도 같은 `translate`나 `run`을 다시 실행하면 이어서 한다.
- 사용 한도에 걸리면 풀리는 시각까지 기다렸다가 자동으로 이어서 한다(`--no-wait`면 기다리지 않고 끝냄).
- 결과는 [M1 결과](docs/research/2026-11-30-m1-results.md), [M2 결과](docs/research/2026-11-30-m2-results.md) 참고.

배포 빌드는 [packaging/README.md](packaging/README.md)를 본다.

## 라이선스

Apache-2.0. 함께 배포하는 모델과 글꼴은 각자의 허용형 라이선스(MIT, Apache-2.0, OFL)를 따른다.
