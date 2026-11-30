// 엔진과의 통신. 토큰은 앱 창을 열 때 URL(?token=)로 받는다. 개발 중 브라우저에서 바로 열면 'dev'.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

const params = new URLSearchParams(window.location.search);
export const token = params.get("token") ?? "dev";

export async function api<T>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  const { json, ...rest } = init ?? {};
  const res = await fetch(`/api${path}`, {
    ...rest,
    method: rest.method ?? (json !== undefined ? "POST" : "GET"),
    body: json !== undefined ? JSON.stringify(json) : rest.body,
    headers: {
      ...(rest.headers ?? {}),
      "X-Kotonoha-Token": token,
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
    throw new Error(`${res.status} ${detail}`);
  }
  return (await res.json()) as T;
}

/** <img src>용: 헤더를 못 붙이므로 토큰을 쿼리로 */
export function imageUrl(path: string, w: number): string {
  return `/api${path}?w=${Math.round(w)}&token=${encodeURIComponent(token)}`;
}

// ---------- 모양 ----------
export type Health = { name: string; version: string; python: string; platform: string; frozen: boolean };

export type Status = {
  assets_missing: string[];
  claude: boolean;
  runner: "running" | "busy" | "auth" | "error" | "stopped" | "none";
  library: string;
  can_pick: boolean;
  presets: string[];
};

export type JobStatus = "queued" | "running" | "waiting" | "paused" | "done" | "failed" | "cancelled";
export type Stage = "detect" | "analyze" | "translate" | "revise" | "pilot" | "export" | "done";

export type Job = {
  id: number;
  bundle_id: number;
  work_id: number;
  work_title: string;
  bundle_name: string;
  volume: number | null;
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
  models: { analysis: string; translation: string };
  usage: { calls: number; wall_s: number; cost_usd_equivalent: number };
};

export type BundleItem = {
  id: number;
  name: string;
  volume: number | null;
  source: string;
  source_exists: boolean;
  pages: number;
  cover: number | null;
  job: Job | null;
};

export type Work = {
  id: number;
  title: string;
  author: string;
  cover: number | null;
  bundle_count: number;
  bundles: BundleItem[];
};

export type PlannedBundle = {
  source: string;
  name: string;
  kind: "folder" | "zip";
  pages: number;
  chapters: number;
  format: "paged" | "webtoon";
  volume: number | null;
  source_lang: string;
  origin: string;
  existing_bundle_id: number | null;
  existing_status: JobStatus | null;
  include: boolean;
};

export type PlannedWork = {
  title: string;
  author: string;
  work_id: number | null;
  candidates: { id: number; title: string; author: string }[];
  bundles: PlannedBundle[];
};

export type ImportPlan = { works: PlannedWork[]; skipped: { path: string; reason: string }[] };

export type PageItem = {
  canvas_id: number;
  idx: number;
  name: string;
  size: [number, number] | null;
  translated: boolean;
  rendered: boolean;
  changed: boolean;
  flags: string[];
  story: string;
  pilot: boolean;
};

export type Region = {
  id: number;
  box: [number, number, number, number];
  bubble_box: [number, number, number, number] | null;
  ocr_text: string;
  treatment: string;
  kind: string;
  tone: string;
  speaker: string;
  addressee: string;
  source_text: string;
  translation: string;
  memo: string;
  flags: string[];
  mentions: string[];
  font_size: number;
  text_bbox: [number, number, number, number] | null;
};

export type PageDetail = {
  canvas_id: number;
  name: string;
  size: [number, number] | null;
  regions: Region[];
  missing: { location_hint: string; kind: string; source_text: string; translation: string }[];
};

// ---------- 설정집 ----------
export type Character = {
  id: string;
  name_source: string;
  name_target: string;
  aliases: string[];
  description: string;
  visual_cues: string;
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
export type BibleChange = { kind: "name" | "relation" | "term" | "style" | "info"; key: string; before: string; after: string; what: string };
export type EditSummary = { base: number | null; changes: BibleChange[]; lines: number; pages: number; jobs: number[] };

export const cropUrl = (s: Scene, w: number) => imageUrl(`/canvases/${s.canvas_id}/image`, w) + `&crop=${s.crop.join(",")}`;

// ---------- 질의 ----------
export const useHealth = () => useQuery({ queryKey: ["health"], queryFn: () => api<Health>("/health"), retry: 2 });
export const useStatus = () => useQuery({ queryKey: ["status"], queryFn: () => api<Status>("/status") });
export const useWorks = () => useQuery({ queryKey: ["works"], queryFn: () => api<Work[]>("/works") });
export const useWork = (id: number) =>
  useQuery({ queryKey: ["work", id], queryFn: () => api<Work>(`/works/${id}`), enabled: id > 0 });
export const useJobs = () => useQuery({ queryKey: ["jobs"], queryFn: () => api<Job[]>("/jobs") });
export const useBible = (workId: number) =>
  useQuery({ queryKey: ["bible", workId], queryFn: () => api<Bible>(`/works/${workId}/bible`), enabled: workId > 0 });
export const usePages = (jobId: number) =>
  useQuery({ queryKey: ["pages", jobId], queryFn: () => api<{ job: Job; pages: PageItem[] }>(`/jobs/${jobId}/pages`) });
export const usePage = (jobId: number, canvasId: number | undefined) =>
  useQuery({
    queryKey: ["page", jobId, canvasId],
    queryFn: () => api<PageDetail>(`/jobs/${jobId}/pages/${canvasId}`),
    enabled: canvasId !== undefined,
  });

export type JobActionName = "pause" | "resume" | "cancel" | "reveal" | "approve";

export async function jobAction(id: number, action: JobActionName): Promise<Job> {
  return api<Job>(`/jobs/${id}/${action}`, { method: "POST" });
}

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

    const es = new EventSource(`/api/events?token=${encodeURIComponent(token)}`);
    es.addEventListener("job", (e) => {
      const ev = JSON.parse((e as MessageEvent).data) as { job_id: number; kind: string };
      touch(["jobs"], ["works"], ["work"], ["pages", ev.job_id]);
      if (ev.kind === "status" || ev.kind === "progress") touch(["page", ev.job_id], ["bible"]);
    });
    es.addEventListener("library", () => touch(["works"], ["work"], ["jobs"]));
    es.addEventListener("bible", (e) => {
      const { work_id } = JSON.parse((e as MessageEvent).data) as { work_id: number };
      touch(["bible", work_id], ["page"]);
    });
    es.addEventListener("runner", () => touch(["status"]));
    es.addEventListener("drop", (e) => {
      const { paths } = JSON.parse((e as MessageEvent).data) as { paths: string[] };
      dropRef.current(paths);
    });
    return () => {
      es.close();
      if (timer) window.clearTimeout(timer);
    };
  }, [qc]);
}
