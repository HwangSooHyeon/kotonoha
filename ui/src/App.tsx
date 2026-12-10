import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { ActivityButton } from "./Activity";
import { Backdrop } from "./Backdrop";
import { useDragZone, useScrolledUnder } from "./band";
import { searchOver } from "./searchNav";
import { BibleScreen } from "./Bible";
import {
  api,
  importBibleFile,
  jobAction,
  pickBibleFile,
  useEngineEvents,
  useHealth,
  useJobs,
  useStatus,
  useWork,
  type Job,
  type Lang,
  type PickedBibleFile,
  errText,
} from "./api";
import { Banner, Button, ExitDiv, Icon, NoticeHost, notify, SearchField, withTransition } from "./components";
import { volumeLabel } from "./format";
import { ExportHost } from "./ExportSheet";
import { msgs, setUiLang, useT, useUiLang } from "./i18n";
import { ImportSheet, PathSheet } from "./ImportSheet";
import { Library } from "./Library";
import { Setup } from "./Setup";
import { Viewer } from "./Viewer";
import { WorkView } from "./WorkView";
import { phrase } from "./phrase";

const M = msgs({
  ko: {
    start: "시작하기",
    settings: "설정",
    results: "결과",
    bible: "설정집",
    assetsMissing: "번역에 필요한 모델 파일이 아직 없어요.",
    get: "받기",
    noKey: "API 키를 아직 넣지 않았어요.",
    noClaude: "Claude Code에 연결되지 않았어요.",
    connectToTranslate: "번역하려면 Claude를 연결하세요.",
    connect: "연결",
    expiring: "Claude Code 로그인이 곧 만료돼요. 번역이 멈추지 않게 미리 다시 로그인하세요.",
    relogin: "다시 로그인",
    keyBroken: "API 키를 쓸 수 없어요. 키를 확인하세요.",
    loginNeeded: "Claude Code 로그인이 필요해요.",
    noAi: (names: string) => `${names}가 연결되지 않았어요. 번역하려면 설정에서 연결하세요.`,
    noAnyAi: "AI가 연결되지 않았어요. 번역하려면 설정에서 Claude나 GPT를 연결하세요.",
    aiRecheck: "AI 연결을 다시 확인해야 해요.",
    resumeAfter: "로그인하면 멈춘 작업을 이어서 해요.",
    login: "로그인",
    retry: "다시 시도",
    busy: "다른 곳(터미널)에서 작업 실행기가 돌고 있어요. 대기열은 그쪽에서 이어서 처리돼요.",
    update: (v: string) => `새 버전 ${v}이 나왔어요.`,
    updateReady: "업데이트를 받아 두었어요.",
    see: "보기",
    back: "뒤로",
    noEngine: "● 엔진에 연결할 수 없어요",
    import: "가져오기",
    dropHere: "놓으면 가져오기 미리보기를 열어요",
    dropKinds: "zip · CBZ · 이미지 폴더",
    pickFiles: "파일 고르기 (zip, CBZ)",
    pickFolder: "폴더 고르기",
    dragHint: "창에 바로 끌어다 놓아도 돼요",
    search: "서재 검색",
    clearSearch: "검색어 지우기",
    bibleFile: "설정집 파일…",
    bibleKept: (t: string) => `「${t}」 설정집을 보관했어요. 이 만화를 가져오면 이 설정집으로 이어서 번역해요.`,
    bibleFailed: (e: string) => `설정집 파일을 가져오지 못했어요. ${e}`,
  },
  en: {
    start: "Get started",
    settings: "Settings",
    results: "results",
    bible: "Series bible",
    assetsMissing: "The models needed for translating aren't downloaded yet.",
    get: "Download",
    noKey: "No API key yet.",
    noClaude: "Claude Code isn't connected.",
    connectToTranslate: "Connect Claude to translate.",
    connect: "Connect",
    expiring: "Your Claude Code sign-in expires soon. Sign in again so translations don't stop.",
    relogin: "Sign in again",
    keyBroken: "The API key can't be used. Check the key.",
    loginNeeded: "Claude Code needs you to sign in.",
    noAi: (names: string) => `${names} isn't connected. Connect it in Settings to translate.`,
    noAnyAi: "No AI is connected. Connect Claude or GPT in Settings to translate.",
    aiRecheck: "Check your AI connection again.",
    resumeAfter: "Paused jobs continue once you sign in.",
    login: "Sign in",
    retry: "Try again",
    busy: "A job runner is running elsewhere (in a terminal). The queue continues there.",
    update: (v: string) => `Version ${v} is available.`,
    updateReady: "The update is downloaded.",
    see: "View",
    back: "Back",
    noEngine: "● Can't reach the engine",
    import: "Import",
    dropHere: "Drop to open the import preview",
    dropKinds: "zip · CBZ · image folders",
    pickFiles: "Choose files (zip, CBZ)",
    pickFolder: "Choose a folder",
    dragHint: "You can also drag them onto the window",
    search: "Search library",
    clearSearch: "Clear search",
    bibleFile: "Series Bible File…",
    bibleKept: (t: string) => `Kept the series bible of “${t}”. Import this comic and translation continues with it.`,
    bibleFailed: (e: string) => `Couldn't import the series bible file. ${e}`,
  },
  ja: {
    start: "はじめに",
    settings: "設定",
    results: "結果",
    bible: "設定集",
    assetsMissing: "翻訳に必要なモデルファイルがまだありません。",
    get: "ダウンロード",
    noKey: "APIキーがまだ入力されていません。",
    noClaude: "Claude Code に接続されていません。",
    connectToTranslate: "翻訳するには Claude を接続してください。",
    connect: "接続",
    expiring: "Claude Code のログインの期限が近づいています。翻訳が止まらないよう、早めにログインし直してください。",
    relogin: "ログインし直す",
    keyBroken: "APIキーを使えません。キーを確認してください。",
    loginNeeded: "Claude Code へのログインが必要です。",
    noAi: (names: string) => `${names} が接続されていません。翻訳するには設定で接続してください。`,
    noAnyAi: "AI が接続されていません。翻訳するには設定で Claude か GPT を接続してください。",
    aiRecheck: "AI の接続を確認し直してください。",
    resumeAfter: "ログインすると、止まったジョブを再開します。",
    login: "ログイン",
    retry: "再試行",
    busy: "別の場所 (ターミナル) でジョブの実行が動いています。キューはそちらで処理されます。",
    update: (v: string) => `新しいバージョン ${v} があります。`,
    updateReady: "アップデートをダウンロードしました。",
    see: "見る",
    back: "戻る",
    noEngine: "● エンジンに接続できません",
    import: "取り込み",
    dropHere: "ドロップすると取り込みプレビューを開きます",
    dropKinds: "zip · CBZ · 画像フォルダー",
    pickFiles: "ファイルを選ぶ (zip、CBZ)",
    pickFolder: "フォルダーを選ぶ",
    dragHint: "ウィンドウに直接ドラッグしても大丈夫です",
    search: "ライブラリを検索",
    clearSearch: "検索語を消す",
    bibleFile: "設定集ファイル…",
    bibleKept: (t: string) => `「${t}」の設定集を保管しました。この漫画を読み込むと、この設定集で続けて翻訳します。`,
    bibleFailed: (e: string) => `設定集ファイルを読み込めませんでした。${e}`,
  },
});

