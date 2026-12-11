<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/sp-ja-dark.webp">
  <img alt="Kotonoha 言の葉: マンガ・ウェブトゥーンを自分で翻訳するアプリ。日本語のページの吹き出しが韓国語に変わります。" src="docs/images/sp-ja-light.webp">
</picture>

<div align="center">

[한국어](README.md) · [English](README.en.md) · **日本語**

[ダウンロード](#ダウンロード) · [よくある質問](#よくある質問) · [お問い合わせ・バグ報告](https://github.com/HwangSooHyeon/kotonoha/issues)

[![最新リリース](https://img.shields.io/github/v/release/HwangSooHyeon/kotonoha?include_prereleases&label=%E3%83%AA%E3%83%AA%E3%83%BC%E3%82%B9)](https://github.com/HwangSooHyeon/kotonoha/releases)
[![ダウンロード数](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2FHwangSooHyeon%2Fkotonoha%2Fbadges%2Fdownloads.json&label=%E3%83%80%E3%82%A6%E3%83%B3%E3%83%AD%E3%83%BC%E3%83%89)](https://github.com/HwangSooHyeon/kotonoha/releases)
[![ライセンス](https://img.shields.io/github/license/HwangSooHyeon/kotonoha?label=%E3%83%A9%E3%82%A4%E3%82%BB%E3%83%B3%E3%82%B9)](LICENSE)

</div>

マンガ・ウェブトゥーンを AI で翻訳するデスクトップアプリです。

元の絵には手を加えず、**吹き出しの中の文字だけ**を差し替えます。

> [!NOTE]
> 現在は v1 のリリース候補 (1.0.0rc6) です。問題があれば [Issues](https://github.com/HwangSooHyeon/kotonoha/issues) でお知らせください。

## ダウンロード

[Releases](https://github.com/HwangSooHyeon/kotonoha/releases) から、お使いの OS に合ったファイルをダウンロードします。

| | ファイル | 動作環境 |
|---|---|---|
| **macOS** | `…-macos-arm64.dmg` | Apple Silicon、macOS 12 以降 |
| **Windows** | `…-windows-x64-setup.exe`<br>または `…-portable.zip` | Windows 10・11 (64 ビット) |
| **Linux** | `…-linux-x86_64.AppImage` | glibc 2.35 以降、WebKitGTK 4.1 |

メモリ 8GB、ストレージ約 1GB あれば十分です。GPU は不要です。

<details>
<summary><b>Windows</b>: 「Windows によって PC が保護されました」と表示されたら</summary>

まだコード署名がないため、SmartScreen に止められることがあります。

「詳細情報 → 実行」を押してください。

ダウンロードしたファイルは、リリースの `SHA256SUMS.txt` で確認できます。

</details>

<details>
<summary><b>Linux</b>: 起動方法と必要なパッケージ</summary>

ダウンロードしたファイルに実行権限を付けて (`chmod +x`) 開きます。

WebKitGTK がなければ、アプリがインストールのコマンドを案内します。

- Ubuntu・Debian: `sudo apt install libwebkit2gtk-4.1-0 gir1.2-webkit2-4.1`
- Fedora: `sudo dnf install webkit2gtk4.1`
- Arch: `sudo pacman -S webkit2gtk-4.1`
- openSUSE: `sudo zypper install libwebkit2gtk-4_1-0 typelib-1_0-WebKit2-4_1`

API キーや ChatGPT のログインを保存するには、Secret Service に対応したキーリング (GNOME キーリングなど) が必要です。

Linux の実機ではまだ確認できていません。問題があればぜひお知らせください。

</details>

## 主な機能

- 📖 **作品分析**: 翻訳の前に作品全体を読み、登場人物と呼び方の関係を把握します。
- 🖌️ **文字だけを差し替え**: 吹き出しと効果音の文字を消して、訳文を入れます。
- 🧪 **試し翻訳**: 冒頭だけを先に翻訳し、問題なければ続きを翻訳します。
- 📝 **設定集**: 人物・呼び方・用語を直すと、それが出てくるセリフだけを翻訳し直します。
- ✏️ **編集**: 訳文、文字の大きさ、見落とした吹き出しを画面ですぐに直せます。
- 📜 **ウェブトゥーン対応**: 縦スクロールのウェブトゥーンも話ごとに処理します。
- 📦 **書き出し**: フォルダ、zip、CBZ、PDF で保存します。

| 原文 | 翻訳先 |
|---|---|
| 日本語、韓国語 | 韓国語、日本語、英語 |

アプリの表示言語は韓国語、英語、日本語です。

## AI の接続と費用

翻訳には**ご自身のアカウント**を使います。接続できる AI アカウントのうち、どれか一つを登録すれば使えます。

- **Claude**: Claude Code へのログイン (有料プラン) または Anthropic の API キー
- **GPT**: ChatGPT へのログイン (有料プラン) または OpenAI の API キー

文字の検出・消去・写植は PC の中で行い、AI には翻訳に必要なデータだけを送ります。

Apple Silicon の場合、1 ページに約 20〜30 秒、200 ページの 1 巻なら 1〜1.5 時間ほどかかります。

## データと著作権

- 翻訳のときに、縮小したページ画像、認識した文字、作品の情報、設定集、これまでの翻訳を AI の会社に送ります。
- アプリはそれ以外に何も収集しません。詳しくは[プライバシーとデータ](docs/privacy.ja.md)をご覧ください。
- Kotonoha は**ご自身で購入したマンガを自分で読むためのツール**です。
- 翻訳結果を著作権者の許可なく共有したり、アップロードしたりしないでください。

Claude Code は Anthropic の、ChatGPT は OpenAI の製品で、このアプリは両社と関係ありません。

## よくある質問

<details>
<summary>費用はどのくらいかかりますか?</summary>

アプリ自体は無料で、費用は接続した AI アカウントの使用量に応じてかかります。

Claude API の料金で換算すると、1 ページあたり「バランス」で約 $0.05、「節約」で約 $0.02 です。

有料プランのアカウントなら、プランの使用上限の範囲内で翻訳します。

上限に達して翻訳が止まった場合は、制限が解除されると自動で続きを翻訳します。

</details>

<details>
<summary>翻訳はどのくらい正確ですか?</summary>

AI による翻訳なので、誤りが出ることがあります。

そのため、冒頭の試し翻訳で仕上がりを先に確かめ、設定集と編集で直せるようにしました。

</details>

<details>
<summary>グラフィックボードは必要ですか?</summary>

いいえ、CPU で動きます。

</details>

<details>
<summary>翻訳中にアプリが終了したらどうなりますか?</summary>

AI の呼び出しが一つ終わるたびに進み具合を保存します。アプリを開き直すと、止まったところから続きを翻訳します。

</details>

## なぜ作っているのか

子どものころ、日本旅行の途中で立ち寄った書店で、見たことのないマンガにたくさん出会いました。韓国では正式に発売されていない作品ばかりでした。絵を見ているだけでも面白かったのですが、翻訳がないのが残念でした。

そのとき初めて、私たちが読んでいる公式の翻訳版は、実際に出版されている作品のごく一部にすぎないと知りました。これは韓国の作品も同じでしょう。それで、あまり知られていない作品も読めるようになればいいなと思うようになりました。

作家の立場から見ても惜しいことです。翻訳されるのは正式に輸入される作品だけなので、海外にいるかもしれない読者を逃していることになります。海外の本を簡単に買えるいまなら、自分の作品を自分で翻訳して海外に届けられることは、作家にとってもよい機会になるはずだと考えました。

作家と読者の両方にとってよいものになることを目指して開発している、マンガ・ウェブトゥーン翻訳のデスクトップアプリです。

## 開発に参加する

ビルド、テスト、コマンドラインでの翻訳は[開発ドキュメント](docs/development.md) (韓国語) をご覧ください。

設計の記録は[製品の決定事項](docs/product-decisions.md)と [ADR](docs/adr/) にあります。

## クレジットとライセンス

- 作例のマンガ: 「ブラックジャックによろしく」 佐藤秀峰 ([利用条件](https://densho810.com/free/))
- コード: Apache-2.0
- モデルとフォント: それぞれの寛容なライセンス (MIT、Apache-2.0、OFL)。アプリの「設定 → 情報」で確認できます。
