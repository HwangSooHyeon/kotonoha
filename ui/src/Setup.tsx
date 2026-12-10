// 시작하기(첫 실행)와 설정 (M7·M8). 첫 실행: 모델 받기 → Claude 연결 → 데이터·저작권 안내 → 기본 조합.
// 설정: 일반(화면 언어, 투명도, 업데이트), 연결, 기본 조합, 모델과 글꼴, 정보.
// 앱은 로그인 정보를 다루지 않는다: Claude Code 자체 로그인을 띄우고, 나온 주소를 보여 줄 뿐이다(ADR-0001).
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import {
  api,
  comboLabel,
  dropKeptBible,
  modelFullLabel,
  modelLabel,
  presetModels,
  LANG_LABEL,
  token,
  useConnect,
  useHealth,
  useKeptBibles,
  useStatus,
  useUpdate,
  type AssetPack,
  type BackdropPref,
  type Connect,
  type KeptBible,
  type PresetInfo,
  type Update,
  errText,
} from "./api";
import { backdropImageUrl } from "./Backdrop";
import { useExportBible } from "./Bible";
import { Button, Icon, notify, Progress, Segmented, Sheet } from "./components";
import { LOCALE, msgs, setUiLang, UI_LANG_NAME, UI_LANGS, uiLang, useT, type UiLang } from "./i18n";
import { phrase } from "./phrase";

const MB = (n: number) => `${Math.max(n > 0 ? 1 : 0, Math.round(n / 1e6)).toLocaleString()}MB`;
const PLAN_LABEL: Record<string, string> = { max_5x: "Max (5x)", max_20x: "Max (20x)", pro: "Pro", team: "Team", enterprise: "Enterprise" };
const date = (t?: number) => (t ? new Date(t * 1000).toLocaleDateString(LOCALE[uiLang()], { month: "long", day: "numeric" }) : "");
const REPO = "https://github.com/HwangSooHyeon/kotonoha";

/** 을/를: 마지막 한글 글자에 받침이 있으면 「을」 (「AI 연결」을, 「모델과 글꼴 받기」를) */
function josa(s: string) {
  const h = [...s].reverse().find((ch) => ch >= "가" && ch <= "힣");
  return h && (h.charCodeAt(0) - 0xac00) % 28 ? "을" : "를";
}

