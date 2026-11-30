import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, imageUrl, jobAction, LANG_LABEL, useBible, useWork, type BundleItem, type Job, type JobActionName, type Lang } from "./api";
import { Button, Icon, Progress, StatusChip } from "./components";
import { openExport } from "./ExportSheet";
import { isActive, jobLine, needsPilotReview, volumeLabel } from "./format";

export function useJobAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, action }: { id: number; action: JobActionName }) => jobAction(id, action),
    onSettled: () => qc.invalidateQueries(),
  });
}

export function JobActions({ job, onView, size = "sm" }: { job: Job; onView?: () => void; size?: "sm" | "md" }) {
  const act = useJobAction();
  const run = (action: JobActionName) => act.mutate({ id: job.id, action });
  const canView = job.status === "done" || job.progress.rendered > 0;
  const pilot = needsPilotReview(job);
  return (
    <div className="row gap-sm">
      {canView && onView && (
        <Button size={size} kind={job.status === "done" ? "primary" : "glass"} icon="split" onClick={onView}>
          결과 보기
        </Button>
      )}
      {pilot && (
        <Button size={size} kind="primary" icon="play" onClick={() => run("approve")} title="시험 번역을 승인하고 나머지를 번역해요">
          계속 번역
        </Button>
      )}
      {job.status === "done" && job.output_exists && (
        <Button size={size} icon="reveal" onClick={() => run("reveal")} title="번역본 위치 열기" />
      )}
      {job.status !== "cancelled" && (
        <Button size={size} icon="export" onClick={() => openExport(job.id)} title="내보내기 설정 (형태·포맷·위치)" />
      )}
      {isActive(job.status) && <Button size={size} icon="pause" onClick={() => run("pause")} title="일시정지" />}
      {((job.status === "paused" && !pilot) || job.status === "failed") && (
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
  const target: Lang = b.source_lang === "ko" ? "ja" : "ko"; // 처음 번역할 때 기본 번역 언어
  const translate = useMutation({
    mutationFn: () => api<Job>(`/bundles/${b.id}/translate`, { json: { preset: "balanced", target } }),
    onSettled: () => qc.invalidateQueries(),
  });
  const jobs = (b.jobs ?? (b.job ? [b.job] : [])).filter((j) => j.status !== "cancelled");
  return (
    <div className="bundle-row">
      <div className="bundle-thumb">{b.cover && <img src={imageUrl(`/canvases/${b.cover}/image`, 160)} alt="" loading="lazy" />}</div>
      <div className="bundle-main">
        <div className="row gap-sm baseline">
          <span className="bundle-title">{volumeLabel(b.volume, b.name)}</span>
          <span className="muted small ellipsis" title={b.source}>
            {b.volume !== null && `${b.name} · `}
            {b.format === "webtoon" ? `웹툰 조각 ${b.pages}개` : `${b.pages}쪽`} · {LANG_LABEL[b.source_lang] ?? b.source_lang} 원문
          </span>
        </div>
        {!b.source_exists && <div className="err small">원본을 찾을 수 없어요: {b.source}</div>}
        {jobs.length ? (
          <div className="bundle-jobs">
            {jobs.map((job) => (
              <div key={job.id} className="bundle-job">
                <div className="bundle-progress">
                  <div className="row gap-sm">
                    <span className="lang-tag" title="번역 언어">
                      → {LANG_LABEL[job.target as Lang] ?? job.target}
                    </span>
                    <StatusChip job={job} />
                    <span className={`small ellipsis ${job.status === "failed" ? "err" : "muted"}`} title={job.error || undefined}>
                      {jobLine(job)}
                    </span>
                  </div>
                  {job.status !== "done" && !needsPilotReview(job) && <Progress value={job.fraction} status={job.status} />}
                </div>
                <JobActions job={job} onView={() => onView(job)} />
              </div>
            ))}
          </div>
        ) : (
          <div className="muted small">아직 번역하지 않았어요</div>
        )}
      </div>
      {!jobs.length && (
        <div className="bundle-actions">
          <Button size="sm" kind="primary" onClick={() => translate.mutate()} disabled={translate.isPending || !b.source_exists}>
            {LANG_LABEL[target]}로 번역
          </Button>
        </div>
      )}
    </div>
  );
}

/** 시험 번역이 끝나 확인을 기다릴 때: 무엇을 보면 되는지와 다음 행동 */
function PilotReview({ jobs, onView, onBible }: { jobs: Job[]; onView: (job: Job) => void; onBible: () => void }) {
  const act = useJobAction();
  const pages = jobs.reduce((n, j) => n + j.progress.pilot, 0);
  return (
    <div className="glass pilot-card">
      <div className="pilot-icon">
        <Icon name="check" size={22} />
      </div>
      <div className="pilot-text">
        <div className="pilot-title">시험 번역 {pages}쪽이 끝났어요</div>
        <div className="muted">
          이야기마다 앞부분만 먼저 번역했어요. 이름 표기와 말투가 마음에 드는지 결과를 보고, 고칠 것이 있으면 설정집에서 고치세요.
          고친 항목이 들어간 대사만 다시 번역해요. 괜찮으면 계속 번역을 누르세요.
        </div>
      </div>
      <div className="pilot-actions">
        <Button icon="split" onClick={() => onView(jobs[0])}>
          결과 보기
        </Button>
        <Button icon="book" onClick={onBible}>
          설정집
        </Button>
        <Button
          kind="primary"
          icon="play"
          onClick={() => jobs.forEach((j) => act.mutate({ id: j.id, action: "approve" }))}
          disabled={act.isPending}
        >
          계속 번역
        </Button>
      </div>
    </div>
  );
}

export function WorkView({ workId, onView, onBible }: { workId: number; onView: (job: Job) => void; onBible: () => void }) {
  const { data: w } = useWork(workId);
  const { data: bible } = useBible(workId, w?.targets?.[0] ?? "ko");
  if (!w) return <div className="loading" />;
  const pilots = w.bundles.map((b) => b.job).filter((j): j is Job => !!j && needsPilotReview(j));
  const people = bible?.data?.characters.length ?? 0;
  return (
    <section className="page">
      <header className="work-hero">
        <div className="hero-cover">{w.cover && <img src={imageUrl(`/canvases/${w.cover}/image`, 420)} alt="" />}</div>
        <div className="grow min0">
          <h1>{w.title}</h1>
          <div className="muted">
            {w.author && <span>{w.author} · </span>}
            {w.bundle_count}권
          </div>
        </div>
        <Button icon="book" onClick={onBible} disabled={!bible?.data} title={bible?.data ? undefined : "작품 분석이 끝나면 설정집이 생겨요"}>
          설정집{people > 0 && <span className="muted"> · 인물 {people}</span>}
        </Button>
      </header>
      {pilots.length > 0 && <PilotReview jobs={pilots} onView={onView} onBible={onBible} />}
      <div className="glass panel">
        {w.bundles.map((b) => (
          <BundleRow key={b.id} b={b} onView={onView} />
        ))}
      </div>
    </section>
  );
}
