import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { ActivityButton } from "./Activity";
import { BibleScreen } from "./Bible";
import { api, jobAction, useEngineEvents, useHealth, useJobs, useStatus, useWork, type Job, type Lang } from "./api";
import { Banner, Button, Icon } from "./components";
import { volumeLabel } from "./format";
import { ImportSheet, PathSheet } from "./ImportSheet";
import { Library } from "./Library";
import { Viewer } from "./Viewer";
import { WorkView } from "./WorkView";

type View =
  | { kind: "library" }
  | { kind: "work"; id: number }
  | { kind: "bible"; workId: number; target?: Lang }
  | { kind: "viewer"; jobId: number; workId: number; canvas?: number };

declare global {
  interface Window {
    pywebview?: unknown;
  }
}

/** 창에 파일을 끌어오는 동안 덮개를 보인다. 실제 경로는 앱 창(pywebview)이 엔진으로 보내고, 엔진이 drop 알림을 준다. */
function useDragOverlay(onBrowserDrop: () => void) {
  const [dragging, setDragging] = useState(false);
  const depth = useRef(0);
  useEffect(() => {
    const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes("Files");
    const enter = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth.current += 1;
      setDragging(true);
    };
    const over = (e: DragEvent) => hasFiles(e) && e.preventDefault();
    const leave = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      depth.current = Math.max(0, depth.current - 1);
      if (depth.current === 0) setDragging(false);
    };
    const drop = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault(); // 웹뷰가 파일로 이동해 버리지 않게
      depth.current = 0;
      setDragging(false);
      if (!window.pywebview) onBrowserDrop(); // 브라우저에서 띄운 개발 화면: 경로를 알 수 없다
    };
    window.addEventListener("dragenter", enter);
    window.addEventListener("dragover", over);
    window.addEventListener("dragleave", leave);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragenter", enter);
      window.removeEventListener("dragover", over);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("drop", drop);
    };
  }, [onBrowserDrop]);
  return dragging;
}

function Title({ view }: { view: View }) {
  const workId = view.kind === "work" ? view.id : view.kind === "library" ? -1 : view.workId;
  const { data: work } = useWork(workId);
  const { data: jobs } = useJobs();
  if (view.kind === "library" || !work) return <span className="wordmark">言の葉 Kotonoha</span>;
  const job = view.kind === "viewer" ? jobs?.find((j) => j.id === view.jobId) : undefined;
  return (
    <span className="crumb ellipsis">
      {work.title}
      {job && <span className="muted"> · {volumeLabel(job.volume, job.bundle_name)} 결과</span>}
      {view.kind === "bible" && <span className="muted"> · 설정집</span>}
    </span>
  );
}

function StatusBanners() {
  const { data: s } = useStatus();
  const { data: jobs } = useJobs();
  const qc = useQueryClient();
  if (!s) return null;
  const authJob = jobs?.find((j) => j.status === "paused" && j.pause_reason === "auth");
  return (
    <>
      {s.assets_missing.length > 0 && (
        <Banner tone="warn">
          모델·글꼴 파일이 없어요 ({s.assets_missing.length}개). 지금은 터미널에서 <code>uv run kotonoha-cli assets fetch</code>로
          받아 주세요. 앱 안에서 받기는 곧 붙여요.
        </Banner>
      )}
      {!s.claude && (
        <Banner tone="warn">Claude Code를 찾을 수 없어요. 번역에는 Claude Code 로그인(구독)이 필요해요.</Banner>
      )}
      {(s.runner === "auth" || authJob) && (
        <Banner
          tone="err"
          action={
            authJob && (
              <Button size="sm" icon="retry" onClick={() => jobAction(authJob.id, "resume").then(() => qc.invalidateQueries())}>
                다시 시도
              </Button>
            )
          }
        >
          Claude Code 로그인이 필요해요. 터미널에서 <code>claude</code>를 실행해 로그인한 뒤 다시 시도하세요.
        </Banner>
      )}
      {s.runner === "busy" && (
        <Banner tone="info">다른 곳(터미널)에서 작업 실행기가 돌고 있어요. 대기열은 그쪽에서 이어서 처리돼요.</Banner>
      )}
    </>
  );
}

