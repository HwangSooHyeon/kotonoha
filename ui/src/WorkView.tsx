import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, errText, imageUrl, jobAction, LANG_LABEL, useBible, useWork, type BundleItem, type Job, type JobActionName, type Lang } from "./api";
import { Button, Icon, notify, Progress, StatusChip } from "./components";
import { openExport } from "./ExportSheet";
import { isActive, jobLine, needsPilotReview, volumeLabel } from "./format";
import { msgs, useT } from "./i18n";
import { DeleteWorkSheet, M as LM } from "./Library";
import { phrase } from "./phrase";

const M = msgs({
  ko: {
    viewResults: "결과 보기",
    awake: "번역하는 동안에는 컴퓨터가 잠자기에 들지 않아요. 다만 노트북 덮개를 닫으면 잠들어 번역이 멈추니 열어 두세요.",
    approveTitle: "시험 번역을 승인하고 나머지를 번역해요",
    continue: "계속 번역",
    reveal: "번역본 위치 열기",
    revealShort: "위치 열기",
    exportShort: "내보내기",
    exportTitle: "내보내기 설정 (형태·포맷·위치)",
    pause: "일시정지",
    resume: "이어서 하기",
    retryNow: "지금 다시 해 보기",
    cancel: "취소",
    stopRevising: "고치기 그만두기 (지금까지의 결과는 그대로 둬요)",
    slices: (n: number) => `웹툰 조각 ${n}개`,
    pages: (n: number) => `${n}쪽`,
    source: (lang: string) => `${lang} 원문`,
    missing: (path: string) => `원본을 찾을 수 없어요: ${path}`,
    targetLang: "번역 언어",
    notYet: "아직 번역하지 않았어요",
    translateInto: (lang: string) => `${lang}로 번역`,
    pilotDone: (n: number) => `시험 번역 ${n}쪽이 끝났어요`,
    pilotBody:
      "이야기마다 앞부분만 먼저 번역했어요. 이름 표기와 말투가 마음에 드는지 결과를 보고, 고칠 것이 있으면 설정집에서 고치세요. 고친 항목이 들어간 대사만 다시 번역해요. 괜찮으면 계속 번역을 누르세요.",
    bible: "설정집",
    volumes: (n: number) => `${n}권`,
    bibleLater: "작품 분석이 끝나면 설정집이 생겨요",
    characters: (n: number) => `인물 ${n}`,
  },
  en: {
    viewResults: "View results",
    awake: "Your computer won't go to sleep while translating. Closing a laptop's lid still puts it to sleep and stops the translation, so keep it open.",
    approveTitle: "Approve the pilot and translate the rest",
    continue: "Continue translating",
    reveal: "Show in folder (translation)", // 보이는 글(Show in folder)이 읽는 이름 안에 들게 (Voice Control)
    revealShort: "Show in folder",
    exportShort: "Export",
    exportTitle: "Export settings (form, format, folder)",
    pause: "Pause",
    resume: "Resume",
    retryNow: "Try again now",
    cancel: "Cancel",
    stopRevising: "Stop revising (keeps the results so far)",
    slices: (n: number) => (n === 1 ? "1 webtoon slice" : `${n} webtoon slices`),
    pages: (n: number) => (n === 1 ? "1 page" : `${n} pages`),
    source: (lang: string) => `${lang} source`,
    missing: (path: string) => `Can't find the original: ${path}`,
    targetLang: "Target language",
    notYet: "Not translated yet",
    translateInto: (lang: string) => `Translate into ${lang}`,
    pilotDone: (n: number) => `The ${n}-page pilot translation is done`,
    pilotBody:
      "The opening of each story was translated first. Check the results to see if you like the name spellings and speech styles, and fix anything in the series bible. Only lines that use the fixed entries are retranslated. If it looks good, click Continue translating.",
    bible: "Series bible",
    volumes: (n: number) => (n === 1 ? "1 volume" : `${n} volumes`),
    bibleLater: "The series bible appears once the work analysis is done",
    characters: (n: number) => (n === 1 ? "1 character" : `${n} characters`),
  },
  ja: {
    viewResults: "結果を見る",
    awake: "翻訳中はパソコンがスリープしません。ただし、ノートパソコンのふたを閉じるとスリープして翻訳が止まるので、開けたままにしてください。",
    approveTitle: "試し翻訳を承認して残りを翻訳します",
    continue: "翻訳を続ける",
    reveal: "翻訳版の場所を開く",
    revealShort: "場所を開く",
    exportShort: "書き出し",
    exportTitle: "書き出し設定(形態・フォーマット・場所)",
    pause: "一時停止",
    resume: "再開",
    retryNow: "今すぐ再試行",
    cancel: "キャンセル",
    stopRevising: "修正をやめる (これまでの結果はそのまま残ります)",
    slices: (n: number) => `ウェブトゥーンの分割画像 ${n}枚`,
    pages: (n: number) => `${n}ページ`,
    source: (lang: string) => `${lang}原文`,
    missing: (path: string) => `元のファイルが見つかりません: ${path}`,
    targetLang: "翻訳先の言語",
    notYet: "まだ翻訳していません",
    translateInto: (lang: string) => `${lang}に翻訳`,
    pilotDone: (n: number) => `試し翻訳 ${n}ページが終わりました`,
    pilotBody:
      "ストーリーごとに冒頭だけを先に翻訳しました。名前の表記や口調が気に入るか結果を見て、直したいところがあれば設定集で直してください。直した項目を含むセリフだけを再翻訳します。問題なければ「翻訳を続ける」を押してください。",
    bible: "設定集",
    volumes: (n: number) => `${n}巻`,
    bibleLater: "作品分析が終わると設定集ができます",
    characters: (n: number) => `登場人物 ${n}人`,
  },
});

