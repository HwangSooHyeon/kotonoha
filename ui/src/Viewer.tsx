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
import { FLAG_LABEL, KIND_LABEL, needsPilotReview, REGION_STATE, volumeLabel } from "./format";
import { useJobAction } from "./WorkView";

type Mode = "side" | "slider" | "translated";
const MODES: { value: Mode; label: string; icon: "split" | "slider" | "single" }[] = [
  { value: "side", label: "나란히", icon: "split" },
  { value: "slider", label: "겹쳐 보기", icon: "slider" },
  { value: "translated", label: "번역본", icon: "single" },
];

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
        <Framed src={original(page, res)} {...common} fit={fit} label="원문" />
        <div className="pending-note glass">
          {job.pilot === "pending" && !page.pilot
            ? "시험 번역 범위 밖이에요. 계속 번역하면 이 페이지도 번역해요."
            : "아직 번역 중인 페이지예요"}
        </div>
      </div>
    );
  } else if (side) {
    body = (
      <>
        <Framed src={original(page, res)} {...common} fit={fit} label="원문" />
        <Framed src={translated(jobId, page, res)} {...common} fit={fit} label="번역" />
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
        <span className="corner-label left">번역</span>
        <span className="corner-label">원문</span>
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
          {r.treatment === "annotate" ? " · 주석" : r.treatment === "keep" ? " · 원문 유지" : r.treatment === "ignore" ? " · 무시" : ""}
        </span>
        {r.state && (
          <span className="small busy-text">
            <span className="spinner" />
            {REGION_STATE[r.state]}
          </span>
        )}
      </div>
      <div className="review-tr">{r.translation || <span className="muted">(번역 없음)</span>}</div>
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
          <div className="review-head">검토 필요 {flagged.length + missing.length}</div>
          {flagged.map(item)}
          {missing.map((m) => (
            <div key={`m${m.id}`} className="review-item">
              <div className="row gap-sm">
                <span className="tag tag-warn" title={FLAG_LABEL.locate.help}>
                  위치 확인
                </span>
                <span className="grow" />
                {onDrawMissing && (
                  <Button size="sm" kind="plain" icon="bubble" onClick={onDrawMissing} title="그림에서 이 글자를 둘러 그려 넣어요">
                    그려 넣기
                  </Button>
                )}
                {onDismissMissing && (
                  <Button size="sm" kind="plain" icon="close" onClick={() => onDismissMissing(m.id)} title="안내 지우기" />
                )}
              </div>
              <div className="review-tr">{m.translation}</div>
              <div className="review-src">
                {m.source_text} <span className="muted">· {m.location_hint}</span>
              </div>
            </div>
          ))}
        </>
      )}
      <div className="review-head">이 페이지의 글자 {shown.length}</div>
      {shown.length === 0 && <div className="muted small pad">번역한 글자가 없는 페이지예요.</div>}
      {shown.filter((r) => r.flags.length === 0).map(item)}
    </aside>
  );
}

export function Viewer({ jobId, startCanvas, onBible }: { jobId: number; startCanvas?: number; onBible: (target: Lang) => void }) {
  const { data } = usePages(jobId);
  const { data: bible } = useBible(data?.job.work_id ?? -1, data?.job.target ?? "ko");
  const act = useJobAction();
  const characters = bible?.data?.characters ?? [];
  const names = useMemo(
    () => new Map((bible?.data?.characters ?? []).map((c) => [c.id, c.name_target || c.name_source])),
    [bible],
  );
  const pages = data?.pages ?? [];
  const [index, setIndex] = useState(0);
  const [mode, setModeState] = useState<Mode>(() => stored("viewer-mode", "side"));
  const [panel, setPanel] = useState(() => stored("viewer-panel", "on") === "on");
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
  useEffect(() => {
    setPinned(null);
    setSelected([]);
  }, [index]);
  const detail = usePage(jobId, page?.canvas_id);
  const edit = useEdit(jobId, page?.canvas_id ?? -1);
  const flaggedPages = pages.filter((p) => p.flags.length > 0).length;
  const canEdit = !!detail.data?.translated && data?.job.status !== "cancelled";

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT") return;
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
  }, [pages.length, editing]);

  useEffect(() => {
    document.querySelector(`[data-rail="${index}"]`)?.scrollIntoView({ block: "nearest" });
  }, [index]);

  if (!data || !page) return <div className="loading" />;
  const job = data.job;
  const regions = detail.data?.regions ?? [];
  const inEdit = editing && canEdit && detail.data;

  return (
    <div className={`viewer${panel || inEdit ? " with-panel" : ""}`}>
      <nav className="glass rail">
        <div className="rail-head">
          <button type="button" className={`rail-filter${onlyFlagged ? " on" : ""}`} onClick={() => setOnlyFlagged(!onlyFlagged)} disabled={!flaggedPages}>
            검토 필요 {flaggedPages}쪽
          </button>
        </div>
        {visible.map((p) => {
          const i = pages.indexOf(p);
          return (
            <button key={p.canvas_id} type="button" data-rail={i} className={`rail-item${i === index ? " on" : ""}`} onClick={() => setIndex(i)}>
              <img src={(shown(p) ? translated(jobId, p, 200) : original(p, 200))(p.parts ? 0 : undefined)} alt="" loading="lazy" className={shown(p) ? "" : "dim"} />
              <span className="rail-num">{i + 1}</span>
              {p.flags.length > 0 && <span className="rail-flag" title={`검토 필요 ${p.flags.length}`} />}
            </button>
          );
        })}
      </nav>

      <div className="viewer-main">
        <div className="glass viewer-bar">
          <div className="row gap-sm min0">
            <Button size="sm" icon="back" onClick={() => setIndex(Math.max(0, index - 1))} disabled={index === 0} title="이전 쪽" />
            <span className="page-count">
              {index + 1} <span className="muted">/ {pages.length}</span>
            </span>
            <Button size="sm" icon="next" onClick={() => setIndex(Math.min(pages.length - 1, index + 1))} disabled={index === pages.length - 1} title="다음 쪽" />
            <span className="muted small ellipsis">
              {job.work_title} · {volumeLabel(job.volume, job.bundle_name)} · {page.name}
            </span>
          </div>
          <div className="row gap-sm">
            {needsPilotReview(job) && (
              <>
                <Button size="sm" icon="book" onClick={() => onBible(job.target as Lang)}>
                  설정집
                </Button>
                <Button size="sm" kind="primary" icon="play" onClick={() => act.mutate({ id: job.id, action: "approve" })} disabled={act.isPending}>
                  계속 번역
                </Button>
              </>
            )}
            {!editing && <Segmented value={mode} options={MODES} onChange={setMode} />}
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
              title={canEdit ? "이 페이지 고치기" : "번역한 페이지만 고칠 수 있어요"}
            >
              {editing ? "편집 끝" : "편집"}
            </Button>
            {!editing && <Button size="sm" icon="panel" kind={panel ? "glass" : "plain"} onClick={togglePanel} title="검토 패널" />}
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
            {editing && !canEdit && <div className="glass pending-note edit-blocked">이 페이지는 번역한 뒤에 고칠 수 있어요.</div>}
            <Compare job={job} page={page} regions={regions} hover={hover ?? pinned} mode={mode} />
          </>
        )}
      </div>

      {inEdit && selected.length > 0 ? (
        <Inspector detail={detail.data!} selected={selected} setSelected={setSelected} characters={characters} edit={edit} />
      ) : (
        (panel || inEdit) && (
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
        )
      )}
    </div>
  );
}
