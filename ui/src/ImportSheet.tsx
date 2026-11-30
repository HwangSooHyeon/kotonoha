import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, imageUrl, type ImportPlan, type PlannedBundle, type PlannedWork } from "./api";
import { Button, Icon, Segmented, Sheet } from "./components";
import { STATUS_LABEL } from "./format";

const PRESETS = [
  { value: "balanced", label: "균형 (권장)", help: "작품 분석은 Opus, 번역은 Sonnet. 화자 판단이 정확하고 사용량이 적당해요." },
  { value: "quality", label: "품질 우선", help: "작품 분석과 번역 모두 Opus. 사용량이 더 많아요." },
] as const;
type Preset = (typeof PRESETS)[number]["value"];

function BundleLine({ b, onChange }: { b: PlannedBundle; onChange: (b: PlannedBundle) => void }) {
  const unsupported = b.format !== "paged";
  return (
    <div className={`plan-bundle${b.include ? "" : " off"}`}>
      <label className="check">
        <input
          type="checkbox"
          checked={b.include}
          disabled={unsupported}
          onChange={(e) => onChange({ ...b, include: e.target.checked })}
        />
      </label>
      <div className="plan-thumb">
        <img src={imageUrl("/import/cover", 120) + `&source=${encodeURIComponent(b.source)}`} alt="" loading="lazy" />
      </div>
      <div className="plan-bundle-main">
        <div className="ellipsis" title={b.source}>
          {b.name}
        </div>
        <div className="row gap-sm small muted wrap">
          <span>{b.pages}쪽</span>
          {b.chapters > 0 && <span>· 화 {b.chapters}개</span>}
          <span className={`tag${unsupported ? " tag-warn" : ""}`}>{b.format === "paged" ? "페이지 만화" : "웹툰 · 곧 지원"}</span>
          {b.existing_status && <span className="tag">이미 서재에 · {STATUS_LABEL[b.existing_status]}</span>}
          {b.origin === "comicinfo" && <span className="tag">ComicInfo</span>}
        </div>
      </div>
      <label className="volume-field" title="권수 (같은 작품은 이 순서로 번역해요)">
        <input
          type="number"
          min={0}
          step={1}
          value={b.volume ?? ""}
          placeholder="–"
          onChange={(e) => onChange({ ...b, volume: e.target.value === "" ? null : Number(e.target.value) })}
        />
        <span>권</span>
      </label>
    </div>
  );
}

function WorkBlock({ w, onChange }: { w: PlannedWork; onChange: (w: PlannedWork) => void }) {
  const existing = w.work_id !== null;
  return (
    <div className="plan-work">
      <div className="plan-work-head">
        <select
          className="field"
          value={w.work_id ?? "new"}
          onChange={(e) => onChange({ ...w, work_id: e.target.value === "new" ? null : Number(e.target.value) })}
          title="넣을 작품"
        >
          <option value="new">새 작품</option>
          {w.candidates.map((c) => (
            <option key={c.id} value={c.id}>
              기존 작품: {c.title}
              {c.author ? ` (${c.author})` : ""}
            </option>
          ))}
        </select>
        {existing ? (
          <div className="plan-existing">
            <Icon name="check" size={16} /> 서재에 있는 작품에 이어서 넣어요.
          </div>
        ) : (
          <div className="row gap-sm grow">
            <input className="field grow" value={w.title} onChange={(e) => onChange({ ...w, title: e.target.value })} placeholder="작품 제목" />
            <input className="field author" value={w.author} onChange={(e) => onChange({ ...w, author: e.target.value })} placeholder="작가" />
          </div>
        )}
      </div>
      {w.bundles.map((b, i) => (
        <BundleLine
          key={b.source}
          b={b}
          onChange={(nb) => onChange({ ...w, bundles: w.bundles.map((x, j) => (j === i ? nb : x)) })}
        />
      ))}
    </div>
  );
}

