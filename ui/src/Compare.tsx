// 조합 비교 (M7, product-decisions "AI 연결"): 샘플 2~3쪽을 최대 4개 조합으로 번역해 결과, 걸린 시간, 상대 사용량,
// 묶음 전체 예상치를 나란히 본다. 조합마다 임시 저장소에서 하므로 서재와 설정집에 섞이지 않는다.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Fragment, useState } from "react";
import {
  api,
  comboLabel,
  compareImageUrl,
  EFFORT_LABEL,
  MODEL_LABEL,
  useCompare,
  type Combo,
  type CompareState,
  type Lang,
  type PresetInfo,
} from "./api";
import { Button, Sheet } from "./components";

export type Choice = { preset: string; custom: Combo | null };
const MAX = 4;

export function ComboPicker({ value, onChange }: { value: Combo; onChange: (c: Combo) => void }) {
  const field = (k: keyof Combo, label: string) => {
    const [m, e] = value[k].split(":");
    return (
      <label className="combo-field">
        <span className="small muted">{label}</span>
        <select className="field" value={m} onChange={(ev) => onChange({ ...value, [k]: `${ev.target.value}:${e}` })}>
          {Object.entries(MODEL_LABEL).map(([id, l]) => (
            <option key={id} value={id}>
              {l}
            </option>
          ))}
        </select>
        <select className="field" value={e} onChange={(ev) => onChange({ ...value, [k]: `${m}:${ev.target.value}` })}>
          {Object.entries(EFFORT_LABEL).map(([id, l]) => (
            <option key={id} value={id}>
              노력치 {l}
            </option>
          ))}
        </select>
      </label>
    );
  };
  return (
    <div className="combo-picker">
      {field("analysis", "작품 분석")}
      {field("translation", "번역")}
    </div>
  );
}

const minutes = (s: number) => (s < 90 ? `${Math.round(s)}초` : `${Math.round(s / 60)}분`);
const STAGE: Record<string, string> = {
  detect: "글자 찾기",
  analyze: "작품 분석",
  translate: "번역",
  render: "지우기·식자",
  export: "내보내기",
};

function Results({ cmp, presets, onPick }: { cmp: CompareState; presets: PresetInfo[]; onPick: (c: Choice) => void }) {
  const nameOf = (c: Combo) => presets.find((p) => p.analysis === c.analysis && p.translation === c.translation)?.label;
  const stamp = `${cmp.source}:${cmp.combos.map((c) => c.state).join(",")}`;
  return (
    <div className="compare-grid" style={{ gridTemplateColumns: `repeat(${cmp.combos.length + 1}, minmax(180px, 1fr))` }}>
      <div className="compare-head">
        <b>원문</b>
        <div className="small muted">
          샘플 {cmp.sample.length}쪽 · 묶음 전체 {cmp.total_pages}쪽
        </div>
      </div>
      {cmp.combos.map((c, k) => (
        <div key={k} className="compare-head">
          <b>{nameOf(c) ?? "직접 고른 조합"}</b>
          <div className="small muted">
            분석 {comboLabel(c.analysis)} · 번역 {comboLabel(c.translation)}
          </div>
          {c.state === "done" ? (
            <div className="compare-stats small">
              <span>
                {minutes(c.wall_s)} · 호출 {c.calls}회 · 사용량 {c.relative ? `${c.relative}×` : "—"}
              </span>
              {c.estimate && (
                <span className="muted">
                  전체 예상: 호출 약 {c.estimate.calls}회 · 약 {minutes(c.estimate.wall_s)} · API 환산 약 ${c.estimate.cost_usd}
                </span>
              )}
              <Button
                size="sm"
                kind="primary"
                onClick={() => {
                  const p = presets.find((x) => x.analysis === c.analysis && x.translation === c.translation);
                  onPick(p ? { preset: p.id, custom: null } : { preset: "", custom: { analysis: c.analysis, translation: c.translation } });
                }}
              >
                이 조합으로
              </Button>
            </div>
          ) : c.state === "failed" ? (
            <div className="err small">실패: {c.error}</div>
          ) : (
            <div className="row gap-sm small muted">
              {c.state === "running" && <span className="spinner" />}
              {c.state === "running" ? (STAGE[cmp.progress.stage ?? ""] ?? "진행 중") : "차례를 기다리는 중"}
            </div>
          )}
        </div>
      ))}
      {cmp.sample.map((_, page) => (
        <Fragment key={page}>
          <div className="compare-cell">
            <img src={compareImageUrl(-1, page, 700, cmp.source)} alt="" loading="lazy" />
          </div>
          {cmp.combos.map((c, k) => (
            <div key={`${k}-${page}`} className="compare-cell">
              {c.state === "done" ? (
                <img src={compareImageUrl(k, page, 700, stamp)} alt="" loading="lazy" />
              ) : (
                <div className="compare-empty muted small">{c.state === "failed" ? "—" : "번역 중"}</div>
              )}
            </div>
          ))}
        </Fragment>
      ))}
    </div>
  );
}