type View =
  | { kind: "library" }
  | { kind: "work"; id: number }
  | { kind: "bible"; workId: number; target?: Lang; file?: PickedBibleFile } // file: 서재에서 고른 설정집 파일 (열리면 합칠지 묻는다)
  | { kind: "viewer"; jobId: number; workId: number; canvas?: number }
  | { kind: "setup"; first: boolean; from?: View }; // from: 설정을 연 화면 (닫으면 그리로. 첫 실행에는 없다)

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
  const workId = view.kind === "work" ? view.id : view.kind === "library" || view.kind === "setup" ? -1 : view.workId;
  const { data: work } = useWork(workId);
  const { data: jobs } = useJobs();
  const m = useT(M);
  if (view.kind === "setup") return <span className="crumb">{view.first ? m.start : m.settings}</span>;
  if (view.kind === "library" || !work) return <span className="wordmark">言の葉 Kotonoha</span>;
  const job = view.kind === "viewer" ? jobs?.find((j) => j.id === view.jobId) : undefined;
  return (
    <span className="crumb ellipsis">
      {phrase(work.title)}
      {job && <span className="muted"> · {volumeLabel(job.volume, job.bundle_name)} {m.results}</span>}
      {view.kind === "bible" && <span className="muted"> · {m.bible}</span>}
    </span>
  );
}

