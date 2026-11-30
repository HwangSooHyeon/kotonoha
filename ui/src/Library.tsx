import { imageUrl, useWorks, type Job, type Work } from "./api";
import { Button, Icon, Progress, StatusChip } from "./components";
import { isActive, jobLine, needsPilotReview } from "./format";
import { msgs, useT } from "./i18n";

const M = msgs({
  ko: {
    volumes: (n: number) => `${n}권`,
    volumesDone: (n: number) => `${n}권 완료`,
    dropHere: "만화 zip이나 폴더를 여기로 끌어다 놓으세요",
    intro: "작품 전체를 먼저 읽고 등장인물과 호칭을 잡은 뒤, 원본 이미지의 글자 부분만 번역해 넣어요.",
    formats: "zip · CBZ · 이미지 폴더 (JPG, PNG, WebP, AVIF)",
    pickFiles: "파일 고르기",
    pickFolder: "폴더 고르기",
    enterPaths: "경로 입력",
    title: "서재",
    works: (n: number) => `작품 ${n}개`,
  },
  en: {
    volumes: (n: number) => (n === 1 ? "1 volume" : `${n} volumes`),
    volumesDone: (n: number) => `${n} done`,
    dropHere: "Drop a comic zip or folder here",
    intro:
      "Kotonoha reads the whole work first to pin down the characters and how they address each other, then translates only the text in the original images.",
    formats: "zip · CBZ · image folders (JPG, PNG, WebP, AVIF)",
    pickFiles: "Choose files",
    pickFolder: "Choose folder",
    enterPaths: "Enter paths",
    title: "Library",
    works: (n: number) => (n === 1 ? "1 work" : `${n} works`),
  },
  ja: {
    volumes: (n: number) => `${n}巻`,
    volumesDone: (n: number) => `${n}巻完了`,
    dropHere: "漫画のzipやフォルダをここにドロップしてください",
    intro: "まず作品全体を読んで登場人物と呼び方を把握してから、元の画像の文字部分だけを翻訳して入れます。",
    formats: "zip · CBZ · 画像フォルダ(JPG、PNG、WebP、AVIF)",
    pickFiles: "ファイルを選ぶ",
    pickFolder: "フォルダを選ぶ",
    enterPaths: "パスを入力",
    title: "ライブラリ",
    works: (n: number) => `作品 ${n}件`,
  },
});

/** 작품에서 지금 보여 줄 작업 하나: 진행 중 > 대기 > 멈춤·실패 > 마지막 */
export function headlineJob(w: Work): Job | null {
  const jobs = w.bundles.map((b) => b.job).filter((j): j is Job => j !== null);
  const rank = (j: Job) =>
    needsPilotReview(j) ? -1 : j.status === "running" ? 0 : j.status === "waiting" ? 1 : j.status === "queued" ? 2 : j.status === "failed" || j.status === "paused" ? 3 : 4;
  return jobs.sort((a, b) => rank(a) - rank(b))[0] ?? null;
}

function WorkCard({ work, onOpen }: { work: Work; onOpen: () => void }) {
  const m = useT(M);
  const job = headlineJob(work);
  const done = work.bundles.filter((b) => b.job?.status === "done").length;
  return (
    <button type="button" className="work-card" onClick={onOpen}>
      <div className="cover">
        {work.cover ? <img src={imageUrl(`/canvases/${work.cover}/image`, 360)} alt="" loading="lazy" /> : <div className="cover-empty" />}
        {job && isActive(job.status) && (
          <div className="cover-progress">
            <Progress value={job.fraction} status={job.status} />
          </div>
        )}
      </div>
      <div className="work-meta">
        <div className="work-title" title={work.title}>
          {work.title}
        </div>
        <div className="work-sub">
          {work.author && <span>{work.author}</span>}
          <span>
            {m.volumes(work.bundle_count)}
            {done > 0 && done < work.bundle_count ? ` · ${m.volumesDone(done)}` : ""}
          </span>
        </div>
        {job && (job.status !== "done" || done === work.bundle_count) && (
          <div className="work-status">
            <StatusChip job={job} />
            {(isActive(job.status) || needsPilotReview(job)) && <span className="muted small ellipsis">{jobLine(job)}</span>}
          </div>
        )}
      </div>
    </button>
  );
}

export function EmptyLibrary({ onPick, canPick, onPaste }: { onPick: (k: "files" | "folder") => void; canPick: boolean; onPaste: () => void }) {
  const m = useT(M);
  return (
    <div className="empty">
      <div className="glass drop-hint">
        <div className="drop-icon">
          <Icon name="pages" size={40} />
        </div>
        <h2>{m.dropHere}</h2>
        <p className="muted">
          {m.intro}
          <br />
          {m.formats}
        </p>
        <div className="row gap">
          {canPick ? (
            <>
              <Button kind="primary" icon="file" onClick={() => onPick("files")}>
                {m.pickFiles}
              </Button>
              <Button icon="folder" onClick={() => onPick("folder")}>
                {m.pickFolder}
              </Button>
            </>
          ) : (
            <Button kind="primary" icon="file" onClick={onPaste}>
              {m.enterPaths}
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}

export function Library({
  onOpen,
  onPick,
  canPick,
  onPaste,
}: {
  onOpen: (id: number) => void;
  onPick: (k: "files" | "folder") => void;
  canPick: boolean;
  onPaste: () => void;
}) {
  const m = useT(M);
  const { data: works, isLoading } = useWorks();
  if (isLoading || !works) return <div className="loading" />;
  if (works.length === 0) return <EmptyLibrary onPick={onPick} canPick={canPick} onPaste={onPaste} />;
  return (
    <section className="page">
      <header className="section-head">
        <h1>{m.title}</h1>
        <span className="muted">{m.works(works.length)}</span>
      </header>
      <div className="grid">
        {works.map((w) => (
          <WorkCard key={w.id} work={w} onOpen={() => onOpen(w.id)} />
        ))}
      </div>
    </section>
  );
}
