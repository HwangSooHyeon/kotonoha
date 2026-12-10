import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  originalUrl,
  translatedUrl,
  useBible,
  usePage,
  usePages,
  type Job,
  type Lang,
  type Missing,
  type PageItem,
  type Part,
  type Region,
} from "./api";
import { Button, Icon, PageImage, Segmented, useFit } from "./components";
import { EditStage, EditTools, Inspector, useEdit, type BrushMode, type Tool } from "./Editor";
import { characterName, FLAG_LABEL, KIND_LABEL, needsPilotReview, REGION_STATE, TREATMENT_LABEL } from "./format";
import { msgs, useT, useUiLang } from "./i18n";
import { useJobAction } from "./WorkView";

type Mode = "side" | "slider" | "translated";
const MODES: { value: Mode; icon: "split" | "slider" | "single" }[] = [
  { value: "side", icon: "split" },
  { value: "slider", icon: "slider" },
  { value: "translated", icon: "single" },
];

const M = msgs({
  ko: {
    modes: { side: "나란히", slider: "겹쳐 보기", translated: "번역본" },
    original: "원문",
    translated: "번역",
    outsidePilot: "시험 번역 범위 밖이에요. 계속 번역하면 이 페이지도 번역해요.",
    stillTranslating: "아직 번역 중인 페이지예요",
    noTranslation: "(번역 없음)",
    needsReview: (n: number) => `검토 필요 ${n}`,
    drawInHint: "그림에서 이 글자를 둘러 그려 넣어요",
    drawIn: "그려 넣기",
    dismiss: "안내 지우기",
    pageText: (n: number) => `이 페이지의 글자 ${n}`,
    noText: "번역한 글자가 없는 페이지예요.",
    flaggedPages: (n: number) => `검토 필요 ${n}쪽`,
    prevPage: "이전 쪽",
    nextPage: "다음 쪽",
    bible: "설정집",
    continue: "계속 번역",
    editPage: "이 페이지 고치기",
    editOnlyTranslated: "번역한 페이지만 고칠 수 있어요",
    doneEditing: "편집 끝",
    edit: "편집",
    reviewPanel: "검토 패널",
    editAfterTranslate: "이 페이지는 번역한 뒤에 고칠 수 있어요.",
  },
  en: {
    modes: { side: "Side by side", slider: "Overlay", translated: "Translated" },
    original: "Original",
    translated: "Translated",
    outsidePilot: "This page is outside the pilot. It will be translated when you continue.",
    stillTranslating: "This page is still being translated",
    noTranslation: "(no translation)",
    needsReview: (n: number) => `Needs review (${n})`,
    drawInHint: "Draw around this text on the image to add it",
    drawIn: "Draw in",
    dismiss: "Dismiss",
    pageText: (n: number) => `Text on this page (${n})`,
    noText: "No translated text on this page.",
    flaggedPages: (n: number) => `${n} to review`,
    prevPage: "Previous page",
    nextPage: "Next page",
    bible: "Series bible",
    continue: "Continue translating",
    editPage: "Edit this page",
    editOnlyTranslated: "Only translated pages can be edited",
    doneEditing: "Done",
    edit: "Edit",
    reviewPanel: "Review panel",
    editAfterTranslate: "You can edit this page once it's translated.",
  },
  ja: {
    modes: { side: "並べて表示", slider: "重ねて表示", translated: "翻訳版" },
    original: "原文",
    translated: "翻訳",
    outsidePilot: "試し翻訳の範囲外です。翻訳を続けると、このページも翻訳されます。",
    stillTranslating: "このページはまだ翻訳中です",
    noTranslation: "(訳文なし)",
    needsReview: (n: number) => `要確認 ${n}`,
    drawInHint: "画像上でこの文字を囲んで追加します",
    drawIn: "囲んで追加",
    dismiss: "案内を消す",
    pageText: (n: number) => `このページの文字 ${n}`,
    noText: "このページに翻訳した文字はありません。",
    flaggedPages: (n: number) => `要確認 ${n}ページ`,
    prevPage: "前のページ",
    nextPage: "次のページ",
    bible: "設定集",
    continue: "翻訳を続ける",
    editPage: "このページを編集",
    editOnlyTranslated: "翻訳済みのページだけ編集できます",
    doneEditing: "編集を終了",
    edit: "編集",
    reviewPanel: "確認パネル",
    editAfterTranslate: "このページは翻訳後に編集できます。",
  },
});

function stored<T extends string>(key: string, fallback: T): T {
  try {
    return (localStorage.getItem(key) as T) || fallback;
  } catch {
    return fallback;
  }
}

