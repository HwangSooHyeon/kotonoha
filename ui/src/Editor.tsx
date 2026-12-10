// 결과 고치기 (편집 1~3단계): 가운데 무대(영역 고르기·말풍선 그려 넣기·마스크 붓·글자 상자 옮기기)와
// 오른쪽 속성 패널. 지우기·식자는 엔진이 다시 하고(ADR-0007), 화면은 고친 값을 보내고 다시 그린 이미지를 받는다.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type PointerEvent as ReactPointerEvent, useEffect, useMemo, useRef, useState } from "react";
import { api, brushUrl, originalUrl, translatedUrl, type Box, type Character, type PageDetail, type PageItem, type Region, errText } from "./api";
import { Button, Icon, notify, PageImage, Segmented, useFit } from "./components";
import { FLAG_LABEL, KIND_LABEL, REGION_STATE, TREATMENT_LABEL } from "./format";
import { msgs, useT } from "./i18n";
import { phrase } from "./phrase";

export type Tool = "select" | "add" | "brush";
export type BrushMode = "erase" | "keep" | "clear";
type Pt = [number, number];

export const TOOLS: { value: Tool; icon: "cursor" | "bubble" | "brush" }[] = [
  { value: "select", icon: "cursor" },
  { value: "add", icon: "bubble" },
  { value: "brush", icon: "brush" },
];
const BRUSH_MODES: BrushMode[] = ["erase", "keep", "clear"];
const BRUSH_ICON = { erase: "sparkle", keep: "shield", clear: "eraser" } as const;
const BRUSH_COLOR: Record<BrushMode, string> = {
  erase: "rgba(255, 69, 58, 0.45)",
  keep: "rgba(48, 209, 88, 0.45)",
  clear: "rgba(255, 255, 255, 0.55)",
};
export const ZOOMS = [1, 1.5, 2, 3, 4];

