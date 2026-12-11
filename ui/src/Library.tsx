import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { deleteWork, imageUrl, useWorks, type Job, type Work, errText, isStatus } from "./api";
import { useExportBible } from "./Bible";
import { Button, Icon, notify, Progress, Sheet, StatusChip, useExit } from "./components";
import { isActive, jobLine, needsPilotReview } from "./format";
import { msgs, useT } from "./i18n";
import { matches } from "./searchNav";
import { phrase } from "./phrase";

export const M = msgs({
  ko: {
    volumes: (n: number) => `${n}권`,
    volumesDone: (n: number) => `${n}권 완료`,
    missing: (n: number, total: number) =>
      n === total ? "원본 파일을 찾을 수 없어요" : `${total}권 중 ${n}권의 원본 파일을 찾을 수 없어요`,
    dropHere: "만화 zip이나 폴더를 여기로 끌어다 놓으세요",
    intro: "작품 전체를 먼저 읽고 등장인물과 호칭을 잡은 뒤, 원본 이미지의 글자 부분만 번역해 넣어요.",
    formats: "zip · CBZ · 이미지 폴더 (JPG, PNG, WebP, AVIF)",
    pickFiles: "파일 고르기",
    pickFolder: "폴더 고르기",
    enterPaths: "경로 입력",
    title: "서재",
    works: (n: number) => `작품 ${n}개`,
    found: (n: number) => `검색 결과 ${n}개`,
    noMatch: (q: string) => `「${q}」에 맞는 작품이 없어요.`,
    add: "가져오기",
    addHint: "zip · CBZ · 이미지 폴더",
    files: "파일",
    folder: "폴더",
    deleteTitle: (t: string) => `「${t}」 작품을 서재에서 지울까요?`,
    deleteBody: "번역 결과, 설정집, 편집한 내용이 함께 지워지고 되돌릴 수 없어요. 원본 파일과 내보낸 파일은 그대로 남아요.",
    deleteKeepBody:
      "번역 결과와 편집한 내용이 지워지고 되돌릴 수 없어요. 설정집은 남겨 두었다가 같은 만화를 다시 가져오면 이어서 써요. 원본 파일과 내보낸 파일은 그대로 남아요.",
    alsoBible: "설정집도 함께 지우기",
    alsoBibleHelp: "남긴 설정집은 설정 → 보관한 설정집에서 내보내거나 지울 수 있어요.",
    keptNotice: (t: string) => `「${t}」 설정집은 보관했어요. 같은 만화를 가져오면 이어서 써요.`,
    exportBible: "설정집 내보내기…",
    deleteBusy: "번역 중인 작업이 있어요. 작업을 멈추거나 끝난 뒤에 지울 수 있어요.",
    delete: "지우기",
    cancel: "취소",
    deleteHint: "서재에서 지우기",
    open: "열기",
    deleteMenu: "서재에서 지우기…",
  },
  en: {
    volumes: (n: number) => (n === 1 ? "1 volume" : `${n} volumes`),
    volumesDone: (n: number) => `${n} done`,
    missing: (n: number, total: number) =>
      n === total ? "Can't find the original files" : `Can't find the original files for ${n} of ${total} volumes`,
    dropHere: "Drop a comic zip or folder here",
    intro:
      "Kotonoha reads the whole work first to pin down the characters and how they address each other, then translates only the text in the original images.",
    formats: "zip · CBZ · image folders (JPG, PNG, WebP, AVIF)",
    pickFiles: "Choose files",
    pickFolder: "Choose folder",
    enterPaths: "Enter paths",
    title: "Library",
    works: (n: number) => (n === 1 ? "1 work" : `${n} works`),
    found: (n: number) => (n === 1 ? "1 result" : `${n} results`),
    noMatch: (q: string) => `No works match “${q}”.`,
    add: "Import",
    addHint: "zip · CBZ · image folders",
    files: "Files",
    folder: "Folder",
    deleteTitle: (t: string) => `Remove “${t}” from the library?`,
    deleteBody: "Its translations, series bible and edits are removed and can't be restored. The original files and exported files stay where they are.",
    deleteKeepBody:
      "Its translations and edits are removed and can't be restored. The series bible is kept and picked up again if you import the same comic. The original files and exported files stay where they are.",
    alsoBible: "Also delete the series bible",
    alsoBibleHelp: "You can export or delete kept bibles in Settings → Kept series bibles.",
    keptNotice: (t: string) => `Kept the series bible of “${t}”. Import the same comic to pick it up again.`,
    exportBible: "Export Series Bible…",
    deleteBusy: "A job is running. Pause it or wait for it to finish, then remove the work.",
    delete: "Remove",
    cancel: "Cancel",
    deleteHint: "Remove from library",
    open: "Open",
    deleteMenu: "Remove from Library…",
  },
  ja: {
    volumes: (n: number) => `${n}巻`,
    volumesDone: (n: number) => `${n}巻完了`,
    missing: (n: number, total: number) =>
      n === total ? "元のファイルが見つかりません" : `${total}巻中${n}巻の元のファイルが見つかりません`,
    dropHere: "漫画のzipやフォルダをここにドロップしてください",
    intro: "まず作品全体を読んで登場人物と呼び方を把握してから、元の画像の文字部分だけを翻訳して入れます。",
    formats: "zip · CBZ · 画像フォルダ(JPG、PNG、WebP、AVIF)",
    pickFiles: "ファイルを選ぶ",
    pickFolder: "フォルダを選ぶ",
    enterPaths: "パスを入力",
    title: "ライブラリ",
    works: (n: number) => `作品 ${n}件`,
    found: (n: number) => `検索結果 ${n}件`,
    noMatch: (q: string) => `「${q}」に合う作品はありません。`,
    add: "読み込む",
    addHint: "zip · CBZ · 画像フォルダ",
    files: "ファイル",
    folder: "フォルダ",
    deleteTitle: (t: string) => `「${t}」をライブラリから削除しますか?`,
    deleteBody: "翻訳結果・設定集・編集内容も削除され、元に戻せません。元のファイルと書き出したファイルはそのまま残ります。",
    deleteKeepBody:
      "翻訳結果と編集内容は削除され、元に戻せません。設定集は残しておき、同じ漫画を読み込むと続けて使います。元のファイルと書き出したファイルはそのまま残ります。",
    alsoBible: "設定集も削除する",
    alsoBibleHelp: "残した設定集は 設定 → 保管した設定集 で書き出しや削除ができます。",
    keptNotice: (t: string) => `「${t}」の設定集を保管しました。同じ漫画を読み込むと続けて使います。`,
    exportBible: "設定集を書き出す…",
    deleteBusy: "処理中のジョブがあります。一時停止するか終わってから削除できます。",
    delete: "削除",
    cancel: "キャンセル",
    deleteHint: "ライブラリから削除",
    open: "開く",
    deleteMenu: "ライブラリから削除…",
  },
});