const M = msgs({
  ko: {
    firstTitle: "시작하기",
    settingsTitle: "설정",
    firstLead: "번역에 필요한 것을 차례로 준비해요.",
    settingsLead: "화면, 연결, 모델 조합, 모델 파일을 바꿀 수 있어요.",
    language: "화면 언어",
    auto: (name: string) => `운영체제 따라가기 (${name})`,
    // 1. 모델
    assetsTitle: "모델과 글꼴 받기",
    assetsReady: "글자 감지·글자 분할·지우기 모델이 준비됐어요.",
    assetsLead: "글자를 찾고 지우는 모델과 식자 글꼴을 받아요. 검증한 버전을 받아 체크섬을 확인해요.",
    assetsLater: "고르지 않은 언어는 그 언어를 처음 번역할 때 자동으로 받아요.",
    sourceLangs: "원문",
    targetLangs: "번역 언어 글꼴",
    fetch: (mb: string) => `받기 (${mb})`,
    refetch: "다시 받기",
    fetchFailed: (e: string) => `받지 못했어요: ${e}`,
    // 2. 연결
    subscription: "Claude 구독 (Claude Code)",
    apiKey: "API 키",
    needClaudeCode: "구독으로 번역하려면 Claude Code가 필요해요. Anthropic의 공식 설치 프로그램(claude.ai)을 내려받아 실행해요. 관리자 권한은 필요 없어요.",
    installConsent: "공식 설치 프로그램을 내려받아 이 PC에 Claude Code를 설치하는 데 동의해요",
    installing: "설치하는 중…",
    install: "Claude Code 설치",
    installFailed: (e: string) => `설치하지 못했어요: ${e}`,
    details: "자세한 출력",
    loggedIn: "로그인됨",
    loginUntil: (d: string) => ` · 로그인은 ${d}까지`,
    expiring: "로그인이 곧 만료돼요. 번역이 멈추지 않게 미리 다시 로그인하세요.",
    relogin: "다시 로그인",
    loginLead: "Claude 구독 계정(Pro, Max, Team, Enterprise)으로 로그인해요. 무료 요금제에는 Claude Code가 포함되지 않아요.",
    loginWait: "브라우저에서 로그인을 마치면 자동으로 넘어가요.",
    loginUrl: "브라우저가 열리지 않았으면 이 주소를 여세요:",
    codePlaceholder: "브라우저에 코드가 보이면 여기에 붙여 넣으세요",
    send: "보내기",
    cancel: "취소",
    browserLogin: "브라우저로 로그인",
    loginFailed: (e: string) => `로그인하지 못했어요: ${e}`,
    keyLead: "Anthropic API 키로 연결해요(console.anthropic.com에서 발급). 사용한 만큼 키에 청구돼요. 키는 이 PC의 키체인에만 저장해요.",
    savedKey: (hint: string) => `저장된 키 ${hint}`,
    remove: "지우기",
    newKey: "새 키로 바꾸기",
    checking: "확인하는 중…",
    checkSave: "확인하고 저장",
    limitNote: (app: string) => `사용 한도는 ${app} 앱과 공유해요. Kotonoha가 쓴 만큼 ${app}에서 쓸 수 있는 양이 줄어요.`,
    // GPT
    aiTitle: "AI 연결",
    aiCaption: "둘 다 연결해 두면 작품 분석과 번역에 서로 다른 회사의 모델을 고를 수도 있어요.",
    aiLater: "나중에 설정에서 바꿀 수 있어요.",
    connected: "연결됨",
    claudeHow: "Claude 구독(Pro 이상)이나 Anthropic API 키로 연결해요.",
    gptHow: "ChatGPT 유료 요금제나 OpenAI API 키로 연결해요.",
    chatgptLogin: "ChatGPT 로그인",
    gptLoginLead: "ChatGPT 유료 요금제(Plus, Pro, Business 등) 계정으로 로그인해요. 무료 요금제로는 쓸 수 없어요.",
    disconnect: "연결 끊기",
    reconnect: "다시 연결",
    gptKeyLead: "OpenAI API 키로 연결해요(platform.openai.com에서 발급). 사용한 만큼 키에 청구돼요. 키는 이 PC의 키체인에만 저장해요.",
    // 3. 안내
    noticeTitle: "전송하는 데이터와 저작권",
    dataNotice:
      "번역할 때 페이지 이미지(줄인 것), 인식한 글자, 작품 제목과 작가 이름(파일 이름이나 ComicInfo.xml에서 읽은 것), 설정집 내용, 지금까지의 번역(둘 다 직접 고친 것 포함)이 고른 모델의 회사(Claude는 Anthropic, GPT는 OpenAI)로 전송돼요. 앱은 그 밖에 아무것도 수집하지 않고, 오류 기록도 이 PC에만 남겨요. 전송된 데이터를 모델 학습에 쓸지는 각 계정의 데이터 설정이나 API 조직 설정을 따르니, 필요하면 먼저 확인하세요.",
    privacyChatGPT: "ChatGPT 데이터 설정",
    privacyOpenAI: "OpenAI 개인정보 처리방침",
    privacyClaude: "Claude 개인정보 설정",
    privacyCenter: "Anthropic 개인정보 센터",
    apiTerms: "API 이용 약관",
    copyrightNotice:
      "Kotonoha는 가지고 있는 만화를 직접 읽으려고 번역하는 도구예요. 번역한 결과물을 저작권자의 허락 없이 공유하거나 올리면 저작권 침해가 될 수 있어요. 무엇을 번역하고 어떻게 쓰는지에 대한 책임은 사용하는 사람에게 있어요.",
    understood: "확인했어요",
    // 4. 조합
    presetTitle: "기본 모델 조합",
    recommended: "추천",
    analysis: "분석",
    translation: "번역",
    apiRecommend: "API 키는 사용한 만큼 청구돼서 균형을 추천해요.",
    planRecommend: (plan: string) => `요금제(${plan})에 맞춰 추천했어요.`,
    presetHint: "가져오기 화면에서 작품마다 바꾸거나, 샘플 몇 쪽으로 조합을 비교해 볼 수 있어요.",
    gptRecommend: (label: string) => `GPT를 연결해서 ${label}을 추천했어요.`,
    gptPresets: "GPT로 번역해요.",
    needConnect: (co: string) => `${co}를 연결하면 고를 수 있어요.`,
    needAi: "AI를 연결하면 고를 수 있어요.",
    revokeUnconfirmed:
      "이 기기에서는 연결을 끊었지만, OpenAI가 로그인 정보 폐기를 확인해 주지 않았어요. ChatGPT 설정에서 Kotonoha 연결을 지워 주세요.",
    // 일반
    generalTitle: "일반",
    reduceTransparency: "투명도 줄이기",
    backdrop: "배경",
    backdropCover: "작품 표지 따라가기",
    backdropImage: "내 이미지",
    backdropNone: "기본",
    backdropCoverHelp: "작품을 열면 그 표지가 흐리게 배경이 돼요. 결과 보기는 표지 색만 써요.",
    backdropImageHelp: "고른 이미지를 모든 화면 뒤에 흐리게 깔아요. 결과 보기는 이미지 색만 써요.",
    backdropNoneHelp: "기본 배경을 써요.",
    backdropChange: "다른 이미지…",
    backdropRemove: "지우기",
    backdropBad: "이미지를 열 수 없어요. JPEG·PNG·WebP 파일을 골라 주세요.",
    reduceHelp: "유리 효과 대신 불투명한 바탕을 써요. 운영체제의 투명도 줄이기 설정도 따라요.",
    checkUpdates: "켤 때 새 버전 확인",
    checkUpdatesHelp: "GitHub에서 최신 릴리스를 확인해요. 계정이나 작품 정보는 보내지 않아요.",
    checkNow: "지금 확인",
    upToDate: (v: string) => `최신 버전이에요 (${v})`,
    checkingUpdate: "확인하는 중…",
    available: (v: string) => `새 버전 ${v}이 나왔어요.`,
    releaseNotes: "바뀐 점",
    downloadUpdate: "받기",
    openRelease: "릴리스 페이지 열기",
    downloadingUpdate: "받는 중…",
    installUpdate: "설치하고 앱 닫기",
    waitingJobs: "번역 작업이 끝나면 설치해요.",
    cancelWait: "미루기 취소",
    installingUpdate: "설치 파일을 열었어요. 앱이 닫혀요.",
    macInstall: "열린 창에서 Kotonoha를 응용 프로그램 폴더로 끌어다 놓으세요.",
    updateFailed: (e: string) => e,
    // 모델 관리
    modelsTitle: "모델과 글꼴",
    keptTitle: "보관한 설정집",
    keptLead: "서재에서 지운 작품이나 파일에서 가져온 설정집이에요. 같은 제목의 만화를 가져오면 이 설정집으로 이어서 번역해요.",
    keptMeta: (langs: string, date: string) => `${langs} · ${date}`,
    keptExport: "내보내기",
    keptDelete: "지우기",
    keptConfirm: (t: string) => `「${t}」 설정집을 지울까요?`,
    keptConfirmBody: "사람이 고친 이름 표기와 번역 방침까지 지워지고 되돌릴 수 없어요. 필요하면 먼저 내보내 두세요.",
    keptCancel: "취소",
    modelsLead: "번역에 쓰는 파일이에요. 받은 파일은 앱 데이터 폴더에 있어요. 지운 묶음은 그 언어를 번역할 때 다시 받아요.",
    packs: {
      base: "공통: 글자 감지 · 글자 분할 · 지우기(LaMa) · 말풍선 모양(SAM 2.1)",
      src_ja: "일본어 원문 인식",
      src_ko: "한국어 원문 인식",
      font_ko: "한국어 글꼴",
      font_ja: "일본어 글꼴",
      font_en: "영어 글꼴",
    } as Record<AssetPack["id"], string>,
    ready: "받음",
    partial: "일부만 있음",
    missing: "없음",
    verify: "확인",
    verified: "체크섬이 맞아요",
    verifyBad: (n: number) => `${n}개 파일이 손상되어 지웠어요. 다시 받으세요.`,
    get: "받기",
    downloading: (cur: string) => `받는 중 · ${cur}`,
    // 정보
    aboutTitle: "정보",
    version: (v: string) => `버전 ${v}`,
    license: "Kotonoha는 Apache-2.0 오픈소스예요.",
    source: "소스 코드와 릴리스",
    credits: "함께 쓰는 모델·글꼴·라이브러리",
    notices: "제3자 고지 전문",
    // 아래
    toLibrary: "서재로",
    remaining: (steps: string) => `${steps}${josa(steps)} 마치면 서재로 갈 수 있어요.`,
    close: "닫기",
  },
  en: {
    firstTitle: "Get started",
    settingsTitle: "Settings",
    firstLead: "Let's get everything ready for translating, one step at a time.",
    settingsLead: "Change the display, connection, model profile and model files.",
    language: "Language",
    auto: (name: string) => `Follow the system (${name})`,
    assetsTitle: "Download models and fonts",
    assetsReady: "The text detection, text mask and cleaning models are ready.",
    assetsLead: "Downloads the models that find and erase text, and the typesetting fonts. Pinned versions, checked by checksum.",
    assetsLater: "Languages you don't pick are downloaded automatically the first time you translate them.",
    sourceLangs: "Source",
    targetLangs: "Fonts for",
    fetch: (mb: string) => `Download (${mb})`,
    refetch: "Try again",
    fetchFailed: (e: string) => `Couldn't download: ${e}`,
    subscription: "Claude subscription (Claude Code)",
    apiKey: "API key",
    needClaudeCode: "Translating with a subscription needs Claude Code. Kotonoha downloads and runs Anthropic's official installer (claude.ai). No admin rights needed.",
    installConsent: "I agree to download the official installer and install Claude Code on this computer",
    installing: "Installing…",
    install: "Install Claude Code",
    installFailed: (e: string) => `Couldn't install: ${e}`,
    details: "Details",
    loggedIn: "Signed in",
    loginUntil: (d: string) => ` · signed in until ${d}`,
    expiring: "Your sign-in expires soon. Sign in again so translations don't stop.",
    relogin: "Sign in again",
    loginLead: "Sign in with a Claude subscription (Pro, Max, Team or Enterprise). The free plan doesn't include Claude Code.",
    loginWait: "Finish signing in in your browser and this continues on its own.",
    loginUrl: "If no browser opened, open this address:",
    codePlaceholder: "If the browser shows a code, paste it here",
    send: "Send",
    cancel: "Cancel",
    browserLogin: "Sign in with browser",
    loginFailed: (e: string) => `Couldn't sign in: ${e}`,
    keyLead: "Connect with an Anthropic API key (from console.anthropic.com). Usage is billed to the key. The key is stored only in this computer's keychain.",
    savedKey: (hint: string) => `Saved key ${hint}`,
    remove: "Remove",
    newKey: "Replace with a new key",
    checking: "Checking…",
    checkSave: "Check and save",
    limitNote: (app: string) => `Usage limits are shared with the ${app} app. Whatever Kotonoha uses comes out of what you can use in ${app}.`,
    aiTitle: "Connect AI",
    aiCaption: "Connect both and you can even pick models from different companies for analysis and translation.",
    aiLater: "You can change this later in Settings.",
    connected: "Connected",
    claudeHow: "Connect with a Claude subscription (Pro or higher) or an Anthropic API key.",
    gptHow: "Connect with a paid ChatGPT plan or an OpenAI API key.",
    chatgptLogin: "ChatGPT sign-in",
    gptLoginLead: "Sign in with a paid ChatGPT plan (Plus, Pro, Business and so on). The free plan can't be used.",
    disconnect: "Disconnect",
    reconnect: "Reconnect",
    gptKeyLead: "Connect with an OpenAI API key (from platform.openai.com). Usage is billed to the key. The key is stored only in this computer's keychain.",
    noticeTitle: "Data and copyright",
    dataNotice:
      "When translating, reduced page images, the recognized text, the work's title and author (read from the file names or ComicInfo.xml), the series bible, and the translations so far (both including your edits) are sent to the company of the model you picked (Anthropic for Claude, OpenAI for GPT). The app collects nothing else, and error logs stay on this computer. Whether sent data is used for model training follows each account's data settings or your API organization's settings, so check them first if it matters to you.",
    privacyChatGPT: "ChatGPT data controls",
    privacyOpenAI: "OpenAI privacy policy",
    privacyClaude: "Claude privacy settings",
    privacyCenter: "Anthropic Privacy Center",
    apiTerms: "API commercial terms",
    copyrightNotice:
      "Kotonoha is a tool for translating comics you own so you can read them yourself. Sharing or posting the translated results without the rights holder's permission may infringe copyright. You are responsible for what you translate and how you use it.",
    understood: "Got it",
    presetTitle: "Default model profile",
    recommended: "Recommended",
    analysis: "Analysis",
    translation: "Translation",
    apiRecommend: "API keys are billed by usage, so Balanced is recommended.",
    planRecommend: (plan: string) => `Recommended for your plan (${plan}).`,
    presetHint: "You can change it per work in the import screen, or compare profiles on a few sample pages.",
    gptRecommend: (label: string) => `GPT is connected, so ${label} is recommended.`,
    gptPresets: "Translates with GPT.",
    needConnect: (co: string) => `Connect ${co} to pick these.`,
    needAi: "Connect an AI to pick these.",
    revokeUnconfirmed:
      "Disconnected on this computer, but OpenAI didn't confirm revoking the sign-in. Remove Kotonoha in your ChatGPT settings.",
    generalTitle: "General",
    reduceTransparency: "Reduce transparency",
    backdrop: "Background",
    backdropCover: "Follow the cover",
    backdropImage: "My image",
    backdropNone: "Default",
    backdropCoverHelp: "Opening a work blurs its cover into the background. The result viewer uses only the cover's colors.",
    backdropImageHelp: "Blurs the image you chose behind every screen. The result viewer uses only its colors.",
    backdropNoneHelp: "Uses the default background.",
    backdropChange: "Choose another…",
    backdropRemove: "Remove",
    backdropBad: "Couldn't open that image. Choose a JPEG, PNG or WebP file.",
    reduceHelp: "Uses solid backgrounds instead of glass. The system's reduce transparency setting is followed too.",
    checkUpdates: "Check for updates at start",
    checkUpdatesHelp: "Looks up the latest release on GitHub. No account or work information is sent.",
    checkNow: "Check now",
    upToDate: (v: string) => `You're up to date (${v})`,
    checkingUpdate: "Checking…",
    available: (v: string) => `Version ${v} is available.`,
    releaseNotes: "What's new",
    downloadUpdate: "Download",
    openRelease: "Open the release page",
    downloadingUpdate: "Downloading…",
    installUpdate: "Install and quit",
    waitingJobs: "Installs when the running translation finishes.",
    cancelWait: "Don't wait",
    installingUpdate: "The installer is open. The app will close.",
    macInstall: "In the window that opened, drag Kotonoha into Applications.",
    updateFailed: (e: string) => e,
    modelsTitle: "Models and fonts",
    keptTitle: "Kept series bibles",
    keptLead: "Series bibles from works you removed or imported from a file. Import a comic with the same title and translation continues with its bible.",
    keptMeta: (langs: string, date: string) => `${langs} · ${date}`,
    keptExport: "Export",
    keptDelete: "Delete",
    keptConfirm: (t: string) => `Delete the series bible of “${t}”?`,
    keptConfirmBody: "Name spellings and translation policies you edited are deleted too and can't be restored. Export it first if you need it.",
    keptCancel: "Cancel",
    modelsLead: "Files used for translating, kept in the app data folder. A removed pack is downloaded again when you translate that language.",
    packs: {
      base: "Common: text detection · text mask · cleaning (LaMa) · bubble shape (SAM 2.1)",
      src_ja: "Japanese text recognition",
      src_ko: "Korean text recognition",
      font_ko: "Korean fonts",
      font_ja: "Japanese fonts",
      font_en: "English fonts",
    } as Record<AssetPack["id"], string>,
    ready: "Downloaded",
    partial: "Partly downloaded",
    missing: "Not downloaded",
    verify: "Verify",
    verified: "Checksums match",
    verifyBad: (n: number) => `${n} damaged files were removed. Download again.`,
    get: "Download",
    downloading: (cur: string) => `Downloading · ${cur}`,
    aboutTitle: "About",
    version: (v: string) => `Version ${v}`,
    license: "Kotonoha is open source under Apache-2.0.",
    source: "Source code and releases",
    credits: "Models, fonts and libraries used",
    notices: "Full third-party notices",
    toLibrary: "Go to library",
    remaining: (steps: string) => `Finish ${steps} to go to the library.`,
    close: "Close",
  },
  ja: {
    firstTitle: "はじめに",
    settingsTitle: "設定",
    firstLead: "翻訳に必要なものを順番に準備します。",
    settingsLead: "表示、接続、モデルの組み合わせ、モデルファイルを変更できます。",
    language: "表示言語",
    auto: (name: string) => `OSに合わせる (${name})`,
    assetsTitle: "モデルとフォントのダウンロード",
    assetsReady: "文字の検出・文字マスク・消去のモデルが準備できました。",
    assetsLead: "文字を見つけて消すモデルと、写植用のフォントをダウンロードします。検証済みのバージョンを取得し、チェックサムを確認します。",
    assetsLater: "選ばなかった言語は、その言語を初めて翻訳するときに自動でダウンロードします。",
    sourceLangs: "原文",
    targetLangs: "翻訳先のフォント",
    fetch: (mb: string) => `ダウンロード (${mb})`,
    refetch: "再試行",
    fetchFailed: (e: string) => `ダウンロードできませんでした: ${e}`,
    subscription: "Claude のサブスクリプション (Claude Code)",
    apiKey: "APIキー",
    needClaudeCode: "サブスクリプションで翻訳するには Claude Code が必要です。Anthropic の公式インストーラー (claude.ai) をダウンロードして実行します。管理者権限は不要です。",
    installConsent: "公式インストーラーをダウンロードし、このPCに Claude Code をインストールすることに同意します",
    installing: "インストール中…",
    install: "Claude Code をインストール",
    installFailed: (e: string) => `インストールできませんでした: ${e}`,
    details: "詳しい出力",
    loggedIn: "ログイン済み",
    loginUntil: (d: string) => ` · ログインは${d}まで`,
    expiring: "ログインの期限が近づいています。翻訳が止まらないよう、早めにログインし直してください。",
    relogin: "ログインし直す",
    loginLead: "Claude のサブスクリプション (Pro、Max、Team、Enterprise) のアカウントでログインします。無料プランには Claude Code が含まれません。",
    loginWait: "ブラウザでログインを終えると、自動で次に進みます。",
    loginUrl: "ブラウザが開かなかった場合は、このアドレスを開いてください:",
    codePlaceholder: "ブラウザにコードが表示されたら、ここに貼り付けてください",
    send: "送信",
    cancel: "キャンセル",
    browserLogin: "ブラウザでログイン",
    loginFailed: (e: string) => `ログインできませんでした: ${e}`,
    keyLead: "Anthropic の APIキー (console.anthropic.com で発行) で接続します。使った分だけキーに請求されます。キーはこのPCのキーチェーンにだけ保存します。",
    savedKey: (hint: string) => `保存済みのキー ${hint}`,
    remove: "削除",
    newKey: "新しいキーに変更",
    checking: "確認中…",
    checkSave: "確認して保存",
    limitNote: (app: string) => `使用上限は ${app} アプリと共有されます。Kotonoha が使った分だけ ${app} で使える量が減ります。`,
    aiTitle: "AI の接続",
    aiCaption: "両方つないでおくと、作品分析と翻訳に別の会社のモデルを選ぶこともできます。",
    aiLater: "あとから設定で変えられます。",
    connected: "接続済み",
    claudeHow: "Claude のサブスクリプション (Pro 以上) か Anthropic の APIキーで接続します。",
    gptHow: "ChatGPT の有料プランか OpenAI の APIキーで接続します。",
    chatgptLogin: "ChatGPT ログイン",
    gptLoginLead: "ChatGPT の有料プラン (Plus、Pro、Business など) のアカウントでログインします。無料プランでは使えません。",
    disconnect: "接続を解除",
    reconnect: "接続し直す",
    gptKeyLead: "OpenAI の APIキー (platform.openai.com で発行) で接続します。使った分だけキーに請求されます。キーはこのPCのキーチェーンにだけ保存します。",
    noticeTitle: "送信するデータと著作権",
    dataNotice:
      "翻訳するときに、縮小したページ画像、認識した文字、作品のタイトルと作者名 (ファイル名や ComicInfo.xml から読み取ったもの)、設定集の内容、これまでの翻訳 (どちらも自分で直したものを含む) が、選んだモデルの会社 (Claude は Anthropic、GPT は OpenAI) に送信されます。アプリはそれ以外を何も収集せず、エラーの記録もこのPCにだけ残します。送信したデータをモデルの学習に使うかどうかは、各アカウントのデータ設定または API の組織設定に従います。必要に応じて先に確認してください。",
    privacyChatGPT: "ChatGPT のデータコントロール",
    privacyOpenAI: "OpenAI プライバシーポリシー",
    privacyClaude: "Claude のプライバシー設定",
    privacyCenter: "Anthropic プライバシーセンター",
    apiTerms: "API 利用規約",
    copyrightNotice:
      "Kotonoha は、持っている漫画を自分で読むために翻訳するツールです。翻訳した結果を著作権者の許可なく共有・投稿すると、著作権の侵害になる場合があります。何を翻訳し、どう使うかの責任は利用者にあります。",
    understood: "確認しました",
    presetTitle: "既定のモデルの組み合わせ",
    recommended: "おすすめ",
    analysis: "分析",
    translation: "翻訳",
    apiRecommend: "APIキーは使った分だけ請求されるため、バランスをおすすめします。",
    planRecommend: (plan: string) => `プラン (${plan}) に合わせておすすめしました。`,
    presetHint: "取り込み画面で作品ごとに変えたり、数ページのサンプルで組み合わせを比較したりできます。",
    gptRecommend: (label: string) => `GPT を接続したので${label}をおすすめしました。`,
    gptPresets: "GPT で翻訳します。",
    needConnect: (co: string) => `${co} を接続すると選べます。`,
    needAi: "AI を接続すると選べます。",
    revokeUnconfirmed: "このパソコンでは接続を解除しましたが、OpenAI がログイン情報の破棄を確認しませんでした。ChatGPT の設定で Kotonoha を削除してください。",
    generalTitle: "一般",
    reduceTransparency: "透明度を下げる",
    backdrop: "背景",
    backdropCover: "作品の表紙に合わせる",
    backdropImage: "自分の画像",
    backdropNone: "標準",
    backdropCoverHelp: "作品を開くと、その表紙がぼかした背景になります。結果ビューは表紙の色だけを使います。",
    backdropImageHelp: "選んだ画像をすべての画面の後ろにぼかして敷きます。結果ビューは画像の色だけを使います。",
    backdropNoneHelp: "標準の背景を使います。",
    backdropChange: "別の画像…",
    backdropRemove: "削除",
    backdropBad: "画像を開けません。JPEG・PNG・WebP ファイルを選んでください。",
    reduceHelp: "ガラス効果の代わりに不透明な背景を使います。OSの「透明度を下げる」設定にも従います。",
    checkUpdates: "起動時に新しいバージョンを確認",
    checkUpdatesHelp: "GitHub で最新のリリースを確認します。アカウントや作品の情報は送りません。",
    checkNow: "今すぐ確認",
    upToDate: (v: string) => `最新のバージョンです (${v})`,
    checkingUpdate: "確認中…",
    available: (v: string) => `新しいバージョン ${v} があります。`,
    releaseNotes: "変更点",
    downloadUpdate: "ダウンロード",
    openRelease: "リリースページを開く",
    downloadingUpdate: "ダウンロード中…",
    installUpdate: "インストールして終了",
    waitingJobs: "実行中の翻訳が終わったらインストールします。",
    cancelWait: "待たない",
    installingUpdate: "インストーラーを開きました。アプリを終了します。",
    macInstall: "開いたウィンドウで Kotonoha を「アプリケーション」フォルダーにドラッグしてください。",
    updateFailed: (e: string) => e,
    modelsTitle: "モデルとフォント",
    keptTitle: "保管した設定集",
    keptLead: "ライブラリから削除した作品や、ファイルから読み込んだ設定集です。同じタイトルの漫画を読み込むと、この設定集で続けて翻訳します。",
    keptMeta: (langs: string, date: string) => `${langs} · ${date}`,
    keptExport: "書き出す",
    keptDelete: "削除",
    keptConfirm: (t: string) => `「${t}」の設定集を削除しますか?`,
    keptConfirmBody: "直した名前の表記や翻訳方針も削除され、元に戻せません。必要なら先に書き出してください。",
    keptCancel: "キャンセル",
    modelsLead: "翻訳に使うファイルです。アプリのデータフォルダーにあります。削除したものは、その言語を翻訳するときに再びダウンロードします。",
    packs: {
      base: "共通: 文字の検出 · 文字マスク · 消去 (LaMa) · 吹き出しの形 (SAM 2.1)",
      src_ja: "日本語の文字認識",
      src_ko: "韓国語の文字認識",
      font_ko: "韓国語フォント",
      font_ja: "日本語フォント",
      font_en: "英語フォント",
    } as Record<AssetPack["id"], string>,
    ready: "ダウンロード済み",
    partial: "一部のみ",
    missing: "未ダウンロード",
    verify: "確認",
    verified: "チェックサムは一致しています",
    verifyBad: (n: number) => `破損したファイル${n}個を削除しました。再度ダウンロードしてください。`,
    get: "ダウンロード",
    downloading: (cur: string) => `ダウンロード中 · ${cur}`,
    aboutTitle: "情報",
    version: (v: string) => `バージョン ${v}`,
    license: "Kotonoha は Apache-2.0 のオープンソースです。",
    source: "ソースコードとリリース",
    credits: "使用しているモデル・フォント・ライブラリ",
    notices: "サードパーティ通知の全文",
    toLibrary: "ライブラリへ",
    remaining: (steps: string) => `${steps}を済ませるとライブラリへ進めます。`,
    close: "閉じる",
  },
});

