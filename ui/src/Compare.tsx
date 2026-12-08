// 조합 비교 (M7, product-decisions "AI 연결"): 샘플 2~3쪽을 최대 4개 조합으로 번역해 결과, 걸린 시간, 상대 사용량,
// 묶음 전체 예상치를 나란히 본다. 조합마다 임시 저장소에서 하므로 서재와 설정집에 섞이지 않는다.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Fragment, useState } from "react";
import {
  api,
  comboLabel,
  compareImageUrl,
  defaultCombo,
  EFFORT_LABEL,
  MODEL_LABEL,
  modelFullLabel,
  presetModels,
  useCompare,
  useConnect,
  type Combo,
  type CompareState,
  type Lang,
  type PresetInfo,
} from "./api";
import { Button, Sheet } from "./components";
import { live, msgs, tr, useT } from "./i18n";

const plural = (n: number, one: string, many: string) => (n === 1 ? one : many);

const M = msgs({
  ko: {
    effort: (l: string) => `노력치 ${l}`,
    analysis: "작품 분석",
    translation: "번역",
    seconds: (n: number) => `${n}초`,
    minutes: (n: number) => `${n}분`,
    source: "원문",
    sampleLine: (sample: number, total: number) => `샘플 ${sample}쪽 · 묶음 전체 ${total}쪽`,
    customCombo: "직접 고른 조합",
    comboLine: (analysis: string, translation: string) => `분석 ${analysis} · 번역 ${translation}`,
    stats: (time: string, calls: number, usage: string) => `${time} · 호출 ${calls}회 · 사용량 ${usage}`,
    estimate: (calls: number, time: string, usd: number) => `전체 예상: 호출 약 ${calls}회 · 약 ${time} · API 환산 약 $${usd}`,
    useThis: "이 조합으로",
    failed: (e: string) => `실패: ${e}`,
    running: "진행 중",
    queued: "차례를 기다리는 중",
    translating: "번역 중",
    title: "모델 조합 비교",
    intro: (name: string) => `${name}에서 글자가 많은 샘플 몇 쪽을 골라 조합마다 번역해요. 결과와 사용량을 보고 고르세요.`,
    close: "닫기",
    custom: "직접 고르기",
    dup: "직접 고른 조합이 위의 프리셋과 같아서 한 번만 돌려요.",
    callsNote: (n: number, calls: number) =>
      `조합마다 작품 분석 1회와 샘플 쪽마다 번역 1회를 해요 (조합 ${n}개 · 호출 약 ${calls}회). 구독이면 사용 한도에서, API 키면 키에서 차감돼요.`,
    picking: "샘플 쪽을 고르는 중…",
    compareFailed: "비교하지 못했어요",
    stop: "비교 멈추기",
    again: "다른 조합으로 다시",
    tooMany: (max: number) => `조합은 ${max}개까지`,
    start: (n: number) => `조합 ${n}개 비교 시작`,
  },
  en: {
    effort: (l: string) => `${l} effort`,
    analysis: "Work analysis",
    translation: "Translation",
    seconds: (n: number) => `${n}s`,
    minutes: (n: number) => `${n} min`,
    source: "Source",
    sampleLine: (sample: number, total: number) =>
      `${sample}-page sample · ${total} ${plural(total, "page", "pages")} in the whole file`,
    customCombo: "Custom profile",
    comboLine: (analysis: string, translation: string) => `Analysis ${analysis} · Translation ${translation}`,
    stats: (time: string, calls: number, usage: string) => `${time} · ${calls} ${plural(calls, "call", "calls")} · usage ${usage}`,
    estimate: (calls: number, time: string, usd: number) =>
      `Estimate for the whole file: about ${calls} calls · about ${time} · API-equivalent about $${usd}`,
    useThis: "Use this profile",
    failed: (e: string) => `Failed: ${e}`,
    running: "In progress",
    queued: "Waiting for its turn",
    translating: "Translating",
    title: "Compare model profiles",
    intro: (name: string) =>
      `Picks a few text-heavy sample pages from ${name} and translates them with each profile. Compare the results and usage, then choose.`,
    close: "Close",
    custom: "Custom",
    dup: "Your custom profile is the same as a preset above, so it runs only once.",
    callsNote: (n: number, calls: number) =>
      `Each profile runs one work analysis plus one translation per sample page (${n} ${plural(n, "profile", "profiles")} · about ${calls} calls). This comes out of your subscription's usage limit, or is billed to your API key.`,
    picking: "Choosing sample pages…",
    compareFailed: "Couldn't run the comparison",
    stop: "Stop comparing",
    again: "Try other profiles",
    tooMany: (max: number) => `Up to ${max} profiles`,
    start: (n: number) => `Compare ${n} ${plural(n, "profile", "profiles")}`,
  },
  ja: {
    effort: (l: string) => `エフォート ${l}`,
    analysis: "作品分析",
    translation: "翻訳",
    seconds: (n: number) => `${n}秒`,
    minutes: (n: number) => `${n}分`,
    source: "原文",
    sampleLine: (sample: number, total: number) => `サンプル ${sample}ページ · ファイル全体 ${total}ページ`,
    customCombo: "カスタムの組み合わせ",
    comboLine: (analysis: string, translation: string) => `分析 ${analysis} · 翻訳 ${translation}`,
    stats: (time: string, calls: number, usage: string) => `${time} · 呼び出し ${calls}回 · 使用量 ${usage}`,
    estimate: (calls: number, time: string, usd: number) => `全体の見込み: 呼び出し 約${calls}回 · 約${time} · API換算 約$${usd}`,
    useThis: "この組み合わせにする",
    failed: (e: string) => `失敗: ${e}`,
    running: "処理中",
    queued: "順番待ち",
    translating: "翻訳中",
    title: "モデルの組み合わせ比較",
    intro: (name: string) =>
      `${name}から文字の多いサンプルページをいくつか選び、組み合わせごとに翻訳します。結果と使用量を見て選んでください。`,
    close: "閉じる",
    custom: "カスタム",
    dup: "カスタムの組み合わせが上のプリセットと同じなので、1回だけ実行します。",
    callsNote: (n: number, calls: number) =>
      `組み合わせごとに作品分析を1回、サンプルページごとに翻訳を1回行います(組み合わせ ${n}個 · 呼び出し 約${calls}回)。サブスクリプションなら使用上限から、APIキーならキーから差し引かれます。`,
    picking: "サンプルページを選んでいます…",
    compareFailed: "比較できませんでした",
    stop: "比較を停止",
    again: "別の組み合わせで再比較",
    tooMany: (max: number) => `組み合わせは${max}個まで`,
    start: (n: number) => `${n}個の組み合わせを比較`,
  },
});

