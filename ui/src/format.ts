// 여러 화면이 함께 쓰는 문구 (화면 언어 3개: i18n.ts)
import type { BibleChange, Character, Job, JobStatus } from "./api";
import { live, LOCALE, msgs, tr, uiLang } from "./i18n";

export const STATUS_LABEL = live<Record<JobStatus, string>>({
  ko: { queued: "대기", running: "진행 중", waiting: "한도 대기", paused: "일시정지", done: "완료", failed: "실패", cancelled: "취소됨" },
  en: { queued: "Queued", running: "Running", waiting: "Waiting", paused: "Paused", done: "Done", failed: "Failed", cancelled: "Cancelled" },
  ja: { queued: "待機", running: "処理中", waiting: "上限待ち", paused: "一時停止", done: "完了", failed: "失敗", cancelled: "取り消し" },
});

export const PAUSE_REASON = live<Record<string, string>>({
  ko: {
    user: "직접 멈춤",
    limit: "사용 한도",
    auth: "로그인 필요",
    pilot: "시험 번역 확인",
    transient: "오류가 이어져 멈춤 · 잠시 뒤 이어서 하기",
    stop: "고치기를 그만두는 중",
  },
  en: {
    user: "Paused by you",
    limit: "Usage limit",
    auth: "Sign-in needed",
    pilot: "Review the pilot",
    transient: "Stopped after repeated errors · Resume later",
    stop: "Stopping the revision",
  },
  ja: {
    user: "手動で停止",
    limit: "使用上限",
    auth: "ログインが必要",
    pilot: "試し翻訳の確認",
    transient: "エラーが続いたため停止 · 少し待って再開",
    stop: "修正を止めています",
  },
});

const M = msgs({
  ko: {
    awaitingReview: "확인 대기",
    waiting: "대기",
    heldForPilot: "앞 권의 시험 번역 확인을 기다리는 중",
    queued: "차례를 기다리는 중",
    limit: (t: string) => `사용 한도 · ${t}에 자동으로 이어서`,
    retry: (t: string) => `연결 오류 · ${t}에 다시 시도`,
    reviewPilot: (n: number) => `시험 번역 ${n}쪽을 확인해 주세요`,
    paused: "일시정지",
    failed: "실패",
    cancelled: "취소됨",
    done: (calls: number, usd: string) => `호출 ${calls}회 · API 환산 $${usd}`,
    assets: "모델 받는 중",
    detect: (i: number, n: number) => `글자 찾는 중 ${i}/${n}쪽`,
    analyze: "작품 분석 중",
    pilot: (i: number, n: number) => `시험 번역 중 ${i}/${n}쪽`,
    translate: (i: number, n: number) => `번역 중 ${i}/${n}쪽`,
    revise: "설정집 반영 중",
    export: "내보내는 중",
    finishing: "마무리 중",
    volume: (v: string) => `${v}권`,
    name: (before: string, after: string) => `이름 표기 ${before} → ${after}`,
    none: "(없음)",
    names: (n: number) => `이름 표기 ${n}곳`,
    relations: (n: number) => `호칭·말투 ${n}곳`,
    terms: (n: number) => `용어 ${n}개`,
    style: "번역 방침 메모",
    info: "설명",
    checking: "바꾼 것을 확인하는 중…",
  },
  en: {
    awaitingReview: "Needs review",
    waiting: "Waiting",
    heldForPilot: "Waiting for the previous volume's pilot to be reviewed",
    queued: "Waiting for its turn",
    limit: (t: string) => `Usage limit · resumes at ${t}`,
    retry: (t: string) => `Connection error · retries at ${t}`,
    reviewPilot: (n: number) => `Review the ${n}-page pilot`,
    paused: "Paused",
    failed: "Failed",
    cancelled: "Cancelled",
    done: (calls: number, usd: string) => `${calls} calls · API-equivalent $${usd}`,
    assets: "Downloading models",
    detect: (i: number, n: number) => `Finding text ${i}/${n} pages`,
    analyze: "Analyzing the work",
    pilot: (i: number, n: number) => `Pilot translation ${i}/${n} pages`,
    translate: (i: number, n: number) => `Translating ${i}/${n} pages`,
    revise: "Applying the series bible",
    export: "Exporting",
    finishing: "Finishing",
    volume: (v: string) => `Vol. ${v}`,
    name: (before: string, after: string) => `Name ${before} → ${after}`,
    none: "(none)",
    names: (n: number) => `${n} names`,
    relations: (n: number) => `${n} forms of address`,
    terms: (n: number) => `${n} terms`,
    style: "Localization notes",
    info: "Descriptions",
    checking: "Checking what changed…",
  },
  ja: {
    awaitingReview: "確認待ち",
    waiting: "待機",
    heldForPilot: "前の巻の試し翻訳の確認待ち",
    queued: "順番待ち",
    limit: (t: string) => `使用上限 · ${t}に自動で再開`,
    retry: (t: string) => `接続エラー · ${t}に再試行`,
    reviewPilot: (n: number) => `試し翻訳 ${n}ページを確認してください`,
    paused: "一時停止",
    failed: "失敗",
    cancelled: "取り消し",
    done: (calls: number, usd: string) => `呼び出し ${calls}回 · API換算 $${usd}`,
    assets: "モデルをダウンロード中",
    detect: (i: number, n: number) => `文字を検出中 ${i}/${n}ページ`,
    analyze: "作品を分析中",
    pilot: (i: number, n: number) => `試し翻訳中 ${i}/${n}ページ`,
    translate: (i: number, n: number) => `翻訳中 ${i}/${n}ページ`,
    revise: "設定集を反映中",
    export: "書き出し中",
    finishing: "仕上げ中",
    volume: (v: string) => `${v}巻`,
    name: (before: string, after: string) => `名前の表記 ${before} → ${after}`,
    none: "(なし)",
    names: (n: number) => `名前の表記 ${n}か所`,
    relations: (n: number) => `呼び方・口調 ${n}か所`,
    terms: (n: number) => `用語 ${n}個`,
    style: "翻訳方針メモ",
    info: "説明",
    checking: "変更を確認中…",
  },
});

