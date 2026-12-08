# 여러 AI 제공자를 지원하고, 제공자마다 구독 CLI 로그인 또는 API 키로 연결한다

Claude 하나만 쓰던 구조를 넓혀 Claude, GPT, Grok, Gemini를 AI 제공자로 지원한다. 연결 방식은 두 가지이며, 제공자마다 쓸 수 있는 것을 쓴다.

- **구독 로그인**: 해당 회사의 수정하지 않은 공식 CLI를 하위 프로세스로 호출해서, 사용자 본인의 구독으로 쓰게 한다(Claude는 [ADR-0001](./0001-claude-via-end-user-claude-code-login.md)의 Claude Code 방식). 회사 정책이 허용할 때만 쓴다.
- **API 키**: 사용자가 직접 발급한 API 키로 그 회사의 공식 API를 호출한다. 모든 제공자에 둔다.

ADR-0001에서 기각했던 "Claude API 키 입력" 경로도 이 결정으로 되살린다. 이제 다른 제공자를 위해 API 키 경로가 어차피 생기고, Claude Code를 설치하고 싶지 않은 사용자도 Claude를 쓸 수 있어야 하기 때문이다.

## Consequences

- 앱은 구독 로그인 정보를 직접 다루지 않는다. 로그인은 각 회사가 문서로 허락한 흐름으로만 한다.
  - Claude와 Grok은 공식 CLI의 자체 흐름이다. 앱은 토큰을 보지 않는다.
  - GPT는 예외다. Sign in with ChatGPT는 앱이 OAuth를 직접 하는 방식이라서, 앱이 토큰을 받는다(2026-12-08 수정).
    - 비밀번호는 브라우저의 OpenAI 화면에서만 입력하고, 앱은 받지 않는다.
    - refresh 토큰은 운영체제의 안전한 저장소에만 둔다. Windows 자격 증명 한 칸의 크기 제한 때문에 조각으로 나눠 넣는다.
    - 액세스 토큰(1시간)은 메모리에만 둔다.
    - 토큰은 로그, 화면, 주소, 설정 파일에 남기지 않는다.
    - 연결을 끊으면 refresh 토큰을 OpenAI에 폐기 요청하고 지운다. 연결 실패·5xx는 조금 쉬었다 다시 묻고, 끝내 폐기를 확인받지 못하면 화면에 알린다.
- API 키는 운영체제의 안전한 저장소(macOS 키체인, Windows 자격 증명 관리자)에만 보관한다.
- 제공자마다 다른 것은 어댑터가 감춘다. 다른 것은 다음과 같다.
  - 모델 이름
  - 노력치를 나타내는 이름과 단계
  - 이미지 전달 방식
  - 구조화된 출력 방식
  - 한도와 오류를 알리는 방식
## 제공자별 연결 방식 (2026-11-29 조사)

| 제공자 | 구독 연결 | 근거 | API 키 |
|---|---|---|---|
| **Claude** | 사용자의 Claude Code(`claude -p`)를 호출한다 | 수정하지 않은 바이너리에 본인 구독으로 로그인하는 것은 허용된다(ADR-0001) | 지원 |
| **GPT** | OpenAI 공식 **Sign in with ChatGPT(SIWC)** 프로그램을 쓴다. 우리 앱 전용 client_id를 동적 등록으로 받고, PKCE 로그인 후 `api.openai.com/v1/responses`를 호출한다 | OpenAI가 "오픈소스·로컬 앱"에 명시적으로 허용한다. <https://developers.openai.com/siwc/token-sharing-open-source> | 지원 |
| **Grok** | 사용자의 Grok Build CLI(`grok -p`)를 호출한다 | xAI 문서에 "다른 앱에 통합하는 용도"가 명시돼 있고, xAI가 만든 Claude Code 플러그인도 같은 방식이다. <https://docs.x.ai/build/overview.md> | 지원 |
| **Gemini** | **지원하지 않는다** | 앱이 직접 Google 로그인을 하는 것은 명시적으로 금지돼 있다("계정 정지 사유"). CLI 호출에 대해서는 정책이 언급하지 않고, 계정 정지 사례가 보고돼 있다. | **API 키만** |

- 쓰지 않는 방식: Koharu처럼 공식 CLI의 client_id를 빌려 쓰거나 비공개 엔드포인트(`chatgpt.com/backend-api`, `cli-chat-proxy.grok.com`)를 직접 부르는 방식. 각 회사가 문서화한 방식이 아니다.
- 개발 초기에 확인할 것:
  - ~~SIWC 미리보기의 제약(system 역할, temperature 등을 쓸 수 없음)~~ 2026-12-08 확인 (아래 「GPT 연결 확인」)
  - Grok CLI의 이미지 입력: 문서화되지 않은 `--prompt-json` 이미지 블록으로 전달한다
  - Grok 사용 한도 오류가 어떤 모양으로 오는지
- OpenAI SIWC 문서는 2026-12-08과 12-09에 Markdown 원문으로 다시 확인했다(아래 「GPT 연결 확인」). xAI 약관 페이지는 접근이 막혀 확인하지 못했다.

## GPT 연결 확인 (2026-12-08, 실제 호출)

OpenAI SIWC 문서의 Markdown 원문(`…/token-sharing-open-source/*.md`)을 다시 읽고, 같은 날 실제 계정으로 불러 확인했다.

- **무료 플랜은 쓸 수 없다.** 동의 화면에서 "현재 워크스페이스와 플랜으로 계속할 수 없습니다"로 막힌다. ChatGPT Plus에서는 된다.
- **필요한 기능이 모두 된다(gpt-6.2-sol):**
  - `instructions`
  - json_schema 구조화 출력(strict)
  - `reasoning.effort`
  - `input_image`(data URL)
- **요청 조건:** `store: false`, `stream: true`가 필수다. temperature, max_output_tokens 등은 받지 않는다. 그래서 API 키 연결도 같은 요청을 쓴다.
- **사용 한도:** 문서는 요금제 한도 오류(`subscription_sharing_usage_limit_exceeded`)의 코드만으로 풀리는 시각을 짐작하지 말라고 한다(이 앱에만 정한 한도일 수도 있다). 앱은 Retry-After가 오면 그 시각을, 없으면 시각을 모르는 한도로 다룬다(30분 뒤 다시 시도).
- **Plus의 5시간 한도:** ChatGPT 요금제를 쓰는 모든 앱(비공개·오픈소스 포함)이 함께 쓴다. 앱마다 따로 받는 몫은 없다. Pro에는 5시간 한도가 없다.
- **모델 목록:** 계정마다 다르다. `GET /v1/models`의 `visibility: "list"`로 받는다.
- **등록:** 처음 로그인하면 이 앱 전용 client_id가 ChatGPT 계정·워크스페이스마다 발급된다. 앱에 넣어 배포하는 비밀 값은 없다.
- **번역 전 과정 확인:** 『블랙잭에게 안부를』 3쪽을 작품 분석부터 식자까지 GPT만으로 끝냈다.
