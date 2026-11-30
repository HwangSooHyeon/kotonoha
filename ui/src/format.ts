// 화면 문구. 화면 언어 3개(M8)를 붙일 때 이 파일이 출발점이 된다.
import type { BibleChange, Job, JobStatus } from "./api";

export const STATUS_LABEL: Record<JobStatus, string> = {
  queued: "대기",
  running: "진행 중",
  waiting: "한도 대기",
  paused: "일시정지",
  done: "완료",
  failed: "실패",
  cancelled: "취소됨",
};

export const PAUSE_REASON: Record<string, string> = {
  user: "직접 멈춤",
  limit: "사용 한도",
  auth: "로그인 필요",
  pilot: "시험 번역 확인",
};

/** 상태 칩 문구: 시험 번역 확인을 기다리는 일시정지는 따로 */
export function statusLabel(j: Pick<Job, "status" | "pause_reason" | "held">): string {
  if (j.status === "paused" && j.pause_reason === "pilot") return "확인 대기";
  if (j.held) return "대기";
  return STATUS_LABEL[j.status];
}

export const needsPilotReview = (j: Job) => j.status === "paused" && j.pause_reason === "pilot";

export const FLAG_LABEL: Record<string, { label: string; help: string }> = {
  speaker_check: { label: "화자 확인", help: "누가 한 말인지 AI가 확신하지 못했어요." },
  overflow: { label: "넘침", help: "번역문이 말풍선에 다 들어가지 않아 테두리를 둘러 넘치게 썼어요." },
  untranslated: { label: "번역되지 않음", help: "번역을 받지 못해 원문을 그대로 두었어요." },
  text_only: { label: "대사만 번역", help: "이미지 없이 대사만으로 번역했어요. 화자와 호칭을 확인하세요." },
  locate: { label: "위치 확인", help: "AI가 찾았지만 감지가 놓친 글자예요. 위치는 정확하지 않을 수 있어요." },
  bible_stale: { label: "설정집 반영 안 됨", help: "고친 설정집으로 다시 번역하지 못해 이전 번역을 두었어요. 직접 확인하세요." },
  particle: { label: "조사 확인", help: "이름 뒤의 조사가 받침에 맞지 않아 보여요 (예: 하룬는 → 하룬은)." },
  redo_failed: { label: "다시 번역 안 됨", help: "화자를 고쳤지만 다시 번역하지 못해 이전 번역을 두었어요. 직접 확인하세요." },
};

export const TREATMENT_LABEL: Record<string, string> = {
  replace: "교체",
  annotate: "주석",
  ignore: "무시",
  keep: "원문 유지",
};

export const REGION_STATE: Record<string, string> = {
  reading: "글자 읽는 중",
  translating: "번역 중",
  retranslating: "다시 번역 중",
};

export const KIND_LABEL: Record<string, string> = {
  dialogue: "대사",
  narration: "내레이션",
  aside: "속말",
  sfx: "효과음",
  scene_text: "배경 글자",
};

/** 설정집에서 바꾼 것 한 줄 (적용 전 막대) */
export function changeSummary(changes: BibleChange[]): string {
  const of = (k: BibleChange["kind"]) => changes.filter((c) => c.kind === k);
  const names = of("name");
  const parts: string[] = [];
  if (names.length === 1) parts.push(`이름 표기 ${names[0].before || "(없음)"} → ${names[0].after || "(없음)"}`);
  else if (names.length) parts.push(`이름 표기 ${names.length}곳`);
  if (of("relation").length) parts.push(`호칭·말투 ${of("relation").length}곳`);
  if (of("term").length) parts.push(`용어 ${of("term").length}개`);
  if (of("style").length) parts.push("번역 방침 메모");
  if (!parts.length && of("info").length) parts.push("설명");
  return parts.length ? parts.join(" · ") : "바꾼 것을 확인하는 중…";
}

export function clock(epoch: number | null): string {
  if (!epoch) return "";
  const d = new Date(epoch * 1000);
  const today = new Date();
  const hm = d.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false });
  return d.toDateString() === today.toDateString() ? hm : `${d.getMonth() + 1}/${d.getDate()} ${hm}`;
}

export function volumeLabel(volume: number | null, name: string): string {
  if (volume === null) return name.replace(/\.(zip|cbz)$/i, "");
  return `${Number.isInteger(volume) ? volume : volume.toFixed(1)}권`;
}

/** 진행 막대 옆에 쓰는 한 줄 */
export function jobLine(j: Job): string {
  const p = j.progress;
  switch (j.status) {
    case "queued":
      return j.held ? "앞 권의 시험 번역 확인을 기다리는 중" : "차례를 기다리는 중";
    case "waiting":
      return j.pause_reason === "limit"
        ? `사용 한도 · ${clock(j.resume_at)}에 자동으로 이어서`
        : `연결 오류 · ${clock(j.resume_at)}에 다시 시도`;
    case "paused":
      if (j.pause_reason === "pilot") return `시험 번역 ${p.pilot}쪽을 확인해 주세요`;
      return PAUSE_REASON[j.pause_reason] ?? "일시정지";
    case "failed":
      return j.error || "실패";
    case "cancelled":
      return "취소됨";
    case "done":
      return `호출 ${j.usage.calls}회 · API 환산 $${j.usage.cost_usd_equivalent.toFixed(2)}`;
  }
  switch (j.stage) {
    case "detect":
      return `글자 찾는 중 ${p.detected}/${p.total}쪽`;
    case "analyze":
      return "작품 분석 중";
    case "translate":
      return j.pilot === "pending" ? `시험 번역 중 ${p.pilot_rendered}/${p.pilot}쪽` : `번역 중 ${p.rendered}/${p.total}쪽`;
    case "revise":
      return "설정집 반영 중";
    case "export":
      return "내보내는 중";
    default:
      return "마무리 중";
  }
}

export const isActive = (s: JobStatus) => s === "queued" || s === "running" || s === "waiting";