/** 상태 칩 문구: 시험 번역 확인을 기다리는 일시정지는 따로 */
export function statusLabel(j: Pick<Job, "status" | "pause_reason" | "held">): string {
  const m = tr(M);
  if (j.status === "paused" && j.pause_reason === "pilot") return m.awaitingReview;
  if (j.held) return m.waiting;
  return STATUS_LABEL[j.status];
}

/** 화면에 보일 인물 이름: 화면 언어가 원문 언어면 원문 이름, 번역 언어면 번역 이름(사람이 고친 것),
 *  둘 다 아니면 설정집이 받아 둔 그 언어 이름(names). 없으면 번역 이름 → 원문 이름 → id */
export function characterName(c: Pick<Character, "id" | "name_source" | "name_target" | "names">, ui: string, source?: string, target?: string): string {
  if (ui === source) return c.name_source || c.name_target || c.id;
  const own = ui === target ? "" : c.names?.[ui as keyof typeof c.names];
  return own || c.name_target || c.name_source || c.id;
}

export const needsPilotReview = (j: Job) => j.status === "paused" && j.pause_reason === "pilot";

export const FLAG_LABEL = live<Record<string, { label: string; help: string }>>({
  ko: {
    speaker_check: { label: "화자 확인", help: "누가 한 말인지 AI가 확신하지 못했어요." },
    overflow: { label: "넘침", help: "번역문이 말풍선에 다 들어가지 않아 테두리를 둘러 넘치게 썼어요." },
    untranslated: { label: "번역되지 않음", help: "번역을 받지 못해 원문을 그대로 두었어요." },
    refused: { label: "내용 때문에 거절", help: "AI가 내용 때문에 번역을 거절했어요. 다시 보내지 않으니 직접 입력하세요." },
    text_only: { label: "대사만 번역", help: "이미지 없이 대사만으로 번역했어요. 화자와 호칭을 확인하세요." },
    locate: { label: "위치 확인", help: "AI가 찾았지만 감지가 놓친 글자예요. 위치는 정확하지 않을 수 있어요." },
    bible_stale: { label: "설정집 반영 안 됨", help: "고친 설정집으로 다시 번역하지 못해 이전 번역을 두었어요. 직접 확인하세요." },
    particle: { label: "조사 확인", help: "이름 뒤의 조사가 받침에 맞지 않아 보여요 (예: 하룬는 → 하룬은)." },
    redo_failed: { label: "다시 번역 안 됨", help: "화자를 고쳤지만 다시 번역하지 못해 이전 번역을 두었어요. 직접 확인하세요." },
  },
  en: {
    speaker_check: { label: "Check speaker", help: "The AI wasn't sure who said this." },
    overflow: { label: "Overflow", help: "The translation didn't fit the bubble, so it spills over with an outline." },
    untranslated: { label: "Not translated", help: "No translation came back, so the source text was kept." },
    refused: { label: "Refused", help: "The AI declined to translate this because of its content. It won't be sent again; please enter it yourself." },
    text_only: { label: "Text-only", help: "Translated from the dialogue alone, without the image. Check the speaker and forms of address." },
    locate: { label: "Check position", help: "The AI found text that detection missed. The position may be off." },
    bible_stale: { label: "Bible not applied", help: "Couldn't retranslate with the edited series bible, so the previous translation was kept. Please check it." },
    particle: { label: "Check particle", help: "The Korean particle after a name doesn't seem to match its final consonant." },
    redo_failed: { label: "Retranslation failed", help: "The speaker was changed but retranslation failed, so the previous translation was kept. Please check it." },
  },
  ja: {
    speaker_check: { label: "話者を確認", help: "誰のセリフか、AIが確信を持てませんでした。" },
    overflow: { label: "はみ出し", help: "訳文が吹き出しに収まらず、縁取りをつけてはみ出させました。" },
    untranslated: { label: "未翻訳", help: "翻訳が得られず、原文のままにしました。" },
    refused: { label: "内容により拒否", help: "AIが内容を理由に翻訳を断りました。再送しないので、直接入力してください。" },
    text_only: { label: "セリフのみ翻訳", help: "画像なしでセリフだけから翻訳しました。話者と呼び方を確認してください。" },
    locate: { label: "位置を確認", help: "AIが見つけたものの、検出が見落とした文字です。位置は正確でない場合があります。" },
    bible_stale: { label: "設定集未反映", help: "修正した設定集で再翻訳できず、以前の訳を残しました。確認してください。" },
    particle: { label: "助詞を確認", help: "名前のあとの韓国語の助詞がパッチムに合っていないようです。" },
    redo_failed: { label: "再翻訳できず", help: "話者を直しましたが再翻訳できず、以前の訳を残しました。確認してください。" },
  },
});