function StatusBanners({ onSetup }: { onSetup: () => void }) {
  const { data: s } = useStatus();
  const { data: jobs } = useJobs();
  const qc = useQueryClient();
  const m = useT(M);
  if (!s) return null;
  const authJob = jobs?.find((j) => j.status === "paused" && j.pause_reason === "auth");
  const setup = (label: string) => (
    <Button size="sm" onClick={onSetup}>
      {label}
    </Button>
  );
  return (
    <>
      {s.assets_missing.length > 0 && (
        <Banner tone="warn" action={setup(m.get)}>
          {m.assetsMissing}
        </Banner>
      )}
      {!s.ready && !authJob && (
        <Banner tone="warn" action={setup(m.connect)}>
          {/* 기본 조합이 Claude만 쓰면 전처럼 자세히, GPT가 끼면 연결할 회사 이름으로 */}
          {!s.ai_ready
            ? m.noAnyAi
            : s.need.some((c) => c === "gpt")
              ? m.noAi(s.need.map((c) => (c === "gpt" ? "GPT" : "Claude")).join("·"))
              : `${s.connection === "api_key" ? m.noKey : m.noClaude} ${m.connectToTranslate}`}
        </Banner>
      )}
      {s.ready && s.login_expiring && (
        <Banner tone="info" action={setup(m.relogin)}>
          {m.expiring}
        </Banner>
      )}
      {(s.runner === "auth" || authJob) && (
        <Banner
          tone="err"
          action={
            <div className="row gap-sm">
              {setup(m.login)}
              {authJob && (
                <Button size="sm" icon="retry" onClick={() =>
                    jobAction(authJob.id, "resume")
                      .catch((e) => notify(errText(e), "err"))
                      .finally(() => qc.invalidateQueries())
                  }
                >
                  {m.retry}
                </Button>
              )}
            </div>
          }
        >
          {s.uses.includes("gpt") ? m.aiRecheck : s.connection === "api_key" ? m.keyBroken : m.loginNeeded} {m.resumeAfter}
        </Banner>
      )}
      {s.runner === "busy" && <Banner tone="info">{m.busy}</Banner>}
      {s.update && (s.update.state === "available" || s.update.state === "ready") && s.update.version && (
        <Banner tone="info" action={setup(m.see)}>
          {s.update.state === "ready" ? m.updateReady : m.update(s.update.version)}
        </Banner>
      )}
    </>
  );
}