export type Choice = { preset: string; custom: Combo | null };
const MAX = 4;

export function ComboPicker({ value, onChange }: { value: Combo; onChange: (c: Combo) => void }) {
  const t = useT(M);
  const { data: conn } = useConnect();
  // 연결된 회사의 모델만 (Claude만 연결이 기본). 작품 분석과 번역에 다른 회사를 섞어도 된다
  // 연결된 회사의 모델. 아무것도 연결되지 않았으면 Claude 것 (가져오기와 같이)
  const gptOnly = !!conn && !conn.claude_ready && conn.openai.ready;
  const ids = [...(gptOnly ? [] : Object.keys(MODEL_LABEL)), ...(conn?.openai.ready ? presetModels(conn.gpt_presets) : [])];
  const field = (k: keyof Combo, label: string) => {
    const [m, e] = value[k].split(":");
    return (
      <label className="combo-field">
        <span className="small muted">{label}</span>
        <select className="field" value={m} onChange={(ev) => onChange({ ...value, [k]: `${ev.target.value}:${e}` })}>
          {(ids.includes(m) ? ids : [m, ...ids]).map((id) => (
            <option key={id} value={id}>
              {modelFullLabel(id)}
            </option>
          ))}
        </select>
        <select className="field" value={e} onChange={(ev) => onChange({ ...value, [k]: `${m}:${ev.target.value}` })}>
          {Object.entries(EFFORT_LABEL).map(([id, l]) => (
            <option key={id} value={id}>
              {t.effort(l)}
            </option>
          ))}
        </select>
      </label>
    );
  };
  return (
    <div className="combo-picker">
      {field("analysis", t.analysis)}
      {field("translation", t.translation)}
    </div>
  );
}

const minutes = (s: number) => (s < 90 ? tr(M).seconds(Math.round(s)) : tr(M).minutes(Math.round(s / 60)));
const STAGE = live<Record<string, string>>({
  ko: {
    detect: "글자 찾기",
    analyze: "작품 분석",
    translate: "번역",
    render: "지우기·식자",
    export: "내보내기",
  },
  en: {
    detect: "Finding text",
    analyze: "Analyzing the work",
    translate: "Translating",
    render: "Erasing and typesetting",
    export: "Exporting",
  },
  ja: {
    detect: "文字の検出",
    analyze: "作品分析",
    translate: "翻訳",
    render: "消去・写植",
    export: "書き出し",
  },
});

