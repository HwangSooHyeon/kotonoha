# Claude 호출은 최종 사용자 본인의 Claude Code 로그인으로 한다

이 프로그램은 macOS·Windows용으로 배포하지만, 번역에 쓰는 Claude는 개발자의 API 키가 아니라 **각 사용자 PC에 설치된 수정되지 않은 Claude Code 바이너리와 그 사용자 본인의 Claude 구독 로그인**으로 호출한다. 사용자가 자기 요금제 안에서 모델과 노력치를 고르게 하려는 것이 핵심 요구이고, Anthropic 정책상 이 형태만 허용된다. 앱이 직접 claude.ai 로그인을 구현하거나 구독 자격 증명으로 요청을 중계하는 것은 금지되어 있다.

## Considered Options

- **개발자 API 키로 일괄 과금**: 사용자 요금제를 쓸 수 없고 비용을 개발자가 떠안는다. 기각.
- **사용자가 API 키 입력(BYOK)**: 정책상 문제는 없지만 "구독 요금제로 쓰고 싶다"는 요구와 맞지 않는다. Claude Code가 원래 API 키 로그인도 지원하므로 별도 경로로 만들지 않는다. → [ADR-0008](./0008-multiple-providers-subscription-cli-or-api-key.md)에서 여러 AI 제공자를 지원하게 되면서, API 키 경로를 추가 경로로 되살렸다. 구독 로그인이 기본이라는 점은 그대로다.
- **앱 안에 claude.ai 로그인 구현 / Agent SDK에 구독 토큰 전달**: 명시적으로 금지. 기각.

## Consequences

출처: <https://code.claude.com/docs/en/legal-and-compliance.md> (2026-11-28 확인)

- Claude Code를 제품 안에서 실행하려면 개발자가 Anthropic **Commercial Terms of Service**에 동의해야 한다고 문서에 적혀 있다. 배포 전에 확인한다.
- Claude Code는 Anthropic 공식 채널로 설치된 그대로 실행한다. 바이너리를 수정하지 않고, Claude 계정 로그인이나 사용자 API 키 같은 기존 인증 방법을 막지 않는다.
- 앱은 Claude 자격 증명이나 세션 토큰을 읽거나 저장하거나 중계하지 않는다. 로그인은 항상 Claude Code 자체 흐름(`claude auth login`)으로 한다.
- 사용량은 사용자 본인에게 과금된다. 개발자가 대신 결제하거나 재판매하지 않는다.
- 제품명과 로고에 Claude나 Anthropic 이름을 쓰지 않는다. "Claude Code 필요" 같은 사실 설명은 쓸 수 있다.
- 구독 사용 한도는 "일반적인 개인 사용"을 전제로 한다. 한 권을 통째로 번역하다 한도에 걸릴 수 있으므로, 작업을 중단했다가 이어서 할 수 있어야 한다.