const original = (p: PageItem, w: number) => (part?: number) => originalUrl(p.canvas_id, w, part);
const translated = (job: number, p: PageItem, w: number) => (part?: number) =>
  translatedUrl(job, p.canvas_id, p.version, w, part);
const shown = (p: PageItem) => p.rendered || p.redrawing;
const STRIP_MAX_W = 760; // 웹툰은 폭에 맞춰 세로로 스크롤한다 (너무 넓으면 읽기 어렵다)

/** 이미지와 그 위의 영역 상자. 틀의 크기가 이미지 비율과 같으므로 상자를 %로 놓으면 맞는다. */
function Framed({ src, parts, size, regions, hover, label, fit }: {
  src: (part?: number) => string;
  parts: Part[] | null;
  size: [number, number];
  regions: Region[];
  hover: number | null;
  label?: string;
  fit?: { w: number; h: number } | null;
}) {
  const [w, h] = size;
  const box = regions.find((r) => r.id === hover);
  return (
    <div className="framed" style={fit ? { width: fit.w, height: fit.h } : undefined}>
      <PageImage src={src} parts={parts} />
      {box && (
        <div
          className="region-box"
          style={{
            left: `${(box.box[0] / w) * 100}%`,
            top: `${(box.box[1] / h) * 100}%`,
            width: `${((box.box[2] - box.box[0]) / w) * 100}%`,
            height: `${((box.box[3] - box.box[1]) / h) * 100}%`,
          }}
        />
      )}
      {label && <span className="corner-label">{label}</span>}
    </div>
  );
}

