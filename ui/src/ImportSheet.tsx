import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import {
  api,
  defaultCombo,
  imageUrl,
  LANG_LABEL,
  usablePresets,
  useConnect,
  type ImportPlan,
  type Lang,
  type PlannedBundle,
  type PlannedWork,
  errText,
} from "./api";
import { CompareSheet, ComboPicker, type Choice } from "./Compare";
import { Button, Icon, Segmented, Sheet } from "./components";
import { STATUS_LABEL } from "./format";
import { msgs, useT } from "./i18n";
import { phrase } from "./phrase";

const SOURCES: Lang[] = ["ja", "ko"];
const TARGETS: Lang[] = ["ko", "en", "ja"];

const M = msgs({
  ko: {
    pages: (n: number) => `${n}쪽`,
    chapters: (n: number) => `화 ${n}개`,
    inLibrary: "이미 서재에",
    formatTitle: "형식 (웹툰은 화마다 조각을 이어 붙여 처리하고, 원래 조각으로 내보내요)",
    paged: "페이지 만화",
    webtoon: "웹툰",
    sourceLang: "원문 언어",
    source: (lang: string) => `${lang} 원문`,
    volumeTitle: "권수 (같은 작품은 이 순서로 번역해요)",
    volumeBefore: "",
    volumeAfter: "권",
    targetWork: "넣을 작품",
    newWork: "새 작품",
    existingWork: (title: string) => `기존 작품: ${title}`,
    keptWork: (title: string) => `보관한 설정집: ${title}`,
    addsToKept: "보관한 설정집으로 이어서 번역해요",
    addsToExisting: "서재에 있는 작품에 이어서 넣어요.",
    titlePlaceholder: "작품 제목",
    authorPlaceholder: "작가",
    heading: "가져오기",
    summary: (works: number, bundles: number) =>
      `작품 ${works}개 · 묶음 ${bundles}개 — 작품별로 묶고 권수 순서로 정리했어요. 틀린 것만 고치세요.`,
    close: "닫기",
    cantImport: (msg: string) => `가져올 수 없어요: ${msg}`,
    skipped: (n: number) => `건너뛴 항목 ${n}개`,
    nothing: "가져올 만화가 없어요.",
    recommended: (label: string) => `${label} (추천)`,
    custom: "직접",
    compareTitle: "샘플 몇 쪽을 여러 조합으로 번역해 비교해요",
    compare: "조합 비교",
    compareHint: "처음 번역하는 작품이면 조합 비교로 품질과 사용량을 먼저 확인해 보세요.",
    targetLang: "번역 언어",
    sameLang: (langs: string[]) => `${langs.join(", ")} 원문은 같은 언어로 번역하지 않아요`,
    analyzeOnce: "작품 분석은 한 번만 해요",
    pilot: "새 이야기는 앞부분만 먼저 번역하고 확인받기 (페이지 만화 10쪽, 웹툰 첫 화)",
    cancel: "취소",
    noBundles: "번역할 묶음이 없어요",
    pickTarget: "번역 언어를 고르세요",
    start: (count: number) => `${count}권 번역 시작`,
    startMany: (count: number, jobs: number) => `${count}권 · ${jobs}개 번역 시작`,
    pathTitle: "경로 입력",
    pathHint: "브라우저에서는 끌어다 놓은 파일의 경로를 알 수 없어요. 한 줄에 하나씩 붙여 넣으세요.",
    pathPlaceholder: "/Users/me/Downloads/작품 1권.zip",
    preview: "미리보기",
  },
  en: {
    pages: (n: number) => (n === 1 ? "1 page" : `${n} pages`),
    chapters: (n: number) => (n === 1 ? "1 chapter" : `${n} chapters`),
    inLibrary: "Already in library",
    formatTitle: "Format (webtoons are stitched together per chapter for processing, then exported as the original slices)",
    paged: "Paged comic",
    webtoon: "Webtoon",
    sourceLang: "Source language",
    source: (lang: string) => `${lang} source`,
    volumeTitle: "Volume number (volumes of the same work are translated in this order)",
    volumeBefore: "Vol.",
    volumeAfter: "",
    targetWork: "Add to work",
    newWork: "New work",
    existingWork: (title: string) => `Existing work: ${title}`,
    keptWork: (title: string) => `Kept series bible: ${title}`,
    addsToKept: "Translation continues with the kept series bible",
    addsToExisting: "Adds to the work already in your library.",
    titlePlaceholder: "Title",
    authorPlaceholder: "Author",
    heading: "Import",
    summary: (works: number, bundles: number) =>
      `${works === 1 ? "1 work" : `${works} works`} · ${bundles === 1 ? "1 file" : `${bundles} files`} — grouped by work and sorted by volume. Fix only what's wrong.`,
    close: "Close",
    cantImport: (msg: string) => `Couldn't import: ${msg}`,
    skipped: (n: number) => `${n} skipped`,
    nothing: "No comics to import.",
    recommended: (label: string) => `${label} (recommended)`,
    custom: "Custom",
    compareTitle: "Translate a few sample pages with several profiles and compare them",
    compare: "Compare profiles",
    compareHint: "If this is a new work, compare profiles first to check quality and usage.",
    targetLang: "Target language",
    sameLang: (langs: string[]) => `${langs.join(", ")} sources aren't translated into the same language`,
    analyzeOnce: "The work is analyzed only once",
    pilot: "Translate just the opening of a new story first and wait for review (10 pages of a paged comic, first chapter of a webtoon)",
    cancel: "Cancel",
    noBundles: "Nothing selected to translate",
    pickTarget: "Choose a target language",
    start: (count: number) => `Translate ${count === 1 ? "1 volume" : `${count} volumes`}`,
    startMany: (count: number, jobs: number) => `Translate ${count === 1 ? "1 volume" : `${count} volumes`} · ${jobs} jobs`,
    pathTitle: "Enter paths",
    pathHint: "In a browser, the paths of dropped files aren't available. Paste one path per line.",
    pathPlaceholder: "/Users/me/Downloads/My Comic Vol 1.zip",
    preview: "Preview",
  },
  ja: {
    pages: (n: number) => `${n}ページ`,
    chapters: (n: number) => `${n}話`,
    inLibrary: "ライブラリにあり",
    formatTitle: "形式(ウェブトゥーンは話ごとに分割画像をつなげて処理し、元の分割画像で書き出します)",
    paged: "ページ漫画",
    webtoon: "ウェブトゥーン",
    sourceLang: "原文の言語",
    source: (lang: string) => `${lang}原文`,
    volumeTitle: "巻数(同じ作品はこの順番で翻訳します)",
    volumeBefore: "",
    volumeAfter: "巻",
    targetWork: "追加先の作品",
    newWork: "新しい作品",
    existingWork: (title: string) => `既存の作品：${title}`,
    keptWork: (title: string) => `保管した設定集：${title}`,
    addsToKept: "保管した設定集で続けて翻訳します",
    addsToExisting: "ライブラリにある作品に追加します。",
    titlePlaceholder: "作品タイトル",
    authorPlaceholder: "作者",
    heading: "取り込み",
    summary: (works: number, bundles: number) =>
      `作品 ${works}件 · ファイル ${bundles}件 — 作品ごとにまとめ、巻数順に並べました。違うところだけ直してください。`,
    close: "閉じる",
    cantImport: (msg: string) => `取り込めません: ${msg}`,
    skipped: (n: number) => `スキップした項目 ${n}件`,
    nothing: "取り込める漫画がありません。",
    recommended: (label: string) => `${label}(おすすめ)`,
    custom: "カスタム",
    compareTitle: "サンプル数ページを複数の組み合わせで翻訳して比較します",
    compare: "組み合わせ比較",
    compareHint: "初めて翻訳する作品なら、組み合わせ比較で品質と使用量を先に確認してみてください。",
    targetLang: "翻訳先の言語",
    sameLang: (langs: string[]) => `${langs.join("・")}原文は同じ言語には翻訳しません`,
    analyzeOnce: "作品分析は1回だけ行います",
    pilot: "新しいストーリーは冒頭だけ先に翻訳して確認する(ページ漫画は10ページ、ウェブトゥーンは第1話)",
    cancel: "キャンセル",
    noBundles: "翻訳するファイルがありません",
    pickTarget: "翻訳先の言語を選んでください",
    start: (count: number) => `${count}巻の翻訳を開始`,
    startMany: (count: number, jobs: number) => `${count}巻 · ${jobs}件の翻訳を開始`,
    pathTitle: "パスを入力",
    pathHint: "ブラウザではドロップしたファイルのパスを取得できません。1行に1つずつ貼り付けてください。",
    pathPlaceholder: "/Users/me/Downloads/作品 1巻.zip",
    preview: "プレビュー",
  },
});

