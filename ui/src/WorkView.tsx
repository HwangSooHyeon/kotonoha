import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, imageUrl, jobAction, useWork, type BundleItem, type Job } from "./api";
import { Button, Progress, StatusChip } from "./components";
import { isActive, jobLine, volumeLabel } from "./format";

function useJobAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, action }: { id: number; action: "pause" | "resume" | "cancel" | "reveal" }) => jobAction(id, action),
    onSettled: () => qc.invalidateQueries(),
  });
}

export function JobActions({ job, onView, size = "sm" }: { job: Job; onView?: () => void; size?: "sm" | "md" }) {
  const act = useJobAction();
  const run = (action: "pause" | "resume" | "cancel" | "reveal") => act.mutate({ id: job.id, action });
  const canView = job.status === "done" || job.progress.rendered > 0;
  return (
    <div className="row gap-sm">
      {canView && onView && (
        <Button size={size} kind={job.status === "done" ? "primary" : "glass"} icon="split" onClick={onView}>
          결과 보기
        </Button>
      )}
      {job.status === "done" && job.output_exists && (
        <Button size={size} icon="reveal" onClick={() => run("reveal")} title="번역본 위치 열기" />
      )}
      {isActive(job.status) && <Button size={size} icon="pause" onClick={() => run("pause")} title="일시정지" />}
      {(job.status === "paused" || job.status === "failed") && (
        <Button size={size} icon="play" onClick={() => run("resume")} title="이어서 하기" />
      )}
      {job.status === "waiting" && <Button size={size} icon="retry" onClick={() => run("resume")} title="지금 다시 해 보기" />}
      {job.status !== "done" && job.status !== "cancelled" && (
        <Button size={size} kind="plain" icon="close" onClick={() => run("cancel")} title="취소" />
      )}
    </div>
  );
}

function BundleRow({ b, onView }: { b: BundleItem; onView: (job: Job) => void }) {
  const qc = useQueryClient();
  const translate = useMutation({
    mutationFn: () => api<Job>(`/bundles/${b.id}/translate`, { json: { preset: "balanced" } }),
    onSettled: () => qc.invalidateQueries(),
  });
  const job = b.job;
  return (
    <div className="bundle-row">
      <div className="bundle-thumb">{b.cover && <img src={imageUrl(`/canvases/${b.cover}/image`, 160)} alt="" loading="lazy" />}</div>
      <div className="bundle-main">
        <div className="row gap-sm baseline">
          <span className="bundle-title">{volumeLabel(b.volume, b.name)}</span>
          <span className="muted small ellipsis" title={b.source}>
            {b.volume !== null && `${b.name} · `}
            {b.pages}쪽
          </span>
        </div>
        {!b.source_exists && <div className="err small">원본을 찾을 수 없어요: {b.source}</div>}
        {job ? (
          <div className="bundle-progress">
            <div className="row gap-sm">
              <StatusChip status={job.status} />
              <span className={`small ellipsis ${job.status === "failed" ? "err" : "muted"}`} title={job.error || undefined}>
                {jobLine(job)}
              </span>
            </div>
            {job.status !== "done" && job.status !== "cancelled" && <Progress value={job.fraction} status={job.status} />}
          </div>
        ) : (
          <div className="muted small">아직 번역하지 않았어요</div>
        )}
      </div>
      <div className="bundle-actions">
        {job && job.status !== "cancelled" ? (
          <JobActions job={job} onView={() => onView(job)} />
        ) : (
          <Button size="sm" kind="primary" onClick={() => translate.mutate()} disabled={translate.isPending || !b.source_exists}>
            번역
          </Button>
        )}
      </div>
    </div>
  );
}

export function WorkView({ workId, onView }: { workId: number; onView: (job: Job) => void }) {
  const { data: w } = useWork(workId);
  if (!w) return <div className="loading" />;
  return (
    <section className="page">
      <header className="work-hero">
        <div className="hero-cover">{w.cover && <img src={imageUrl(`/canvases/${w.cover}/image`, 420)} alt="" />}</div>
        <div>
          <h1>{w.title}</h1>
          <div className="muted">
            {w.author && <span>{w.author} · </span>}
            {w.bundle_count}권
          </div>
        </div>
      </header>
      <div className="glass panel">
        {w.bundles.map((b) => (
          <BundleRow key={b.id} b={b} onView={onView} />
        ))}
      </div>
    </section>
  );
}
