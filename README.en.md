<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme-en-dark.webp">
  <img alt="Kotonoha: the speech bubbles on a Japanese manga page turning into English" src="docs/images/readme-en-light.webp">
</picture>

# Kotonoha (言の葉)

[한국어](README.md) · **English** · [日本語](README.ja.md)

A desktop app for translating manga and webtoons (v1 release candidate).

Give it a zip or a folder, and it reads the whole work first to learn who the characters are and how they address each other.
Then it translates the speech bubbles and sound effects and replaces **only the lettering in the original pages**.

- Source: Japanese, Korean / Target: Korean, Japanese, English
- Page manga and webtoons (vertical scroll)
- Translation runs on your own AI account. You connect each company separately, and you can even use one company's model to
  analyse a work and another's to translate it.
  - Claude: your Claude Code login (subscription) or an Anthropic API key
  - GPT: your ChatGPT login (a paid plan such as Plus or Pro) or an OpenAI API key
  - Claude Code is made by Anthropic and ChatGPT by OpenAI. This app isn't affiliated with either.
- Detection, text recognition, cleaning and lettering run locally on your computer.
- App languages: Korean, English, Japanese (follows your system language at first)

## Why I'm building this

Japanese bookstores are full of great manga, yet a lot of it never gets an official release in Korea.
Without an official translation, you can't read it unless a fan steps up and translates it.
Readers in every country run into the same wall.

Kotonoha's goal is to let anyone read books from other countries without much effort.
Creators get an easier way to reach readers abroad, readers get to enjoy the originals they've already bought, and that should
help the market grow. I started this project hoping it would work out for creators and readers alike.

So Kotonoha is a tool for translating books you bought through official channels. It isn't meant for, and doesn't encourage,
unauthorized translations.

## Copyright and your data

### Copyright

Kotonoha is for translating manga you own so you can read it yourself.
Sharing or uploading the results without the copyright holder's permission may infringe their copyright.
You're responsible for what you translate and how you use it.

### What gets sent

- When you translate, the following goes to the company behind the model you picked (Anthropic for Claude, OpenAI for GPT):
  - downscaled page images
  - the recognized text
  - the work's title and author, read from the file names or ComicInfo.xml (you can edit them when importing)
  - the series bible (characters, forms of address, terms, translation notes, including your edits)
  - the translations so far (including your edits), to keep tone and flow consistent and to revise lines
