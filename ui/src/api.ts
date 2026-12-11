// 엔진과의 통신. 토큰은 앱 창을 열 때 URL(?token=)로 받는다. 개발 중 브라우저에서 바로 열면 'dev'.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { live, uiLang } from "./i18n";
import { phrase } from "./phrase";

const params = new URLSearchParams(window.location.search);
export const token = params.get("token") ?? "dev";
// 앱 창이 신호등을 화면 띠 안에 들이면(macOS) 띠 왼쪽을 비운다 (titlebar.py)
if (params.get("frame") === "inset") document.documentElement.dataset.frame = "inset";

export async function api<T>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  const { json, ...rest } = init ?? {};
  const res = await fetch(`/api${path}`, {
    ...rest,
    method: rest.method ?? (json !== undefined ? "POST" : "GET"),
    body: json !== undefined ? JSON.stringify(json) : rest.body,
    headers: {
      ...(rest.headers ?? {}),
      "X-Kotonoha-Token": token,
      "X-Kotonoha-Lang": uiLang(), // 엔진이 보내는 문구(오류, 알림)와 AI 설명을 화면 언어로
      ...(json !== undefined ? { "Content-Type": "application/json" } : {}),
    },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* 본문 없음 */
    }
    throw new ApiError(res.status, String(detail));
  }
  return (await res.json()) as T;
}

/** 엔진이 거절한 요청. message는 엔진의 문구 그대로(화면 언어), 상태 코드는 따로 둔다. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

/** 화면에 보일 오류 글 (상태 코드나 "Error:" 없이) */
// 화면에 보일 오류 문구 (엔진이 화면 언어로 보낸 것). 일본어는 구절 사이에서만 꺾이게 (phrase.ts)
export const errText = (e: unknown): string => phrase(e instanceof Error ? e.message : String(e));
/** 엔진이 이 상태 코드로 거절했나 */
export const isStatus = (e: unknown, status: number): boolean => e instanceof ApiError && e.status === status;

/** <img src>용: 헤더를 못 붙이므로 토큰을 쿼리로 */
export function imageUrl(path: string, w: number): string {
  return `/api${path}?w=${Math.round(w)}&token=${encodeURIComponent(token)}`;
}

// ---------- 모양 ----------
export type BackdropPref = "cover" | "image" | "none";
export type Health = { name: string; version: string; python: string; platform: string; frozen: boolean };

export type Status = {
  assets_missing: string[];
  claude: boolean;
  /** 번역을 시작할 수 있게 연결됨 (Claude Code 로그인 또는 API 키) */
  ready: boolean;
  connection: "claude_code" | "api_key";
  login_expiring: boolean;
  notice_seen: boolean;
  setup_done: boolean; // 시작하기를 한 번 다 마쳤다 (그 전에는 시작하기를 떠날 수 없다)
  runner: "running" | "busy" | "auth" | "error" | "stopped" | "none";
  library: string;
  can_pick: boolean;
  presets: string[];
  uses: ("claude" | "gpt")[]; // 기본 조합이 쓰는 회사
  need: ("claude" | "gpt")[]; // 그 가운데 연결되지 않은 회사
  ai_ready: boolean; // 어느 회사든 연결돼 있다
  /** 화면 언어 (""은 운영체제 언어) */
  ui_lang: "" | "ko" | "en" | "ja";
  reduce_transparency: boolean;
  /** 배경: 작품 표지를 따라감 | 고른 이미지 | 기본. image는 고른 이미지의 판(없으면 null) */
  backdrop: { mode: BackdropPref; image: number | null };
  update: { state: Update["state"]; version: string | null } | null;
};

/** 새 버전 확인과 업데이트 (M8) */
export type Update = {
  state: "idle" | "checking" | "none" | "available" | "downloading" | "ready" | "waiting" | "installing" | "failed";
  error: string;
  current: string;
  checked_at: number | null;
  latest: { version: string; url: string; notes: string; published_at: string | null } | null;
  done_bytes: number;
  total_bytes: number;
  /** 설치 파일로 바꿀 수 있다 (아니면 릴리스 페이지를 연다) */
  can_install: boolean;
};

/** 모델·글꼴 묶음 (M8 모델 관리) */
export type AssetPack = {
  id: "base" | "src_ja" | "src_ko" | "font_ko" | "font_ja" | "font_en";
  size: number;
  missing_bytes: number;
  ready: boolean;
  partial: boolean;
  files: { name: string; size: number; license: string; ready: boolean; source: string }[];
};

