# Privacy and data

[한국어](privacy.md) · **English** · [日本語](privacy.ja.md)

What Kotonoha sends, where it goes, and what stays on your computer.

## What goes to the AI company

When translating, the app sends the following to the company behind the model you chose (Anthropic for Claude, OpenAI for GPT).

- Downscaled page images
- The recognized text
- The title and author of the work
  - Read from the file name or ComicInfo.xml. You can change them when importing.
- The series bible
  - Characters, forms of address, terms and translation notes, including your own edits.
- The translation so far
  - Including your own edits. It keeps the tone and flow consistent, and shows what to fix when translating again.

Whether the data can be used to train models depends on your account settings.

- Claude: [Claude privacy settings](https://claude.ai/settings/data-privacy-controls)
- ChatGPT: [ChatGPT data controls](https://chatgpt.com/#settings/DataControls)
- API keys: the settings of that API organization

Each company's policy: [Anthropic Privacy Center](https://privacy.claude.com/), [OpenAI Privacy Policy](https://openai.com/policies/privacy-policy/)

## What the app collects

Nothing. The app sends no usage data or statistics, and error logs stay on your computer.

## Sign-ins and keys

- The app never asks for your password. You sign in on each company's own page in your browser.
- API keys and the ChatGPT sign-in token are stored only in your system's secure storage.
  - macOS: Keychain
  - Windows: Credential Manager
  - Linux: a Secret Service keyring such as GNOME Keyring. On KDE, turn on KWallet's Secret Service.
- When you sign in to ChatGPT, the app also sends OpenAI a random value that identifies this computer (`ext_agent_host_id`).\
  It's created once at your first sign-in and reused after that. It isn't derived from your email or account details.
- "Disconnect" for ChatGPT asks OpenAI to revoke the token and deletes the token stored on your computer.\
  If OpenAI doesn't confirm it, the app tells you. Then remove Kotonoha in your ChatGPT settings yourself.

## Other network use

- Downloading the models and fonts the first time (pinned versions, checksums verified)
- Checking for a new version at launch (GitHub; you can turn this off in Settings)
  - If you click the update, the app downloads the installer (checksum verified) and opens it. During a translation, it installs once the translation finishes.
- Installing Claude Code (only if you agree)
- Fetching the list of GPT models your connected account can use

## What stays on your computer

The app keeps its settings, the downloaded models and fonts, and the library (translation records and series bibles) in its data folder.

- The models and fonts take about 820MB. Each translated volume's records take 20–50MB.
- The app doesn't copy your original manga files; it reads them where they are. If you move or delete an original, viewing, editing, re-translating and exporting that volume won't work properly. Put it back where it was and it works again.
- Data folder
  - macOS: `~/Library/Application Support/Kotonoha`
  - Windows: `%LOCALAPPDATA%\Kotonoha`
  - Linux: `~/.local/share/kotonoha` (follows `XDG_DATA_HOME`)

## Copyright

- Kotonoha is a tool for reading manga you bought yourself.
- Sharing or posting translations without the copyright holder's permission may infringe copyright.
- You're responsible for what you translate and how you use it.
