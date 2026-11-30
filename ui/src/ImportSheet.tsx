import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, imageUrl, LANG_LABEL, useConnect, type ImportPlan, type Lang, type PlannedBundle, type PlannedWork } from "./api";
import { CompareSheet, ComboPicker, type Choice } from "./Compare";
import { Button, Icon, Segmented, Sheet } from "./components";
import { STATUS_LABEL } from "./format";

const SOURCES: Lang[] = ["ja", "ko"];
const TARGETS: Lang[] = ["ko", "en", "ja"];

function BundleLine({ b, onChange }: { b: PlannedBundle; onChange: (b: PlannedBundle) => void }) {
  return (
    <div className={`plan-bundle${b.include ? "" : " off"}`}>
      <label className="check">
        <input type="checkbox" checked={b.include} onChange={(e) => onChange({ ...b, include: e.target.checked })} />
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
          {b.existing_status && <span className="tag">이미 서재에 · {STATUS_LABEL[b.existing_status]}</span>}
          {b.origin === "comicinfo" && <span className="tag">ComicInfo</span>}
        </div>
      </div>
      <div className="plan-selects">
        <select
          className="field"
          value={b.format}
          onChange={(e) => onChange({ ...b, format: e.target.value as PlannedBundle["format"] })}
          title="형식 (웹툰은 화마다 조각을 이어 붙여 처리하고, 원래 조각으로 내보내요)"
        >
          <option value="paged">페이지 만화</option>
          <option value="webtoon">웹툰</option>
        </select>
        <select
          className="field"
          value={b.source_lang}
          onChange={(e) => onChange({ ...b, source_lang: e.target.value as Lang })}
          title="원문 언어"
        >
          {SOURCES.map((l) => (
            <option key={l} value={l}>
              {LANG_LABEL[l]} 원문
            </option>
          ))}
        </select>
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
            <input
              className="field grow"
              value={w.title}
              onChange={(e) => onChange({ ...w, title: e.target.value })}
              placeholder="작품 제목"
            />
            <input
              className="field author"
              value={w.author}
              onChange={(e) => onChange({ ...w, author: e.target.value })}
              placeholder="작가"
            />
          </div>
        )}
      </div>
      {w.bundles.map((b, i) => (
        <BundleLine key={b.source} b={b} onChange={(nb) => onChange({ ...w, bundles: w.bundles.map((x, j) => (j === i ? nb : x)) })} />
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
  const { data: conn } = useConnect();
  const presets = conn?.presets ?? [];
  const [choice, setChoice] = useState<Choice | null>(null); // null: 설정의 기본 조합
  const current: Choice = choice ?? { preset: conn?.custom ? "" : (conn?.preset ?? "balanced"), custom: conn?.custom ?? null };
  const [comparing, setComparing] = useState(false);
  const [pilot, setPilot] = useState(true);
  const [targets, setTargets] = useState<Lang[]>(["ko"]);
  const toggle = (l: Lang) => setTargets(targets.includes(l) ? targets.filter((x) => x !== l) : [...targets, l]);
  useEffect(() => {
    if (planQ.data) setPlan(planQ.data);
  }, [planQ.data]);

  const commit = useMutation({
    mutationFn: () =>
      api<{ jobs: number[]; works: number[] }>("/import/commit", {
        json: { plan, pilot, targets, ...(current.custom ? { models: current.custom } : { preset: current.preset }) },
      }),
    onSuccess: (r) => {
      qc.invalidateQueries();
      onDone(r.works);
    },
  });

  const included = plan?.works.flatMap((w) => w.bundles.filter((b) => b.include)) ?? [];
  const count = included.length;
  // 원문과 같은 번역 언어는 건너뛴다: 번역 작업 = 묶음 × (원문이 아닌 번역 언어)
  const jobs = included.reduce((n, b) => n + targets.filter((t) => t !== b.source_lang).length, 0);
  const many = included.some((b) => targets.filter((t) => t !== b.source_lang).length > 1);
  const skipped = targets.filter((t) => included.some((b) => b.source_lang === t));
  const bundles = plan?.works.reduce((n, w) => n + w.bundles.length, 0) ?? 0;

  return (
    <>
      <Sheet onClose={onClose} wide hidden={comparing}>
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
            <div className="row gap-sm wrap">
              <Segmented
                value={current.custom ? "custom" : current.preset}
                options={[
                  ...presets.map((p) => ({ value: p.id, label: p.id === conn?.recommended ? `${p.label} (추천)` : p.label })),
                  { value: "custom", label: "직접" },
                ]}
                onChange={(v) =>
                  setChoice(
                    v === "custom"
                      ? { preset: "", custom: current.custom ?? { analysis: "opus:high", translation: "sonnet:medium" } }
                      : { preset: v, custom: null },
                  )
                }
              />
              <Button
                size="sm"
                icon="split"
                onClick={() => setComparing(true)}
                disabled={!included.length}
                title="샘플 몇 쪽을 여러 조합으로 번역해 비교해요"
              >
                조합 비교
              </Button>
            </div>
            {current.custom ? (
              <ComboPicker value={current.custom} onChange={(c) => setChoice({ preset: "", custom: c })} />
            ) : (
              <div className="muted small">{presets.find((p) => p.id === current.preset)?.help}</div>
            )}
            {included.some((b) => b.existing_bundle_id === null) && plan?.works.some((w) => w.work_id === null) && (
              <div className="small muted">처음 번역하는 작품이면 조합 비교로 품질과 사용량을 먼저 확인해 보세요.</div>
            )}
            <div className="targets">
              <span className="small muted">번역 언어</span>
              {TARGETS.map((l) => (
                <button key={l} type="button" className={`target-chip${targets.includes(l) ? " on" : ""}`} onClick={() => toggle(l)}>
                  {LANG_LABEL[l]}
                </button>
              ))}
              {skipped.length > 0 && (
                <span className="small warn-text">{skipped.map((t) => LANG_LABEL[t]).join(", ")} 원문은 같은 언어로 번역하지 않아요</span>
              )}
              {many && <span className="small muted">작품 분석은 한 번만 해요</span>}
            </div>
            <label className="check-line small">
              <input type="checkbox" checked={pilot} onChange={(e) => setPilot(e.target.checked)} />
              <span>새 이야기는 앞부분만 먼저 번역하고 확인받기 (페이지 만화 10쪽, 웹툰 첫 화)</span>
            </label>
          </div>
          <div className="row gap-sm">
            {commit.error && <span className="err small">{(commit.error as Error).message}</span>}
            <Button onClick={onClose}>취소</Button>
            <Button kind="primary" onClick={() => commit.mutate()} disabled={!jobs || commit.isPending}>
              {!count
                ? "번역할 묶음이 없어요"
                : !jobs
                  ? "번역 언어를 고르세요"
                  : jobs > count
                    ? `${count}권 · ${jobs}개 번역 시작`
                    : `${count}권 번역 시작`}
            </Button>
          </div>
        </footer>
      </Sheet>
      {comparing && included[0] && (
        <CompareSheet
          bundle={{ source: included[0].source, name: included[0].name, format: included[0].format, source_lang: included[0].source_lang }}
          target={targets.find((t) => t !== included[0].source_lang) ?? "ko"}
          presets={presets}
          initial={current}
          onPick={(c) => {
            setChoice(c);
            setComparing(false);
          }}
          onClose={() => setComparing(false)}
        />
      )}
    </>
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
        <textarea
          className="field"
          rows={5}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="/Users/me/Downloads/작품 1권.zip"
          autoFocus
        />
      </div>
      <footer className="sheet-foot end">
        <Button onClick={onClose}>취소</Button>
        <Button
          kind="primary"
          onClick={() =>
            onSubmit(
              text
                .split("\n")
                .map((s) => s.trim())
                .filter(Boolean),
            )
          }
          disabled={!text.trim()}
        >
          미리보기
        </Button>
      </footer>
    </Sheet>
  );
}