export type Lang = "ko" | "en" | "ja";
export const LANG_LABEL = live<Record<Lang, string>>({
  ko: { ko: "한국어", en: "영어", ja: "일본어" },
  en: { ko: "Korean", en: "English", ja: "Japanese" },
  ja: { ko: "韓国語", en: "英語", ja: "日本語" },
});

export type JobStatus = "queued" | "running" | "waiting" | "paused" | "done" | "failed" | "cancelled";
export type Stage = "assets" | "detect" | "analyze" | "translate" | "revise" | "pilot" | "export" | "done";

export type Job = {
  id: number;
  bundle_id: number;
  work_id: number;
  work_title: string;
  bundle_name: string;
  source_dir: string; // 원본이 있는 폴더 (「원본 옆」)
  volume: number | null;
  format: "paged" | "webtoon";
  source_lang: Lang;
  status: JobStatus;
  pause_reason: string;
  resume_at: number | null;
  error: string;
  target: string;
  output: string;
  output_exists: boolean;
  exported: boolean;
  progress: { total: number; detected: number; translated: number; rendered: number; pilot: number; pilot_rendered: number };
  stage: Stage;
  fraction: number;
  /** 시험 번역: "" 없음 | pending 시험분 번역 중·확인 대기 | approved 승인함 */
  pilot: "" | "pending" | "approved";
  /** 같은 작품의 시험 번역 확인을 기다리느라 대기열에서 쉬는 중 */
  held: boolean;
  hidden: boolean; // 작업 목록에서 지웠다 (결과는 작품에 남는다)
  finished: boolean; // 한 번 끝났다: 대기열에 있으면 결과를 고치는 중 (취소하면 고치기만 그만둔다)
  models: { analysis: string; translation: string };
  usage: { calls: number; wall_s: number; cost_usd_equivalent: number };
  export: ExportOptions; // 이 권을 지금 내보낸 설정
  work_export: ExportOptions; // 작품의 설정 (내보내기 시트가 보인다: 작품 전체에 같다)
};

/** 내보내기 설정 (작품마다 기억). quality 0: 원본에 맞춤. folder "": 원본 옆 */
export type ExportOptions = {
  form: "same" | "folder" | "zip" | "cbz" | "pdf";
  image: "same" | "png" | "jpeg" | "webp";
  quality: number;
  scope: "changed" | "all";
  folder: string;
};

export type BundleItem = {
  id: number;
  name: string;
  volume: number | null;
  source: string;
  source_exists: boolean;
  pages: number;
  cover: number | null;
  format: "paged" | "webtoon";
  source_lang: Lang;
  /** 마지막 작업 (번역 언어 상관없이) */
  job: Job | null;
  /** 번역 언어마다 마지막 작업 */
  jobs: Job[];
};

export type Work = {
  id: number;
  title: string;
  author: string;
  /** 다른 언어 제목·지은이 (작품 분석이 정함). 서재 검색이 이것도 본다 */
  names?: string[];
  /** 원본이 남은 첫 권의 첫 페이지. 모든 권의 원본이 없으면 null */
  cover: number | null;
  bundle_count: number;
  /** 원본(zip·폴더)을 옮기거나 지워서 찾을 수 없는 권의 수 */
  missing_sources: number;
  /** 설정집이 있다 (지울 때 남길지 묻는다) */
  has_bible: boolean;
  bundles: BundleItem[];
  /** 번역 작업이 있는 번역 언어들 (설정집은 번역 언어마다 하나) */
  targets: Lang[];
};

export type PlannedBundle = {
  source: string;
  name: string;
  kind: "folder" | "zip";
  pages: number;
  chapters: number;
  format: "paged" | "webtoon";
  volume: number | null;
  source_lang: Lang;
  origin: string;
  existing_bundle_id: number | null;
  existing_status: JobStatus | null;
  include: boolean;
};

export type PlannedWork = {
  title: string;
  author: string;
  work_id: number | null;
  /** kept: 권 없이 설정집만 남은 작품 (고르면 그 설정집을 이어 쓴다) */
  candidates: { id: number; title: string; author: string; kept: boolean }[];
  bundles: PlannedBundle[];
};

export type ImportPlan = { works: PlannedWork[]; skipped: { path: string; reason: string }[] };

/** 웹툰 스트립의 조각 (위에서 아래로) */
export type Part = { name: string; w: number; h: number };

