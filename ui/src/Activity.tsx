import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { hideFinishedJobs, useJobs, type Job } from "./api";
import { Button, ExitDiv, Icon, Progress, StatusChip } from "./components";
import { isActive, jobLine, volumeLabel } from "./format";
import { msgs, useT } from "./i18n";
import { JobActions, useJobAction } from "./WorkView";

const M = msgs({
  ko: {
    jobs: "작업",
    jobsCount: (n: number) => `작업 ${n}`,
    attention: "확인이 필요한 작업이 있어요",
    order: "한 번에 하나씩, 같은 작품은 권수 순서로 처리해요",
    none: "아직 작업이 없어요.",
    cleared: "목록이 비었어요. 결과는 각 작품에 그대로 있어요.",
    remove: "목록에서 지우기 (결과는 작품에 남아요)",
    clearDone: "끝난 작업 지우기",
  },
  en: {
    jobs: "Jobs",
    jobsCount: (n: number) => `Jobs ${n}`,
    attention: "Some jobs need your attention",
    order: "One at a time; volumes of the same work run in order",
    none: "No jobs yet.",
    cleared: "The list is clear. Results stay in each work.",
    remove: "Remove from list (results stay in the work)",
    clearDone: "Clear finished",
  },
  ja: {
    jobs: "ジョブ",
    jobsCount: (n: number) => `ジョブ ${n}`,
    attention: "確認が必要なジョブがあります",
    order: "1件ずつ、同じ作品は巻数順に処理します",
    none: "まだジョブはありません。",
    cleared: "一覧は空です。結果は各作品に残っています。",
    remove: "一覧から消す(結果は作品に残ります)",
    clearDone: "終わったジョブを消す",
  },
});

/** 띠의 작업 단추: 진행 중인 작업이 있으면 고리로 진행률을 보이고, 누르면 작업 목록이 열린다.
 *  끝난 작업은 목록에서 지울 수 있다(하나씩 또는 한꺼번에). 결과와 작품은 서재에 그대로 남는다. */
export function ActivityButton({ onView, onOpenWork }: { onView: (job: Job) => void; onOpenWork: (id: number) => void }) {
  const m = useT(M);
  const { data: jobs = [] } = useJobs();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && (e.preventDefault(), setOpen(false)); // 받았다고 남긴다: 설정은 이 Esc로 닫히지 않는다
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
  const listed = jobs.filter((j) => !j.hidden);
  const shown = [...listed.filter((j) => isActive(j.status)), ...listed.filter((j) => !isActive(j.status) && j.status !== "cancelled")].slice(0, 12);
  const finished = listed.some(ended);
  const act = useJobAction();
  const qc = useQueryClient();
  const clearDone = () => hideFinishedJobs().finally(() => qc.invalidateQueries());

  return (
    <div className="activity" ref={ref}>
      <button type="button" className={`btn btn-plain btn-md activity-btn${open ? " on" : ""}`} onClick={() => setOpen(!open)}>
        <Ring value={running?.fraction ?? 0} spinning={!!running} />
        <span>{active.length ? m.jobsCount(active.length) : m.jobs}</span>
        {attention.length > 0 && <span className="dot-err" title={m.attention} />}
      </button>
      {open && (
        <ExitDiv className="glass popover">
          <div className="popover-head">
            <div className="row gap-sm">
              <span className="grow">{m.jobs}</span>
              {finished && (
                <Button size="sm" kind="plain" onClick={clearDone}>
                  {m.clearDone}
                </Button>
              )}
            </div>
            <span className="muted small">{m.order}</span>
          </div>
          {shown.length === 0 && <div className="muted small pad">{jobs.some((j) => j.hidden) ? m.cleared : m.none}</div>}
          {shown.map((j) => (
            <div key={j.id} className="activity-row">
              <div className="row gap-sm">
                <button type="button" className="link ellipsis grow" onClick={() => (setOpen(false), onOpenWork(j.work_id))}>
                  {j.work_title} · {volumeLabel(j.volume, j.bundle_name)}
                </button>
                {ended(j) && (
                  <Button size="sm" kind="plain" icon="close" title={m.remove} onClick={() => act.mutate({ id: j.id, action: "hide" })} />
                )}
              </div>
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

/** 목록에서 지울 수 있는 작업: 끝났다 (완료·실패·취소). 멈춘 작업은 다시 이어 할 수 있어 남긴다. */
const ended = (j: Job) => j.status === "done" || j.status === "failed" || j.status === "cancelled";

function Ring({ value, spinning }: { value: number; spinning: boolean }) {
  const r = 7;
  const c = 2 * Math.PI * r;
  if (!spinning) return <Icon name="jobs" size={16} />;
  return (
    <svg width={16} height={16} viewBox="0 0 18 18" className="ring" aria-hidden>
      <circle cx="9" cy="9" r={r} className="ring-track" />
      <circle cx="9" cy="9" r={r} className="ring-fill" strokeDasharray={c} strokeDashoffset={c * (1 - Math.max(0.04, value))} />
    </svg>
  );
}
