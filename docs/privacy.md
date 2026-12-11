# 개인정보와 데이터

**한국어** · [English](privacy.en.md) · [日本語](privacy.ja.md)

Kotonoha가 무엇을 어디로 보내고, 무엇을 PC에 남기는지 정리합니다.

## AI 회사로 보내는 것

번역할 때 다음을 선택한 모델의 회사로 보냅니다(Claude는 Anthropic, GPT는 OpenAI).

- 크기를 줄인 페이지 이미지
- 인식한 글자
- 작품 제목과 작가 이름
  - 파일 이름이나 ComicInfo.xml에서 읽은 것입니다. 가져올 때 고칠 수 있습니다.
- 설정집 내용
  - 인물, 호칭, 용어, 번역 방침. 직접 고친 것도 포함합니다.
- 지금까지의 번역
  - 직접 고친 것도 포함합니다. 말투와 흐름을 맞추고, 다시 번역할 때 고칠 곳을 찾는 데 씁니다.

보낸 데이터를 모델 학습에 쓸지는 각 계정의 설정을 따릅니다.

- Claude: [Claude 개인정보 설정](https://claude.ai/settings/data-privacy-controls)
- ChatGPT: [ChatGPT 데이터 설정](https://chatgpt.com/#settings/DataControls)
- API 키: 그 API 조직의 설정

회사별 처리방침: [Anthropic 개인정보 센터](https://privacy.claude.com/), [OpenAI 개인정보 처리방침](https://openai.com/policies/privacy-policy/)

## 앱이 수집하는 것

없습니다. 앱은 사용 기록이나 통계를 보내지 않고, 오류 기록도 PC에만 남깁니다.

## 로그인과 키

- 앱은 비밀번호를 받지 않습니다. 로그인은 각 회사의 브라우저 화면에서 합니다.
- API 키와 ChatGPT 로그인 토큰은 운영체제의 안전한 저장소에만 저장합니다.
  - macOS: 키체인
  - Windows: 자격 증명 관리자
  - Linux: GNOME 키링 같은 Secret Service 키체인. KDE는 KWallet의 Secret Service를 켜야 합니다.
- ChatGPT 로그인 때 OpenAI에 이 PC를 가리키는 무작위 값(`ext_agent_host_id`)을 함께 보냅니다.\
  처음 로그인할 때 한 번 만들어 계속 같은 값을 쓰고, 이메일이나 계정 정보로 만들지 않습니다.
- ChatGPT 「연결 끊기」는 OpenAI에 토큰 폐기를 요청하고 PC에 저장한 토큰을 지웁니다.\
  폐기를 확인받지 못하면 앱이 알려 드리니, ChatGPT 설정에서 직접 지워 주세요.

## 그 밖의 네트워크

- 모델·글꼴을 처음 받을 때(고정한 버전, 체크섬 확인)
- 켤 때 새 버전 확인(GitHub. 설정에서 끌 수 있습니다)
  - 업데이트를 누르면 설치 파일을 받아(체크섬 확인) 엽니다. 번역 중이면 끝난 뒤에 설치합니다.
- Claude Code 설치(동의한 때만)
- 연결한 계정에서 쓸 수 있는 GPT 모델 목록 받기

## PC에 남는 것

앱 데이터 폴더에 설정, 받은 모델·글꼴, 작품 저장소(번역 기록과 설정집)를 둡니다.

- 모델·글꼴은 약 820MB, 작품 한 권의 번역 기록은 20\~50MB입니다.
- 원본 만화 파일은 복사하지 않고 원래 자리에서 읽습니다. 원본을 옮기거나 지우면 그 권은 결과 보기, 편집, 다시 번역, 내보내기가 제대로 되지 않습니다. 원래 자리에 되돌려 놓으면 다시 됩니다.
- 앱 데이터 폴더 위치
  - macOS: `~/Library/Application Support/Kotonoha`
  - Windows: `%LOCALAPPDATA%\Kotonoha`
  - Linux: `~/.local/share/kotonoha`(`XDG_DATA_HOME`을 따릅니다)

## 저작권

- Kotonoha는 본인이 구매한 만화를 직접 읽기 위한 도구입니다.
- 번역 결과를 저작권자의 허락 없이 공유하거나 올리면 저작권 침해가 될 수 있습니다.
- 무엇을 번역하고 어떻게 쓰는지에 대한 책임은 사용자에게 있습니다.