export type PageItem = {
  canvas_id: number;
  idx: number;
  name: string;
  size: [number, number] | null;
  parts: Part[] | null;
  translated: boolean;
  rendered: boolean;
  changed: boolean;
  flags: string[];
  story: string;
  pilot: boolean;
  /** 그린 횟수: 다시 그리면 늘어난다 (번역본 이미지 새로 고침) */
  version: number;
  /** 고쳐서 다시 그리는 중 (지난번 번역본을 보여 준다) */
  redrawing: boolean;
};

export type Box = [number, number, number, number];

/** 사람이 고친 처리 방식·배치 (편집 1·2단계) */
export type RegionEdit = {
  treatment?: "replace" | "annotate" | "ignore";
  size?: number;
  role?: "dialogue" | "shout";
  box?: Box;
  text?: boolean;
  speaker?: boolean;
  reviewed?: string;
};

export type Region = {
  id: number;
  box: Box;
  bubble_box: Box | null;
  ocr_text: string;
  /** detect: 감지가 찾음 | user: 사람이 그려 넣거나 합침 */
  origin: "detect" | "user";
  /** reading: 글자 읽는 중 | translating: 번역 중 | retranslating: 다시 번역 중 */
  state: "" | "reading" | "translating" | "retranslating";
  treatment: string;
  is_text: boolean;
  kind: string;
  tone: string;
  speaker: string;
  addressee: string;
  source_text: string;
  translation: string;
  memo: string;
  flags: string[];
  mentions: string[];
  edit: RegionEdit;
  /** 번역문을 넣는 자리 (글자는 이 상자에 내접한 타원 안에) */
  area: Box | null;
  overflow: boolean;
  font_size: number;
  text_bbox: Box | null;
};

export type Missing = { id: number; location_hint: string; kind: string; source_text: string; translation: string };

export type PageDetail = {
  canvas_id: number;
  name: string;
  size: [number, number] | null;
  parts: Part[] | null;
  regions: Region[];
  missing: Missing[];
  version: number;
  rendered: boolean;
  translated: boolean;
  /** 마스크 붓 자국 (원본 픽셀) */
  brush: { x: number; y: number; w: number; h: number; key: string } | null;
  /** 글자 크기 고르기 범위 (원본 픽셀) */
  sizes: { min: number; max: number };
  roles: string[];
};

// ---------- 설정집 ----------
export type Character = {
  id: string;
  name_source: string;
  name_target: string;
  aliases: string[];
  description: string;
  visual_cues: string;
  names?: { ko: string; en: string; ja: string }; // 화면 언어별 이름 (보이기만 한다). 예전 설정집에는 빈 값
};
export type Relation = {
  story: string;
  from: string;
  to: string;
  speech_level: string;
  form_of_address: string;
  target_rendering: string;
};
export type Term = { source: string; target: string; note: string };
export type Story = { id: string; title: string; summary: string };
export type BibleData = {
  summary: string;
  stories: Story[];
  characters: Character[];
  address_relations: Relation[];
  terms: Term[];
  style_notes: string;
  line_attribution_cautions: string[];
};
export type Scene = {
  kind: "face" | "line";
  canvas_id: number;
  job_id: number | null;
  crop: [number, number, number, number];
  tag?: number;
};
export type StorySpan = { job_id: number; bundle: string; volume: number | null; first: number; last: number; pilot: number };
export type Bible = {
  target: string;
  version: number | null;
  origin: string;
  note: string;
  data: BibleData | null;
  scenes: Record<string, Scene[]>;
  story_pages: Record<string, StorySpan[]>;
};
export type BibleChange = {
  kind: "name" | "relation" | "term" | "style" | "info";
  key: string;
  before: string;
  after: string;
  what: string;
};
export type EditSummary = { base: number | null; changes: BibleChange[]; lines: number; pages: number; jobs: number[] };

export const cropUrl = (s: Scene, w: number) => imageUrl(`/canvases/${s.canvas_id}/image`, w) + `&crop=${s.crop.join(",")}`;