function Results({ cmp, presets, onPick }: { cmp: CompareState; presets: PresetInfo[]; onPick: (c: Choice) => void }) {
  const m = useT(M);
  const nameOf = (c: Combo) => presets.find((p) => p.analysis === c.analysis && p.translation === c.translation)?.label;
  const stamp = `${cmp.source}:${cmp.combos.map((c) => c.state).join(",")}`;
  return (
    <div className="compare-grid" style={{ gridTemplateColumns: `repeat(${cmp.combos.length + 1}, minmax(180px, 1fr))` }}>
      <div className="compare-head">
        <b>{m.source}</b>
        <div className="small muted">{m.sampleLine(cmp.sample.length, cmp.total_pages)}</div>
      </div>
      {cmp.combos.map((c, k) => (
        <div key={k} className="compare-head">
          <b>{nameOf(c) ?? m.customCombo}</b>
          <div className="small muted">{m.comboLine(comboLabel(c.analysis), comboLabel(c.translation))}</div>
          {c.state === "done" ? (
            <div className="compare-stats small">
              <span>{m.stats(minutes(c.wall_s), c.calls, c.relative ? `${c.relative}×` : "—")}</span>
              {c.estimate && (
                <span className="muted">{m.estimate(c.estimate.calls, minutes(c.estimate.wall_s), c.estimate.cost_usd)}</span>
              )}
              <Button
                size="sm"
                kind="primary"
                onClick={() => {
                  const p = presets.find((x) => x.analysis === c.analysis && x.translation === c.translation);
                  onPick(p ? { preset: p.id, custom: null } : { preset: "", custom: { analysis: c.analysis, translation: c.translation } });
                }}
              >
                {m.useThis}
              </Button>
            </div>
          ) : c.state === "failed" ? (
            <div className="err small">{m.failed(c.error)}</div>
          ) : (
            <div className="row gap-sm small muted">
              {c.state === "running" && <span className="spinner" />}
              {c.state === "running" ? (STAGE[cmp.progress.stage ?? ""] ?? m.running) : m.queued}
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
                <div className="compare-empty muted small">{c.state === "failed" ? "—" : m.translating}</div>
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
  const m = useT(M);
  const qc = useQueryClient();
  const { data: cmp } = useCompare();
  const { data: conn } = useConnect();
  // 처음에는 프리셋 셋까지 (두 회사가 다 연결돼 프리셋이 여섯이어도 한 번에 최대 4개 조합)
  const [picked, setPicked] = useState<string[]>(presets.slice(0, 3).map((p) => p.id));
  const isPreset = (c: Combo) => presets.some((p) => p.analysis === c.analysis && p.translation === c.translation);
  // 직접 고른 조합이 프리셋과 같으면 처음엔 끈다 (같은 조합을 두 번 돌리지 않게)
  const [useCustom, setUseCustom] = useState(!!initial.custom && !isPreset(initial.custom));
  const [custom, setCustom] = useState<Combo>(
    initial.custom && !isPreset(initial.custom) ? initial.custom : defaultCombo(conn),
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
          <h2>{m.title}</h2>
          <div className="muted small">{m.intro(bundle.name)}</div>
        </div>
        <Button kind="plain" icon="close" onClick={onClose} title={m.close} />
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
                  <span className="muted small">{m.comboLine(comboLabel(p.analysis), comboLabel(p.translation))}</span>
                </span>
              </label>
            ))}
            <label className="check-line">
              <input type="checkbox" checked={useCustom} onChange={(e) => setUseCustom(e.target.checked)} />
              <span>
                <b>{m.custom}</b>
              </span>
            </label>
            {useCustom && <ComboPicker value={custom} onChange={setCustom} />}
            {dup && <div className="small warn-text">{m.dup}</div>}
            <div className="small muted">{m.callsNote(combos.length, combos.length * 4)}</div>
            {start.error && <div className="err small">{String((start.error as Error).message).replace(/^\d+ /, "")}</div>}
          </div>
        ) : mine.state === "preparing" ? (
          <div className="setup-wait">
            <span className="spinner" /> {m.picking}
          </div>
        ) : (
          <>
            {mine.state === "failed" && <div className="err small">{mine.error || m.compareFailed}</div>}
            <Results cmp={mine} presets={presets} onPick={onPick} />
          </>
        )}
      </div>
      <footer className="sheet-foot end">
        {running ? (
          <Button onClick={() => cancel.mutate()}>{m.stop}</Button>
        ) : mine ? (
          <Button onClick={() => setFresh(true)}>{m.again}</Button>
        ) : (
          <Button kind="primary" onClick={() => start.mutate()} disabled={!combos.length || combos.length > MAX || start.isPending}>
            {combos.length > MAX ? m.tooMany(MAX) : m.start(combos.length)}
          </Button>
        )}
      </footer>
    </Sheet>
  );
}