function BundleLine({ b, onChange }: { b: PlannedBundle; onChange: (b: PlannedBundle) => void }) {
  const m = useT(M);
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
          <span>{m.pages(b.pages)}</span>
          {b.chapters > 0 && <span>· {m.chapters(b.chapters)}</span>}
          {b.existing_status && (
            <span className="tag">
              {m.inLibrary} · {STATUS_LABEL[b.existing_status]}
            </span>
          )}
          {b.origin === "comicinfo" && <span className="tag">ComicInfo</span>}
        </div>
      </div>
      <div className="plan-selects">
        <select
          className="field"
          value={b.format}
          onChange={(e) => onChange({ ...b, format: e.target.value as PlannedBundle["format"] })}
          title={m.formatTitle}
        >
          <option value="paged">{m.paged}</option>
          <option value="webtoon">{m.webtoon}</option>
        </select>
        <select
          className="field"
          value={b.source_lang}
          onChange={(e) => onChange({ ...b, source_lang: e.target.value as Lang })}
          title={m.sourceLang}
        >
          {SOURCES.map((l) => (
            <option key={l} value={l}>
              {m.source(LANG_LABEL[l])}
            </option>
          ))}
        </select>
      </div>
      <label className="volume-field" title={m.volumeTitle}>
        {m.volumeBefore && <span>{m.volumeBefore}</span>}
        <input
          type="number"
          min={0}
          step={1}
          value={b.volume ?? ""}
          placeholder="–"
          onChange={(e) => onChange({ ...b, volume: e.target.value === "" ? null : Number(e.target.value) })}
        />
        {m.volumeAfter && <span>{m.volumeAfter}</span>}
      </label>
    </div>
  );
}