/** 모델·글꼴·라이브러리 (정보 화면). 라이선스는 docs/research와 assets.py에서 확인한 것 */
const CREDITS: [string, string, string][] = [
  ["comic-text-and-bubble-detector", "Apache-2.0", "https://huggingface.co/ogkalu/comic-text-and-bubble-detector"],
  ["Baberu OCR", "Apache-2.0", "https://huggingface.co/genshiai-daichi/baberu-ocr"],
  ["PP-OCRv5", "Apache-2.0", "https://github.com/PaddlePaddle/PaddleOCR"],
  ["comic-text-mask", "MIT", "https://huggingface.co/DeWoke/comic-text-mask-onnx"],
  ["LaMa (manga)", "Apache-2.0", "https://huggingface.co/ogkalu/lama-manga-onnx-dynamic"],
  ["SAM 2.1 hiera-small (Meta, onnx-community)", "Apache-2.0", "https://huggingface.co/onnx-community/sam2.1-hiera-small-ONNX"],
  ["Noto Serif KR · Noto Sans KR (본명조·본고딕)", "OFL-1.1", "https://github.com/notofonts/noto-cjk"],
  ["Black Han Sans (검은고딕)", "OFL-1.1", "https://fonts.google.com/specimen/Black+Han+Sans"],
  ["源暎アンチック (GenEi Antique)", "OFL-1.1", "https://okoneya.jp/font/genei-antique.html"],
  ["Comic Neue", "OFL-1.1", "https://comicneue.com"],
  ["ONNX Runtime", "MIT", "https://onnxruntime.ai"],
  ["OpenCV", "Apache-2.0", "https://opencv.org"],
  ["Pillow", "MIT-CMU", "https://python-pillow.org"],
  ["NumPy", "BSD-3-Clause", "https://numpy.org"],
  ["fontTools", "MIT", "https://github.com/fonttools/fonttools"],
  ["FastAPI · Uvicorn", "MIT · BSD-3-Clause", "https://fastapi.tiangolo.com"],
  ["pywebview", "BSD-3-Clause", "https://pywebview.flowrl.com"],
  ["Anthropic Python SDK", "Apache-2.0", "https://github.com/anthropics/anthropic-sdk-python"],
  ["keyring", "MIT", "https://github.com/jaraco/keyring"],
  ["React · TanStack Query", "MIT", "https://react.dev"],
];