export function useJobAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, action }: { id: number; action: JobActionName }) => jobAction(id, action),
    onError: (e) => notify(errText(e), "err"), // 거절된 까닭을 보인다 (그새 상태가 바뀌었을 때 등)
    onSettled: () => qc.invalidateQueries(),
  });
}

// labeled: 작품 화면처럼 자리가 넉넉하면 위치 열기·내보내기에 이름도 단다. 멈춤·재개·취소는 늘 아이콘만 (작업 목록은 좁아 아이콘만)
export function JobActions({ job, onView, size = "sm", labeled = false }: { job: Job; onView?: () => void; size?: "sm" | "md"; labeled?: boolean }) {
  const m = useT(M);
  const act = useJobAction();
  const run = (action: JobActionName) => act.mutate({ id: job.id, action });
  const canView = job.status === "done" || job.progress.rendered > 0;
  const pilot = needsPilotReview(job);
  return (
    <div className="row gap-sm">
      {canView && onView && (
        <Button size={size} kind={job.status === "done" ? "primary" : "glass"} icon="split" onClick={onView}>
          {m.viewResults}
        </Button>
      )}
      {pilot && (
        <Button size={size} kind="primary" icon="play" onClick={() => run("approve")} title={m.approveTitle}>
          {m.continue}
        </Button>
      )}
      {/* 끝난 작업이면 늘 둔다: 결과 파일이 아직(다시 내보내는 중)·이제(지움) 없으면 사라지지 않고 누를 수 없게만 (12-11 기기 확인) */}
      {job.status === "done" && (
        <Button size={size} icon="reveal" onClick={() => run("reveal")} title={m.reveal} disabled={!job.output_exists}>
          {labeled && m.revealShort}
        </Button>
      )}
      {job.status !== "cancelled" && (
        <Button size={size} icon="export" onClick={() => openExport(job.id)} title={m.exportTitle}>
          {labeled && m.exportShort}
        </Button>
      )}
      {isActive(job.status) && <Button size={size} icon="pause" onClick={() => run("pause")} title={m.pause} />}
      {((job.status === "paused" && !pilot) || job.status === "failed") && (
        <Button size={size} icon="play" onClick={() => run("resume")} title={m.resume} />
      )}
      {job.status === "waiting" && <Button size={size} icon="retry" onClick={() => run("resume")} title={m.retryNow} />}
      {job.status !== "done" && job.status !== "cancelled" && (
        <Button size={size} kind="plain" icon="close" onClick={() => run("cancel")} title={job.finished ? m.stopRevising : m.cancel} />
      )}
    </div>
  );
}