function Compare({ job, page, regions, hover, mode }: { job: Job; page: PageItem; regions: Region[]; hover: number | null; mode: Mode }) {
  const m = useT(M);
  const jobId = job.id;
  const size = page.size ?? [1000, 1414];
  const side = mode === "side" && shown(page);
  const strip = !!page.parts;
  const { ref: stage, fit } = useFit(size[0] / size[1], side ? 2 : 1, 12, strip, STRIP_MAX_W);
  const [pos, setPos] = useState(50);
  const frame = useRef<HTMLDivElement>(null);
  const drag = useCallback((e: React.PointerEvent) => {
    const r = frame.current?.getBoundingClientRect();
    if (r) setPos(Math.min(100, Math.max(0, ((e.clientX - r.left) / r.width) * 100)));
  }, []);
  const common = { size, regions, hover, parts: page.parts };
  const res = strip ? 1200 : 1400; // 웹툰 조각은 폭 기준

  let body;
  if (!shown(page)) {
    body = (
      <div className="pending-page">
        <Framed src={original(page, res)} {...common} fit={fit} label={m.original} />
        <div className="pending-note glass">
          {job.pilot === "pending" && !page.pilot ? m.outsidePilot : m.stillTranslating}
        </div>
      </div>
    );
  } else if (side) {
    body = (
      <>
        <Framed src={original(page, res)} {...common} fit={fit} label={m.original} />
        <Framed src={translated(jobId, page, res)} {...common} fit={fit} label={m.translated} />
      </>
    );
  } else if (mode === "translated") {
    body = <Framed src={translated(jobId, page, strip ? 1200 : 2000)} {...common} fit={fit} />;
  } else {
    body = (
      <div
        className="slider-frame"
        ref={frame}
        style={fit ? { width: fit.w, height: fit.h } : undefined}
        onPointerDown={(e) => {
          (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
          drag(e);
        }}
        onPointerMove={(e) => e.buttons && drag(e)}
      >
        <Framed src={original(page, strip ? 1200 : 2000)} {...common} />
        <div className="slider-top" style={{ clipPath: `inset(0 ${100 - pos}% 0 0)` }}>
          <Framed src={translated(jobId, page, strip ? 1200 : 2000)} {...common} />
        </div>
        <div className="slider-handle" style={{ left: `${pos}%` }}>
          <span className="slider-knob">
            <Icon name="slider" size={16} />
          </span>
        </div>
        <span className="corner-label left">{m.translated}</span>
        <span className="corner-label">{m.original}</span>
      </div>
    );
  }
  return (
    <div className={`stage${strip ? " strip" : ""}`} ref={stage}>
      {fit && body}
    </div>
  );
}

function ReviewPanel({ regions, missing, hover, setHover, pinned, setPinned, names, editing, onDrawMissing, onDismissMissing }: {
  names: Map<string, string>;
  regions: Region[];
  missing: Missing[];
  hover: number | null;
  setHover: (id: number | null) => void;
  pinned: number | null;
  setPinned: (id: number | null) => void;
  editing?: boolean;
  onDrawMissing?: () => void;
  onDismissMissing?: (id: number) => void;
}) {
  const m = useT(M);
  // 목록이 사라질 때(대사를 눌러 고치기 창으로 바뀔 때 등) 마우스가 떠난 신호가 오지 않으므로 여기서 지운다
  useEffect(() => () => setHover(null), [setHover]);
  // 편집 중에는 무시한 영역·그려 넣는 중인 영역도 보인다 (고를 수 있게)
  const shown = regions.filter((r) => editing || r.state || (r.treatment && r.treatment !== "ignore"));
  const flagged = shown.filter((r) => r.flags.length > 0);
  const item = (r: Region) => (
    <div
      key={r.id}
      className={`review-item${hover === r.id || pinned === r.id ? " on" : ""}${r.treatment === "ignore" ? " off" : ""}`}
      onMouseEnter={() => setHover(r.id)}
      onMouseLeave={() => setHover(null)}
      onClick={() => setPinned(pinned === r.id && !editing ? null : r.id)}
      role="button"
      tabIndex={0}
    >
      <div className="row gap-sm baseline">
        <span className="tagnum">{r.id}</span>
        <span className="muted small">
          {r.speaker ? names.get(r.speaker) || r.speaker : KIND_LABEL[r.kind] || ""}
          {r.speaker && r.addressee && ` → ${names.get(r.addressee) || r.addressee}`}
          {r.treatment === "annotate" || r.treatment === "keep" || r.treatment === "ignore" ? ` · ${TREATMENT_LABEL[r.treatment]}` : ""}
        </span>
        {r.state && (
          <span className="small busy-text">
            <span className="spinner" />
            {REGION_STATE[r.state]}
          </span>
        )}
      </div>
      <div className="review-tr">{r.translation || <span className="muted">{m.noTranslation}</span>}</div>
      <div className="review-src">{r.source_text}</div>
      {r.flags.length > 0 && (
        <div className="row gap-sm wrap">
          {r.flags.map((f) => (
            <span key={f} className="tag tag-warn" title={FLAG_LABEL[f]?.help}>
              {FLAG_LABEL[f]?.label ?? f}
            </span>
          ))}
        </div>
      )}
      {r.memo && <div className="review-memo">{r.memo}</div>}
    </div>
  );
  return (
    <aside className="glass review">
      {(flagged.length > 0 || missing.length > 0) && (
        <>
          <div className="review-head">{m.needsReview(flagged.length + missing.length)}</div>
          {flagged.map(item)}
          {missing.map((x) => (
            <div key={`m${x.id}`} className="review-item">
              <div className="row gap-sm">
                <span className="tag tag-warn" title={FLAG_LABEL.locate.help}>
                  {FLAG_LABEL.locate.label}
                </span>
                <span className="grow" />
                {onDrawMissing && (
                  <Button size="sm" kind="plain" icon="bubble" onClick={onDrawMissing} title={m.drawInHint}>
                    {m.drawIn}
                  </Button>
                )}
                {onDismissMissing && (
                  <Button size="sm" kind="plain" icon="close" onClick={() => onDismissMissing(x.id)} title={m.dismiss} />
                )}
              </div>
              <div className="review-tr">{x.translation}</div>
              <div className="review-src">
                {x.source_text} <span className="muted">· {x.location_hint}</span>
              </div>
            </div>
          ))}
        </>
      )}
      <div className="review-head">{m.pageText(shown.length)}</div>
      {shown.length === 0 && <div className="muted small pad">{m.noText}</div>}
      {shown.filter((r) => r.flags.length === 0).map(item)}
    </aside>
  );
}

/** 오른쪽 패널 자리: 열림·닫힘에 따라 폭이 0 ↔ 패널 폭으로 움직인다(styles.css --panel). 닫히는 움직임이 끝날 때까지 내용을 둔다. */
function SideSlot({ open, children }: { open: boolean; children: React.ReactNode }) {
  const [present, setPresent] = useState(open);
  useEffect(() => {
    if (open) return setPresent(true);
    const t = setTimeout(() => setPresent(false), 450);
    return () => clearTimeout(t);
  }, [open]);
  return <div className="side-slot">{(open || present) && children}</div>;
}

export function Viewer({
  jobId,
  startCanvas,
  onPage,
  onBible,
  paused,
}: {
  jobId: number;
  startCanvas?: number;
  onPage?: (canvas: number) => void; // 보고 있는 쪽 (설정에 다녀와도 그 쪽으로 돌아오게)
  onBible: (target: Lang) => void;
  paused?: boolean; // 검색 덮개 밑에 숨어 있다: 키를 받지 않는다 (덮개를 걷으면 그대로 이어진다)
}) {
  const m = useT(M);
  const { data } = usePages(jobId);
  const { data: bible } = useBible(data?.job.work_id ?? -1, data?.job.target ?? "ko");
  const act = useJobAction();
  const characters = bible?.data?.characters ?? [];
  const lang = useUiLang();
  const source = data?.job.source_lang;
  const names = useMemo(
    () => new Map((bible?.data?.characters ?? []).map((c) => [c.id, characterName(c, lang, source)])),
    [bible, lang, source],
  );
  const pages = data?.pages ?? [];
  const [index, setIndex] = useState(0);
  const [mode, setModeState] = useState<Mode>(() => stored("viewer-mode", "side"));
  const [panel, setPanel] = useState(() => stored("viewer-panel", "on") === "on");
  const lastSide = useRef<"inspector" | "review" | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  const [pinned, setPinned] = useState<number | null>(null); // 눌러서 고정한 영역 (마우스를 떼도 상자를 보인다)
  const [onlyFlagged, setOnlyFlagged] = useState(false);
  // 편집 (M5)
  const [editing, setEditing] = useState(false);
  const [tool, setTool] = useState<Tool>("select");
  const [brushMode, setBrushMode] = useState<BrushMode>("erase");
  const [brushSize, setBrushSize] = useState(24);
  const [zoom, setZoom] = useState(1);
  const [selected, setSelected] = useState<number[]>([]);
  const [showOriginal, setShowOriginal] = useState(false);

  useEffect(() => {
    if (startCanvas !== undefined && pages.length) {
      const i = pages.findIndex((p) => p.canvas_id === startCanvas);
      if (i >= 0) setIndex(i);
    }
  }, [startCanvas, pages.length]);
  const shownCanvas = pages[index]?.canvas_id;
  useEffect(() => {
    if (shownCanvas !== undefined) onPage?.(shownCanvas);
  }, [shownCanvas, onPage]);

  const setMode = (m: Mode) => {
    setModeState(m);
    try {
      localStorage.setItem("viewer-mode", m);
    } catch {
      /* 저장 못 해도 괜찮다 */
    }
  };
  const togglePanel = () => {
    setPanel(!panel);
    try {
      localStorage.setItem("viewer-panel", panel ? "off" : "on");
    } catch {
      /* */
    }
  };

  const visible = useMemo(() => pages.filter((p) => !onlyFlagged || p.flags.length > 0), [pages, onlyFlagged]);
  const page = pages[index];
  const detail = usePage(jobId, page?.canvas_id);
  const edit = useEdit(jobId, page?.canvas_id ?? -1);
  const resetEdit = edit.reset;
  useEffect(() => {
    setPinned(null);
    setHover(null);
    setSelected([]);
    resetEdit(); // 지난 페이지에서 보내던 고치기 상태(저장 중 표시)를 다음 페이지에 남기지 않는다
  }, [index, resetEdit]);
  const flaggedPages = pages.filter((p) => p.flags.length > 0).length;
  const canEdit = !!detail.data?.translated && data?.job.status !== "cancelled";

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (paused || t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT") return;
      if (editing) {
        if (e.key === "Escape") return setSelected([]);
        if (e.key === "v") return setTool("select");
        if (e.key === "n") return setTool("add");
        if (e.key === "b") return setTool("brush");
      }
      if (e.key === "ArrowRight" || e.key === "ArrowDown") setIndex((i) => Math.min(pages.length - 1, i + 1));
      if (e.key === "ArrowLeft" || e.key === "ArrowUp") setIndex((i) => Math.max(0, i - 1));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pages.length, editing, paused]);

  useEffect(() => {
    document.querySelector(`[data-rail="${index}"]`)?.scrollIntoView({ block: "nearest" });
  }, [index]);

  if (!data || !page) return <div className="loading" />;
  const job = data.job;
  const regions = detail.data?.regions ?? [];
  const inEdit = editing && canEdit && detail.data;
  const side = inEdit && selected.length > 0 ? "inspector" : panel || inEdit ? "review" : null;
  if (side) lastSide.current = side;

  return (
    <div className={`viewer${side ? " with-panel" : ""}`}>
      <nav className="glass rail">
        <div className="rail-head">
          <button type="button" className={`rail-filter${onlyFlagged ? " on" : ""}`} onClick={() => setOnlyFlagged(!onlyFlagged)} disabled={!flaggedPages}>
            {m.flaggedPages(flaggedPages)}
          </button>
        </div>
        {visible.map((p) => {
          const i = pages.indexOf(p);
          return (
            <button key={p.canvas_id} type="button" data-rail={i} className={`rail-item${i === index ? " on" : ""}`} onClick={() => setIndex(i)}>
              <img src={(shown(p) ? translated(jobId, p, 200) : original(p, 200))(p.parts ? 0 : undefined)} alt="" loading="lazy" className={shown(p) ? "" : "dim"} />
              <span className="rail-num">{i + 1}</span>
              {p.flags.length > 0 && <span className="rail-flag" title={m.needsReview(p.flags.length)} />}
            </button>
          );
        })}
      </nav>

      <div className="viewer-main">
        <div className="glass viewer-bar">
          <div className="row gap-sm min0">
            <Button size="sm" icon="back" onClick={() => setIndex(Math.max(0, index - 1))} disabled={index === 0} title={m.prevPage} />
            <span className="page-count">
              {index + 1} <span className="muted">/ {pages.length}</span>
            </span>
            <Button size="sm" icon="next" onClick={() => setIndex(Math.min(pages.length - 1, index + 1))} disabled={index === pages.length - 1} title={m.nextPage} />
            <span className="muted small ellipsis viewer-where" title={page.name}>
              {page.name}
            </span>
          </div>
          <div className="row gap-sm">
            {needsPilotReview(job) && (
              <>
                <Button size="sm" icon="book" onClick={() => onBible(job.target as Lang)}>
                  {m.bible}
                </Button>
                <Button size="sm" kind="primary" icon="play" onClick={() => act.mutate({ id: job.id, action: "approve" })} disabled={act.isPending}>
                  {m.continue}
                </Button>
              </>
            )}
            {!editing && <Segmented value={mode} options={MODES.map((o) => ({ ...o, label: m.modes[o.value] }))} onChange={setMode} />}
            <Button
              size="sm"
              icon="pencil"
              kind={editing ? "primary" : "glass"}
              onClick={() => {
                setEditing(!editing);
                setSelected([]);
                setTool("select");
              }}
              disabled={!canEdit && !editing}
              title={canEdit ? m.editPage : m.editOnlyTranslated}
            >
              {editing ? m.doneEditing : m.edit}
            </Button>
            {!editing && <Button size="sm" icon="panel" kind={panel ? "glass" : "plain"} onClick={togglePanel} title={m.reviewPanel} />}
          </div>
        </div>
        {inEdit ? (
          <>
            <EditTools
              tool={tool}
              setTool={setTool}
              brushMode={brushMode}
              setBrushMode={setBrushMode}
              brushSize={brushSize}
              setBrushSize={setBrushSize}
              zoom={zoom}
              setZoom={setZoom}
              showOriginal={showOriginal}
              setShowOriginal={setShowOriginal}
              hasBrush={!!detail.data!.brush}
              onClearBrush={() => edit.mutate({ path: "/brush", method: "DELETE" })}
            />
            <EditStage
              jobId={jobId}
              page={page}
              detail={detail.data!}
              tool={tool}
              brushMode={brushMode}
              brushSize={brushSize}
              zoom={zoom}
              setZoom={setZoom}
              selected={selected}
              setSelected={setSelected}
              showOriginal={showOriginal}
              edit={edit}
            />
          </>
        ) : (
          <>
            {editing && !canEdit && <div className="glass pending-note edit-blocked">{m.editAfterTranslate}</div>}
            <Compare key={mode} job={job} page={page} regions={regions} hover={hover ?? pinned} mode={mode} />
          </>
        )}
      </div>

      {/* 오른쪽 패널: 열고 닫을 때 오른쪽에서 밀려 나오고 들어간다 (.side-slot). 닫히는 동안에는 마지막 내용을 그대로 둔다. */}
      <SideSlot open={!!side}>
        {(side ?? lastSide.current) === "inspector" && detail.data && selected.length > 0 ? (
          <Inspector detail={detail.data} selected={selected} setSelected={setSelected} characters={characters} names={names} edit={edit} />
        ) : (
          <ReviewPanel
            regions={regions}
            missing={detail.data?.missing ?? []}
            hover={hover}
            setHover={setHover}
            pinned={pinned}
            setPinned={inEdit ? (id) => id !== null && setSelected([id]) : setPinned}
            names={names}
            editing={!!inEdit}
            onDrawMissing={inEdit ? () => setTool("add") : undefined}
            onDismissMissing={inEdit ? (id) => edit.mutate({ path: `/missing/${id}`, method: "DELETE" }) : undefined}
          />
        )}
      </SideSlot>
    </div>
  );
}
