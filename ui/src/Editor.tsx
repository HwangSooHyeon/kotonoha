// 결과 고치기 (편집 1~3단계): 가운데 무대(영역 고르기·말풍선 그려 넣기·마스크 붓·글자 상자 옮기기)와
// 오른쪽 속성 패널. 지우기·식자는 엔진이 다시 하고(ADR-0007), 화면은 고친 값을 보내고 다시 그린 이미지를 받는다.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type PointerEvent as ReactPointerEvent, useEffect, useMemo, useRef, useState } from "react";
import { api, brushUrl, originalUrl, translatedUrl, type Box, type Character, type PageDetail, type PageItem, type Region } from "./api";
import { Button, Icon, PageImage, Segmented, useFit } from "./components";
import { FLAG_LABEL, KIND_LABEL, REGION_STATE, TREATMENT_LABEL } from "./format";

export type Tool = "select" | "add" | "brush";
export type BrushMode = "erase" | "keep" | "clear";
type Pt = [number, number];

export const TOOLS: { value: Tool; label: string; icon: "cursor" | "bubble" | "brush" }[] = [
  { value: "select", label: "고르기", icon: "cursor" },
  { value: "add", label: "말풍선 추가", icon: "bubble" },
  { value: "brush", label: "마스크 붓", icon: "brush" },
];
const BRUSH_MODES: { value: BrushMode; label: string }[] = [
  { value: "erase", label: "지울 곳" },
  { value: "keep", label: "남길 곳" },
  { value: "clear", label: "붓 지우개" },
];
const BRUSH_COLOR: Record<BrushMode, string> = {
  erase: "rgba(255, 69, 58, 0.45)",
  keep: "rgba(48, 209, 88, 0.45)",
  clear: "rgba(255, 255, 255, 0.55)",
};
export const ZOOMS = [1, 1.5, 2, 3, 4];

/** 고치기 요청: 응답(고친 뒤의 페이지)으로 바로 화면을 바꾸고, 다시 그린 이미지는 알림 뒤에 받는다 */
export function useEdit(jobId: number, canvasId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ path, method, json }: { path: string; method: "POST" | "PATCH" | "DELETE"; json?: unknown }) =>
      api<PageDetail & { tag?: number }>(`/jobs/${jobId}/pages/${canvasId}${path}`, { method, json }),
    onSuccess: (data) => {
      qc.setQueryData(["page", jobId, canvasId], data);
      qc.invalidateQueries({ queryKey: ["pages", jobId] });
    },
  });
}
export type Edit = ReturnType<typeof useEdit>;

const pct = (v: number, of: number) => `${(v / of) * 100}%`;
const norm = (a: Pt, b: Pt): Box => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])];
const inBox = (p: Pt, b: Box) => p[0] >= b[0] && p[0] <= b[2] && p[1] >= b[1] && p[1] <= b[3];
const area = (b: Box) => (b[2] - b[0]) * (b[3] - b[1]);
const HANDLES = ["nw", "n", "ne", "e", "se", "s", "sw", "w"] as const;
type Handle = (typeof HANDLES)[number];

function handlePoint(b: Box, h: Handle): Pt {
  const x = h.includes("w") ? b[0] : h.includes("e") ? b[2] : (b[0] + b[2]) / 2;
  const y = h.includes("n") ? b[1] : h.includes("s") ? b[3] : (b[1] + b[3]) / 2;
  return [x, y];
}

function resize(b: Box, h: Handle | "move", d: Pt, W: number, H: number): Box {
  let [x0, y0, x1, y1] = b;
  if (h === "move") {
    const dx = Math.max(-x0, Math.min(W - x1, d[0]));
    const dy = Math.max(-y0, Math.min(H - y1, d[1]));
    return [x0 + dx, y0 + dy, x1 + dx, y1 + dy];
  }
  if (h.includes("w")) x0 = Math.min(x1 - 12, Math.max(0, x0 + d[0]));
  if (h.includes("e")) x1 = Math.max(x0 + 12, Math.min(W, x1 + d[0]));
  if (h.includes("n")) y0 = Math.min(y1 - 12, Math.max(0, y0 + d[1]));
  if (h.includes("s")) y1 = Math.max(y0 + 12, Math.min(H, y1 + d[1]));
  return [x0, y0, x1, y1];
}