const M = msgs({
  ko: {
    tools: { select: "고르기", add: "말풍선 추가", brush: "마스크 붓" },
    brushModes: { erase: "지울 곳", keep: "남길 곳", clear: "붓 지우개" },
    saving: "저장하는 중",
    redrawing: "다시 그리는 중",
    brushSize: "붓 크기 (화면 픽셀)",
    clearBrushHint: "이 페이지의 붓 자국을 모두 지워요",
    clearBrush: "붓 자국 모두 지우기",
    addHint: "놓친 말풍선을 둘러 그리세요. 그 말풍선만 읽고 번역해요.",
    selectHint: "영역을 누르면 고칠 수 있어요. ⇧를 누른 채 여러 개 골라 합쳐요.",
    showOriginal: "원문 보기",
    zoomOut: "축소",
    fit: "화면에 맞추기",
    zoomIn: "확대",
    regions: (n: number) => `영역 ${n}개`,
    deselect: "고르기 해제",
    deselectEsc: "고르기 해제 (Esc)",
    mergeHint: "한 말풍선이 여러 영역으로 나뉘었으면 하나로 합치세요. 원문을 이어 붙이고 합친 영역만 다시 번역해요.",
    merge: "하나로 합치기",
    noTranslation: "(번역 없음)",
    drawnRegion: "그려 넣은 영역",
    region: "영역",
    reviewedHint: "검토 필요 표시를 꺼요",
    reviewed: "확인함",
    translation: "번역문",
    lineBreakHint: "· 줄을 바꾸면 그대로 나눠 써요",
    translationPlaceholder: "번역문을 직접 써 넣을 수 있어요",
    apply: "적용",
    revert: "되돌리기",
    retranslateHint: "이 영역만 이미지와 함께 다시 번역해요",
    retranslate: "다시 번역",
    source: "원문",
    unread: "(읽지 못함)",
    treatment: "처리 방식",
    autoTreatment: "자동으로 되돌리기",
    speaker: "화자",
    speakerHint: "· 바꾸면 이 대사를 다시 번역해요",
    unknown: "모름",
    text: "글자",
    textHint: "· 상자는 그림에서 끌어 옮기고 모서리로 크기를 바꿔요",
    size: "크기",
    font: "글꼴",
    fontRegular: "보통",
    fontBold: "굵게",
    overflow: "말풍선에 다 들어가지 않아요. 글자를 줄이거나 상자를 넓혀 보세요.",
    resetLayout: "배치 원래대로",
    deleteNote: "영역을 지우면 그 자리는 원본대로 돌아가요.",
    delete: "지우기",
    cancel: "취소",
    deleteRegion: "영역 지우기",
  },
  en: {
    tools: { select: "Select", add: "Add bubble", brush: "Mask brush" },
    brushModes: { erase: "Clean", keep: "Keep", clear: "Eraser" },
    saving: "Saving",
    redrawing: "Redrawing",
    brushSize: "Brush size (screen pixels)",
    clearBrushHint: "Remove all brush marks on this page",
    clearBrush: "Clear all brush marks",
    addHint: "Draw around a missed bubble. Only that bubble is read and translated.",
    selectHint: "Click a region to edit it. Hold ⇧ to select several and merge them.",
    showOriginal: "Show original",
    zoomOut: "Zoom out",
    fit: "Fit to screen",
    zoomIn: "Zoom in",
    regions: (n: number) => (n === 1 ? "1 region" : `${n} regions`),
    deselect: "Deselect",
    deselectEsc: "Deselect (Esc)",
    mergeHint: "If one bubble was split into several regions, merge them. The source text is joined and only the merged region is retranslated.",
    merge: "Merge into one",
    noTranslation: "(no translation)",
    drawnRegion: "Drawn region",
    region: "Region",
    reviewedHint: "Clear the review flag",
    reviewed: "Mark reviewed",
    translation: "Translation",
    lineBreakHint: "· Line breaks are kept as typed",
    translationPlaceholder: "You can type the translation yourself",
    apply: "Apply",
    revert: "Revert",
    retranslateHint: "Retranslate just this region, with the image",
    retranslate: "Retranslate",
    source: "Source",
    unread: "(couldn't read)",
    treatment: "Treatment",
    autoTreatment: "Back to automatic",
    speaker: "Speaker",
    speakerHint: "· Changing it retranslates this line",
    unknown: "Unknown",
    text: "Text",
    textHint: "· Drag the box on the image to move it, and its corners to resize",
    size: "Size",
    font: "Font",
    fontRegular: "Regular",
    fontBold: "Bold",
    overflow: "It doesn't fit the bubble. Try smaller text or a wider box.",
    resetLayout: "Reset layout",
    deleteNote: "Deleting the region restores the original image there.",
    delete: "Delete",
    cancel: "Cancel",
    deleteRegion: "Delete region",
  },
  ja: {
    tools: { select: "選択", add: "吹き出しを追加", brush: "マスクブラシ" },
    brushModes: { erase: "消す範囲", keep: "残す範囲", clear: "消しゴム" },
    saving: "保存中",
    redrawing: "再描画中",
    brushSize: "ブラシサイズ (画面ピクセル)",
    clearBrushHint: "このページのブラシ跡をすべて消します",
    clearBrush: "ブラシ跡をすべて消去",
    addHint: "見落とされた吹き出しを囲んでください。その吹き出しだけを読み取って翻訳します。",
    selectHint: "領域をクリックすると編集できます。⇧を押しながら複数選ぶと結合できます。",
    showOriginal: "原文を表示",
    zoomOut: "縮小",
    fit: "画面に合わせる",
    zoomIn: "拡大",
    regions: (n: number) => `領域 ${n}個`,
    deselect: "選択を解除",
    deselectEsc: "選択を解除 (Esc)",
    mergeHint: "1つの吹き出しが複数の領域に分かれている場合は、1つに結合してください。原文をつなげて、結合した領域だけを再翻訳します。",
    merge: "1つに結合",
    noTranslation: "(訳文なし)",
    drawnRegion: "描き加えた領域",
    region: "領域",
    reviewedHint: "要確認の表示を外します",
    reviewed: "確認済み",
    translation: "訳文",
    lineBreakHint: "· 改行はそのまま反映されます",
    translationPlaceholder: "訳文を直接入力できます",
    apply: "適用",
    revert: "元に戻す",
    retranslateHint: "この領域だけを画像と一緒に再翻訳します",
    retranslate: "再翻訳",
    source: "原文",
    unread: "(読み取れず)",
    treatment: "処理方法",
    autoTreatment: "自動に戻す",
    speaker: "話者",
    speakerHint: "· 変えるとこのセリフを再翻訳します",
    unknown: "不明",
    text: "文字",
    textHint: "· ボックスは画像上でドラッグして移動し、角をドラッグしてサイズを変えます",
    size: "サイズ",
    font: "フォント",
    fontRegular: "標準",
    fontBold: "太字",
    overflow: "吹き出しに収まりません。文字を小さくするか、ボックスを広げてみてください。",
    resetLayout: "配置を元に戻す",
    deleteNote: "領域を削除すると、その部分は元画像に戻ります。",
    delete: "削除",
    cancel: "キャンセル",
    deleteRegion: "領域を削除",
  },
});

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
    // 그리기·붓·지우기처럼 영역 창 밖에서 고친 것도 거절되면 까닭을 보인다 (너무 작은 상자 등)
    onError: (e) => notify(errText(e), "err"),
  });
}
export type Edit = ReturnType<typeof useEdit>;

