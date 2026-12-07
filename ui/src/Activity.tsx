import { useEffect, useRef, useState } from "react";
import { useJobs, type Job } from "./api";
import { ExitDiv, Icon, Progress, StatusChip } from "./components";
import { isActive, jobLine, volumeLabel } from "./format";
import { msgs, useT } from "./i18n";
import { JobActions } from "./WorkView";

const M = msgs({
  ko: {
    jobs: "작업",
    jobsCount: (n: number) => `작업 ${n}`,
    attention: "확인이 필요한 작업이 있어요",
    order: "한 번에 하나씩, 같은 작품은 권수 순서로 처리해요",
    none: "아직 작업이 없어요.",
  },
  en: {
    jobs: "Jobs",
    jobsCount: (n: number) => `Jobs ${n}`,
    attention: "Some jobs need your attention",
    order: "One at a time; volumes of the same work run in order",
    none: "No jobs yet.",
  },
  ja: {
    jobs: "ジョブ",
    jobsCount: (n: number) => `ジョブ ${n}`,
    attention: "確認が必要なジョブがあります",
    order: "1件ずつ、同じ作品は巻数順に処理します",
    none: "まだジョブはありません。",
  },
});

/** 툴바의 작업 단추: 진행 중인 작업이 있으면 고리로 진행률을 보이고, 누르면 작업 목록이 열린다. */
export function ActivityButton({ onView, onOpenWork }: { onView: (job: Job) => void; onOpenWork: (id: number) => void }) {
  const m = useT(M);
  const { data: jobs = [] } = useJobs();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const active = jobs.filter((j) => isActive(j.status));
  const running = jobs.find((j) => j.status === "running");
  const attention = jobs.filter((j) => j.status === "failed" || (j.status === "paused" && j.pause_reason !== "user"));
  const shown = [...active, ...jobs.filter((j) => !isActive(j.status) && j.status !== "cancelled")].slice(0, 12);

  return (
    <div className="activity" ref={ref}>
      <button type="button" className={`btn btn-glass btn-md activity-btn${open ? " on" : ""}`} onClick={() => setOpen(!open)}>
        <Ring value={running?.fraction ?? 0} spinning={!!running} />
        <span>{active.length ? m.jobsCount(active.length) : m.jobs}</span>
        {attention.length > 0 && <span className="dot-err" title={m.attention} />}
      </button>
      {open && (
        <ExitDiv className="glass popover">
          <div className="popover-head">
            <span>{m.jobs}</span>
            <span className="muted small">{m.order}</span>
          </div>
          {shown.length === 0 && <div className="muted small pad">{m.none}</div>}
          {shown.map((j) => (
            <div key={j.id} className="activity-row">
              <button type="button" className="link ellipsis" onClick={() => (setOpen(false), onOpenWork(j.work_id))}>
                {j.work_title} · {volumeLabel(j.volume, j.bundle_name)}
              </button>
              <div className="row gap-sm">
                <StatusChip job={j} />
                <span className={`small ellipsis ${j.status === "failed" ? "err" : "muted"}`}>{jobLine(j)}</span>
              </div>
              {isActive(j.status) && <Progress value={j.fraction} status={j.status} />}
              <JobActions job={j} onView={() => (setOpen(false), onView(j))} />
            </div>
          ))}
        </ExitDiv>
      )}
    </div>
  );
}

function Ring({ value, spinning }: { value: number; spinning: boolean }) {
  const r = 7;
  const c = 2 * Math.PI * r;
  if (!spinning) return <Icon name="activity" size={17} />;
  return (
    <svg width={18} height={18} viewBox="0 0 18 18" className="ring" aria-hidden>
      <circle cx="9" cy="9" r={r} className="ring-track" />
      <circle cx="9" cy="9" r={r} className="ring-fill" strokeDasharray={c} strokeDashoffset={c * (1 - Math.max(0.04, value))} />
    </svg>
  );
}