/** 화면 언어에 맞춰 처음 받을 묶음 (대부분 일본 만화를 한국어로, 영어 화면이면 영어로, 일본어 화면이면 한국 웹툰을 일본어로) */
const DEFAULT_PACKS: Record<UiLang, AssetPack["id"][]> = {
  ko: ["src_ja", "font_ko"],
  en: ["src_ja", "font_en"],
  ja: ["src_ko", "font_ja"],
};

function useAct() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ path, method = "POST", json }: { path: string; method?: string; json?: unknown }) =>
      api<Connect>(path, { method, json }),
    onSuccess: (d) => {
      if (d && "connection" in d) qc.setQueryData(["connect"], d);
      qc.invalidateQueries({ queryKey: ["status"] });
    },
  });
}
type Act = ReturnType<typeof useAct>;

function Step({ n, title, done, children }: { n: number; title: string; done: boolean; children: ReactNode }) {
  return (
    <section className={`glass setup-step${done ? " done" : ""}`}>
      <div className="setup-num">{done ? <Icon name="check" size={16} /> : n}</div>
      <div className="setup-body">
        <h2>{title}</h2>
        {children}
      </div>
    </section>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="glass setup-step settings-sec">
      <div className="setup-body">
        <h2>{title}</h2>
        {children}
      </div>
    </section>
  );
}

function Log({ text }: { text: string }) {
  const m = useT(M);
  if (!text.trim()) return null;
  return (
    <details className="setup-log">
      <summary className="muted small">{m.details}</summary>
      <pre>{text.trim().split("\n").slice(-20).join("\n")}</pre>
    </details>
  );
}