function WorkBlock({ w, onChange }: { w: PlannedWork; onChange: (w: PlannedWork) => void }) {
  const m = useT(M);
  const existing = w.work_id !== null;
  return (
    <div className="plan-work">
      <div className="plan-work-head">
        <select
          className="field"
          value={w.work_id ?? "new"}
          onChange={(e) => onChange({ ...w, work_id: e.target.value === "new" ? null : Number(e.target.value) })}
          title={m.targetWork}
        >
          <option value="new">{m.newWork}</option>
          {w.candidates.map((c) => (
            <option key={c.id} value={c.id}>
              {c.kept ? m.keptWork(c.title) : m.existingWork(c.title)}
              {c.author ? ` (${c.author})` : ""}
            </option>
          ))}
        </select>
        {existing ? (
          <div className="plan-existing">
            <Icon name="check" size={16} /> {w.candidates.find((c) => c.id === w.work_id)?.kept ? m.addsToKept : m.addsToExisting}
          </div>
        ) : (
          <div className="row gap-sm grow">
            <input
              className="field grow"
              value={w.title}
              onChange={(e) => onChange({ ...w, title: e.target.value })}
              placeholder={m.titlePlaceholder}
            />
            <input
              className="field author"
              value={w.author}
              onChange={(e) => onChange({ ...w, author: e.target.value })}
              placeholder={m.authorPlaceholder}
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
  const m = useT(M);
  const qc = useQueryClient();
  const planQ = useQuery({
    queryKey: ["plan", paths],
    queryFn: () => api<ImportPlan>("/import/plan", { json: { paths } }),
    gcTime: 0,
  });
  const [plan, setPlan] = useState<ImportPlan | null>(null);
  const { data: conn } = useConnect();
  const presets = usablePresets(conn); // 연결된 회사의 프리셋 (없으면 Claude 것: 작업은 연결을 기다린다)
  const [choice, setChoice] = useState<Choice | null>(null); // null: 설정의 기본 조합
  const current: Choice = choice ?? { preset: conn?.custom ? "" : (conn?.preset ?? "balanced"), custom: conn?.custom ?? null };
  const [comparing, setComparing] = useState(false);
  // 시험 번역에서 멈출지는 사용자가 고르고, 고른 것을 다음 가져오기에도 쓴다 (처음에는 멈춘다). 앱 설정에 둔다:
  // 앱 창은 켤 때마다 주소(포트)가 바뀌고 브라우저 저장소를 남기지 않아서 localStorage로는 잊힌다
  const [picked, setPicked] = useState<boolean | null>(null);
  const pilot = picked ?? conn?.pilot ?? true;
  const setPilot = (on: boolean) => {
    setPicked(on);
    api("/connect", { method: "PATCH", json: { pilot: on } })
      .then(() => qc.invalidateQueries({ queryKey: ["connect"] }))
      .catch(() => {}); // 저장 못 해도 이번 가져오기에는 고른 대로 쓴다
  };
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
            <h2>{m.heading}</h2>
            {plan && <div className="muted small">{m.summary(plan.works.length, bundles)}</div>}
          </div>
          <Button kind="plain" icon="close" onClick={onClose} title={m.close} />
        </header>

        <div className="sheet-body">
          {planQ.isLoading && <div className="loading" />}
          {planQ.error && <div className="err">{m.cantImport(errText(planQ.error))}</div>}
          {plan?.works.map((w, i) => (
            <WorkBlock key={i} w={w} onChange={(nw) => setPlan({ ...plan, works: plan.works.map((x, j) => (j === i ? nw : x)) })} />
          ))}
          {plan && plan.skipped.length > 0 && (
            <details className="skipped">
              <summary className="muted small">{m.skipped(plan.skipped.length)}</summary>
              {plan.skipped.map((s) => (
                <div key={s.path} className="small">
                  <span className="ellipsis">{s.path}</span> — <span className="muted">{s.reason}</span>
                </div>
              ))}
            </details>
          )}
          {plan && plan.works.length === 0 && <div className="muted">{m.nothing}</div>}
        </div>

        <footer className="sheet-foot">
          <div className="preset">
            <div className="row gap-sm wrap">
              <Segmented
                value={current.custom ? "custom" : current.preset}
                options={[
                  ...presets.map((p) => ({ value: p.id, label: p.id === conn?.recommended ? m.recommended(p.label) : p.label })),
                  { value: "custom", label: m.custom },
                ]}
                onChange={(v) =>
                  setChoice(
                    v === "custom"
                      ? { preset: "", custom: current.custom ?? defaultCombo(conn) }
                      : { preset: v, custom: null },
                  )
                }
              />
              <Button
                size="sm"
                icon="split"
                onClick={() => setComparing(true)}
                disabled={!included.length}
                title={m.compareTitle}
              >
                {m.compare}
              </Button>
            </div>
            {current.custom ? (
              <ComboPicker value={current.custom} onChange={(c) => setChoice({ preset: "", custom: c })} />
            ) : (
              <div className="muted small">{phrase(presets.find((p) => p.id === current.preset)?.help ?? "")}</div>
            )}
            {included.some((b) => b.existing_bundle_id === null) && plan?.works.some((w) => w.work_id === null) && (
              <div className="small muted">{m.compareHint}</div>
            )}
            <div className="targets">
              <span className="small muted">{m.targetLang}</span>
              {TARGETS.map((l) => (
                <button key={l} type="button" className={`target-chip${targets.includes(l) ? " on" : ""}`} onClick={() => toggle(l)}>
                  {LANG_LABEL[l]}
                </button>
              ))}
              {!targets.length && <span className="small warn-text">{m.pickTarget}</span>}
              {skipped.length > 0 && (
                <span className="small warn-text">{m.sameLang(skipped.map((t) => LANG_LABEL[t]))}</span>
              )}
              {many && <span className="small muted">{m.analyzeOnce}</span>}
            </div>
            <label className="check-line small">
              <input type="checkbox" checked={pilot} onChange={(e) => setPilot(e.target.checked)} />
              <span>{m.pilot}</span>
            </label>
            {/* 오류는 단추 줄(줄지 않음)이 아니라 이 칸에 둔다. 긴 오류가 단추를 시트 밖으로 밀지 않게 */}
            {commit.error && <span className="err small">{errText(commit.error)}</span>}
          </div>
          <div className="row gap-sm">
            <Button onClick={onClose}>{m.cancel}</Button>
            <Button kind="primary" onClick={() => commit.mutate()} disabled={!jobs || commit.isPending}>
              {/* 언어를 다 끄면 단추 글자는 그대로 두고 안내는 언어 줄에 띄운다. 긴 안내 글자로 단추가 넓어져 밀리지 않게 */}
              {!count ? m.noBundles : jobs > count ? m.startMany(count, jobs) : m.start(count)}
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
  const m = useT(M);
  const [text, setText] = useState("");
  return (
    <Sheet onClose={onClose}>
      <header className="sheet-head">
        <div>
          <h2>{m.pathTitle}</h2>
          <div className="muted small">{m.pathHint}</div>
        </div>
      </header>
      <div className="sheet-body">
        <textarea
          className="field"
          rows={5}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={m.pathPlaceholder}
          autoFocus
        />
      </div>
      <footer className="sheet-foot end">
        <Button onClick={onClose}>{m.cancel}</Button>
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
          {m.preview}
        </Button>
      </footer>
    </Sheet>
  );
}