- The app collects nothing else. Error logs stay on your computer.
- Whether that data can be used to train models depends on your account settings.
  - Claude: [Claude privacy settings](https://claude.ai/settings/data-privacy-controls)
  - ChatGPT: [ChatGPT data controls](https://chatgpt.com/#settings/DataControls)
  - API keys: the settings of the API organization the key belongs to
- Privacy policies: [Anthropic Privacy Center](https://privacy.claude.com/), [OpenAI Privacy Policy](https://openai.com/policies/privacy-policy/)

### Logins and keys

- The app never asks for your password. You sign in on each company's own page in your browser.
- API keys and the ChatGPT login token are kept only in your system's secure storage (Keychain on macOS, Credential Manager on Windows, a Secret Service keychain such as GNOME Keyring on Linux).
- When you sign in with ChatGPT, the app also sends OpenAI a random ID for this computer (`ext_agent_host_id`).
  It's created once, the first time you sign in, and stays the same after that. It isn't derived from your email or account.
- "Disconnect" for ChatGPT asks OpenAI to revoke the token, then deletes the copy on your computer.
  If OpenAI doesn't confirm the revocation, the app will let you know so you can remove the connection in your ChatGPT settings.

### Other network access

- Downloading models and fonts the first time (pinned versions, checksums verified)
- Checking for updates at launch (GitHub; you can turn this off in Settings)
- Installing Claude Code (only if you agree)
- Fetching the list of GPT models your connected account can use

## Install

Download it from [Releases](https://github.com/HwangSooHyeon/kotonoha/releases).

| | File | Requirements |
|---|---|---|
| macOS | `Kotonoha-<version>-macos-arm64.dmg` (signed and notarized) | Apple Silicon, macOS 12 or later |
| Windows | `…-windows-x64-setup.exe` (installer, no admin rights needed) or `…-portable.zip` | 64-bit Windows 10 or 11, WebView2 (included with Windows 11) |
| Linux | `…-linux-x86_64.AppImage` | x86_64, glibc 2.35 or later (Ubuntu 22.04 and newer, etc.), WebKitGTK 4.1 |

- **All**: 8GB of RAM or more and about 1GB of disk space. No GPU needed; everything runs on the CPU.
  - Disk: about 820MB for models and fonts, plus 20–50MB of translation data per volume
- **Windows**: the build isn't code-signed yet (I plan to apply to the SignPath Foundation). If SmartScreen shows a warning,
  click "More info", then "Run anyway".
- **Linux**: make the file executable (`chmod +x`) and open it.
  - The window uses your system's WebKitGTK 4.1. If it's missing, the app shows the install command for your distribution.
    - Ubuntu, Debian: `sudo apt install libwebkit2gtk-4.1-0 gir1.2-webkit2-4.1`
    - Fedora: `sudo dnf install webkit2gtk4.1`
    - Arch: `sudo pacman -S webkit2gtk-4.1`
    - openSUSE: `sudo zypper install libwebkit2gtk-4_1-0 typelib-1_0-WebKit2-4_1`
  - Saving an API key or the ChatGPT sign-in needs a keychain that supports Secret Service.
    - GNOME Keyring is the usual one. On KDE, turn on KWallet's Secret Service support.
  - It isn't code-signed. Verify it with `SHA256SUMS.txt`.
  - I haven't been able to test it on a Linux machine (CI only checks that the window opens on Ubuntu, Debian, Fedora,
    Arch and openSUSE). If something goes wrong, please tell me in [Issues](https://github.com/HwangSooHyeon/kotonoha/issues).
- **Updates**: the app tells you when a new version is out. Click it to download the installer (checksum verified) and open it.
  - If a translation is running, the update waits until it's done.
  - The portable build opens the releases page instead.
  - On Linux it replaces the AppImage you're running and restarts. If it can't write to that folder, it opens the releases page.

### Speed and usage

Measured on Apple Silicon (CPU) with Claude's Balanced profile.

- About 20–30 seconds per page: roughly 2 seconds for detection and recognition, 6–14 seconds for cleaning (LaMa), and 10 seconds for
  the Claude translation call
- A 200-page volume takes about an hour to an hour and a half.
- At Claude API prices, that's about $0.05 per page on Balanced and $0.02 on Economy
  ([M7 results](docs/research/2026-11-30-m7-results.md), in Korean).
- On a subscription, it counts toward your usage limit. If you hit the limit, the app picks up again once it resets.

## Using the app

### First run

The setup screen walks you through everything, no terminal needed. Pick the app language at the top.

1. **Download models and fonts**: about 500MB of shared files, plus only the source and target languages you chose. Other languages
   are downloaded the first time you translate into them.
2. **Connect an AI**: one company is enough.
   - Claude: your Claude Code login or an API key. If Claude Code isn't installed, the app asks before installing it with the official
     installer, then you sign in in your browser.
   - GPT: sign in with ChatGPT in your browser, or use an API key
3. **Data and copyright notice**
4. **Default model profile**: the app recommends one from the companies you connected, based on your plan.

You can't move on to the library until the models are downloaded, an AI is connected and you've read the notice.

Later, you can change these from Settings (the gear in the toolbar): app language, background, reduce transparency, updates, connections, default
profile, models and fonts (download, verify, delete), kept series bibles, and About (third-party notices).

### How it flows

1. **Library**: your list of works
2. **Import preview**: files are grouped by work and sorted by volume. You can fix anything that's off.
3. **Job progress**
4. **Result view**: see the original and the translation side by side or overlaid, with marks on spots that need a look.

The command line uses the same library.

### Features

- **Trial translation**: for a new work, the app first translates only the opening of each story (10 pages of a page manga,
  the first episode of a webtoon) and stops.
  Check them in the result view and the series bible, then press "Continue translating" for the rest.
- **Series bible**: review and edit the characters (with their faces and the scenes they came from), forms of address and speech
  styles, terms, and translation notes. When you apply changes, only the lines affected are retranslated and only those pages are
  redrawn.
- **Format and languages**: chosen in the import preview.
  - Format: page manga or webtoon
  - Source language: Japanese or Korean
  - Target languages: Korean, English, Japanese (pick as many as you like). The work is still analysed only once.
  - Webtoons are stitched together per episode for processing, then exported back as the original strips.
- **Model profile**: choose Quality, Balanced, Economy or Custom in the import preview.
  "Compare profiles" translates three text-heavy sample pages with each profile and shows the results, time taken, relative usage
  and an estimate for the whole batch side by side.
- **Editing**: in the result view, change the translation (including line breaks), how a region is handled, the speaker, and the text
  size, font and box.
  - Draw around a bubble the app missed to add it, and paint over leftover text with the mask brush to erase it.
  - Only the regions you edited are retranslated, and only that page is redrawn.
- **Export**: choose from the Export button on a job.
  - Export as: same as original, folder, zip, CBZ, PDF
  - Image format: same as original, PNG, JPEG, WebP
  - Quality, scope (changed pages only or all) and location
  - Your choices are remembered per work, and finished jobs export again right away. For CBZ, the language in ComicInfo.xml is
    set to the target language.

## Documents

The design documents are written in Korean.

- [Product decisions](docs/product-decisions.md), [v1 plan](docs/v1-plan.md), [glossary](GLOSSARY.md), [ADRs](docs/adr/)
- Validation records: [phase 0](docs/research/2026-11-29-phase0-results.md), [M1](docs/research/2026-11-30-m1-results.md), [M2](docs/research/2026-11-30-m2-results.md), [M3](docs/research/2026-11-30-m3-results.md), [M4](docs/research/2026-11-30-m4-results.md), [M5](docs/research/2026-11-30-m5-results.md), [M6](docs/research/2026-11-30-m6-results.md), [M7](docs/research/2026-11-30-m7-results.md), [M8](docs/research/2026-12-01-m8-results.md)

## Development

You'll need [uv](https://docs.astral.sh/uv/) (it fetches Python 3.13 for you) and Node 22 or later.

```sh
uv sync                      # engine dependencies
npm --prefix ui install      # UI dependencies

# Dev mode: two terminals
npm --prefix ui run dev      # UI (Vite, http://localhost:5173)
uv run kotonoha --dev        # engine (8765) + app window

uv run pytest                # tests
uv run kotonoha --self-test  # check the engine only, no window
uv run kotonoha --self-test-ui  # open the window, check the UI, then close
uv run kotonoha --self-test-drop book.zip  # simulate dropping a file on the window and check that the import preview appears
```

Running the app (page manga, Japanese to Korean):

```sh
npm --prefix ui run build && uv run kotonoha          # setup screen on first run; then drag a zip, CBZ or folder onto the window to import
uv run kotonoha book.zip                              # open straight into the import preview
packaging/macos/dev.sh                                # macOS: same window style as the release build (the large window buttons on macOS 26). Takes the same arguments as kotonoha
```

### Command-line translation (no UI)

```sh
uv run kotonoha-cli assets fetch          # download models and fonts (about 820MB, checksums verified)
uv run kotonoha-cli translate book.zip     # → "book [ko].zip" next to the original + a JSON report (--pilot 0: skip the trial)
uv run kotonoha-cli translate webtoon-folder --source ko --target ja   # Korean → Japanese webtoon (--format auto|paged|webtoon, --target ko|ja|en)
uv run kotonoha-cli jobs                  # list jobs and their progress
uv run kotonoha-cli run                   # resume jobs that were interrupted or paused by a limit
uv run kotonoha-cli pause|resume|cancel ID
uv run kotonoha-cli approve ID            # approve the trial translation and queue the rest
uv run kotonoha-cli bible WORK_ID         # series bible (JSON)
```

- It uses whatever you connected in the app: your Claude Code login, ChatGPT login or a saved API key.
- Progress is saved to the library after every AI call (`library` in the app data folder; change it with `--library`).
  If it stops partway, run the same `translate` or `run` again to pick up where it left off.
- If you hit a usage limit, it waits until the limit resets and then carries on by itself.
  If the company doesn't say when that is, it tries again after 30 minutes (`--no-wait` exits instead of waiting).
- A new story stops after its opening (the first 10 pages of a page manga (`--pilot`), the first episode of a webtoon). Run `approve` to translate the rest.
- For results, see [M1](docs/research/2026-11-30-m1-results.md) and [M2](docs/research/2026-11-30-m2-results.md) (in Korean).

For release builds, see [packaging/README.md](packaging/README.md).

## License

Apache-2.0.

- The models and fonts the app downloads come under their own permissive licenses (MIT, Apache-2.0, OFL).
- Release builds include `THIRD_PARTY_NOTICES.txt`, which collects the licenses of the bundled packages. You can also read it in the
  app under Settings → About (`packaging/notices.py`).