/** 작품에서 지금 보여 줄 작업 하나: 진행 중 > 대기 > 멈춤·실패 > 마지막 */
export function headlineJob(w: Work): Job | null {
  const jobs = w.bundles.map((b) => b.job).filter((j): j is Job => j !== null);
  const rank = (j: Job) =>
    needsPilotReview(j) ? -1 : j.status === "running" ? 0 : j.status === "waiting" ? 1 : j.status === "queued" ? 2 : j.status === "failed" || j.status === "paused" ? 3 : 4;
  return jobs.sort((a, b) => rank(a) - rank(b))[0] ?? null;
}

function WorkCard({ work, onOpen, onMenu }: { work: Work; onOpen: () => void; onMenu: (x: number, y: number) => void }) {
  const m = useT(M);
  const job = headlineJob(work);
  const done = work.bundles.filter((b) => b.job?.status === "done").length;
  // 표지를 읽지 못하면(원본이 막 사라졌는데 목록이 아직 옛것일 때 등) 깨진 그림 대신 빈 표지
  const [broken, setBroken] = useState<number | null>(null);
  const cover = work.cover !== null && work.cover !== broken ? work.cover : null;
  return (
    <button
      type="button"
      className="work-card"
      onClick={onOpen}
      // 오른쪽 단추(macOS: Control-클릭): 열기 · 서재에서 지우기 메뉴
      onContextMenu={(e) => {
        e.preventDefault();
        onMenu(e.clientX, e.clientY);
      }}
    >
      <div className="cover">
        {cover !== null ? (
          <img src={imageUrl(`/canvases/${cover}/image`, 360)} alt="" loading="lazy" onError={() => setBroken(cover)} />
        ) : (
          <div className="cover-empty" />
        )}
        {job && isActive(job.status) && (
          <div className="cover-progress">
            <Progress value={job.fraction} status={job.status} />
          </div>
        )}
      </div>
      <div className="work-meta">
        <div className="work-title" title={work.title}>
          {phrase(work.title)}
        </div>
        <div className="work-sub">
          {work.author && <span>{work.author}</span>}
          <span>
            {m.volumes(work.bundle_count)}
            {done > 0 && done < work.bundle_count ? ` · ${m.volumesDone(done)}` : ""}
          </span>
        </div>
        {work.missing_sources > 0 && <div className="small warn-text">{phrase(m.missing(work.missing_sources, work.bundle_count))}</div>}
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

/** 서재의 끝 칸: 가져오기 (띠의 가져오기와 같다) */
function AddCard({ onPick, canPick, onPaste }: { onPick: (k: "files" | "folder") => void; canPick: boolean; onPaste: () => void }) {
  const m = useT(M);
  return (
    <div className="work-card add-card">
      <button type="button" className="cover add-cover" onClick={() => (canPick ? onPick("files") : onPaste())}>
        <Icon name="plus" size={28} />
        <span className="add-label">{m.add}</span>
        <span className="muted small">{m.addHint}</span>
      </button>
      {canPick && (
        <div className="add-actions">
          <Button size="sm" icon="file" onClick={() => onPick("files")}>
            {m.files}
          </Button>
          <Button size="sm" icon="folder" onClick={() => onPick("folder")}>
            {m.folder}
          </Button>
        </div>
      )}
    </div>
  );
}

/** 작품 카드의 오른쪽 단추 메뉴. 포인터 자리에 뜨고, 바깥을 누르거나 Esc·스크롤이면 닫힌다. */
function CardMenu({
  x,
  y,
  onOpen,
  onExport,
  onDelete,
  onClose,
}: {
  x: number;
  y: number;
  onOpen: () => void;
  onExport?: () => void;
  onDelete: () => void;
  onClose: () => void;
}) {
  const m = useT(M);
  const ref = useExit<HTMLDivElement>(); // 닫힐 때도 움직인다 (.menu.leaving, 다른 메뉴와 같이)
  const [pos, setPos] = useState({ left: x, top: y });
  useEffect(() => {
    const el = ref.current;
    if (el) {
      // 창 밖으로 나가지 않게 (오른쪽·아래 끝이면 포인터 반대쪽으로)
      const r = el.getBoundingClientRect();
      setPos({
        left: x + r.width > window.innerWidth - 8 ? Math.max(8, x - r.width) : x,
        top: y + r.height > window.innerHeight - 8 ? Math.max(8, y - r.height) : y,
      });
    }
    const down = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && onClose();
    const key = (e: KeyboardEvent) => e.key === "Escape" && (e.preventDefault(), onClose());
    window.addEventListener("mousedown", down);
    window.addEventListener("keydown", key);
    window.addEventListener("scroll", onClose, true);
    window.addEventListener("blur", onClose);
    return () => {
      window.removeEventListener("mousedown", down);
      window.removeEventListener("keydown", key);
      window.removeEventListener("scroll", onClose, true);
      window.removeEventListener("blur", onClose);
    };
  }, [x, y, onClose]);
  return createPortal(
    <div ref={ref} className="glass menu context-menu" style={pos} role="menu">
      <button type="button" role="menuitem" onClick={() => (onClose(), onOpen())}>
        <Icon name="book" size={16} /> {m.open}
      </button>
      {onExport && (
        <button type="button" role="menuitem" onClick={() => (onClose(), onExport())}>
          <Icon name="export" size={16} /> {m.exportBible}
        </button>
      )}
      <button type="button" role="menuitem" className="menu-danger" onClick={() => (onClose(), onDelete())}>
        <Icon name="trash" size={16} /> {m.deleteMenu}
      </button>
    </div>,
    document.body,
  );
}

/** 작품을 서재에서 지울지 묻는다. 지우면 onDone. */
export function DeleteWorkSheet({
  work,
  onClose,
  onDone,
}: {
  work: Pick<Work, "id" | "title" | "has_bible">;
  onClose: () => void;
  onDone?: () => void;
}) {
  const m = useT(M);
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [alsoBible, setAlsoBible] = useState(false); // 기본: 설정집은 남긴다
  const keep = work.has_bible && !alsoBible;
  const go = async () => {
    setBusy(true);
    try {
      const r = await deleteWork(work.id, keep);
      onClose();
      onDone?.();
      qc.invalidateQueries();
      if (r.kept_bible) notify(m.keptNotice(work.title));
    } catch (e) {
      setError(isStatus(e, 409) ? m.deleteBusy : errText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Sheet onClose={onClose}>
      <header className="sheet-head">
        <h2>{m.deleteTitle(work.title)}</h2>
      </header>
      <div className="sheet-body">
        <p className="muted">{keep ? m.deleteKeepBody : m.deleteBody}</p>
        {work.has_bible && (
          <label className="check-line">
            <input type="checkbox" checked={alsoBible} onChange={(e) => setAlsoBible(e.target.checked)} />
            <span>
              {m.alsoBible}
              {!alsoBible && <span className="small muted"> · {m.alsoBibleHelp}</span>}
            </span>
          </label>
        )}
        {error && <p className="err small">{error}</p>}
      </div>
      <footer className="sheet-foot end">
        <Button onClick={onClose}>{m.cancel}</Button>
        <Button kind="danger" icon="trash" onClick={go} disabled={busy}>
          {m.delete}
        </Button>
      </footer>
    </Sheet>
  );
}

export function Library({
  onOpen,
  onPick,
  canPick,
  onPaste,
  query = "",
}: {
  onOpen: (id: number) => void;
  onPick: (k: "files" | "folder") => void;
  canPick: boolean;
  onPaste: () => void;
  query?: string;
}) {
  const m = useT(M);
  const { data: works, isLoading } = useWorks();
  const [deleting, setDeleting] = useState<Work | null>(null);
  const [menu, setMenu] = useState<{ work: Work; x: number; y: number } | null>(null);
  const closeMenu = useRef(() => setMenu(null)).current;
  const exportBible = useExportBible();
  if (isLoading || !works) return <div className="loading" />;
  if (works.length === 0) return <EmptyLibrary onPick={onPick} canPick={canPick} onPaste={onPaste} />;
  const searching = !!query.trim();
  const shown = works.filter((w) => matches(w, query));
  return (
    <section className="page">
      <header className="section-head">
        <h1>{m.title}</h1>
        <span className="muted">{searching ? m.found(shown.length) : m.works(works.length)}</span>
      </header>
      {searching && shown.length === 0 && <p className="muted">{m.noMatch(query.trim())}</p>}
      <div className="grid">
        {shown.map((w) => (
          <WorkCard key={w.id} work={w} onOpen={() => onOpen(w.id)} onMenu={(x, y) => setMenu({ work: w, x, y })} />
        ))}
        {!searching && <AddCard onPick={onPick} canPick={canPick} onPaste={onPaste} />}
      </div>
      {menu && (
        <CardMenu
          x={menu.x}
          y={menu.y}
          onOpen={() => onOpen(menu.work.id)}
          onExport={menu.work.has_bible && canPick ? () => exportBible(menu.work.id) : undefined}
          onDelete={() => setDeleting(menu.work)}
          onClose={closeMenu}
        />
      )}
      {deleting && <DeleteWorkSheet work={deleting} onClose={() => setDeleting(null)} />}
    </section>
  );
}