// ---------- 연결 (M7) ----------
export type TaskState = { state: "idle" | "running" | "waiting" | "done" | "failed" | "cancelled"; output: string; error: string };
export type PresetInfo = { id: string; label: string; help: string; analysis: string; translation: string };
export type Combo = { analysis: string; translation: string };
export type LoginState = { state: "idle" | "waiting" | "done" | "failed" | "cancelled"; error: string; url: string };
export type Connect = {
  connection: "claude_code" | "api_key";
  claude_off: boolean; // 구독 연결을 이 앱에서만 끊었다 (Claude Code 로그인은 그대로)
  claude_ready: boolean;
  preset: string;
  recommended: string;
  custom: Combo | null;
  notice_seen: boolean;
  ready: boolean;
  ui_lang: "" | "ko" | "en" | "ja";
  reduce_transparency: boolean;
  check_updates: boolean;
  pilot: boolean;
  backdrop: BackdropPref;
  backdrop_image: number | null;
  claude: {
    installed: boolean;
    version?: string;
    logged_in: boolean;
    subscription?: string;
    plan?: string;
    expires_at?: number;
    expiring?: boolean;
  };
  api_key: { saved: boolean; hint: string };
  presets: PresetInfo[];
  gpt_presets: PresetInfo[];
  // GPT (ADR-0008): ChatGPT 요금제 로그인 또는 OpenAI API 키. 고른 쪽만 쓴다
  openai: {
    connection: "" | "chatgpt" | "api_key";
    ready: boolean;
    chatgpt: {
      connected: boolean;
      account: string;
      expires_at?: number;
      expiring?: boolean;
      revoke_unconfirmed?: boolean; // 지난 연결 끊기에서 OpenAI가 폐기를 확인해 주지 않았다
      login: LoginState;
    };
    api_key: { saved: boolean; hint: string };
  };
  install: TaskState;
  login: TaskState & { url: string };
  assets: {
    state: "idle" | "running" | "done" | "failed";
    error: string;
    missing: string[];
    missing_bytes: number;
    done_bytes: number;
    total_bytes: number;
    current: string;
    packs: AssetPack[];
  };
};

export type CompareCombo = Combo & {
  state: "waiting" | "running" | "done" | "failed";
  error: string;
  calls: number;
  wall_s: number;
  cost_usd: number;
  relative: number | null;
  estimate: { cost_usd: number; wall_s: number; calls: number } | null;
  lines: { page: string; source: string; translation: string; speaker: string; flags: string[] }[];
};
export type CompareState = {
  state: "preparing" | "running" | "done" | "failed" | "cancelled";
  error: string;
  source: string;
  total_pages: number;
  sample: string[];
  combos: CompareCombo[];
  progress: { stage?: string; index?: number; total?: number };
};
export const compareImageUrl = (k: number, page: number, w: number, stamp: string) =>
  imageUrl("/compare/image", w) + `&k=${k}&page=${page}&s=${encodeURIComponent(stamp)}`;

export const MODEL_LABEL: Record<string, string> = { opus: "Opus", sonnet: "Sonnet", haiku: "Haiku" };
export const isGpt = (model: string) => model.startsWith("gpt-");
/** 모델 이름: opus → Opus, gpt-6.2-astra → Astra (버전은 프리셋 설명에 쓴다) */
export const modelLabel = (model: string) => {
  if (MODEL_LABEL[model]) return MODEL_LABEL[model];
  const g = /^gpt-[\d.]+-([a-z]+)$/.exec(model);
  return g ? g[1][0].toUpperCase() + g[1].slice(1) : model;
};
/** 프리셋들이 쓰는 모델 (나온 차례대로, 한 번씩) */
export const presetModels = (ps: PresetInfo[]) => [
  ...new Set(ps.flatMap((p) => [p.analysis, p.translation].map((s) => s.split(":")[0]))),
];
/** GPT 모델의 전체 이름: gpt-6.2-astra → GPT-6.2 Astra (고르는 목록처럼 회사가 섞이는 곳에) */
export const modelFullLabel = (model: string) => {
  const g = /^gpt-([\d.]+)-([a-z]+)$/.exec(model);
  return g ? `GPT-${g[1]} ${modelLabel(model)}` : modelLabel(model);
};
/** 직접 고르기를 처음 열 때의 조합: 쓸 수 있는 회사의 균형 프리셋 */
export const defaultCombo = (c: Connect | undefined): Combo => {
  const p = usablePresets(c).find((x) => x.id.endsWith("balanced"));
  return p ? { analysis: p.analysis, translation: p.translation } : { analysis: "opus:high", translation: "sonnet:medium" };
};
/** 가져오기에서 고를 수 있는 프리셋: 연결된 회사의 것 (아무것도 연결되지 않았으면 Claude 것: 작업은 연결될 때까지
 * 기다린다). 둘 다면 GPT 것에 회사 이름을 붙여 구분한다 */