type Drag =
  | { kind: "box"; tag: number; handle: Handle | "move"; start: Pt; from: Box; cur: Box }
  | { kind: "band"; start: Pt; cur: Pt }
  | { kind: "stroke"; points: Pt[] };

/** 가운데 무대: 번역본(또는 원문) 위에 영역·글자 상자·붓 자국을 겹쳐 보이고 고친다 */
export function EditStage({
  jobId,
  page,
  detail,
  tool,
  brushMode,
  brushSize,
  zoom,
  setZoom,
  selected,
  setSelected,
  showOriginal,
  edit,
}: {
  jobId: number;
  page: PageItem;
  detail: PageDetail;
  tool: Tool;
  brushMode: BrushMode;
  brushSize: number;
  zoom: number;
  setZoom: (z: number) => void;
  selected: number[];
  setSelected: (s: number[]) => void;
  showOriginal: boolean;
  edit: Edit;
}) {
  const [W, H] = detail.size ?? page.size ?? [1000, 1414];
  const parts = detail.parts ?? page.parts;
  const { ref: stage, fit } = useFit(W / H, 1, 0, !!parts, 760); // 웹툰은 폭에 맞추고 세로로 스크롤
  const svg = useRef<SVGSVGElement>(null);
  const [drag, setDragState] = useState<Drag | null>(null);
  const dragRef = useRef<Drag | null>(null); // 포인터 이벤트가 렌더보다 빨리 이어져도 마지막 위치를 놓치지 않게
  const setDrag = (d: Drag | null) => {
    dragRef.current = d;
    setDragState(d);
  };
  const [hover, setHover] = useState<Pt | null>(null);
  const frameW = (fit?.w ?? 0) * zoom;
  const px = frameW ? W / frameW : 1; // 화면 1px = 원본 몇 px
  const r = (brushSize / 2) * px;
  const one = selected.length === 1 ? detail.regions.find((x) => x.id === selected[0]) : undefined;

  const point = (e: { clientX: number; clientY: number }): Pt => {
    const b = svg.current!.getBoundingClientRect();
    return [((e.clientX - b.left) / b.width) * W, ((e.clientY - b.top) / b.height) * H];
  };

  const hit = (p: Pt): Region | undefined =>
    detail.regions.filter((x) => inBox(p, x.box) || (x.area && inBox(p, x.area))).sort((a, b) => area(a.box) - area(b.box))[0];

  const onDown = (e: ReactPointerEvent<SVGSVGElement>) => {
    if (e.button !== 0) return;
    const p = point(e);
    (e.currentTarget as Element).setPointerCapture(e.pointerId);
    if (tool === "add") return setDrag({ kind: "band", start: p, cur: p });
    if (tool === "brush") return setDrag({ kind: "stroke", points: [p] });
    if (one?.area && one.treatment !== "ignore" && one.treatment !== "keep" && inBox(p, one.area) && !e.shiftKey)
      return setDrag({ kind: "box", tag: one.id, handle: "move", start: p, from: one.area, cur: one.area });
    const h = hit(p);
    if (!h) return setSelected([]);
    if (e.shiftKey) setSelected(selected.includes(h.id) ? selected.filter((t) => t !== h.id) : [...selected, h.id]);
    else setSelected([h.id]);
  };

  const onHandle = (e: ReactPointerEvent, h: Handle) => {
    if (!one?.area || e.button !== 0) return;
    e.stopPropagation();
    svg.current!.setPointerCapture(e.pointerId);
    const p = point(e);
    setDrag({ kind: "box", tag: one.id, handle: h, start: p, from: one.area, cur: one.area });
  };

  const onMove = (e: ReactPointerEvent<SVGSVGElement>) => {
    const p = point(e);
    if (tool === "brush") setHover(p);
    const drag = dragRef.current;
    if (!drag) return;
    if (drag.kind === "band") setDrag({ ...drag, cur: p });
    else if (drag.kind === "box")
      setDrag({ ...drag, cur: resize(drag.from, drag.handle, [p[0] - drag.start[0], p[1] - drag.start[1]], W, H) });
    else {
      const last = drag.points[drag.points.length - 1];
      if (Math.hypot(p[0] - last[0], p[1] - last[1]) > r / 3) setDrag({ ...drag, points: [...drag.points, p] });
    }
  };

  const onUp = () => {
    const d = dragRef.current;
    setDrag(null);
    if (!d) return;
    if (d.kind === "band") {
      const b = norm(d.start, d.cur);
      if (b[2] - b[0] < 8 * px || b[3] - b[1] < 8 * px) return;
      edit.mutate(
        { path: "/regions", method: "POST", json: { box: b.map((v) => Math.round(v)) } },
        { onSuccess: (data) => data.tag && setSelected([data.tag]) },
      );
    } else if (d.kind === "box") {
      const moved = d.cur.some((v, i) => Math.abs(v - d.from[i]) > 0.5);
      if (moved) edit.mutate({ path: `/regions/${d.tag}`, method: "PATCH", json: { box: d.cur.map((v) => Math.round(v)) } });
    } else {
      const points = d.points.map(([x, y]) => [Math.round(x), Math.round(y)]);
      edit.mutate({ path: "/brush", method: "POST", json: { strokes: [{ mode: brushMode, r: Math.max(1, Math.round(r)), points }] } });
    }
  };

  // ⌘/Ctrl + 휠: 확대·축소
  useEffect(() => {
    const el = stage.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      const i = ZOOMS.indexOf(zoom);
      const next = ZOOMS[Math.max(0, Math.min(ZOOMS.length - 1, i + (e.deltaY < 0 ? 1 : -1)))];
      if (next !== zoom) setZoom(next);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [zoom, setZoom, stage]);

  const res = parts ? 1600 : 2400;
  const src = (part?: number) =>
    showOriginal || !page.version
      ? originalUrl(page.canvas_id, res, part)
      : translatedUrl(jobId, page.canvas_id, detail.version, res, part);
  const shownArea = (x: Region) => (drag?.kind === "box" && drag.tag === x.id ? drag.cur : x.area);
  const redrawing = page.translated && !detail.rendered;

  return (
    <div className="edit-wrap">
      <div className={`edit-scroll tool-${tool}`} ref={stage}>
        {fit && (
          <div className="framed edit-frame" style={{ width: frameW, height: fit.h * zoom }}>
            <PageImage src={src} parts={parts} />
            {detail.brush && tool === "brush" && !showOriginal && (
              <img
                className="brush-layer"
                src={brushUrl(page.canvas_id, detail.brush.key)}
                alt=""
                draggable={false}
                style={{
                  left: pct(detail.brush.x, W),
                  top: pct(detail.brush.y, H),
                  width: pct(detail.brush.w, W),
                  height: pct(detail.brush.h, H),
                }}
              />
            )}
            <svg
              ref={svg}
              className="edit-overlay"
              viewBox={`0 0 ${W} ${H}`}
              preserveAspectRatio="none"
              onPointerDown={onDown}
              onPointerMove={onMove}
              onPointerUp={(e) => {
                onMove(e); // 마지막 위치까지
                onUp();
              }}
              onPointerCancel={() => setDrag(null)}
              onPointerLeave={() => setHover(null)}
            >
              {detail.regions.map((x) => {
                const on = selected.includes(x.id);
                const cls = ["rg", on && "on", x.state && "busy", x.flags.length > 0 && "flag", tool !== "select" && "dim"]
                  .filter(Boolean)
                  .join(" ");
                return (
                  <g key={x.id} className={cls}>
                    <rect x={x.box[0]} y={x.box[1]} width={x.box[2] - x.box[0]} height={x.box[3] - x.box[1]} rx={4 * px} />
                    <g transform={`translate(${x.box[0]} ${x.box[1]})`}>
                      <rect
                        className="rg-tag"
                        x={0}
                        y={-17 * px}
                        width={(String(x.id).length * 7 + 10) * px}
                        height={16 * px}
                        rx={4 * px}
                      />
                      <text x={5 * px} y={-5 * px} fontSize={11 * px}>
                        {x.id}
                      </text>
                    </g>
                  </g>
                );
              })}
              {one && shownArea(one) && one.treatment !== "ignore" && one.treatment !== "keep" && (
                <AreaHandles box={shownArea(one)!} px={px} onHandle={onHandle} />
              )}
              {drag?.kind === "band" &&
                (() => {
                  const b = norm(drag.start, drag.cur);
                  return <rect className="band" x={b[0]} y={b[1]} width={b[2] - b[0]} height={b[3] - b[1]} rx={6 * px} />;
                })()}
              {drag?.kind === "stroke" && (
                <polyline
                  points={drag.points.map((p) => p.join(",")).join(" ")}
                  fill="none"
                  stroke={BRUSH_COLOR[brushMode]}
                  strokeWidth={2 * r}
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              )}
              {tool === "brush" && hover && <circle className="brush-cursor" cx={hover[0]} cy={hover[1]} r={r} />}
            </svg>
          </div>
        )}
      </div>
      {(redrawing || edit.isPending) && (
        <div className="edit-status glass">
          <span className="spinner" />
          {edit.isPending ? "저장하는 중" : "다시 그리는 중"}
        </div>
      )}
    </div>
  );
}

function AreaHandles({ box, px, onHandle }: { box: Box; px: number; onHandle: (e: ReactPointerEvent, h: Handle) => void }) {
  const [x0, y0, x1, y1] = box;
  const s = 9 * px;
  return (
    <g className="area">
      <rect className="area-box" x={x0} y={y0} width={x1 - x0} height={y1 - y0} />
      <ellipse className="area-ell" cx={(x0 + x1) / 2} cy={(y0 + y1) / 2} rx={(x1 - x0) / 2} ry={(y1 - y0) / 2} />
      {HANDLES.map((h) => {
        const [x, y] = handlePoint(box, h);
        return (
          <rect
            key={h}
            className={`handle h-${h}`}
            x={x - s / 2}
            y={y - s / 2}
            width={s}
            height={s}
            rx={2 * px}
            onPointerDown={(e) => onHandle(e, h)}
          />
        );
      })}
    </g>
  );
}

/** 편집 도구 막대 (결과 화면 위) */
export function EditTools({
  tool,
  setTool,
  brushMode,
  setBrushMode,
  brushSize,
  setBrushSize,
  zoom,
  setZoom,
  showOriginal,
  setShowOriginal,
  hasBrush,
  onClearBrush,
}: {
  tool: Tool;
  setTool: (t: Tool) => void;
  brushMode: BrushMode;
  setBrushMode: (m: BrushMode) => void;
  brushSize: number;
  setBrushSize: (n: number) => void;
  zoom: number;
  setZoom: (z: number) => void;
  showOriginal: boolean;
  setShowOriginal: (v: boolean) => void;
  hasBrush: boolean;
  onClearBrush: () => void;
}) {
  const zi = ZOOMS.indexOf(zoom);
  return (
    <div className="glass edit-tools">
      <Segmented value={tool} options={TOOLS} onChange={setTool} />
      {tool === "brush" && (
        <div className="row gap-sm">
          <Segmented value={brushMode} options={BRUSH_MODES} onChange={setBrushMode} />
          <label className="brush-size" title="붓 크기 (화면 픽셀)">
            <input type="range" min={6} max={80} value={brushSize} onChange={(e) => setBrushSize(Number(e.target.value))} />
            <span>{brushSize}</span>
          </label>
          {hasBrush && (
            <Button size="sm" kind="plain" onClick={onClearBrush} title="이 페이지의 붓 자국을 모두 지워요">
              붓 자국 모두 지우기
            </Button>
          )}
        </div>
      )}
      {tool === "add" && <span className="muted small">놓친 말풍선을 둘러 그리세요. 그 말풍선만 읽고 번역해요.</span>}
      {tool === "select" && <span className="muted small">영역을 누르면 고칠 수 있어요. ⇧를 누른 채 여러 개 골라 합쳐요.</span>}
      <div className="row gap-sm edit-tools-end">
        <Button
          size="sm"
          icon="eye"
          kind={showOriginal ? "primary" : "glass"}
          onClick={() => setShowOriginal(!showOriginal)}
          title="원문 보기"
        />
        <Button size="sm" icon="zoomOut" onClick={() => setZoom(ZOOMS[Math.max(0, zi - 1)])} disabled={zi <= 0} title="축소" />
        <button type="button" className="zoom-label" onClick={() => setZoom(1)} title="화면에 맞추기">
          {Math.round(zoom * 100)}%
        </button>
        <Button
          size="sm"
          icon="zoomIn"
          onClick={() => setZoom(ZOOMS[Math.min(ZOOMS.length - 1, zi + 1)])}
          disabled={zi >= ZOOMS.length - 1}
          title="확대"
        />
      </div>
    </div>
  );
}

/** 오른쪽 패널: 고른 영역 고치기 (1단계 내용, 2단계 배치, 3단계 지우기·합치기) */
export function Inspector({
  detail,
  selected,
  setSelected,
  characters,
  edit,
}: {
  detail: PageDetail;
  selected: number[];
  setSelected: (s: number[]) => void;
  characters: Character[];
  edit: Edit;
}) {
  const regions = detail.regions.filter((r) => selected.includes(r.id));
  if (regions.length > 1) {
    return (
      <aside className="glass review inspector">
        <div className="insp-head">
          <span className="insp-title">영역 {regions.length}개</span>
          <Button size="sm" kind="plain" icon="close" onClick={() => setSelected([])} title="고르기 해제" />
        </div>
        <p className="muted small pad">
          한 말풍선이 여러 영역으로 나뉘었으면 하나로 합치세요. 원문을 이어 붙이고 합친 영역만 다시 번역해요.
        </p>
        <div className="pad">
          <Button
            kind="primary"
            icon="merge"
            disabled={edit.isPending || regions.some((r) => r.state === "reading")}
            onClick={() =>
              edit.mutate(
                { path: "/regions/merge", method: "POST", json: { tags: selected } },
                { onSuccess: (d) => d.tag && setSelected([d.tag]) },
              )
            }
          >
            하나로 합치기
          </Button>
        </div>
        {regions.map((r) => (
          <div key={r.id} className="review-item">
            <div className="row gap-sm baseline">
              <span className="tagnum">{r.id}</span>
              <span className="review-tr">{r.translation || <span className="muted">(번역 없음)</span>}</span>
            </div>
            <div className="review-src">{r.source_text || r.ocr_text}</div>
          </div>
        ))}
      </aside>
    );
  }
  const r = regions[0];
  if (!r) return null;
  return (
    <RegionForm
      key={`${detail.canvas_id}:${r.id}`}
      r={r}
      detail={detail}
      characters={characters}
      edit={edit}
      onClose={() => setSelected([])}
    />
  );
}

function RegionForm({
  r,
  detail,
  characters,
  edit,
  onClose,
}: {
  r: Region;
  detail: PageDetail;
  characters: Character[];
  edit: Edit;
  onClose: () => void;
}) {
  const [text, setText] = useState(r.translation);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [size, setSize] = useState<number>(r.edit.size ?? r.font_size);
  useEffect(() => setText(r.translation), [r.translation]);
  useEffect(() => {
    const v = r.edit.size ?? r.font_size;
    if (v) setSize(v); // 다시 그리는 동안(크기 0)에는 지난 값을 둔다
  }, [r.edit.size, r.font_size]);
  const patch = (json: Record<string, unknown>) => edit.mutate({ path: `/regions/${r.id}`, method: "PATCH", json });

  // 글자 크기: 끄는 동안은 숫자만, 멈추면 보낸다
  const sizeTimer = useRef<number | undefined>(undefined);
  const onSize = (v: number) => {
    setSize(v);
    window.clearTimeout(sizeTimer.current);
    sizeTimer.current = window.setTimeout(() => patch({ size: v }), 350);
  };
  useEffect(() => () => window.clearTimeout(sizeTimer.current), []);

  const busy = r.state !== "";
  const textChanged = text.trim() !== r.translation.trim();
  const people = useMemo(() => {
    const list = characters.map((c) => ({ id: c.id, name: c.name_target || c.name_source || c.id }));
    for (const id of [r.speaker, r.addressee]) if (id && !list.some((c) => c.id === id)) list.push({ id, name: id });
    return list;
  }, [characters, r.speaker, r.addressee]);
  const draws = r.treatment === "replace" || r.treatment === "annotate";
  const custom = r.edit.size !== undefined || r.edit.role !== undefined || r.edit.box !== undefined;
  const treatments = [
    { value: "replace", label: TREATMENT_LABEL.replace },
    { value: "annotate", label: TREATMENT_LABEL.annotate },
    { value: "ignore", label: TREATMENT_LABEL.ignore },
  ];
  const shownTreatment = r.edit.treatment ?? (r.treatment === "keep" ? "" : r.treatment);

  return (
    <aside className="glass review inspector">
      <div className="insp-head">
        <span className="tagnum">{r.id}</span>
        <span className="insp-title">
          {r.origin === "user" ? "그려 넣은 영역" : KIND_LABEL[r.kind] || "영역"}
          {r.treatment === "keep" && <span className="muted"> · 원문 유지</span>}
        </span>
        <Button size="sm" kind="plain" icon="close" onClick={onClose} title="고르기 해제 (Esc)" />
      </div>

      {busy && (
        <div className="insp-busy">
          <span className="spinner" />
          {REGION_STATE[r.state]}…
        </div>
      )}
      {r.flags.length > 0 && (
        <div className="insp-flags">
          <div className="row gap-sm wrap">
            {r.flags.map((f) => (
              <span key={f} className="tag tag-warn" title={FLAG_LABEL[f]?.help}>
                {FLAG_LABEL[f]?.label ?? f}
              </span>
            ))}
          </div>
          <Button size="sm" icon="check" onClick={() => patch({ reviewed: true })} disabled={edit.isPending} title="검토 필요 표시를 꺼요">
            확인함
          </Button>
        </div>
      )}

      <section className="insp-sec">
        <label className="insp-label" htmlFor="tr">
          번역문 <span className="muted">· 줄을 바꾸면 그대로 나눠 써요</span>
        </label>
        <textarea
          id="tr"
          className="field insp-text"
          value={text}
          rows={Math.min(6, Math.max(2, text.split("\n").length + 1))}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && textChanged) patch({ translation: text });
            e.stopPropagation();
          }}
          disabled={busy}
          placeholder={busy ? "" : "번역문을 직접 써 넣을 수 있어요"}
        />
        <div className="row gap-sm">
          <Button size="sm" kind="primary" onClick={() => patch({ translation: text })} disabled={!textChanged || edit.isPending}>
            적용
          </Button>
          {textChanged && (
            <Button size="sm" kind="plain" onClick={() => setText(r.translation)}>
              되돌리기
            </Button>
          )}
          <span className="grow" />
          <Button
            size="sm"
            icon="retry"
            onClick={() => patch({ retranslate: true })}
            disabled={busy || edit.isPending}
            title="이 영역만 이미지와 함께 다시 번역해요"
          >
            다시 번역
          </Button>
        </div>
        <div className="insp-src">
          <span className="muted small">원문</span> {r.source_text || r.ocr_text || <span className="muted">(읽지 못함)</span>}
        </div>
        {r.memo && <div className="review-memo">{r.memo}</div>}
      </section>

      <section className="insp-sec">
        <div className="insp-label">처리 방식</div>
        <Segmented value={shownTreatment as string} options={treatments} onChange={(v) => patch({ treatment: v })} />
        {r.edit.treatment && (
          <button type="button" className="link small" onClick={() => patch({ treatment: "" })}>
            자동으로 되돌리기
          </button>
        )}
      </section>

      <section className="insp-sec">
        <div className="insp-label">
          화자 <span className="muted">· 바꾸면 이 대사를 다시 번역해요</span>
        </div>
        <div className="row gap-sm">
          <select className="field" value={r.speaker} onChange={(e) => patch({ speaker: e.target.value })} disabled={busy}>
            <option value="">모름</option>
            {people.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
          <span className="muted">→</span>
          <select className="field" value={r.addressee} onChange={(e) => patch({ addressee: e.target.value })} disabled={busy}>
            <option value="">모름</option>
            {people.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </div>
      </section>

      {draws && (
        <section className="insp-sec">
          <div className="insp-label">
            글자 <span className="muted">· 상자는 그림에서 끌어 옮기고 모서리로 크기를 바꿔요</span>
          </div>
          <div className="row gap-sm">
            <span className="insp-key">크기</span>
            <input
              type="range"
              className="grow"
              min={Math.max(6, detail.sizes.min - 4)}
              max={detail.sizes.max + 24}
              value={size || detail.sizes.min}
              onChange={(e) => onSize(Number(e.target.value))}
            />
            <span className="insp-num">{size || "—"}</span>
          </div>
          <div className="row gap-sm">
            <span className="insp-key">글꼴</span>
            <Segmented
              value={r.edit.role ?? (r.tone === "shout" ? "shout" : "dialogue")}
              options={[
                { value: "dialogue", label: "보통" },
                { value: "shout", label: "굵게" },
              ]}
              onChange={(v) => patch({ role: v })}
            />
          </div>
          {r.overflow && <div className="small warn-text">말풍선에 다 들어가지 않아요. 글자를 줄이거나 상자를 넓혀 보세요.</div>}
          {custom && (
            <Button size="sm" kind="plain" icon="undo" onClick={() => patch({ reset_layout: true })}>
              배치 원래대로
            </Button>
          )}
        </section>
      )}

      <section className="insp-sec">
        {confirmDelete ? (
          <div className="row gap-sm">
            <span className="small">영역을 지우면 그 자리는 원본대로 돌아가요.</span>
            <Button
              size="sm"
              kind="danger"
              onClick={() => {
                edit.mutate({ path: `/regions/${r.id}`, method: "DELETE" });
                onClose();
              }}
            >
              지우기
            </Button>
            <Button size="sm" kind="plain" onClick={() => setConfirmDelete(false)}>
              취소
            </Button>
          </div>
        ) : (
          <Button size="sm" kind="plain" icon="trash" onClick={() => setConfirmDelete(true)}>
            영역 지우기
          </Button>
        )}
      </section>
      {edit.error && <div className="err small pad">{String((edit.error as Error).message)}</div>}
    </aside>
  );
}
