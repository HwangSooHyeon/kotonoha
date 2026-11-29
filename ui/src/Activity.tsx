import { useEffect, useRef, useState } from "react";
import { useJobs, type Job } from "./api";
import { Icon, Progress, StatusChip } from "./components";
import { isActive, jobLine, volumeLabel } from "./format";
import { JobActions } from "./WorkView";

/** 툴바의 작업 단추: 진행 중인 작업이 있으면 고리로 진행률을 보이고, 누르면 작업 목록이 열린다. */
export function ActivityButton({ onView, onOpenWork }: { onView: (job: Job) => void; onOpenWork: (id: number) => void }) {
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
        <span>{active.length ? `작업 ${active.length}` : "작업"}</span>
        {attention.length > 0 && <span className="dot-err" title="확인이 필요한 작업이 있어요" />}
      </button>
      {open && (
        <div className="glass popover">
          <div className="popover-head">
            <span>작업</span>
            <span className="muted small">한 번에 하나씩, 같은 작품은 권수 순서로 처리해요</span>
          </div>
          {shown.length === 0 && <div className="muted small pad">아직 작업이 없어요.</div>}
          {shown.map((j) => (
            <div key={j.id} className="activity-row">
              <button type="button" className="link ellipsis" onClick={() => (setOpen(false), onOpenWork(j.work_id))}>
                {j.work_title} · {volumeLabel(j.volume, j.bundle_name)}
              </button>
              <div className="row gap-sm">
                <StatusChip status={j.status} />
                <span className={`small ellipsis ${j.status === "failed" ? "err" : "muted"}`}>{jobLine(j)}</span>
              </div>
              {isActive(j.status) && <Progress value={j.fraction} status={j.status} />}
              <JobActions job={j} onView={() => (setOpen(false), onView(j))} />
            </div>
          ))}
        </div>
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