function BundleRow({ b, onView }: { b: BundleItem; onView: (job: Job) => void }) {
  const m = useT(M);
  const qc = useQueryClient();
  const target: Lang = b.source_lang === "ko" ? "ja" : "ko"; // 처음 번역할 때 기본 번역 언어
  const translate = useMutation({
    mutationFn: () => api<Job>(`/bundles/${b.id}/translate`, { json: { target } }), // 조합은 설정의 기본을 따른다
    onError: (e) => notify(errText(e), "err"),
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
            {b.format === "webtoon" ? m.slices(b.pages) : m.pages(b.pages)} · {m.source(LANG_LABEL[b.source_lang] ?? b.source_lang)}
          </span>
        </div>
        {!b.source_exists && <div className="err small">{m.missing(b.source)}</div>}
        {jobs.length ? (
          <div className="bundle-jobs">
            {jobs.map((job) => (
              <div key={job.id} className="bundle-job">
                <div className="bundle-progress">
                  <div className="row gap-sm">
                    <span className="lang-tag" title={m.targetLang}>
                      → {LANG_LABEL[job.target as Lang] ?? job.target}
                    </span>
                    <StatusChip job={job} />
                    <span className={`small ellipsis ${job.status === "failed" ? "err" : "muted"}`} title={job.error || undefined}>
                      {jobLine(job)}
                    </span>
                  </div>
                  {job.status !== "done" && !needsPilotReview(job) && <Progress value={job.fraction} status={job.status} />}
                  {job.status === "running" && <div className="muted small">{m.awake}</div>}
                </div>
                <JobActions job={job} onView={() => onView(job)} labeled />
              </div>
            ))}
          </div>
        ) : (
          <div className="muted small">{m.notYet}</div>
        )}
      </div>
      {!jobs.length && (
        <div className="bundle-actions">
          <Button size="sm" kind="primary" onClick={() => translate.mutate()} disabled={translate.isPending || !b.source_exists}>
            {m.translateInto(LANG_LABEL[target])}
          </Button>
        </div>
      )}
    </div>
  );
}

/** 시험 번역이 끝나 확인을 기다릴 때: 무엇을 보면 되는지와 다음 행동 */
function PilotReview({ jobs, onView, onBible }: { jobs: Job[]; onView: (job: Job) => void; onBible: () => void }) {
  const m = useT(M);
  const act = useJobAction();
  const pages = jobs.reduce((n, j) => n + j.progress.pilot, 0);
  return (
    <div className="glass pilot-card">
      <div className="pilot-icon">
        <Icon name="check" size={22} />
      </div>
      <div className="pilot-text">
        <div className="pilot-title">{m.pilotDone(pages)}</div>
        <div className="muted">{m.pilotBody}</div>
      </div>
      <div className="pilot-actions">
        <Button icon="split" onClick={() => onView(jobs[0])}>
          {m.viewResults}
        </Button>
        <Button icon="book" onClick={onBible}>
          {m.bible}
        </Button>
        <Button
          kind="primary"
          icon="play"
          onClick={() => jobs.forEach((j) => act.mutate({ id: j.id, action: "approve" }))}
          disabled={act.isPending}
        >
          {m.continue}
        </Button>
      </div>
    </div>
  );
}

export function WorkView({
  workId,
  onView,
  onBible,
  onDeleted,
}: {
  workId: number;
  onView: (job: Job) => void;
  onBible: () => void;
  onDeleted: () => void;
}) {
  const m = useT(M);
  const lm = useT(LM);
  const { data: w } = useWork(workId);
  const [deleting, setDeleting] = useState(false);
  const { data: bible } = useBible(workId, w?.targets?.[0] ?? "ko");
  if (!w) return <div className="loading" />;
  const pilots = w.bundles.map((b) => b.job).filter((j): j is Job => !!j && needsPilotReview(j));
  const people = bible?.data?.characters.length ?? 0;
  return (
    <section className="page">
      <header className="work-hero">
        <div className="hero-cover">{w.cover && <img src={imageUrl(`/canvases/${w.cover}/image`, 420)} alt="" />}</div>
        <div className="grow min0">
          <h1>{phrase(w.title)}</h1>
          <div className="muted">
            {w.author && <span>{w.author} · </span>}
            {m.volumes(w.bundle_count)}
          </div>
        </div>
        <Button icon="book" onClick={onBible} disabled={!bible?.data} title={bible?.data ? undefined : m.bibleLater}>
          {m.bible}
          {people > 0 && <span className="muted"> · {m.characters(people)}</span>}
        </Button>
        <Button kind="plain" icon="trash" onClick={() => setDeleting(true)} title={lm.deleteHint} />
      </header>
      {deleting && <DeleteWorkSheet work={w} onClose={() => setDeleting(false)} onDone={onDeleted} />}
      {pilots.length > 0 && <PilotReview jobs={pilots} onView={onView} onBible={onBible} />}
      <div className="glass panel">
        {w.bundles.map((b) => (
          <BundleRow key={b.id} b={b} onView={onView} />
        ))}
      </div>
    </section>
  );
}
