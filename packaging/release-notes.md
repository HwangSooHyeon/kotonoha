Kotonoha — 만화·웹툰 번역 데스크톱 앱 / manga & webtoon translator / 漫画・ウェブトゥーン翻訳アプリ

## 받기 / Download / ダウンロード

| | 파일 / File / ファイル | |
|---|---|---|
| macOS (Apple Silicon, 12+) | [`Kotonoha-{version}-macos-arm64.dmg`]({download}/Kotonoha-{version}-macos-arm64.dmg) | 서명·공증됨 / signed & notarized / 署名・公証済み |
| Windows 10·11 x64 | [`Kotonoha-{version}-windows-x64-setup.exe`]({download}/Kotonoha-{version}-windows-x64-setup.exe) | 설치판, 관리자 권한 없음 / per-user installer / インストーラー (管理者権限不要) |
| Windows 10·11 x64 | [`Kotonoha-{version}-windows-x64-portable.zip`]({download}/Kotonoha-{version}-windows-x64-portable.zip) | 포터블 / portable / ポータブル版 |
| Linux x86_64 (glibc 2.35+) | [`Kotonoha-{version}-linux-x86_64.AppImage`]({download}/Kotonoha-{version}-linux-x86_64.AppImage) | WebKitGTK 4.1 필요 / needs WebKitGTK 4.1 / WebKitGTK 4.1 が必要 |

받은 파일은 [`SHA256SUMS.txt`]({download}/SHA256SUMS.txt)로 확인할 수 있습니다.

You can verify downloads with [`SHA256SUMS.txt`]({download}/SHA256SUMS.txt).

ダウンロードしたファイルは [`SHA256SUMS.txt`]({download}/SHA256SUMS.txt) で確認できます。

Windows 판은 아직 코드 서명이 없습니다. SmartScreen이 막으면 "추가 정보 → 실행"을 누릅니다.

The Windows build isn't code-signed yet. If SmartScreen blocks it, choose "More info → Run anyway".

Windows 版にはまだコード署名がありません。SmartScreen に止められたら「詳細情報 → 実行」を押してください。

Linux 판은 실행 권한을 주고(`chmod +x`) 엽니다. WebKitGTK 4.1이 없으면 앱이 설치 명령을 알려 드립니다.
Linux 기기로 직접 확인하지 못해서, 문제가 있으면 Issues로 알려 주시면 큰 도움이 됩니다.
[`Kotonoha-{version}-linux-lgpl-sources.tar.gz`]({download}/Kotonoha-{version}-linux-lgpl-sources.tar.gz)는 AppImage에 함께 실은 LGPL 부품의 소스입니다.

Make the Linux AppImage executable (`chmod +x`) and open it. If WebKitGTK 4.1 is missing, the app tells you how to install it.
I couldn't test it on a Linux machine, so reports in Issues help a lot.
[`Kotonoha-{version}-linux-lgpl-sources.tar.gz`]({download}/Kotonoha-{version}-linux-lgpl-sources.tar.gz) is the source of the LGPL components included in the AppImage.

Linux 版は実行権限を付けて (`chmod +x`) 開いてください。WebKitGTK 4.1 がなければ、アプリがインストール方法を案内します。
Linux の実機では確認できていないので、問題があれば Issues で教えていただけると助かります。
[`Kotonoha-{version}-linux-lgpl-sources.tar.gz`]({download}/Kotonoha-{version}-linux-lgpl-sources.tar.gz) は AppImage に含めた LGPL 部品のソースです。

## 처음 실행 / First run / 初回起動

화면 언어, 모델·글꼴 받기, AI 연결(Claude: Claude Code 구독 또는 API 키 / GPT: ChatGPT 로그인 또는 OpenAI API 키),
데이터·저작권 안내, 기본 모델 조합을 차례로 준비합니다.

Pick a language, download models and fonts, connect an AI (Claude: Claude Code subscription or API key / GPT: ChatGPT
sign-in or OpenAI API key), read the data and copyright notice, and choose a default model profile.

画面の言語、モデル・フォントのダウンロード、AI の接続 (Claude: Claude Code のサブスクリプションまたは API キー / GPT:
ChatGPT ログインまたは OpenAI API キー)、データと著作権の案内、既定のモデル構成を順に設定します。

## 전송하는 데이터 / What gets sent / 送信するデータ

번역할 때 줄인 페이지 이미지, 인식한 글자, 작품 제목과 작가 이름(파일 이름이나 ComicInfo.xml에서 읽은 것), 설정집 내용,
지금까지의 번역(둘 다 직접 고친 것 포함)을 고른 모델의 회사로 전송합니다.
앱은 그 밖에 아무것도 수집하지 않습니다.

When translating, downscaled page images, the recognized text, the work's title and author (from the file names or
ComicInfo.xml), the series bible, and the translations so far (both including your edits) go to the
company behind the model you picked. The app collects nothing else.

翻訳のとき、縮小したページ画像、認識した文字、作品のタイトルと作者名 (ファイル名や ComicInfo.xml から読み取ったもの)、
設定集の内容、これまでの翻訳 (どちらも自分で直したものを含む) を、選んだモデルの会社に送ります。アプリはそれ以外を何も集めません。

## 저작권 / Copyright / 著作権

가지고 있는 만화를 직접 읽으려고 번역하는 도구입니다. 번역한 결과물을 저작권자의 허락 없이 공유하거나 올리지 마세요.

Translate comics you own for your own reading. Don't share or post translations without the rights holder's permission.

持っている漫画を自分で読むための翻訳ツールです。翻訳した結果を著作権者の許可なく共有・投稿しないでください。

Claude Code는 Anthropic, ChatGPT는 OpenAI의 제품이며, 이 앱은 두 회사와 관계가 없습니다.

Claude Code is an Anthropic product and ChatGPT is an OpenAI product; this app is not affiliated with either company.

Claude Code は Anthropic、ChatGPT は OpenAI の製品で、このアプリは両社と関係ありません。