export const usablePresets = (c: Connect | undefined): PresetInfo[] => {
  if (!c) return [];
  const gpt = c.openai.ready, claude = c.claude_ready || !gpt;
  if (claude && gpt) return [...c.presets, ...c.gpt_presets.map((p) => ({ ...p, label: `GPT ${p.label}` }))];
  return gpt ? c.gpt_presets : c.presets;
};
export const EFFORT_LABEL = live<Record<string, string>>({
  ko: { low: "낮음", medium: "보통", high: "높음" },
  en: { low: "Low", medium: "Medium", high: "High" },
  ja: { low: "低", medium: "中", high: "高" },
});
export const comboLabel = (spec: string) => {
  const [m, e] = spec.split(":");
  return `${modelLabel(m)} · ${EFFORT_LABEL[e] ?? e}`;
};

// ---------- 질의 ----------
export const useHealth = () => useQuery({ queryKey: ["health"], queryFn: () => api<Health>("/health"), retry: 2 });
export const useStatus = () => useQuery({ queryKey: ["status"], queryFn: () => api<Status>("/status") });
export const useWorks = () => useQuery({ queryKey: ["works"], queryFn: () => api<Work[]>("/works") });
export const useWork = (id: number) => useQuery({ queryKey: ["work", id], queryFn: () => api<Work>(`/works/${id}`), enabled: id > 0 });
export const useConnect = () => useQuery({ queryKey: ["connect"], queryFn: () => api<Connect>("/connect"), retry: false });
export const useUpdate = () => useQuery({ queryKey: ["update"], queryFn: () => api<Update>("/update"), retry: false });
export const useCompare = () => useQuery({ queryKey: ["compare"], queryFn: () => api<CompareState | null>("/compare") });
export const useJobs = () => useQuery({ queryKey: ["jobs"], queryFn: () => api<Job[]>("/jobs") });
export const useBible = (workId: number, target: string = "ko") =>
  useQuery({
    queryKey: ["bible", workId, target],
    queryFn: () => api<Bible>(`/works/${workId}/bible?target=${target}`),
    enabled: workId > 0,
  });
export const usePages = (jobId: number) =>
  useQuery({ queryKey: ["pages", jobId], queryFn: () => api<{ job: Job; pages: PageItem[] }>(`/jobs/${jobId}/pages`) });
export const usePage = (jobId: number, canvasId: number | undefined) =>
  useQuery({
    queryKey: ["page", jobId, canvasId],
    queryFn: () => api<PageDetail>(`/jobs/${jobId}/pages/${canvasId}`),
    enabled: canvasId !== undefined,
  });

export type JobActionName = "pause" | "resume" | "cancel" | "reveal" | "approve" | "hide";

/** 번역본 이미지: version이 바뀌면(다시 그림) 새로 받는다. part: 웹툰 조각 번호 */
export const translatedUrl = (job: number, canvas: number, version: number, w: number, part?: number) =>
  imageUrl(`/jobs/${job}/pages/${canvas}/image`, w) + `&v=${version}` + (part !== undefined ? `&part=${part}` : "");
export const originalUrl = (canvas: number, w: number, part?: number) =>
  imageUrl(`/canvases/${canvas}/image`, w) + (part !== undefined ? `&part=${part}` : "");
export const brushUrl = (canvas: number, key: string) => imageUrl(`/canvases/${canvas}/brush`, 0) + `&v=${key}`;

export async function jobAction(id: number, action: JobActionName): Promise<Job> {
  return api<Job>(`/jobs/${id}/${action}`, { method: "POST" });
}

/** 끝난 작업을 작업 목록에서 모두 지운다 (결과는 작품에 남는다). */
export async function hideFinishedJobs(): Promise<void> {
  await api("/jobs/hide-finished", { method: "POST" });
}

/** 작품을 서재에서 지운다. 원본과 내보낸 파일은 남는다. 번역 중이면 409. */
/** keepBible: 설정집은 남긴다 (같은 제목의 만화를 다시 가져오면 이어 쓴다) */
export async function deleteWork(id: number, keepBible = true): Promise<{ kept_bible: boolean }> {
  return api(`/works/${id}?keep_bible=${keepBible}`, { method: "DELETE" });
}

// ---------- 설정집 파일 · 보관한 설정집 ----------
export type KeptBible = { id: number; title: string; author: string; targets: Lang[]; updated_at: number };
export const useKeptBibles = () => useQuery({ queryKey: ["kept-bibles"], queryFn: () => api<KeptBible[]>("/kept-bibles") });
export const dropKeptBible = (id: number) => api(`/kept-bibles/${id}`, { method: "DELETE" });