export default function App() {
  const health = useHealth();
  const { data: status } = useStatus();
  const [view, setView] = useState<View>({ kind: "library" });
  const [importPaths, setImportPaths] = useState<string[] | null>(null);
  const [pasting, setPasting] = useState(false);

  const openImport = useCallback((paths: string[]) => {
    if (paths.length) setImportPaths(paths);
  }, []);
  useEngineEvents({ onDrop: openImport });
  const dragging = useDragOverlay(useCallback(() => setPasting(true), []));

  const pick = async (kind: "files" | "folder") => {
    const r = await api<{ paths: string[] }>("/pick", { json: { kind } });
    openImport(r.paths);
  };
  const viewJob = (job: Job) => setView({ kind: "viewer", jobId: job.id, workId: job.work_id });
  const back = (): View =>
    view.kind === "viewer" || view.kind === "bible" ? { kind: "work", id: view.workId } : { kind: "library" };
  // 파일 고르기 대화상자는 앱 창(pywebview)에 뜬다. 같은 엔진에 붙은 브라우저(개발용)에서는 경로 입력으로.
  const canPick = (status?.can_pick ?? false) && !!window.pywebview;

  return (
    <main className="app" data-engine={health.data ? "ok" : health.error ? "error" : "pending"}>
      <header className="glass toolbar">
        <div className="row gap-sm grow min0">
          {view.kind !== "library" && (
            <Button
              size="sm"
              icon="back"
              onClick={() => setView(back())}
              title="뒤로"
            />
          )}
          <Title view={view} />
        </div>
        <div className="row gap-sm">
          {health.error && <span className="err small">● 엔진에 연결할 수 없어요</span>}
          <ActivityButton onView={viewJob} onOpenWork={(id) => setView({ kind: "work", id })} />
          {canPick ? (
            <ImportMenu onPick={pick} />
          ) : (
            <Button kind="primary" icon="plus" onClick={() => setPasting(true)}>
              가져오기
            </Button>
          )}
        </div>
      </header>

      <div className={view.kind === "viewer" ? "content content-full" : "content"}>
        {view.kind !== "viewer" && <StatusBanners />}
        {view.kind === "library" && (
          <Library onOpen={(id) => setView({ kind: "work", id })} onPick={pick} canPick={canPick} onPaste={() => setPasting(true)} />
        )}
        {view.kind === "work" && (
          <WorkView workId={view.id} onView={viewJob} onBible={() => setView({ kind: "bible", workId: view.id })} />
        )}
        {view.kind === "bible" && (
          <BibleScreen
            workId={view.workId}
            target={view.target}
            onOpenPage={(jobId, canvas) => setView({ kind: "viewer", jobId, workId: view.workId, canvas })}
          />
        )}
        {view.kind === "viewer" && (
          <Viewer
            key={`${view.jobId}:${view.canvas ?? ""}`}
            jobId={view.jobId}
            startCanvas={view.canvas}
            onBible={(target) => setView({ kind: "bible", workId: view.workId, target })}
          />
        )}
      </div>

      {dragging && (
        <div className="drop-overlay">
          <div className="drop-target">
            <Icon name="plus" size={36} />
            <div>놓으면 가져오기 미리보기를 열어요</div>
            <div className="small muted">zip · CBZ · 이미지 폴더</div>
          </div>
        </div>
      )}
      {importPaths && (
        <ImportSheet
          paths={importPaths}
          onClose={() => setImportPaths(null)}
          onDone={(works) => {
            setImportPaths(null);
            if (works.length === 1) setView({ kind: "work", id: works[0] });
          }}
        />
      )}
      {pasting && (
        <PathSheet
          onClose={() => setPasting(false)}
          onSubmit={(paths) => {
            setPasting(false);
            openImport(paths);
          }}
        />
      )}
    </main>
  );
}

function ImportMenu({ onPick }: { onPick: (k: "files" | "folder") => void }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    window.addEventListener("mousedown", close);
    return () => window.removeEventListener("mousedown", close);
  }, [open]);
  return (
    <div className="menu-wrap" ref={ref}>
      <Button kind="primary" icon="plus" onClick={() => setOpen(!open)}>
        가져오기
      </Button>
      {open && (
        <div className="glass menu">
          <button type="button" onClick={() => (setOpen(false), onPick("files"))}>
            <Icon name="file" size={16} /> 파일 고르기 (zip, CBZ)
          </button>
          <button type="button" onClick={() => (setOpen(false), onPick("folder"))}>
            <Icon name="folder" size={16} /> 폴더 고르기
          </button>
          <div className="menu-note small muted">창에 바로 끌어다 놓아도 돼요</div>
        </div>
      )}
    </div>
  );
}