export const TREATMENT_LABEL = live<Record<string, string>>({
  ko: { replace: "교체", annotate: "주석", ignore: "무시", keep: "원문 유지" },
  en: { replace: "Replace", annotate: "Annotate", ignore: "Ignore", keep: "Keep source" },
  ja: { replace: "置き換え", annotate: "注釈", ignore: "無視", keep: "原文のまま" },
});

export const REGION_STATE = live<Record<string, string>>({
  ko: { reading: "글자 읽는 중", translating: "번역 중", retranslating: "다시 번역 중" },
  en: { reading: "Reading text", translating: "Translating", retranslating: "Retranslating" },
  ja: { reading: "文字を読み取り中", translating: "翻訳中", retranslating: "再翻訳中" },
});

export const KIND_LABEL = live<Record<string, string>>({
  ko: { dialogue: "대사", narration: "내레이션", aside: "속말", sfx: "효과음", scene_text: "배경 글자" },
  en: { dialogue: "Dialogue", narration: "Narration", aside: "Aside", sfx: "SFX", scene_text: "Scene text" },
  ja: { dialogue: "セリフ", narration: "ナレーション", aside: "モノローグ", sfx: "効果音", scene_text: "背景文字" },
});

/** 설정집에서 바꾼 것 한 줄 (적용 전 막대) */
export function changeSummary(changes: BibleChange[]): string {
  const m = tr(M);
  const of = (k: BibleChange["kind"]) => changes.filter((c) => c.kind === k);
  const names = of("name");
  const parts: string[] = [];
  if (names.length === 1) parts.push(m.name(names[0].before || m.none, names[0].after || m.none));
  else if (names.length) parts.push(m.names(names.length));
  if (of("relation").length) parts.push(m.relations(of("relation").length));
  if (of("term").length) parts.push(m.terms(of("term").length));
  if (of("style").length) parts.push(m.style);
  if (!parts.length && of("info").length) parts.push(m.info);
  return parts.length ? parts.join(" · ") : m.checking;
}

export function clock(epoch: number | null): string {
  if (!epoch) return "";
  const d = new Date(epoch * 1000);
  const today = new Date();
  const hm = d.toLocaleTimeString(LOCALE[uiLang()], { hour: "2-digit", minute: "2-digit", hour12: false });
  return d.toDateString() === today.toDateString() ? hm : `${d.getMonth() + 1}/${d.getDate()} ${hm}`;
}

export function volumeLabel(volume: number | null, name: string): string {
  if (volume === null) return name.replace(/\.(zip|cbz)$/i, "");
  return tr(M).volume(Number.isInteger(volume) ? String(volume) : volume.toFixed(1));
}

/** 진행 막대 옆에 쓰는 한 줄 */
export function jobLine(j: Job): string {
  const m = tr(M);
  const p = j.progress;
  switch (j.status) {
    case "queued":
      return j.held ? m.heldForPilot : m.queued;
    case "waiting":
      return j.pause_reason === "limit" ? m.limit(clock(j.resume_at)) : m.retry(clock(j.resume_at));
    case "paused":
      if (j.pause_reason === "pilot") return m.reviewPilot(p.pilot);
      return PAUSE_REASON[j.pause_reason] ?? m.paused;
    case "failed":
      return j.error || m.failed;
    case "cancelled":
      return m.cancelled;
    case "done":
      return m.done(j.usage.calls, j.usage.cost_usd_equivalent.toFixed(2));
  }
  switch (j.stage) {
    case "assets":
      return m.assets;
    case "detect":
      return m.detect(p.detected, p.total);
    case "analyze":
      return m.analyze;
    case "translate":
      return j.pilot === "pending" ? m.pilot(p.pilot_rendered, p.pilot) : m.translate(p.rendered, p.total);
    case "revise":
      return m.revise;
    case "export":
      return m.export;
    default:
      return m.finishing;
  }
}

export const isActive = (s: JobStatus) => s === "queued" || s === "running" || s === "waiting";