export function CompareSheet({
  bundle,
  target,
  presets,
  initial,
  onPick,
  onClose,
}: {
  bundle: { source: string; name: string; format: string; source_lang: Lang };
  target: Lang;
  presets: PresetInfo[];
  initial: Choice;
  onPick: (c: Choice) => void;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const { data: cmp } = useCompare();
  const [picked, setPicked] = useState<string[]>(presets.map((p) => p.id));
  const isPreset = (c: Combo) => presets.some((p) => p.analysis === c.analysis && p.translation === c.translation);
  // 직접 고른 조합이 프리셋과 같으면 처음엔 끈다 (같은 조합을 두 번 돌리지 않게)
  const [useCustom, setUseCustom] = useState(!!initial.custom && !isPreset(initial.custom));
  const [custom, setCustom] = useState<Combo>(
    initial.custom && !isPreset(initial.custom) ? initial.custom : { analysis: "opus:high", translation: "sonnet:low" },
  );
  const chosen = presets.filter((p) => picked.includes(p.id)).map((p) => ({ analysis: p.analysis, translation: p.translation }));
  const dup = useCustom && chosen.some((c) => c.analysis === custom.analysis && c.translation === custom.translation);
  const combos: Combo[] = [...chosen, ...(useCustom && !dup ? [custom] : [])];
  const [fresh, setFresh] = useState(false); // "다른 조합으로 다시": 지난 결과를 숨기고 고르기부터
  const start = useMutation({
    mutationFn: () =>
      api<CompareState>("/compare", {
        json: { source: bundle.source, format: bundle.format, source_lang: bundle.source_lang, target, combos },
      }),
    onSuccess: (d) => {
      setFresh(false);
      qc.setQueryData(["compare"], d);
    },
  });
  const cancel = useMutation({
    mutationFn: () => api<CompareState>("/compare", { method: "DELETE" }),
    onSuccess: (d) => qc.setQueryData(["compare"], d),
  });
  const mine = !fresh && cmp && cmp.source === bundle.source && cmp.state !== "cancelled" ? cmp : null;
  const running = mine && (mine.state === "preparing" || mine.state === "running");

  return (
    <Sheet onClose={onClose} size="xl">
      <header className="sheet-head">
        <div>
          <h2>모델 조합 비교</h2>
          <div className="muted small">
            {bundle.name}에서 글자가 많은 샘플 몇 쪽을 골라 조합마다 번역해요. 결과와 사용량을 보고 고르세요.
          </div>
        </div>
        <Button kind="plain" icon="close" onClick={onClose} title="닫기" />
      </header>
      <div className="sheet-body">
        {!mine ? (
          <div className="setup-col">
            {presets.map((p) => (
              <label key={p.id} className="check-line">
                <input
                  type="checkbox"
                  checked={picked.includes(p.id)}
                  onChange={(e) => setPicked(e.target.checked ? [...picked, p.id] : picked.filter((x) => x !== p.id))}
                />
                <span>
                  <b>{p.label}</b>{" "}
                  <span className="muted small">
                    분석 {comboLabel(p.analysis)} · 번역 {comboLabel(p.translation)}
                  </span>
                </span>
              </label>
            ))}
            <label className="check-line">
              <input type="checkbox" checked={useCustom} onChange={(e) => setUseCustom(e.target.checked)} />
              <span>
                <b>직접 고르기</b>
              </span>
            </label>
            {useCustom && <ComboPicker value={custom} onChange={setCustom} />}
            {dup && <div className="small warn-text">직접 고른 조합이 위의 프리셋과 같아서 한 번만 돌려요.</div>}
            <div className="small muted">
              조합마다 작품 분석 1회와 샘플 쪽마다 번역 1회를 해요 (조합 {combos.length}개 · 호출 약 {combos.length * 4}회). 구독이면 사용
              한도에서, API 키면 키에서 차감돼요.
            </div>
            {start.error && <div className="err small">{String((start.error as Error).message).replace(/^\d+ /, "")}</div>}
          </div>
        ) : mine.state === "preparing" ? (
          <div className="setup-wait">
            <span className="spinner" /> 샘플 쪽을 고르는 중…
          </div>
        ) : (
          <>
            {mine.state === "failed" && <div className="err small">{mine.error || "비교하지 못했어요"}</div>}
            <Results cmp={mine} presets={presets} onPick={onPick} />
          </>
        )}
      </div>
      <footer className="sheet-foot end">
        {running ? (
          <Button onClick={() => cancel.mutate()}>비교 멈추기</Button>
        ) : mine ? (
          <Button onClick={() => setFresh(true)}>다른 조합으로 다시</Button>
        ) : (
          <Button kind="primary" onClick={() => start.mutate()} disabled={!combos.length || combos.length > MAX || start.isPending}>
            {combos.length > MAX ? `조합은 ${MAX}개까지` : `조합 ${combos.length}개 비교 시작`}
          </Button>
        )}
      </footer>
    </Sheet>
  );
}
