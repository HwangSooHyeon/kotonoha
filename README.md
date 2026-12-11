<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/sp-ko-dark.webp">
  <img alt="Kotonoha 言の葉: 만화·웹툰을 직접 번역하는 앱. 일본어 페이지의 말풍선이 한국어로 바뀝니다." src="docs/images/sp-ko-light.webp">
</picture>

<div align="center">

**한국어** · [English](README.en.md) · [日本語](README.ja.md)

[다운로드](#다운로드) · [자주 묻는 질문](#자주-묻는-질문) · [문의·버그 제보](https://github.com/HwangSooHyeon/kotonoha/issues)

[![최신 릴리스](https://img.shields.io/github/v/release/HwangSooHyeon/kotonoha?include_prereleases&label=%EB%A6%B4%EB%A6%AC%EC%8A%A4)](https://github.com/HwangSooHyeon/kotonoha/releases)
[![다운로드 수](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2FHwangSooHyeon%2Fkotonoha%2Fbadges%2Fdownloads.json&label=%EB%8B%A4%EC%9A%B4%EB%A1%9C%EB%93%9C)](https://github.com/HwangSooHyeon/kotonoha/releases)
[![라이선스](https://img.shields.io/github/license/HwangSooHyeon/kotonoha?label=%EB%9D%BC%EC%9D%B4%EC%84%A0%EC%8A%A4)](LICENSE)

</div>

만화·웹툰을 AI로 번역하는 데스크톱 앱입니다.

원본 그림 변경 없이 **말풍선 내의 문자만** 바꿔 넣습니다.

> [!NOTE]
> 지금은 v1 릴리스 후보(1.0.0rc6)입니다. 문제를 만나면 [Issues](https://github.com/HwangSooHyeon/kotonoha/issues)로 알려 주세요.

## 다운로드

[Releases](https://github.com/HwangSooHyeon/kotonoha/releases)에서 운영체제에 맞는 파일을 받습니다.

| | 파일 | 요구 사항 |
|---|---|---|
| **macOS** | `…-macos-arm64.dmg` | Apple Silicon, macOS 12 이상 |
| **Windows** | `…-windows-x64-setup.exe`<br>또는 `…-portable.zip` | Windows 10·11 64비트 |
| **Linux** | `…-linux-x86_64.AppImage` | glibc 2.35 이상, WebKitGTK 4.1 |

메모리 8GB, 저장 용량 약 1GB면 충분합니다. GPU는 필요 없습니다.

<details>
<summary><b>Windows</b>: "PC 보호" 경고가 뜰 때</summary>

아직 코드 서명이 없어서 SmartScreen이 막을 수 있습니다.

「추가 정보 → 실행」을 누르면 됩니다.

받은 파일은 릴리스의 `SHA256SUMS.txt`로 확인할 수 있습니다.

</details>

<details>
<summary><b>Linux</b>: 실행 방법과 필요한 패키지</summary>

받은 파일에 실행 권한을 주고(`chmod +x`) 엽니다.

WebKitGTK가 없으면 앱이 설치 명령을 알려 드립니다.

- Ubuntu·Debian: `sudo apt install libwebkit2gtk-4.1-0 gir1.2-webkit2-4.1`
- Fedora: `sudo dnf install webkit2gtk4.1`
- Arch: `sudo pacman -S webkit2gtk-4.1`
- openSUSE: `sudo zypper install libwebkit2gtk-4_1-0 typelib-1_0-WebKit2-4_1`

API 키나 ChatGPT 로그인을 저장하려면 Secret Service 키체인(GNOME 키링 등)이 필요합니다.

Linux 기기로는 직접 확인하지 못했습니다. 문제가 있으면 꼭 알려 주세요.

</details>

## 주요 기능

- 📖 **작품 분석**: 번역 전에 작품 전체를 읽고 등장인물과 호칭 관계를 파악합니다.
- 🖌️ **글자만 교체**: 말풍선과 효과음의 글자를 지우고 번역문을 넣습니다.
- 🧪 **시험 번역**: 앞부분만 먼저 번역해 보고, 괜찮으면 계속 진행합니다.
- 📝 **설정집**: 인물·호칭·용어를 수정하면 해당 대사만 다시 번역합니다.
- ✏️ **편집**: 번역문, 글자 크기, 누락된 말풍선을 화면에서 바로 고칠 수 있습니다.
- 📜 **웹툰 지원**: 세로 스크롤 웹툰도 회차 단위로 처리합니다.
- 📦 **내보내기**: 폴더, zip, CBZ, PDF로 저장합니다.

| 원문 | 번역 |
|---|---|
| 일본어, 한국어 | 한국어, 일본어, 영어 |

화면 언어는 한국어, 영어, 일본어입니다.

## AI 연결과 비용

번역은 **사용자 본인의 계정**을 사용합니다. 연결 가능한 AI 계정 중 하나만 등록해도 됩니다.

- **Claude**: Claude Code 로그인(유료 요금제) 또는 Anthropic API 키
- **GPT**: ChatGPT 로그인(유료 요금제) 또는 OpenAI API 키

글자 찾기, 지우기, 식자는 PC 안에서 처리하고, AI에는 번역에 필요한 데이터만 보냅니다.

Apple Silicon 기준으로 한 쪽에 약 20\~30초, 200쪽 한 권이면 1\~1.5시간쯤 걸립니다.

## 데이터와 저작권

- 번역할 때 크기를 줄인 페이지 이미지, 인식한 글자, 작품 정보, 설정집, 지금까지의 번역을 AI 회사로 보냅니다.
- 앱은 그 밖에 아무것도 수집하지 않습니다. 자세한 내용은 [개인정보와 데이터](docs/privacy.md)를 참고하세요.
- Kotonoha는 **본인이 구매한 만화를 직접 읽기 위한 도구**입니다.
- 번역 결과를 저작권자의 허락 없이 공유하거나 올리지 마세요.

Claude Code는 Anthropic, ChatGPT는 OpenAI의 제품이며, 이 앱은 두 회사와 관계가 없습니다.

## 자주 묻는 질문

<details>
<summary>비용이 얼마나 드나요?</summary>

앱 자체는 무료이며, 비용은 연결된 AI 계정의 사용량에 따라 발생합니다.

Claude API로 환산하면 한 페이지당 「균형」 조합이면 약 $0.05, 「절약」이면 약 $0.02입니다.

유료 구독 계정이면 요금제의 사용 한도 안에서만 번역합니다.

만약 한도에 도달해 번역이 정지될 경우, 한도 제한이 풀리면 자동으로 이어서 진행합니다.

</details>

<details>
<summary>번역은 얼마나 정확한가요?</summary>

AI 번역이라 오류가 있을 수 있습니다.

초반부 시험 번역으로 예상 결과를 먼저 확인하고, 설정집과 편집으로 고칠 수 있게 만들었습니다.

</details>

<details>
<summary>그래픽카드가 필요한가요?</summary>

아니요, CPU로 동작합니다.

</details>

<details>
<summary>번역 중에 꺼지면 어떻게 되나요?</summary>

AI 호출이 한 번 끝날 때마다 진행 사항을 저장하며, 앱을 다시 실행하면 중지된 부분부터 이어서 진행합니다.

</details>

## 왜 만드는가

어렸을 적 일본 여행 중 서점에 들렀는데, 생전 처음 보는 만화책들이 있었습니다. 한국에 정식 발매가 되지 않은 작품들이었죠. 그림만 봐도 재밌었는데, 번역이 없는 게 아쉬웠습니다.

그때 처음으로 우리가 보는 공식 번역본은 실제 출판작의 극히 일부라는 걸 알았습니다. 이건 한국도 마찬가지겠죠. 그래서 잘 알려지지 않은 작품들도 볼 수 있으면 좋겠다는 생각을 했어요.

게다가 작가의 입장에서도 아쉬운 일이죠. 번역은 정식 수입 작품에만 적용되다 보니, 잠재적인 해외 독자를 놓치는 셈이기도 하니까요. 요즘같이 해외 서적을 쉽게 구매할 수 있는 시기에, 자신의 작품을 직접 번역해 외국에도 선보일 수 있다면 그들에게도 좋은 기회가 될 거라고 생각했습니다.

작가와 독자 모두 상생할 수 있는 것을 목표로 개발 중인 만화·웹툰 번역 데스크톱 앱입니다.

## 개발에 참여하기

빌드, 테스트, 명령줄 번역은 [개발 문서](docs/development.md)를 참고해주세요.

설계 기록은 [제품 결정](docs/product-decisions.md)과 [ADR](docs/adr/)에 있습니다.

## 크레딧과 라이선스

- 예시 만화: 「ブラックジャックによろしく」 佐藤秀峰 ([이용 조건](https://densho810.com/free/))
- 코드: Apache-2.0
- 모델과 글꼴: 각자의 허용형 라이선스(MIT, Apache-2.0, OFL). 앱의 설정 → 정보에서 볼 수 있습니다.