export default function App() {
  const health = useHealth();
  const { data: status } = useStatus();
  const m = useT(M);
  const qc = useQueryClient();
  useUiLang(); // 화면 언어가 바뀌면 앱 전체를 다시 그린다 (모듈 수준 문구표 포함)
  // 엔진 설정의 화면 언어와 투명도 줄이기를 적용한다
  useEffect(() => {
    if (status) setUiLang(status.ui_lang);
  }, [status?.ui_lang]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    document.documentElement.toggleAttribute("data-reduce-transparency", !!status?.reduce_transparency);
  }, [status?.reduce_transparency]);
  const [view, setViewNow] = useState<View>({ kind: "library" });
  // 검색 덮개: 다른 화면에서 검색하는 동안 서재를 그 위에 보인다 (searchNav.ts). 화면을 옮기면 걷힌다.
  const [over, setOverNow] = useState(false);
  // 화면을 바꿀 때는 짧게 겹쳐 바뀐다 (지원하는 웹뷰에서만)
  const setView = useCallback(
    (v: View) =>
      withTransition(() => {
        setOverNow(false);
        setViewNow(v);
      }),
    [],
  );
  const [importPaths, setImportPaths] = useState<string[] | null>(null);
  const [pasting, setPasting] = useState(false);
  // 첫 실행: 시작하기(모델·AI 연결·데이터 안내)를 다 마치기 전에는 시작하기를 떠날 수 없다. 서재로 버튼도 그때 켜진다.
  // 한 번 마친 뒤로는(setup_done) 연결이 끊겨도 다시 가두지 않는다: 서재 알림으로만 알린다.
  // finished: 서재로를 누른 순간 (서버의 setup_done이 상태에 실려 오기 전에 되돌아오지 않게)
  const [finished, setFinished] = useState(false);
  const locked = !!status && !status.setup_done && !finished;
  useEffect(() => {
    if (locked && !(view.kind === "setup" && view.first)) setView({ kind: "setup", first: true });
  }, [locked, view]);

  const openImport = useCallback(
    (paths: string[]) => {
      if (paths.length && !locked) setImportPaths(paths);
    },
    [locked],
  );
  useEngineEvents({ onDrop: openImport });
  const dragging = useDragOverlay(useCallback(() => setPasting(true), []));

  // 서재에서 설정집 파일 가져오기: 같은 제목이 서재에 있으면 그 설정집 화면에서 합치고, 없으면 보관한다
  const importBible = async () => {
    try {
      const f = await pickBibleFile();
      if (!f) return;
      const r = await importBibleFile(f.path);
      if (r.action === "open") setView({ kind: "bible", workId: r.work_id, file: f });
      else {
        notify(m.bibleKept(r.title));
        qc.invalidateQueries();
      }
    } catch (e) {
      notify(m.bibleFailed(errText(e)), "err");
    }
  };
  const pick = async (kind: "files" | "folder") => {
    const r = await api<{ paths: string[] }>("/pick", { json: { kind } });
    openImport(r.paths);
  };
  const viewJob = (job: Job) => setView({ kind: "viewer", jobId: job.id, workId: job.work_id });
  // 설정은 어느 화면에서든 열 수 있다. 닫으면(뒤로·완료) 열기 직전 화면으로 그 상태 그대로 돌아간다.
  // 설정은 보던 화면 위에 덮어 연다(쌓기): 밑 화면은 숨겨 둔 채 그대로 살아 있고, 닫으면 그 상태로 돌아간다(꺼내기)
  const settingsOver = view.kind === "setup" && !!view.from;
  const base: View = view.kind === "setup" && view.from ? view.from : view;
  const back = (): View =>
    view.kind === "setup" && view.from
      ? view.from
      : view.kind === "viewer" || view.kind === "bible"
        ? { kind: "work", id: view.workId }
        : { kind: "library" };
  // 시작하기를 마치기 전(locked)에는 뒤로·톱니바퀴·가져오기·검색이 모두 꺼져 있다
  const goBack = () => setView(back());
  // 밑 화면은 살아 있으므로: 그 화면의 시트(body에 붙는다)가 떠 있으면 열지 않는다 (⌘,가 시트 위로 설정을 덮지 않게).
  // 닫으면 열었던 단추로 초점을 돌린다
  const opener = useRef<HTMLElement | null>(null);
  const openSetup = () => {
    if (locked || document.querySelector(".scrim:not([hidden])")) return;
    if (view.kind !== "setup") opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setView({ kind: "setup", first: false, from: view.kind === "setup" ? view.from : view });
  };
  // Esc로 설정을 닫는다 (창 안에 겹쳐 뜨는 설정: Slack·Discord처럼). ⌘,는 열기만 한다 (macOS 관례: 다시 눌러도 그대로).
  // 시트·작업 목록·메뉴가 열려 있으면 Esc는 그것만 닫는다. 입력기 조합 중(한·일 입력 취소)과 검색 칸(검색어 지우기)은 건드리지 않는다
  const closeSettings = useRef<() => void>(() => {});
  closeSettings.current = goBack;
  useEffect(() => {
    if (!settingsOver || over) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.isComposing || e.keyCode === 229 || e.defaultPrevented) return;
      if (e.target instanceof HTMLInputElement && e.target.type === "search") return;
      // 닫히는 중인 잔상(.leaving)은 빼고 센다: 시트를 Esc로 닫고 곧바로 한 번 더 누르면 설정이 닫혀야 한다
      if (document.querySelector(".scrim:not([hidden]):not(.leaving), .popover:not(.leaving), .menu:not(.leaving)")) return;
      closeSettings.current();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [settingsOver, over]);
  useEffect(() => {
    if (settingsOver || !opener.current) return;
    if (opener.current.isConnected) opener.current.focus({ preventScroll: true });
    opener.current = null;
  }, [settingsOver]);
  // macOS 앱 메뉴의 「설정…」(⌘,)도 같은 화면을 연다 (titlebar.py)
  const openSetupRef = useRef(openSetup);
  openSetupRef.current = openSetup;
  useEffect(() => {
    const on = () => openSetupRef.current();
    window.addEventListener("kotonoha:settings", on);
    return () => window.removeEventListener("kotonoha:settings", on);
  }, []);
  // 작업 알림(notify.py)을 누르면: 끝난 작업은 결과 보기, 시험 번역 확인·실패·로그인·한도는 작품 화면(그 카드가 있다)
  useEffect(() => {
    const on = (e: Event) => {
      const d = (e as CustomEvent<{ jobId: number; workId: number; kind: string }>).detail;
      if (!d) return;
      setView(d.kind === "done" ? { kind: "viewer", jobId: d.jobId, workId: d.workId } : { kind: "work", id: d.workId });
    };
    window.addEventListener("kotonoha:open-job", on);
    return () => window.removeEventListener("kotonoha:open-job", on);
  }, []);
  // Windows·Linux: 창이 앞에 있는지 엔진에 알린다 (앞에 있으면 작업 알림을 띄우지 않는다. macOS는 앱이 직접 안다)
  useEffect(() => {
    type FrontApi = { api?: { app_front?: (front: boolean) => unknown } };
    const tell = (front: boolean) => (window.pywebview as FrontApi | undefined)?.api?.app_front?.(front);
    const focus = () => tell(true);
    const blur = () => tell(false);
    const ready = () => tell(document.hasFocus());
    window.addEventListener("focus", focus);
    window.addEventListener("blur", blur);
    window.addEventListener("pywebviewready", ready);
    return () => {
      window.removeEventListener("focus", focus);
      window.removeEventListener("blur", blur);
      window.removeEventListener("pywebviewready", ready);
    };
  }, []);
  // 띠의 검색: 서재의 작품을 제목·지은이로 거른다. 다른 화면에서 치면 서재가 그 위에 덮이고, 검색어를 지우면
  // (Esc·지우기 단추·뒤로) 덮개만 걷혀 하던 화면이 그대로 돌아온다. 검색 결과에서 작품을 열면 그 화면으로 옮긴다.
  const [query, setQuery] = useState("");
  const search = (q: string) => {
    const next = searchOver(view.kind, q);
    if (next === over) return setQuery(q);
    // 덮개를 걷을 때는 검색어도 화면 전환 안에서 지운다. 먼저 지우면 걸러지지 않은 서재 전체가 전환의 옛 화면으로
    // 찍혀, 사라지는 동안 검색에 안 맞던 작품들이 깜빡 보인다.
    if (!next) return withTransition(() => {
      setQuery(q);
      setOverNow(false);
    });
    setQuery(q);
    withTransition(() => setOverNow(true));
  };
  const shown: View = over ? { kind: "library" } : view; // 띠·배경이 따르는 화면
  // 파일 고르기 대화상자는 앱 창(pywebview)에 뜬다. 같은 엔진에 붙은 브라우저(개발용)에서는 경로 입력으로.
  const canPick = (status?.can_pick ?? false) && !!window.pywebview;
  // 창 맨 위 띠: 빈 곳을 끌면 창이 움직이고(macOS), 내용이 밑으로 스크롤되면 흐림과 가는 줄이 생긴다
  const band = useRef<HTMLElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const searchLayer = useRef<HTMLDivElement>(null);
  const settingsLayer = useRef<HTMLDivElement>(null);
  useDragZone(band);
  const under = useScrolledUnder(over ? searchLayer : settingsOver ? settingsLayer : scroller, over ? "search" : view);

  return (
    <main className="app" data-engine={health.data ? "ok" : health.error ? "error" : "pending"}>
      <Backdrop
        workId={shown.kind === "work" ? shown.id : shown.kind === "bible" || shown.kind === "viewer" ? shown.workId : -1}
        mode={shown.kind === "work" || shown.kind === "bible" ? "cover" : shown.kind === "viewer" ? "tint" : "none"}
        pref={status?.backdrop ?? { mode: "cover", image: null }}
      />
      <header ref={band} className={under ? "toolbar under" : "toolbar"}>
        <div className="row gap-sm grow min0">
          {/* 검색 덮개에서 뒤로 = 검색어를 지우고 하던 화면으로 */}
          {(over || view.kind !== "library") && !locked && (
            <Button size="sm" icon="back" onClick={() => (over ? search("") : goBack())} title={m.back} />
          )}
          <Title view={shown} />
        </div>
        <div className="band-tools">
          {health.error && <span className="err small">{m.noEngine}</span>}
          <SearchField value={query} onChange={search} placeholder={m.search} clearTitle={m.clearSearch} disabled={locked} />
          <div className="band-group" data-no-drag>
            {/* 설정 화면에서 한 번 더 누르면 닫는다 (뒤로와 같이 열기 직전 화면으로) */}
            <Button
              kind="plain"
              icon="gear"
              onClick={() => (shown.kind === "setup" ? goBack() : openSetup())}
              disabled={locked}
              title={m.settings}
              on={shown.kind === "setup"}
            />
            <ActivityButton onView={viewJob} onOpenWork={(id) => setView({ kind: "work", id })} />
          </div>
          {canPick ? (
            <ImportMenu onPick={pick} onBibleFile={importBible} disabled={locked} />
          ) : (
            <Button kind="primary" icon="plus" onClick={() => setPasting(true)} disabled={locked}>
              {m.import}
            </Button>
          )}
        </div>
      </header>

      {/* 검색 덮개가 있는 동안 밑 화면은 보이지 않고 누를 수 없지만 그대로 살아 있다 (걷으면 그 상태로 돌아온다) */}
      <div
        ref={scroller}
        className={`${base.kind === "viewer" ? "content content-full" : "content"}${over || settingsOver ? " under-search" : ""}`}
        inert={over || settingsOver}
        aria-hidden={over || settingsOver || undefined}
      >
        {base.kind !== "viewer" && base.kind !== "setup" && <StatusBanners onSetup={openSetup} />}
        {base.kind === "setup" && (
          <Setup
            first={base.first}
            onDone={() => {
              if (base.first) setFinished(true);
              setView({ kind: "library" });
            }}
          />
        )}
        {base.kind === "library" && (
          <Library
            onOpen={(id) => setView({ kind: "work", id })}
            onPick={pick}
            canPick={canPick}
            onPaste={() => setPasting(true)}
            query={query}
          />
        )}
        {base.kind === "work" && (
          <WorkView
            workId={base.id}
            onView={viewJob}
            onBible={() => setView({ kind: "bible", workId: base.id })}
            onDeleted={() => setView({ kind: "library" })}
          />
        )}
        {base.kind === "bible" && (
          <BibleScreen
            workId={base.workId}
            target={base.target}
            file={base.file}
            onOpenPage={(jobId, canvas) => setView({ kind: "viewer", jobId, workId: base.workId, canvas })}
          />
        )}
        {base.kind === "viewer" && (
          <Viewer
            key={`${base.jobId}:${base.canvas ?? ""}`}
            jobId={base.jobId}
            startCanvas={base.canvas}
            paused={over || settingsOver}
            onBible={(target) => setView({ kind: "bible", workId: base.workId, target })}
          />
        )}
      </div>

      {view.kind === "setup" && view.from && (
        <div
          ref={settingsLayer}
          className={`content search-layer${over ? " under-search" : ""}`}
          inert={over}
          aria-hidden={over || undefined}
        >
          <Setup first={false} onDone={() => setView(view.from!)} />
        </div>
      )}

      {over && (
        <div ref={searchLayer} className="content search-layer">
          <StatusBanners onSetup={openSetup} />
          <Library
            onOpen={(id) => setView({ kind: "work", id })}
            onPick={pick}
            canPick={canPick}
            onPaste={() => setPasting(true)}
            query={query}
          />
        </div>
      )}

      {dragging && (
        <div className="drop-overlay">
          <div className="drop-target">
            <Icon name="plus" size={36} />
            <div>{m.dropHere}</div>
            <div className="small muted">{m.dropKinds}</div>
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
      <ExportHost />
      <NoticeHost />
    </main>
  );
}

function ImportMenu({
  onPick,
  onBibleFile,
  disabled,
}: {
  onPick: (k: "files" | "folder") => void;
  onBibleFile: () => void;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const m = useT(M);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && (e.preventDefault(), setOpen(false)); // 키보드로도 닫힌다. 받았다고 남겨 설정은 그대로
    window.addEventListener("mousedown", close);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", close);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);
  return (
    <div className="menu-wrap" ref={ref}>
      <Button kind="primary" icon="plus" onClick={() => setOpen(!open)} disabled={disabled}>
        {m.import}
      </Button>
      {open && (
        <ExitDiv className="glass menu">
          <button type="button" onClick={() => (setOpen(false), onPick("files"))}>
            <Icon name="file" size={16} /> {m.pickFiles}
          </button>
          <button type="button" onClick={() => (setOpen(false), onPick("folder"))}>
            <Icon name="folder" size={16} /> {m.pickFolder}
          </button>
          <button type="button" onClick={() => (setOpen(false), onBibleFile())}>
            <Icon name="book" size={16} /> {m.bibleFile}
          </button>
          <div className="menu-note small muted">{m.dragHint}</div>
        </ExitDiv>
      )}
    </div>
  );
}
