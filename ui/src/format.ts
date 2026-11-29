// 화면 문구. 화면 언어 3개(M8)를 붙일 때 이 파일이 출발점이 된다.
import type { Job, JobStatus } from "./api";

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
};

export const FLAG_LABEL: Record<string, { label: string; help: string }> = {
  speaker_check: { label: "화자 확인", help: "누가 한 말인지 AI가 확신하지 못했어요." },
  overflow: { label: "넘침", help: "번역문이 말풍선에 다 들어가지 않아 테두리를 둘러 넘치게 썼어요." },
  untranslated: { label: "번역되지 않음", help: "번역을 받지 못해 원문을 그대로 두었어요." },
  text_only: { label: "대사만 번역", help: "이미지 없이 대사만으로 번역했어요. 화자와 호칭을 확인하세요." },
  locate: { label: "위치 확인", help: "AI가 찾았지만 감지가 놓친 글자예요. 위치는 정확하지 않을 수 있어요." },
};

export const KIND_LABEL: Record<string, string> = {
  dialogue: "대사",
  narration: "내레이션",
  aside: "속말",
  sfx: "효과음",
  scene_text: "배경 글자",
};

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
      return "차례를 기다리는 중";
    case "waiting":
      return j.pause_reason === "limit"
        ? `사용 한도 · ${clock(j.resume_at)}에 자동으로 이어서`
        : `연결 오류 · ${clock(j.resume_at)}에 다시 시도`;
    case "paused":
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
      return `번역 중 ${p.rendered}/${p.total}쪽`;
    case "export":
      return "내보내는 중";
    default:
      return "마무리 중";
  }
}

export const isActive = (s: JobStatus) => s === "queued" || s === "running" || s === "waiting";