/** 서버(editing._clean_text)와 같은 정리: 줄마다 공백을 하나로, 빈 줄은 뺀다 */
export function cleanText(text: string): string {
  return text
    .replace(/\r\n/g, "\n")
    .split("\n")
    .map((ln) => ln.split(/\s+/).filter(Boolean).join(" "))
    .filter(Boolean)
    .join("\n");
}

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
  const m = useT(M);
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
  // 확대·축소를 바꿀 때만 그림 크기가 부드럽게 바뀐다 (창 크기를 바꾸는 동안에는 바로 따라간다)
  // (크기가 바뀌는 그 렌더에 이미 움직임이 걸려 있어야 해서, 바뀐 시각을 렌더 중에 적어 둔다)
  const lastZoom = useRef(zoom);
  const zoomAt = useRef(0);
  if (lastZoom.current !== zoom) {
    lastZoom.current = zoom;
    zoomAt.current = performance.now();
  }
  const zooming = performance.now() - zoomAt.current < 400;
  const [, settle] = useState(0);
  useEffect(() => {
    if (!zooming) return;
    const t = setTimeout(() => settle((n) => n + 1), 420);
    return () => clearTimeout(t);
  }, [zoom, zooming]);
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
      <div
        className={`edit-scroll tool-${tool}`}
        ref={stage}
        // 페이지 밖 빈 곳을 누르면 고른 것을 푼다 (페이지 안 빈 곳은 onDown이 푼다). 스크롤 막대를 끄는 것은 빼고
        onPointerDown={(e) => {
          const el = e.currentTarget;
          const onBar = e.nativeEvent.offsetX >= el.clientWidth || e.nativeEvent.offsetY >= el.clientHeight;
          if (e.target === el && e.button === 0 && tool === "select" && !onBar) setSelected([]);
        }}
      >
        {fit && (
          <div className={`framed edit-frame${zooming ? " zooming" : ""}`} style={{ width: frameW, height: fit.h * zoom }}>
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
          {edit.isPending ? m.saving : m.redrawing}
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
  const m = useT(M);
  const zi = ZOOMS.indexOf(zoom);
  const tools = TOOLS.map((t) => ({ ...t, label: m.tools[t.value] }));
  const brushModes = BRUSH_MODES.map((v) => ({ value: v, label: m.brushModes[v], icon: BRUSH_ICON[v] }));
  return (
    <div className="glass edit-tools">
      <Segmented value={tool} options={tools} onChange={setTool} />
      {tool === "brush" && (
        <div className="row gap-sm">
          <Segmented value={brushMode} options={brushModes} onChange={setBrushMode} />
          <label className="brush-size" title={m.brushSize}>
            <input type="range" min={6} max={80} value={brushSize} onChange={(e) => setBrushSize(Number(e.target.value))} />
            <span>{brushSize}</span>
          </label>
          {hasBrush && (
            <Button size="sm" kind="plain" icon="trash" onClick={onClearBrush} title={m.clearBrushHint}>
              {m.clearBrush}
            </Button>
          )}
        </div>
      )}
      {tool === "add" && <span className="muted small edit-hint" title={m.addHint}>{m.addHint}</span>}
      {tool === "select" && <span className="muted small edit-hint" title={m.selectHint}>{m.selectHint}</span>}
      <div className="row gap-sm edit-tools-end">
        <Button
          size="sm"
          icon="eye"
          kind={showOriginal ? "primary" : "glass"}
          onClick={() => setShowOriginal(!showOriginal)}
          title={m.showOriginal}
        />
        <Button size="sm" icon="zoomOut" onClick={() => setZoom(ZOOMS[Math.max(0, zi - 1)])} disabled={zi <= 0} title={m.zoomOut} />
        <button type="button" className="zoom-label" onClick={() => setZoom(1)} title={m.fit}>
          {Math.round(zoom * 100)}%
        </button>
        <Button
          size="sm"
          icon="zoomIn"
          onClick={() => setZoom(ZOOMS[Math.min(ZOOMS.length - 1, zi + 1)])}
          disabled={zi >= ZOOMS.length - 1}
          title={m.zoomIn}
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
  names,
  edit,
}: {
  detail: PageDetail;
  selected: number[];
  setSelected: (s: number[]) => void;
  characters: Character[];
  names: Map<string, string>; // 인물 id → 화면 언어로 고른 이름
  edit: Edit;
}) {
  const m = useT(M);
  const regions = detail.regions.filter((r) => selected.includes(r.id));
  if (regions.length > 1) {
    return (
      <aside className="glass review inspector">
        <div className="insp-head">
          <span className="insp-title">{m.regions(regions.length)}</span>
          <Button size="sm" kind="plain" icon="close" onClick={() => setSelected([])} title={m.deselect} />
        </div>
        <p className="muted small pad">{m.mergeHint}</p>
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
            {m.merge}
          </Button>
        </div>
        {regions.map((r) => (
          <div key={r.id} className="review-item">
            <div className="row gap-sm baseline">
              <span className="tagnum">{r.id}</span>
              <span className="review-tr">{phrase(r.translation) || <span className="muted">{m.noTranslation}</span>}</span>
            </div>
            <div className="review-src">{phrase(r.source_text || r.ocr_text)}</div>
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
      names={names}
      edit={edit}
      onClose={() => setSelected([])}
    />
  );
}

function RegionForm({
  r,
  detail,
  characters,
  names,
  edit,
  onClose,
}: {
  r: Region;
  detail: PageDetail;
  characters: Character[];
  names: Map<string, string>;
  edit: Edit;
  onClose: () => void;
}) {
  const m = useT(M);
  const [text, setText] = useState(r.translation);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [size, setSize] = useState<number>(r.edit.size ?? r.font_size);
  // 뒤에서 번역이 바뀌면(설정집 반영 등) 따라가되, 쓰고 있던 글은 덮지 않는다
  const base = useRef(r.translation);
  useEffect(() => {
    const was = base.current;
    base.current = r.translation;
    // 저장하면 서버가 공백을 정리한다: 정리한 모양이 같으면 고치지 않은 글로 본다
    setText((t) => (t === was || cleanText(t) === r.translation ? r.translation : t));
  }, [r.translation]);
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
    const list = characters.map((c) => ({ id: c.id, name: names.get(c.id) || c.id }));
    for (const id of [r.speaker, r.addressee]) if (id && !list.some((c) => c.id === id)) list.push({ id, name: id });
    return list;
  }, [characters, names, r.speaker, r.addressee]);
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
          {r.origin === "user" ? m.drawnRegion : KIND_LABEL[r.kind] || m.region}
          {r.treatment === "keep" && <span className="muted"> · {TREATMENT_LABEL.keep}</span>}
        </span>
        <Button size="sm" kind="plain" icon="close" onClick={onClose} title={m.deselectEsc} />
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
          <Button size="sm" icon="check" onClick={() => patch({ reviewed: true })} disabled={edit.isPending} title={m.reviewedHint}>
            {m.reviewed}
          </Button>
        </div>
      )}

      <section className="insp-sec">
        <label className="insp-label" htmlFor="tr">
          {m.translation} <span className="muted">{m.lineBreakHint}</span>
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
          placeholder={busy ? "" : m.translationPlaceholder}
        />
        <div className="row gap-sm">
          <Button size="sm" kind="primary" onClick={() => patch({ translation: text })} disabled={!textChanged || edit.isPending}>
            {m.apply}
          </Button>
          {textChanged && (
            <Button size="sm" kind="plain" onClick={() => setText(r.translation)}>
              {m.revert}
            </Button>
          )}
          <span className="grow" />
          <Button
            size="sm"
            icon="retry"
            onClick={() => patch({ retranslate: true })}
            disabled={busy || edit.isPending}
            title={m.retranslateHint}
          >
            {m.retranslate}
          </Button>
        </div>
        <div className="insp-src">
          <span className="muted small">{m.source}</span> {phrase(r.source_text || r.ocr_text) || <span className="muted">{m.unread}</span>}
        </div>
        {r.memo && <div className="review-memo">{phrase(r.memo)}</div>}
      </section>

      <section className="insp-sec">
        <div className="insp-label">{m.treatment}</div>
        <Segmented value={shownTreatment as string} options={treatments} onChange={(v) => patch({ treatment: v })} />
        {r.edit.treatment && (
          <button type="button" className="link small" onClick={() => patch({ treatment: "" })}>
            {m.autoTreatment}
          </button>
        )}
      </section>

      <section className="insp-sec">
        <div className="insp-label">
          {m.speaker} <span className="muted">{m.speakerHint}</span>
        </div>
        <div className="row gap-sm">
          <select className="field" value={r.speaker} onChange={(e) => patch({ speaker: e.target.value })} disabled={busy}>
            <option value="">{m.unknown}</option>
            {people.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
          <span className="muted">→</span>
          <select className="field" value={r.addressee} onChange={(e) => patch({ addressee: e.target.value })} disabled={busy}>
            <option value="">{m.unknown}</option>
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
            {m.text} <span className="muted">{m.textHint}</span>
          </div>
          <div className="row gap-sm">
            <span className="insp-key">{m.size}</span>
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
            <span className="insp-key">{m.font}</span>
            <Segmented
              value={r.edit.role ?? (r.tone === "shout" ? "shout" : "dialogue")}
              options={[
                { value: "dialogue", label: m.fontRegular },
                { value: "shout", label: m.fontBold },
              ]}
              onChange={(v) => patch({ role: v })}
            />
          </div>
          {r.overflow && <div className="small warn-text">{m.overflow}</div>}
          {custom && (
            <Button size="sm" kind="plain" icon="undo" onClick={() => patch({ reset_layout: true })}>
              {m.resetLayout}
            </Button>
          )}
        </section>
      )}

      <section className="insp-sec">
        {confirmDelete ? (
          <div className="row gap-sm">
            <span className="small">{m.deleteNote}</span>
            <Button
              size="sm"
              kind="danger"
              onClick={() => {
                edit.mutate({ path: `/regions/${r.id}`, method: "DELETE" });
                onClose();
              }}
            >
              {m.delete}
            </Button>
            <Button size="sm" kind="plain" onClick={() => setConfirmDelete(false)}>
              {m.cancel}
            </Button>
          </div>
        ) : (
          <Button size="sm" kind="plain" icon="trash" onClick={() => setConfirmDelete(true)}>
            {m.deleteRegion}
          </Button>
        )}
      </section>
    </aside>
  );
}