/** 저장 대화상자를 열어 설정집 파일로 쓴다. 취소하면 path=null */
export const exportBible = (workId: number) =>
  api<{ path: string | null; targets?: Lang[] }>(`/works/${workId}/bible/export`, { method: "POST" });

export type PickedBibleFile = { path: string; title: string; author: string; targets: Lang[] };
/** 설정집 파일 고르기. 취소하면 null */
export async function pickBibleFile(): Promise<PickedBibleFile | null> {
  const r = await api<PickedBibleFile | { path: null }>("/bible-file/pick", { method: "POST" });
  return r.path ? (r as PickedBibleFile) : null;
}

export type BibleMergeMode = "merge" | "replace";
/** 파일의 설정집을 지금 설정집과 합친 초안 (저장하지 않는다) */
export const bibleFromFile = (workId: number, path: string, target: Lang, mode: BibleMergeMode) =>
  api<{ data: BibleData; from_target: Lang; title: string }>(`/works/${workId}/bible/from-file`, {
    json: { path, target, mode },
  });

/** 서재에서 설정집 파일 가져오기: 같은 제목이 서재에 있으면 open, 없으면 보관(kept) */
export const importBibleFile = (path: string) =>
  api<{ action: "open" | "kept"; work_id: number; title: string }>("/bible-file/import", { json: { path } });

// ---------- 알림 (SSE) ----------
type Handlers = { onDrop: (paths: string[]) => void };

/** 엔진 알림을 받아 해당 질의를 새로 고친다. 진행 알림은 잦으므로 잠깐 모아서 한 번에. */
export function useEngineEvents({ onDrop }: Handlers) {
  const qc = useQueryClient();
  const dropRef = useRef(onDrop);
  dropRef.current = onDrop;

  useEffect(() => {
    let timer: number | undefined;
    const pending = new Set<string>();
    const flush = () => {
      timer = undefined;
      for (const key of pending) qc.invalidateQueries({ queryKey: JSON.parse(key) });
      pending.clear();
    };
    const touch = (...keys: unknown[][]) => {
      for (const k of keys) pending.add(JSON.stringify(k));
      timer ??= window.setTimeout(flush, 250);
    };

    let es: EventSource;
    let retry: number | undefined;
    let lost = false;
    let seen = Date.now();
    const connect = () => {
      seen = Date.now();
      es = new EventSource(`/api/events?token=${encodeURIComponent(token)}`);
      listen(es);
      es.onopen = () => {
        if (lost) qc.invalidateQueries(); // 끊긴 동안 놓친 알림 대신 모두 새로
        lost = false;
      };
      es.onerror = () => {
        lost = true;
        // 연결이 아예 닫히면(엔진이 잠시 내려가 502 등) 브라우저가 다시 붙지 않는다: 직접 다시 연다
        if (es.readyState === EventSource.CLOSED) retry = window.setTimeout(connect, 2000);
      };
    };
    // 엔진이 15초마다 ping을 보낸다. 오래 아무것도 오지 않으면 끊긴 연결로 보고 다시 연다 (반쯤 열린 연결)
    const watchdog = window.setInterval(() => {
      if (Date.now() - seen > 40_000 && es.readyState !== EventSource.CONNECTING) {
        es.close();
        lost = true;
        connect();
      }
    }, 10_000);
    const listen = (es: EventSource) => {
      const on = (name: string, fn: (data: never) => void) =>
        es.addEventListener(name, (e) => {
          seen = Date.now();
          fn(JSON.parse((e as MessageEvent).data || "{}") as never);
        });
      on("ping", () => {});
      on("job", (ev: { job_id: number; kind: string }) => {
        touch(["jobs"], ["works"], ["work"], ["pages", ev.job_id]);
        if (ev.kind === "status" || ev.kind === "progress") touch(["page", ev.job_id], ["bible"]);
        if (ev.kind === "edited") touch(["page", ev.job_id]);
      });
      on("library", () => touch(["works"], ["work"], ["jobs"], ["kept-bibles"]));
      on("bible", ({ work_id }: { work_id: number }) => touch(["bible", work_id], ["page"]));
      on("runner", () => touch(["status"]));
      on("connect", () => touch(["connect"], ["status"]));
      on("update", () => touch(["update"], ["status"]));
      on("compare", () => touch(["compare"]));
      on("drop", ({ paths }: { paths: string[] }) => dropRef.current(paths));
    };
    connect();
    return () => {
      es.close();
      if (timer) window.clearTimeout(timer);
      if (retry) window.clearTimeout(retry);
      window.clearInterval(watchdog);
    };
  }, [qc]);
}