function ext(href: string, label: string) {
  return (
    <a href={href} target="_blank" rel="noreferrer" className="ext-link">
      {label}
    </a>
  );
}

// ---------- 일반 ----------
function LanguagePicker({ c, act }: { c: Connect; act: Act }) {
  const m = useT(M);
  const detected = (navigator.languages?.[0] || navigator.language || "").slice(0, 2);
  const sys = UI_LANGS.includes(detected as UiLang) ? UI_LANG_NAME[detected as UiLang] : "English";
  return (
    <label className="settings-row">
      <span>{m.language}</span>
      <select
        className="field"
        value={c.ui_lang}
        onChange={(e) => {
          const v = e.target.value as UiLang | "";
          setUiLang(v);
          act.mutate({ path: "/connect", method: "PATCH", json: { ui_lang: v } });
        }}
      >
        <option value="">{m.auto(sys)}</option>
        {UI_LANGS.map((l) => (
          <option key={l} value={l}>
            {UI_LANG_NAME[l]}
          </option>
        ))}
      </select>
    </label>
  );
}

function BackdropPicker({ c }: { c: Connect }) {
  const m = useT(M);
  const act = useAct(); // 이 칸만의 오류를 보이려고 따로 둔다
  const { data: status } = useStatus();
  const canPick = !!status?.can_pick;
  const choose = () => act.mutate({ path: "/backdrop/pick" });
  const help = { cover: m.backdropCoverHelp, image: m.backdropImageHelp, none: m.backdropNoneHelp }[c.backdrop];
  return (
    <div className="setup-backdrop">
      <label className="settings-row">
        <span>{m.backdrop}</span>
        <select
          className="field"
          value={c.backdrop}
          onChange={(e) => {
            const v = e.target.value as BackdropPref;
            // 고른 이미지가 없으면 바로 고르게 한다. 취소하면 그대로 (값은 서버를 따른다)
            if (v === "image" && !c.backdrop_image) choose();
            else act.mutate({ path: "/connect", method: "PATCH", json: { backdrop: v } });
          }}
        >
          <option value="cover">{m.backdropCover}</option>
          <option value="image" disabled={!canPick && !c.backdrop_image}>
            {m.backdropImage}
          </option>
          <option value="none">{m.backdropNone}</option>
        </select>
      </label>
      <div className="small muted">{help}</div>
      {c.backdrop === "image" && c.backdrop_image && (
        <div className="row gap-sm">
          <img className="backdrop-thumb" src={backdropImageUrl(c.backdrop_image)} alt="" />
          <Button size="sm" onClick={choose} disabled={!canPick || act.isPending}>
            {m.backdropChange}
          </Button>
          <Button size="sm" onClick={() => act.mutate({ path: "/backdrop/image", method: "DELETE" })} disabled={act.isPending}>
            {m.backdropRemove}
          </Button>
        </div>
      )}
      {act.isError && <div className="small err">{m.backdropBad}</div>}
    </div>
  );
}