export function ImportSheet({ paths, onClose, onDone }: { paths: string[]; onClose: () => void; onDone: (workIds: number[]) => void }) {
  const qc = useQueryClient();
  const planQ = useQuery({
    queryKey: ["plan", paths],
    queryFn: () => api<ImportPlan>("/import/plan", { json: { paths } }),
    gcTime: 0,
  });
  const [plan, setPlan] = useState<ImportPlan | null>(null);
  const [preset, setPreset] = useState<Preset>("balanced");
  const [pilot, setPilot] = useState(true);
  useEffect(() => {
    if (planQ.data) setPlan(planQ.data);
  }, [planQ.data]);

  const commit = useMutation({
    mutationFn: () => api<{ jobs: number[]; works: number[] }>("/import/commit", { json: { plan, preset, pilot } }),
    onSuccess: (r) => {
      qc.invalidateQueries();
      onDone(r.works);
    },
  });

  const count = plan?.works.reduce((n, w) => n + w.bundles.filter((b) => b.include).length, 0) ?? 0;
  const bundles = plan?.works.reduce((n, w) => n + w.bundles.length, 0) ?? 0;

  return (
    <Sheet onClose={onClose} wide>
      <header className="sheet-head">
        <div>
          <h2>가져오기</h2>
          {plan && (
            <div className="muted small">
              작품 {plan.works.length}개 · 묶음 {bundles}개 — 작품별로 묶고 권수 순서로 정리했어요. 틀린 것만 고치세요.
            </div>
          )}
        </div>
        <Button kind="plain" icon="close" onClick={onClose} title="닫기" />
      </header>

      <div className="sheet-body">
        {planQ.isLoading && <div className="loading" />}
        {planQ.error && <div className="err">가져올 수 없어요: {(planQ.error as Error).message}</div>}
        {plan?.works.map((w, i) => (
          <WorkBlock key={i} w={w} onChange={(nw) => setPlan({ ...plan, works: plan.works.map((x, j) => (j === i ? nw : x)) })} />
        ))}
        {plan && plan.skipped.length > 0 && (
          <details className="skipped">
            <summary className="muted small">건너뛴 항목 {plan.skipped.length}개</summary>
            {plan.skipped.map((s) => (
              <div key={s.path} className="small">
                <span className="ellipsis">{s.path}</span> — <span className="muted">{s.reason}</span>
              </div>
            ))}
          </details>
        )}
        {plan && plan.works.length === 0 && <div className="muted">가져올 만화가 없어요.</div>}
      </div>

      <footer className="sheet-foot">
        <div className="preset">
          <Segmented value={preset} options={PRESETS.map((p) => ({ value: p.value, label: p.label }))} onChange={setPreset} />
          <div className="muted small">{PRESETS.find((p) => p.value === preset)?.help}</div>
          <label className="check-line small">
            <input type="checkbox" checked={pilot} onChange={(e) => setPilot(e.target.checked)} />
            <span>새 이야기는 앞 10쪽만 먼저 번역하고 확인받기</span>
          </label>
        </div>
        <div className="row gap-sm">
          {commit.error && <span className="err small">{(commit.error as Error).message}</span>}
          <Button onClick={onClose}>취소</Button>
          <Button kind="primary" onClick={() => commit.mutate()} disabled={!count || commit.isPending}>
            {count ? `${count}권 번역 시작` : "번역할 묶음이 없어요"}
          </Button>
        </div>
      </footer>
    </Sheet>
  );
}

export function PathSheet({ onClose, onSubmit }: { onClose: () => void; onSubmit: (paths: string[]) => void }) {
  const [text, setText] = useState("");
  return (
    <Sheet onClose={onClose}>
      <header className="sheet-head">
        <div>
          <h2>경로 입력</h2>
          <div className="muted small">브라우저에서는 끌어다 놓은 파일의 경로를 알 수 없어요. 한 줄에 하나씩 붙여 넣으세요.</div>
        </div>
      </header>
      <div className="sheet-body">
        <textarea className="field" rows={5} value={text} onChange={(e) => setText(e.target.value)} placeholder="/Users/me/Downloads/작품 1권.zip" autoFocus />
      </div>
      <footer className="sheet-foot end">
        <Button onClick={onClose}>취소</Button>
        <Button
          kind="primary"
          onClick={() => onSubmit(text.split("\n").map((s) => s.trim()).filter(Boolean))}
          disabled={!text.trim()}
        >
          미리보기
        </Button>
      </footer>
    </Sheet>
  );
}
