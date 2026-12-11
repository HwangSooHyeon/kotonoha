<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/sp-en-dark.webp">
  <img alt="Kotonoha 言の葉: an app for translating manga and webtoons yourself. The speech bubbles on a Japanese page turn into English." src="docs/images/sp-en-light.webp">
</picture>

<div align="center">

[한국어](README.md) · **English** · [日本語](README.ja.md)

[Download](#download) · [FAQ](#faq) · [Questions & bug reports](https://github.com/HwangSooHyeon/kotonoha/issues)

[![Latest release](https://img.shields.io/github/v/release/HwangSooHyeon/kotonoha?include_prereleases&label=release)](https://github.com/HwangSooHyeon/kotonoha/releases)
[![Downloads](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2FHwangSooHyeon%2Fkotonoha%2Fbadges%2Fdownloads.json&label=downloads)](https://github.com/HwangSooHyeon/kotonoha/releases)
[![License](https://img.shields.io/github/license/HwangSooHyeon/kotonoha?label=license)](LICENSE)

</div>

A desktop app that translates manga and webtoons with AI.

It replaces **only the text in the speech bubbles** and leaves the original artwork untouched.

> [!NOTE]
> This is a v1 release candidate (1.0.0rc6). If you run into a problem, please let me know in [Issues](https://github.com/HwangSooHyeon/kotonoha/issues).

## Download

Get the file for your system from [Releases](https://github.com/HwangSooHyeon/kotonoha/releases).

| | File | Requirements |
|---|---|---|
| **macOS** | `…-macos-arm64.dmg` | Apple Silicon, macOS 12 or later |
| **Windows** | `…-windows-x64-setup.exe`<br>or `…-portable.zip` | Windows 10 or 11, 64-bit |
| **Linux** | `…-linux-x86_64.AppImage` | glibc 2.35 or later, WebKitGTK 4.1 |

8GB of RAM and about 1GB of disk space are enough. No GPU needed.

<details>
<summary><b>Windows</b>: if you see a "Windows protected your PC" warning</summary>

The app isn't code-signed yet, so SmartScreen may block it.

Click "More info → Run anyway".

You can verify the download with `SHA256SUMS.txt` on the release page.

</details>

<details>
<summary><b>Linux</b>: how to run it and what to install</summary>

Make the file executable (`chmod +x`) and open it.

If WebKitGTK is missing, the app tells you the command to install it.

- Ubuntu, Debian: `sudo apt install libwebkit2gtk-4.1-0 gir1.2-webkit2-4.1`
- Fedora: `sudo dnf install webkit2gtk4.1`
- Arch: `sudo pacman -S webkit2gtk-4.1`
- openSUSE: `sudo zypper install libwebkit2gtk-4_1-0 typelib-1_0-WebKit2-4_1`

To save an API key or your ChatGPT sign-in, you need a Secret Service keyring (such as GNOME Keyring).

I haven't been able to test on a Linux machine myself. If something goes wrong, please let me know.

</details>

## Features

- 📖 **Work analysis**: before translating, it reads the whole work to learn who the characters are and how they address each other.
- 🖌️ **Replaces only the lettering**: it erases the text in speech bubbles and sound effects, then sets the translation in its place.
- 🧪 **Trial translation**: it translates the opening first, and you continue once you're happy with it.
- 📝 **Series bible**: edit a character, a form of address or a term, and only the lines that use it are translated again.
- ✏️ **Editing**: fix the translation, the text size and missed speech bubbles right on screen.
- 📜 **Webtoons**: vertical-scroll webtoons are handled episode by episode.
- 📦 **Export**: save as a folder, zip, CBZ or PDF.

| Source | Translation |
|---|---|
| Japanese, Korean | Korean, Japanese, English |

The app itself is in Korean, English and Japanese.

## AI accounts and cost

Translation runs on **your own account**. Connecting just one of the supported AI accounts is enough.

- **Claude**: your Claude Code login (paid plan) or an Anthropic API key
- **GPT**: your ChatGPT login (paid plan) or an OpenAI API key

Finding, erasing and lettering the text happen on your computer. Only what translation needs is sent to the AI.

On Apple Silicon, each page takes about 20–30 seconds, so a 200-page volume takes about 1–1.5 hours.

## Your data and copyright

- When translating, it sends downscaled page images, the recognized text, details about the work, the series bible and the translation so far to the AI company.
- The app collects nothing else. See [Privacy and data](docs/privacy.en.md) for details.
- Kotonoha is **a tool for reading manga you bought yourself**.
- Please don't share or post the translations without the copyright holder's permission.

Claude Code is made by Anthropic and ChatGPT by OpenAI. This app isn't affiliated with either.

## FAQ

<details>
<summary>How much does it cost?</summary>

The app is free. The cost depends on how much you use your connected AI account.

At Claude API prices, that's about $0.05 per page with the "Balanced" profile and about $0.02 with "Economy".

With a paid subscription, translation stays within your plan's usage limits.

If translation stops because you hit a limit, it picks up again automatically once the limit resets.

</details>

<details>
<summary>How accurate is the translation?</summary>

It's AI translation, so it can make mistakes.

That's why you can check the trial translation first, and fix things with the series bible and editing.

</details>

<details>
<summary>Do I need a graphics card?</summary>

No, it runs on the CPU.

</details>

<details>
<summary>What happens if the app closes while translating?</summary>

It saves its progress every time an AI call finishes. When you open the app again, it continues from where it stopped.

</details>

## Why I'm building this

When I was young, I visited a bookstore on a trip to Japan and found manga I had never seen before. They were titles that had never been officially released in Korea. They were fun just to look at, but I wished I could read them.

That's when I first realized that the official translations we read are only a tiny fraction of what's actually published. The same is surely true of Korean works. So I started wishing that lesser-known works could be read too.

It's a loss for creators as well. Only officially licensed works get translated, so they miss out on readers abroad who might love their work. Now that it's easy to buy books from other countries, being able to translate your own work and show it to readers abroad could be a real opportunity.

Kotonoha is a manga and webtoon translation app built with the goal of benefiting creators and readers alike.

## Contributing

For building, testing and command-line translation, see the [development guide](docs/development.md) (in Korean).

Design records are in [product decisions](docs/product-decisions.md) and the [ADRs](docs/adr/).

## Credits and license

- Sample manga: 「ブラックジャックによろしく」 by Shuho Sato ([terms of use](https://densho810.com/free/))
- Code: Apache-2.0
- Models and fonts: each under its own permissive license (MIT, Apache-2.0, OFL). You can see them in the app under Settings → About.