function UpdateBox({ c, act }: { c: Connect; act: Act }) {
  const m = useT(M);
  const qc = useQueryClient();
  const { data: u } = useUpdate();
  const run = useMutation({
    mutationFn: (action: string) => api<Update>(`/update/${action}`, { method: "POST" }),
    onSuccess: (d) => qc.setQueryData(["update"], d),
  });
  const mac = navigator.userAgent.includes("Mac");
  return (
    <div className="setup-col">
      <label className="check-line">
        <input
          type="checkbox"
          checked={c.check_updates}
          onChange={(e) => act.mutate({ path: "/connect", method: "PATCH", json: { check_updates: e.target.checked } })}
        />
        <span>
          {m.checkUpdates}
          <span className="small muted"> · {m.checkUpdatesHelp}</span>
        </span>
      </label>
      {u && (
        <div className="update-box">
          {u.state === "available" && u.latest ? (
            <>
              <div className="setup-ok">
                <Icon name="alert" size={16} /> {m.available(u.latest.version)}
              </div>
              {u.latest.notes && (
                <details className="setup-log">
                  <summary className="muted small">{m.releaseNotes}</summary>
                  <pre>{u.latest.notes}</pre>
                </details>
              )}
              <div className="row gap-sm">
                <Button kind="primary" size="sm" onClick={() => run.mutate("download")}>
                  {u.can_install ? m.downloadUpdate : m.openRelease}
                </Button>
              </div>
            </>
          ) : u.state === "downloading" ? (
            <>
              <Progress value={u.total_bytes ? u.done_bytes / u.total_bytes : 0} status="running" />
              <div className="muted small">
                {m.downloadingUpdate} {MB(u.done_bytes)} / {MB(u.total_bytes)}
              </div>
            </>
          ) : u.state === "ready" ? (
            <div className="row gap-sm">
              <Button kind="primary" size="sm" onClick={() => run.mutate("install")}>
                {m.installUpdate}
              </Button>
              {mac && <span className="small muted">{m.macInstall}</span>}
            </div>
          ) : u.state === "waiting" ? (
            <div className="row gap-sm">
              <span className="spinner" /> <span className="small">{m.waitingJobs}</span>
              <Button size="sm" kind="plain" onClick={() => run.mutate("cancel")}>
                {m.cancelWait}
              </Button>
            </div>
          ) : u.state === "installing" ? (
            <div className="small">{m.installingUpdate}</div>
          ) : (
            <div className="row gap-sm">
              <Button size="sm" onClick={() => run.mutate("check")} disabled={u.state === "checking" || run.isPending}>
                {u.state === "checking" || run.isPending ? m.checkingUpdate : m.checkNow}
              </Button>
              {u.state === "none" && <span className="small muted">{m.upToDate(u.current)}</span>}
              {u.state === "failed" && <span className="small err">{m.updateFailed(u.error)}</span>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function General({ c, act }: { c: Connect; act: Act }) {
  const m = useT(M);
  return (
    <div className="setup-col">
      <LanguagePicker c={c} act={act} />
      <BackdropPicker c={c} />
      <label className="check-line">
        <input
          type="checkbox"
          checked={c.reduce_transparency}
          onChange={(e) => act.mutate({ path: "/connect", method: "PATCH", json: { reduce_transparency: e.target.checked } })}
        />
        <span>
          {m.reduceTransparency}
          <span className="small muted"> · {m.reduceHelp}</span>
        </span>
      </label>
      <UpdateBox c={c} act={act} />
    </div>
  );
}

// ---------- 모델 ----------
function FirstAssets({ c, act }: { c: Connect; act: Act }) {
  const m = useT(M);
  const a = c.assets;
  const [picked, setPicked] = useState<AssetPack["id"][]>(DEFAULT_PACKS[uiLang()]);
  const packs = Object.fromEntries(a.packs.map((p) => [p.id, p])) as Record<AssetPack["id"], AssetPack>;
  const chosen: AssetPack["id"][] = ["base", ...picked];
  const bytes = chosen.reduce((n, id) => n + (packs[id]?.missing_bytes ?? 0), 0);
  const toggle = (id: AssetPack["id"]) => setPicked(picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id]);
  const box = (id: AssetPack["id"], label: string) => (
    <label key={id} className="check-line">
      <input type="checkbox" checked={picked.includes(id) || !!packs[id]?.ready} disabled={!!packs[id]?.ready} onChange={() => toggle(id)} />
      <span>
        {label}
        {packs[id] && !packs[id].ready && <span className="small muted"> · {MB(packs[id].missing_bytes)}</span>}
      </span>
    </label>
  );
  if (a.state === "running")
    return (
      <div className="setup-col">
        <Progress value={a.total_bytes ? a.done_bytes / a.total_bytes : 0} status="running" />
        <div className="muted small">
          {MB(a.done_bytes)} / {MB(a.total_bytes)} · {a.current.split("/").pop()}
        </div>
      </div>
    );
  return (
    <div className="setup-col">
      {packs.base?.ready ? (
        <div className="setup-ok">
          <Icon name="check" size={16} /> {m.assetsReady}
        </div>
      ) : (
        <p>{m.assetsLead}</p>
      )}
      <div className="pack-pick">
        <span className="small muted">{m.sourceLangs}</span>
        {box("src_ja", LANG_LABEL.ja)}
        {box("src_ko", LANG_LABEL.ko)}
      </div>
      <div className="pack-pick">
        <span className="small muted">{m.targetLangs}</span>
        {box("font_ko", LANG_LABEL.ko)}
        {box("font_en", LANG_LABEL.en)}
        {box("font_ja", LANG_LABEL.ja)}
      </div>
      <div className="row gap-sm">
        {bytes > 0 && (
          <Button kind="primary" icon="plus" onClick={() => act.mutate({ path: "/assets/fetch", json: { packs: chosen } })}>
            {a.state === "failed" ? m.refetch : m.fetch(MB(bytes))}
          </Button>
        )}
        <span className="small muted">{m.assetsLater}</span>
      </div>
      {a.state === "failed" && <div className="err small">{m.fetchFailed(a.error)}</div>}
    </div>
  );
}

function Models({ c, act }: { c: Connect; act: Act }) {
  const m = useT(M);
  const a = c.assets;
  const [note, setNote] = useState<Record<string, string>>({});
  const verify = useMutation({
    mutationFn: (id: string) => api<Connect & { bad: string[] }>(`/assets/${id}/verify`, { method: "POST" }),
    onSuccess: (d, id) => setNote((n) => ({ ...n, [id]: d.bad.length ? m.verifyBad(d.bad.length) : m.verified })),
  });
  const busy = a.state === "running";
  return (
    <div className="setup-col">
      <p className="small muted">{m.modelsLead}</p>
      {busy && (
        <>
          <Progress value={a.total_bytes ? a.done_bytes / a.total_bytes : 0} status="running" />
          <div className="muted small">{m.downloading(a.current.split("/").pop() ?? "")}</div>
        </>
      )}
      <div className="pack-list">
        {a.packs.map((p) => (
          <div key={p.id} className="pack-row">
            <div className="grow min0">
              <div>
                {m.packs[p.id]} <span className="muted small">· {MB(p.size)}</span>
              </div>
              <div className="small muted ellipsis">
                {[...new Set(p.files.map((f) => f.license))].join(", ")} · {[...new Set(p.files.map((f) => f.source))].join(", ")}
              </div>
              {note[p.id] && <div className="small">{note[p.id]}</div>}
            </div>
            <span className={`small ${p.ready ? "ok-text" : "muted"}`}>{p.ready ? m.ready : p.partial ? m.partial : m.missing}</span>
            <div className="row gap-sm">
              {!p.ready && (
                <Button size="sm" disabled={busy} onClick={() => act.mutate({ path: "/assets/fetch", json: { packs: [p.id] } })}>
                  {m.get}
                </Button>
              )}
              {(p.ready || p.partial) && (
                <>
                  <Button size="sm" kind="plain" disabled={busy || verify.isPending} onClick={() => verify.mutate(p.id)}>
                    {m.verify}
                  </Button>
                  <Button size="sm" kind="plain" disabled={busy} onClick={() => act.mutate({ path: `/assets/${p.id}`, method: "DELETE" })}>
                    {m.remove}
                  </Button>
                </>
              )}
            </div>
          </div>
        ))}
      </div>
      {a.state === "failed" && <div className="err small">{m.fetchFailed(a.error)}</div>}
    </div>
  );
}

// ---------- 연결 ----------
// ---------- 연결 (Claude·GPT 공용 부품: 같은 상황은 같은 모양과 같은 문구) ----------
type Co = "claude" | "gpt";
const APP_OF: Record<Co, string> = { claude: "Claude", gpt: "ChatGPT" };

/** 연결 방법: 요금제 로그인 | API 키 */
function MethodPicker({ value, login, onChange }: { value: string; login: [string, string]; onChange: (v: string) => void }) {
  const m = useT(M);
  return (
    <Segmented
      value={value}
      options={[
        { value: login[0], label: login[1] },
        { value: "api_key", label: m.apiKey },
      ]}
      onChange={onChange}
    />
  );
}

/** 연결된 상태 한 줄 */
function OkLine({ children }: { children: ReactNode }) {
  return (
    <div className="setup-ok">
      <Icon name="check" size={16} /> {children}
    </div>
  );
}

/** 요금제 연결의 한도 안내 (API 키에는 없다) */
function LimitNote({ co }: { co: Co }) {
  const m = useT(M);
  return <div className="small muted">{m.limitNote(APP_OF[co])}</div>;
}

/** 브라우저 로그인 기다리기: 스피너, 열리지 않았을 때의 주소, (Claude: 코드 칸) 취소 */
function WaitLogin({ url, onCancel, children }: { url: string; onCancel: () => void; children?: ReactNode }) {
  const m = useT(M);
  return (
    <>
      <div className="setup-wait">
        <span className="spinner" /> {m.loginWait}
      </div>
      {url && (
        <div className="small muted">
          {m.loginUrl} <span className="setup-url">{url}</span>
        </div>
      )}
      <div className="row gap-sm">
        {children}
        <Button size="sm" kind="plain" onClick={onCancel}>
          {m.cancel}
        </Button>
      </div>
    </>
  );
}

function LoginFailed({ error }: { error: string }) {
  const m = useT(M);
  return <div className="err small">{m.loginFailed(error)}</div>;
}

/** 연결된 요금제: 상태 줄(…· 로그인은 …까지) → (곧 만료) → 한도 → (다시 로그인 실패) → [다시 로그인] [연결 끊기] */
function ConnectedBox({
  co,
  line,
  expiresAt,
  expiring,
  login,
  onRelogin,
  onDisconnect,
}: {
  co: Co;
  line: ReactNode;
  expiresAt?: number;
  expiring?: boolean;
  login: { state: string; error: string };
  onRelogin: () => void;
  onDisconnect: () => void;
}) {
  const m = useT(M);
  return (
    <div className="setup-col">
      <OkLine>
        {line}
        {expiresAt && <span className="muted">{m.loginUntil(date(expiresAt))}</span>}
      </OkLine>
      {expiring && <div className="warn-text small">{m.expiring}</div>}
      <LimitNote co={co} />
      {login.state === "failed" && <LoginFailed error={login.error} />}
      <div className="row gap-sm">
        <Button size="sm" onClick={onRelogin} disabled={login.state === "running"}>
          {m.relogin}
        </Button>
        <Button size="sm" onClick={onDisconnect}>
          {m.disconnect}
        </Button>
      </div>
    </div>
  );
}

/** 아직 로그인하지 않은 요금제 연결: 안내 → 한도 → (실패) → 브라우저로 로그인. 기다리는 동안은 WaitLogin만 */
function LoginBox({
  co,
  lead,
  login,
  busy = false,
  startLabel,
  onStart,
  onCancel,
  waitExtra,
}: {
  co: Co;
  lead: string;
  login: { state: string; url: string; error: string };
  busy?: boolean;
  startLabel?: string;
  onStart: () => void;
  onCancel: () => void;
  waitExtra?: ReactNode;
}) {
  const m = useT(M);
  if (login.state === "waiting")
    return (
      <div className="setup-col">
        <WaitLogin url={login.url} onCancel={onCancel}>
          {waitExtra}
        </WaitLogin>
      </div>
    );
  return (
    <div className="setup-col">
      <p>{lead}</p>
      <LimitNote co={co} />
      {login.state === "failed" && <LoginFailed error={login.error} />}
      <div className="row gap-sm">
        <Button kind="primary" onClick={onStart} disabled={busy}>
          {login.state === "failed" ? m.relogin : (startLabel ?? m.browserLogin)}
        </Button>
        {busy && <span className="spinner" />}
      </div>
    </div>
  );
}

/** API 키 칸: 안내, 저장된 키, 새 키 넣기 (확인하고 저장) */
function ApiKeyBox({
  lead,
  placeholder,
  saved,
  path,
  act,
}: {
  lead: string;
  placeholder: string;
  saved: { saved: boolean; hint: string };
  path: string;
  act: Act;
}) {
  const m = useT(M);
  const [key, setKey] = useState("");
  return (
    <div className="setup-col">
      <p>{lead}</p>
      {saved.saved && (
        <OkLine>
          {m.savedKey(saved.hint)}
          <Button size="sm" kind="plain" onClick={() => act.mutate({ path, method: "DELETE" })}>
            {m.remove}
          </Button>
        </OkLine>
      )}
      <div className="row gap-sm">
        <input
          className="field grow"
          type="password"
          autoComplete="off"
          value={key}
          onChange={(e) => setKey(e.target.value)}
          placeholder={saved.saved ? m.newKey : placeholder}
        />
        <Button
          kind="primary"
          size="sm"
          disabled={!key.trim() || act.isPending}
          onClick={() => act.mutate({ path, method: "PUT", json: { key } }, { onSuccess: () => setKey("") })}
        >
          {act.isPending ? m.checking : m.checkSave}
        </Button>
      </div>
    </div>
  );
}

function ClaudeCode({ c, act }: { c: Connect; act: Act }) {
  const m = useT(M);
  const [code, setCode] = useState("");
  const [consent, setConsent] = useState(false);
  const cl = c.claude;
  const planLabel = PLAN_LABEL[cl.plan ?? ""] ?? (cl.plan || cl.subscription || m.loggedIn);
  if (!cl.installed) {
    const busy = c.install.state === "running";
    return (
      <div className="setup-col">
        <p>{m.needClaudeCode}</p>
        <label className="check-line small">
          <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} disabled={busy} />
          <span>{m.installConsent}</span>
        </label>
        <div className="row gap-sm">
          <Button kind="primary" icon="plus" disabled={!consent || busy} onClick={() => act.mutate({ path: "/connect/install" })}>
            {busy ? m.installing : m.install}
          </Button>
          {busy && <span className="spinner" />}
        </div>
        {c.install.state === "failed" && <div className="err small">{m.installFailed(c.install.error)}</div>}
        <Log text={c.install.output} />
      </div>
    );
  }
  const L = c.login;
  const setOff = (off: boolean) => act.mutate({ path: "/connect", method: "PATCH", json: { claude_off: off } });
  if (cl.logged_in && !c.claude_off && L.state !== "waiting") {
    return (
      <ConnectedBox
        co="claude"
        line={`Claude Code ${cl.version} · ${planLabel}`}
        expiresAt={cl.expires_at}
        expiring={cl.expiring}
        login={L}
        onRelogin={() => act.mutate({ path: "/connect/login" })}
        onDisconnect={() => setOff(true)}
      />
    );
  }
  // 끊었지만 Claude Code에는 로그인돼 있다: 브라우저 없이 다시 연결만
  const quick = cl.logged_in && c.claude_off;
  return (
    <LoginBox
      co="claude"
      lead={m.loginLead}
      login={L}
      busy={L.state === "running"}
      startLabel={quick ? m.reconnect : undefined}
      onStart={() => (quick ? setOff(false) : act.mutate({ path: "/connect/login" }))}
      onCancel={() => act.mutate({ path: "/connect/login", method: "DELETE" })}
      waitExtra={
        <>
          <input className="field grow" value={code} onChange={(e) => setCode(e.target.value)} placeholder={m.codePlaceholder} />
          <Button size="sm" onClick={() => act.mutate({ path: "/connect/login/code", json: { code } })} disabled={!code.trim()}>
            {m.send}
          </Button>
        </>
      }
    />
  );
}

function ChatGPT({ c, act }: { c: Connect; act: Act }) {
  const m = useT(M);
  const g = c.openai.chatgpt;
  const L = g.login;
  if (g.connected && L.state !== "waiting") {
    return (
      <ConnectedBox
        co="gpt"
        line={`ChatGPT${g.account ? ` · ${g.account}` : ""}`}
        expiresAt={g.expires_at}
        expiring={g.expiring}
        login={L}
        onRelogin={() => act.mutate({ path: "/connect/chatgpt" })}
        onDisconnect={() => act.mutate({ path: "/connect/chatgpt", method: "DELETE" })}
      />
    );
  }
  return (
    <>
      {g.revoke_unconfirmed && <div className="warn-text small">{m.revokeUnconfirmed}</div>}
      <LoginBox
        co="gpt"
        lead={m.gptLoginLead}
        login={L}
        onStart={() => act.mutate({ path: "/connect/chatgpt" })}
        onCancel={() => act.mutate({ path: "/connect/chatgpt/login", method: "DELETE" })}
      />
    </>
  );
}

function ClaudeConnect({ c, act }: { c: Connect; act: Act }) {
  const m = useT(M);
  return (
    <>
      <MethodPicker
        value={c.connection}
        login={["claude_code", m.subscription]}
        onChange={(v) => act.mutate({ path: "/connect", method: "PATCH", json: { connection: v } })}
      />
      {c.connection === "claude_code" ? (
        <ClaudeCode c={c} act={act} />
      ) : (
        <ApiKeyBox lead={m.keyLead} placeholder="sk-ant-…" saved={c.api_key} path="/connect/api-key" act={act} />
      )}
    </>
  );
}

function GptConnect({ c, act }: { c: Connect; act: Act }) {
  const m = useT(M);
  // 아직 고르지 않았으면 ChatGPT 로그인을 먼저 보여 준다 (고르는 순간 저장)
  const method = c.openai.connection || "chatgpt";
  return (
    <>
      <MethodPicker
        value={method}
        login={["chatgpt", m.chatgptLogin]}
        onChange={(v) => act.mutate({ path: "/connect", method: "PATCH", json: { openai: v } })}
      />
      {method === "chatgpt" ? (
        <ChatGPT c={c} act={act} />
      ) : (
        <ApiKeyBox lead={m.gptKeyLead} placeholder="sk-…" saved={c.openai.api_key} path="/connect/openai-key" act={act} />
      )}
    </>
  );
}

/** 회사 이름 옆의 모델들: GPT-6.2 Astra · Sol · GPT-6.1 Terra (같은 판이면 앞을 생략) */
function modelsLine(ps: PresetInfo[]) {
  let prev = "";
  return presetModels(ps)
    .map((id) => {
      const full = modelFullLabel(id);
      const ver = full.startsWith("GPT-") ? full.split(" ")[0] : "";
      const out = ver && ver === prev ? modelLabel(id) : full;
      prev = ver;
      return out;
    })
    .join(" · ");
}

/** AI 연결 (시작하기 2단계와 설정이 같다): 회사를 고르고 그 회사의 연결 칸. 회사가 늘어도 카드만 는다 */
function AiConnect({ c, act, first }: { c: Connect; act: Act; first: boolean }) {
  const m = useT(M);
  const [co, setCo] = useState<Co>(c.openai.ready && !c.claude_ready ? "gpt" : "claude");
  const card = (id: Co, name: string, models: string, how: string, ready: boolean) => (
    <button key={id} type="button" className={`preset-card${co === id ? " on" : ""}`} onClick={() => setCo(id)}>
      <div className="row gap-sm baseline">
        <b>{name}</b>
        {ready && <span className="lang-tag ok-tag">{m.connected}</span>}
      </div>
      <div className="small muted">{models}</div>
      <div className="small">{how}</div>
    </button>
  );
  return (
    <>
      <div className="preset-cards">
        {card("claude", "Claude", modelsLine(c.presets), m.claudeHow, c.claude_ready)}
        {card("gpt", "GPT", modelsLine(c.gpt_presets), m.gptHow, c.openai.ready)}
      </div>
      <div className="small muted">
        {m.aiCaption}
        {first && ` ${m.aiLater}`}
      </div>
      {co === "claude" ? <ClaudeConnect c={c} act={act} /> : <GptConnect c={c} act={act} />}
    </>
  );
}

// ---------- 안내 ----------
function Notice({ c, act, confirm }: { c: Connect; act: Act; confirm: boolean }) {
  const m = useT(M);
  return (
    <div className="setup-col">
      <p>{m.dataNotice}</p>
      <div className="row gap wrap small">
        {ext("https://claude.ai/settings/data-privacy-controls", m.privacyClaude)}
        {ext("https://privacy.claude.com/", m.privacyCenter)}
        {ext("https://www.anthropic.com/legal/commercial-terms", m.apiTerms)}
        {ext("https://chatgpt.com/#settings/DataControls", m.privacyChatGPT)}
        {ext("https://openai.com/policies/privacy-policy/", m.privacyOpenAI)}
      </div>
      <p>{m.copyrightNotice}</p>
      {confirm && !c.notice_seen && (
        <div className="row gap-sm">
          <Button kind="primary" onClick={() => act.mutate({ path: "/connect", method: "PATCH", json: { notice_seen: true } })}>
            {m.understood}
          </Button>
        </div>
      )}
    </div>
  );
}

function Presets({ c, act }: { c: Connect; act: Act }) {
  const m = useT(M);
  const planLabel = PLAN_LABEL[c.claude.plan ?? ""] ?? (c.claude.plan || c.claude.subscription || m.loggedIn);
  // 고른 탭이 없으면 지금 기본 조합의 회사 (연결하면서 추천이 바뀌면 따라간다)
  const [picked, setCo] = useState<Co | null>(null);
  const co: Co = picked ?? (c.preset.startsWith("gpt-") ? "gpt" : "claude");
  const list = co === "gpt" ? c.gpt_presets : c.presets;
  // 두 회사가 같은 규칙: 연결된 회사의 조합만 고를 수 있다 (QA 12-09: 전에는 아무것도 연결되지 않으면 Claude 것만 켜져 있었다)
  const usable = co === "gpt" ? c.openai.ready : c.claude_ready;
  const rec = c.gpt_presets.find((p) => p.id === c.recommended);
  const caption = !usable
    ? c.claude_ready || c.openai.ready
      ? m.needConnect(co === "gpt" ? "GPT" : "Claude")
      : m.needAi
    : co === "gpt"
      ? rec && !c.claude_ready
        ? m.gptRecommend(rec.label)
        : m.gptPresets
      : c.connection === "api_key"
        ? m.apiRecommend
        : m.planRecommend(planLabel);
  return (
    <div className="setup-col">
      <div className="row">
        <Segmented
          value={co}
          options={[
            { value: "claude", label: "Claude" },
            { value: "gpt", label: "GPT" },
          ]}
          onChange={(v) => setCo(v as Co)}
        />
      </div>
      <div className="preset-cards">
        {list.map((p) => (
          <button
            key={p.id}
            type="button"
            disabled={!usable}
            className={`preset-card${c.preset === p.id && !c.custom ? " on" : ""}`}
            onClick={() => act.mutate({ path: "/connect", method: "PATCH", json: { preset: p.id, custom: null } })}
          >
            <div className="row gap-sm baseline">
              <b>{p.label}</b>
              {p.id === c.recommended && <span className="lang-tag">{m.recommended}</span>}
            </div>
            <div className="small muted">
              {m.analysis} {comboLabel(p.analysis)} · {m.translation} {comboLabel(p.translation)}
            </div>
            <div className="small">{phrase(p.help)}</div>
          </button>
        ))}
      </div>
      <div className="small muted">
        {caption} {usable && m.presetHint}
      </div>
    </div>
  );
}

function Notices() {
  const m = useT(M);
  const [text, setText] = useState<string | null>(null);
  return (
    <details
      className="setup-log"
      onToggle={(e) => {
        if ((e.target as HTMLDetailsElement).open && text === null)
          fetch("/api/notices", { headers: { "X-Kotonoha-Token": token } })
            .then((r) => r.text())
            .then(setText, () => setText(""));
      }}
    >
      <summary className="muted small">{m.notices}</summary>
      <pre className="notices">{text ?? "…"}</pre>
    </details>
  );
}

function About() {
  const m = useT(M);
  const { data: h } = useHealth();
  return (
    <div className="setup-col">
      <div>
        <b>Kotonoha (言の葉)</b> <span className="muted">· {m.version(h?.version ?? "?")}</span>
      </div>
      <div className="small">
        {m.license} {ext(REPO, m.source)}
      </div>
      <details className="setup-log">
        <summary className="muted small">{m.credits}</summary>
        <ul className="credits">
          {CREDITS.map(([name, lic, href]) => (
            <li key={name}>
              {ext(href, name)} <span className="muted">· {lic}</span>
            </li>
          ))}
        </ul>
      </details>
      <Notices />
    </div>
  );
}

/** 권 없이 설정집만 남은 작품들. 하나도 없으면 칸을 두지 않는다. */
function KeptBibles() {
  const m = useT(M);
  const qc = useQueryClient();
  const { data: kept = [] } = useKeptBibles();
  const { data: status } = useStatus();
  const save = useExportBible();
  const [dropping, setDropping] = useState<KeptBible | null>(null);
  const canPick = !!status?.can_pick && !!window.pywebview;
  if (!kept.length) return null;
  const date = (t: number) => new Date(t * 1000).toLocaleDateString(LOCALE[uiLang()]);
  return (
    <Section title={m.keptTitle}>
      <p className="muted small">{m.keptLead}</p>
      <div className="kept-list">
        {kept.map((k) => (
          <div key={k.id} className="kept-row">
            <div className="grow min0">
              <div className="ellipsis">{k.title}</div>
              <div className="muted small">{m.keptMeta(k.targets.map((t) => LANG_LABEL[t]).join(" · "), date(k.updated_at))}</div>
            </div>
            {canPick && (
              <Button size="sm" icon="export" onClick={() => save(k.id)}>
                {m.keptExport}
              </Button>
            )}
            <Button size="sm" kind="plain" icon="trash" onClick={() => setDropping(k)}>
              {m.keptDelete}
            </Button>
          </div>
        ))}
      </div>
      {dropping && (
        <Sheet onClose={() => setDropping(null)}>
          <header className="sheet-head">
            <h2>{m.keptConfirm(dropping.title)}</h2>
          </header>
          <div className="sheet-body">
            <p className="muted">{m.keptConfirmBody}</p>
          </div>
          <footer className="sheet-foot end">
            <Button onClick={() => setDropping(null)}>{m.keptCancel}</Button>
            <Button
              kind="danger"
              icon="trash"
              onClick={async () => {
                try {
                  await dropKeptBible(dropping.id);
                } catch (e) {
                  notify(errText(e), "err"); // 그새 같은 작품을 가져와 설정집이 작품으로 돌아갔을 때 등
                } finally {
                  setDropping(null);
                  qc.invalidateQueries();
                }
              }}
            >
              {m.keptDelete}
            </Button>
          </footer>
        </Sheet>
      )}
    </Section>
  );
}

export function Setup({ onDone, first }: { onDone: () => void; first: boolean }) {
  const m = useT(M);
  const { data: c, error } = useConnect();
  const act = useAct();
  if (error) return <div className="page err">{(error as Error).message}</div>;
  if (!c) return <div className="loading" />;
  const baseReady = c.assets.missing.length === 0;
  const allDone = baseReady && c.ready && c.notice_seen;
  // AI 연결 단계는 어느 회사든 연결되면 끝난다. 기본 조합의 회사가 연결되지 않았으면(c.ready 아님) 기본 조합 단계가 남는다
  // (정확성 리뷰 12-09: GPT가 「연결됨」인데 AI 연결이 남았다고 했다)
  const anyAi = c.claude_ready || c.openai.ready;
  // 첫 실행에서 아직 남은 단계 (서재로 버튼 옆에 적는다. 다 마치면 사라지고 버튼이 켜진다)
  const left = [
    !baseReady && m.assetsTitle,
    !anyAi && m.aiTitle,
    !c.notice_seen && m.noticeTitle,
    anyAi && !c.ready && m.presetTitle,
  ].filter(
    (x): x is string => !!x,
  );
  const finish = () =>
    first ? act.mutate({ path: "/connect", method: "PATCH", json: { setup_done: true } }, { onSuccess: onDone }) : onDone();
  // 연결 오류는 그 회사의 칸 아래에 (설정에서는 Claude·GPT 칸이 따로 있다)
  const errCo: Co = /openai|chatgpt/.test(act.variables?.path ?? "") || "openai" in ((act.variables?.json as object) ?? {}) ? "gpt" : "claude";
  const errFor = (co: Co) =>
    act.error && errCo === co && <div className="err small">{errText(act.error)}</div>;
  return (
    <section className="page setup">
      <header className="setup-head">
        <div className="row gap wrap">
          <h1 className="grow">{first ? m.firstTitle : m.settingsTitle}</h1>
          {first && (
            <div className="setup-lang">
              <LanguagePicker c={c} act={act} />
            </div>
          )}
        </div>
        <p className="muted">{first ? m.firstLead : m.settingsLead}</p>
      </header>

      {first ? (
        <>
          <Step n={1} title={m.assetsTitle} done={baseReady && c.assets.state !== "running"}>
            <FirstAssets c={c} act={act} />
          </Step>
          <Step n={2} title={m.aiTitle} done={anyAi}>
            <AiConnect c={c} act={act} first />
            {errFor("claude")}
            {errFor("gpt")}
          </Step>
          <Step n={3} title={m.noticeTitle} done={c.notice_seen}>
            <Notice c={c} act={act} confirm />
          </Step>
          <Step n={4} title={m.presetTitle} done={anyAi && c.ready}>
            <Presets c={c} act={act} />
          </Step>
        </>
      ) : (
        <>
          <Section title={m.generalTitle}>
            <General c={c} act={act} />
          </Section>
          <Section title={m.aiTitle}>
            <AiConnect c={c} act={act} first={false} />
            {errFor("claude")}
            {errFor("gpt")}
          </Section>
          <Section title={m.presetTitle}>
            <Presets c={c} act={act} />
          </Section>
          <Section title={m.modelsTitle}>
            <Models c={c} act={act} />
          </Section>
          <KeptBibles />
          <Section title={m.noticeTitle}>
            <Notice c={c} act={act} confirm={false} />
          </Section>
          <Section title={m.aboutTitle}>
            <About />
          </Section>
        </>
      )}

      <footer className="setup-foot">
        {first && left.length > 0 && <span className="muted small">{m.remaining(left.map((x) => `「${x}」`).join(", "))}</span>}
        <Button kind={allDone ? "primary" : "glass"} onClick={finish} disabled={first && !allDone}>
          {allDone || first ? m.toLibrary : m.close}
        </Button>
      </footer>
    </section>
  );
}
