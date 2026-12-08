import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  bibleFromFile,
  cropUrl,
  exportBible,
  LANG_LABEL,
  pickBibleFile,
  useBible,
  useStatus,
  useWork,
  type BibleData,
  type BibleMergeMode,
  type PickedBibleFile,
  type Character,
  type EditSummary,
  type Lang,
  type Scene,
  type StorySpan,
} from "./api";
import { Button, Icon, notify, Segmented, Sheet } from "./components";
import { changeSummary, volumeLabel } from "./format";
import { msgs, tr, useT } from "./i18n";

const plural = (n: number, one: string, many: string) => (n === 1 ? one : many);

const M = msgs({
  ko: {
    title: "설정집",
    bibleFor: (lang: string) => `${lang} 설정집`,
    empty: "작품 분석이 끝나면 등장인물, 호칭, 용어가 여기에 모여요.",
    meta: (lang: string, edited: boolean, v: number | null) => `${lang} 번역 방침 · ${edited ? "직접 고친" : "작품 분석"} ${v ?? ""}판`,
    lede: "원문을 몰라도 판단할 수 있게 인물 얼굴과 대사가 나온 장면을 함께 보여 줘요. 고치고 적용하면, 고친 항목이 들어간 대사만 다시 번역해요.",
    summary: "줄거리",
    characters: "등장인물",
    charactersHint: "이름 표기를 바꾸면 그 이름이 나온 대사만 다시 번역해요. 조사도 받침에 맞게 바뀌어요.",
    noCharacters: "찾은 등장인물이 없어요.",
    namePlaceholder: "이름 표기",
    nameAria: (who: string) => `${who}의 이름 표기`,
    none: "(없음)",
    openScene: "이 장면의 페이지 열기",
    relations: "호칭과 말투",
    relationsHint: "누가 누구를 어떻게 부르고 어떤 말투로 말하는지예요. 바꾸면 그 두 사람 사이의 대사만 다시 번역해요.",
    relationPlaceholder: "어떻게 부르고 어떤 말투로 말하는지",
    source: (s: string) => `원문: ${s}`,
    story: (id: string) => `이야기 ${id}`,
    terms: "용어",
    termsHint: "바꾸면 그 용어가 나온 대사만 다시 번역해요.",
    style: "번역 방침 메모",
    styleHint: "사투리, 말버릇, 전체 말투처럼 작품 전체에 적용할 방침이에요. 바꾸면 이미 번역한 대사를 모두 다시 번역해요.",
    stylePlaceholder: "예: 마유의 간사이 사투리는 경상도 말투로 옮긴다",
    stories: "이야기",
    storiesHint: "등장인물과 호칭을 함께 쓰는 화의 모음이에요. 새 이야기는 앞부분을 먼저 시험 번역해요.",
    noVolumes: "아직 번역한 묶음이 없어요",
    pages: (first: number, last: number) => (first === last ? `${first}쪽` : `${first}–${last}쪽`),
    pilot: (n: number) => ` · 시험 번역 ${n}쪽`,
    conflict: "그사이 설정집이 바뀌었어요(다른 권의 작품 분석 등). 다시 불러와서 고쳐 주세요.",
    reload: "다시 불러오기",
    applied: (lines: number, pages: number) =>
      `적용했어요. 대사 ${lines}개를 다시 번역하고 있어요 (${pages}쪽). 결과 보기에서 바뀐 대사를 확인하세요.`,
    appliedNone: "적용했어요. 앞으로 번역할 페이지에 쓰여요.",
    counting: "다시 번역할 대사를 세는 중…",
    willRedo: (lines: number, pages: number) => `다시 번역할 대사 ${lines}개 · ${pages}쪽 (이미지 없이 대사만 보내요)`,
    noEffect: "이미 번역한 대사에는 영향이 없어요. 앞으로 번역할 페이지에 쓰여요.",
    revert: "되돌리기",
    apply: "적용",
    exportFile: "파일로 내보내기",
    importFile: "파일에서 가져오기",
    fileHint: "컴퓨터를 옮기거나 다른 사람과 나눌 때 써요. 글만 담기고 그림과 번역 결과는 들어가지 않아요.",
    exported: (path: string) => `설정집 파일을 저장했어요: ${path}`,
    fileFailed: (e: string) => `설정집 파일을 다루지 못했어요. ${e}`,
    importTitle: "설정집 파일 가져오기",
    fileFrom: (t: string) => `파일: 「${t || "제목 없음"}」`,
    otherWork: "이 작품과 제목이 달라요. 맞는 파일인지 확인하세요.",
    otherLang: (lang: string) => `이 언어의 설정집이 파일에 없어 ${lang} 설정집에서 원작 정보(원문 이름, 말투, 용어 원문)만 가져와요.`,
    merge: "합치기",
    mergeHelp: "지금 이름 표기, 호칭, 용어 번역, 방침 메모는 그대로 두고, 파일에만 있는 인물과 용어를 더해요.",
    replace: "덮어쓰기",
    replaceHelp: "파일 내용으로 바꿔요.",
    load: "불러오기",
    cancel: "취소",
    loaded: "불러왔어요. 아래에서 다시 번역될 대사를 확인하고 적용하세요.",
  },
  en: {
    title: "Series bible",
    bibleFor: (lang: string) => `${lang} series bible`,
    empty: "Characters, forms of address and terms will appear here once the work analysis is done.",
    meta: (lang: string, edited: boolean, v: number | null) =>
      `${lang} localization · version ${v ?? ""} (${edited ? "edited by you" : "from work analysis"})`,
    lede: "Faces and the scenes where each line appears are shown so you can decide without reading the source. When you edit and apply, only the lines that use what you changed are retranslated.",
    summary: "Summary",
    characters: "Characters",
    charactersHint: "Changing a name retranslates only the lines where it appears. Korean particles are adjusted to match.",
    noCharacters: "No characters found.",
    namePlaceholder: "Name",
    nameAria: (who: string) => `Name for ${who}`,
    none: "(none)",
    openScene: "Open the page with this scene",
    relations: "Forms of address and speech style",
    relationsHint: "Who calls whom what, and in what speech style. Changing one retranslates only the lines between those two.",
    relationPlaceholder: "What they call them and how they speak",
    source: (s: string) => `Source: ${s}`,
    story: (id: string) => `Story ${id}`,
    terms: "Terms",
    termsHint: "Changing a term retranslates only the lines where it appears.",
    style: "Localization notes",
    styleHint: "Guidelines for the whole work, such as dialects, verbal tics and overall tone. Changing them retranslates every line already translated.",
    stylePlaceholder: "e.g. Render Mayu's Kansai dialect as a Southern accent",
    stories: "Stories",
    storiesHint: "Groups of chapters that share characters and forms of address. A new story starts with a pilot translation of its opening pages.",
    noVolumes: "No volumes translated yet",
    pages: (first: number, last: number) => (first === last ? `p. ${first}` : `pp. ${first}–${last}`),
    pilot: (n: number) => ` · ${n}-page pilot`,
    conflict: "The series bible changed in the meantime (for example, from another volume's work analysis). Reload it and make your edits again.",
    reload: "Reload",
    applied: (lines: number, pages: number) =>
      `Applied. Retranslating ${lines} ${plural(lines, "line", "lines")} (${pages} ${plural(pages, "page", "pages")}). Check the changed lines in View results.`,
    appliedNone: "Applied. It will be used for pages translated from now on.",
    counting: "Counting lines to retranslate…",
    willRedo: (lines: number, pages: number) =>
      `${lines} ${plural(lines, "line", "lines")} to retranslate · ${pages} ${plural(pages, "page", "pages")} (sends the text only, no images)`,
    noEffect: "Lines already translated aren't affected. It will be used for pages translated from now on.",
    revert: "Revert",
    apply: "Apply",
    exportFile: "Export to file",
    importFile: "Import from file",
    fileHint: "Use it to move to another computer or share with someone. It holds text only — no images or translations.",
    exported: (path: string) => `Saved the series bible file: ${path}`,
    fileFailed: (e: string) => `Couldn't handle the series bible file. ${e}`,
    importTitle: "Import a series bible file",
    fileFrom: (t: string) => `File: “${t || "Untitled"}”`,
    otherWork: "The title doesn't match this work. Make sure it's the right file.",
    otherLang: (lang: string) => `The file has no bible for this language, so only the source facts (original names, speech, source terms) come from the ${lang} bible.`,
    merge: "Merge",
    mergeHelp: "Keeps the current name spellings, forms of address, term translations and notes, and adds characters and terms only the file has.",
    replace: "Replace",
    replaceHelp: "Uses the file's contents instead.",
    load: "Load",
    cancel: "Cancel",
    loaded: "Loaded. Check which lines will be retranslated below, then apply.",
  },
  ja: {
    title: "設定集",
    bibleFor: (lang: string) => `${lang}の設定集`,
    empty: "作品分析が終わると、登場人物・呼び方・用語がここにまとまります。",
    meta: (lang: string, edited: boolean, v: number | null) => `${lang}の翻訳方針 · ${edited ? "手動で修正" : "作品分析"} 第${v ?? ""}版`,
    lede: "原文が読めなくても判断できるよう、登場人物の顔とセリフが出てくる場面をあわせて表示します。修正して適用すると、修正した項目を含むセリフだけを再翻訳します。",
    summary: "あらすじ",
    characters: "登場人物",
    charactersHint: "名前の表記を変えると、その名前が出てくるセリフだけを再翻訳します。韓国語の助詞もパッチムに合わせて変わります。",
    noCharacters: "登場人物が見つかりませんでした。",
    namePlaceholder: "名前の表記",
    nameAria: (who: string) => `${who}の名前の表記`,
    none: "(なし)",
    openScene: "この場面のページを開く",
    relations: "呼び方と口調",
    relationsHint: "誰が誰をどう呼び、どんな口調で話すかです。変えると、その二人の間のセリフだけを再翻訳します。",
    relationPlaceholder: "どう呼び、どんな口調で話すか",
    source: (s: string) => `原文: ${s}`,
    story: (id: string) => `ストーリー ${id}`,
    terms: "用語",
    termsHint: "変えると、その用語が出てくるセリフだけを再翻訳します。",
    style: "翻訳方針メモ",
    styleHint: "方言や口癖、全体の口調など、作品全体に適用する方針です。変えると、翻訳済みのセリフをすべて再翻訳します。",
    stylePlaceholder: "例: マユの関西弁は慶尚道の方言で訳す",
    stories: "ストーリー",
    storiesHint: "登場人物と呼び方を共有する話のまとまりです。新しいストーリーは冒頭を先に試し翻訳します。",
    noVolumes: "まだ翻訳したファイルがありません",
    pages: (first: number, last: number) => (first === last ? `${first}ページ` : `${first}–${last}ページ`),
    pilot: (n: number) => ` · 試し翻訳 ${n}ページ`,
    conflict: "その間に設定集が変わりました(別の巻の作品分析など)。再読み込みしてから修正してください。",
    reload: "再読み込み",
    applied: (lines: number, pages: number) =>
      `適用しました。セリフ${lines}個を再翻訳しています(${pages}ページ)。「結果を見る」で変わったセリフを確認してください。`,
    appliedNone: "適用しました。これから翻訳するページに使われます。",
    counting: "再翻訳するセリフを数えています…",
    willRedo: (lines: number, pages: number) => `再翻訳するセリフ ${lines}個 · ${pages}ページ(画像なしでセリフだけを送ります)`,
    noEffect: "翻訳済みのセリフには影響しません。これから翻訳するページに使われます。",
    revert: "元に戻す",
    apply: "適用",
    exportFile: "ファイルに書き出す",
    importFile: "ファイルから読み込む",
    fileHint: "別のパソコンへの移動や共有に使います。文字だけが入り、画像や翻訳結果は入りません。",
    exported: (path: string) => `設定集ファイルを保存しました: ${path}`,
    fileFailed: (e: string) => `設定集ファイルを扱えませんでした。${e}`,
    importTitle: "設定集ファイルを読み込む",
    fileFrom: (t: string) => `ファイル: 「${t || "無題"}」`,
    otherWork: "この作品とタイトルが違います。正しいファイルか確認してください。",
    otherLang: (lang: string) => `この言語の設定集がファイルにないため、${lang}の設定集から原作情報(原文の名前・話し方・用語の原文)だけを読み込みます。`,
    merge: "統合",
    mergeHelp: "今の名前の表記・呼び方・用語の訳・方針メモはそのままにし、ファイルにだけある人物と用語を加えます。",
    replace: "上書き",
    replaceHelp: "ファイルの内容に置き換えます。",
    load: "読み込む",
    cancel: "キャンセル",
    loaded: "読み込みました。下で再翻訳されるセリフを確認して適用してください。",
  },
});

type OpenScene = (jobId: number, canvasId: number) => void;

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** 인물 얼굴: AI가 짚은 얼굴 상자를 넉넉히 자른 것. 없으면 이름 첫 글자. */
function Face({ c, scenes, size }: { c: Character | undefined; scenes: Scene[]; size: number }) {
  const face = scenes.find((s) => s.kind === "face");
  const label = (c?.name_target || c?.name_source || c?.id || "?").slice(0, 1);
  return (
    <span className="face" style={{ width: size, height: size }}>
      {face ? <img src={cropUrl(face, size * 2)} alt="" loading="lazy" /> : <span className="face-initial">{label}</span>}
    </span>
  );
}

function PersonCard({
  c,
  was,
  scenes,
  onChange,
  onOpen,
}: {
  c: Character;
  was: Character | undefined;
  scenes: Scene[];
  onChange: (c: Character) => void;
  onOpen?: (s: Scene) => void;
}) {
  const m = useT(M);
  const lines = scenes.filter((s) => s.kind === "line");
  const renamed = was && was.name_target !== c.name_target;
  return (
    <div className={`person${renamed ? " edited" : ""}`}>
      <div className="person-top">
        <Face c={c} scenes={scenes} size={68} />
        <div className="person-main">
          <input
            className="name-field"
            value={c.name_target}
            placeholder={m.namePlaceholder}
            onChange={(e) => onChange({ ...c, name_target: e.target.value })}
            aria-label={m.nameAria(c.name_source || c.id)}
          />
          <div className="muted small ellipsis" title={[c.name_source, ...c.aliases].join(", ")}>
            {c.name_source}
            {c.aliases.length > 0 && <span> · {c.aliases.join(", ")}</span>}
          </div>
          {renamed && (
            <div className="edit-note small">
              {was.name_target || m.none} → {c.name_target || m.none}
            </div>
          )}
        </div>
      </div>
      {c.description && <p className="person-desc">{c.description}</p>}
      {lines.length > 0 && (
        <div className="person-scenes">
          {lines.map((s, i) => (
            <button key={i} type="button" className="scene" onClick={() => onOpen?.(s)} title={m.openScene} disabled={!onOpen}>
              <img src={cropUrl(s, 360)} alt="" loading="lazy" />
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function spanLabel(s: StorySpan): string {
  const m = tr(M);
  return `${volumeLabel(s.volume, s.bundle)} ${m.pages(s.first, s.last)}${s.pilot ? m.pilot(s.pilot) : ""}`;
}

/** 설정집은 (작품, 번역 언어)마다 하나: 번역 언어가 여럿이면 고른다 */
/** 설정집 파일로 내보내기 (저장 대화상자). 서재 카드 메뉴와 보관한 설정집 목록도 쓴다. */
export function useExportBible() {
  const m = useT(M);
  return async (workId: number) => {
    try {
      const r = await exportBible(workId);
      if (r.path) notify(m.exported(r.path));
    } catch (e) {
      notify(m.fileFailed(String(e).replace(/^Error: \d+ /, "")), "err");
    }
  };
}

const sameTitle = (a: string, b: string) => {
  const n = (t: string) => t.normalize("NFKC").toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
  return n(a) === n(b);
};

/** 고른 설정집 파일을 합칠지 덮어쓸지 묻고, 그 결과를 초안으로 넘긴다 (저장은 화면의 적용으로). */
function ImportBibleSheet({
  file,
  workId,
  workTitle,
  target,
  hasCurrent,
  onClose,
  onLoaded,
}: {
  file: PickedBibleFile;
  workId: number;
  workTitle: string;
  target: Lang;
  hasCurrent: boolean;
  onClose: () => void;
  onLoaded: (data: BibleData) => void;
}) {
  const m = useT(M);
  const [mode, setMode] = useState<BibleMergeMode>("merge");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const other = file.targets.includes(target) ? null : file.targets[0];
  const load = async () => {
    setBusy(true);
    try {
      const r = await bibleFromFile(workId, file.path, target, hasCurrent ? mode : "replace");
      onLoaded(r.data);
      onClose();
    } catch (e) {
      setError(m.fileFailed(String(e).replace(/^Error: \d+ /, "")));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Sheet onClose={onClose}>
      <header className="sheet-head">
        <h2>{m.importTitle}</h2>
      </header>
      <div className="sheet-body col gap">
        <div>
          <div>{m.fileFrom(file.title)}</div>
          {file.title && !sameTitle(file.title, workTitle) && <div className="warn-text small">{m.otherWork}</div>}
          {other && <div className="muted small">{m.otherLang(LANG_LABEL[other])}</div>}
        </div>
        {hasCurrent && (
          <div className="col gap-sm" role="radiogroup">
            {(["merge", "replace"] as const).map((k) => (
              <label key={k} className="check-line">
                <input type="radio" name="bible-mode" checked={mode === k} onChange={() => setMode(k)} />
                <span>
                  {k === "merge" ? m.merge : m.replace}
                  <span className="small muted"> · {k === "merge" ? m.mergeHelp : m.replaceHelp}</span>
                </span>
              </label>
            ))}
          </div>
        )}
        {error && <p className="err small">{error}</p>}
      </div>
      <footer className="sheet-foot end">
        <Button onClick={onClose}>{m.cancel}</Button>
        <Button kind="primary" icon="import" onClick={load} disabled={busy}>
          {m.load}
        </Button>
      </footer>
    </Sheet>
  );
}

/** 설정집 화면 위의 파일 단추들 */
function BibleFileActions({ workId, canExport, onPick }: { workId: number; canExport: boolean; onPick: (f: PickedBibleFile) => void }) {
  const m = useT(M);
  const { data: status } = useStatus();
  const save = useExportBible();
  if (!(status?.can_pick && window.pywebview)) return null; // 파일 대화상자는 앱 창에서만
  const pick = async () => {
    try {
      const f = await pickBibleFile();
      if (f) onPick(f);
    } catch (e) {
      notify(m.fileFailed(String(e).replace(/^Error: \d+ /, "")), "err");
    }
  };
  return (
    <div className="bible-file" title={m.fileHint}>
      {canExport && (
        <Button size="sm" icon="export" onClick={() => save(workId)}>
          {m.exportFile}
        </Button>
      )}
      <Button size="sm" icon="import" onClick={pick}>
        {m.importFile}
      </Button>
    </div>
  );
}

export function BibleScreen({
  workId,
  target,
  file,
  onOpenPage,
}: {
  workId: number;
  target?: Lang;
  /** 서재에서 고른 설정집 파일: 열리자마자 합칠지 묻는다 */
  file?: PickedBibleFile;
  onOpenPage: OpenScene;
}) {
  const m = useT(M);
  const { data: work } = useWork(workId);
  const targets = work?.targets?.length ? work.targets : (["ko"] as Lang[]);
  const [cur, setCur] = useState<Lang>(target && targets.includes(target) ? target : targets[0]);
  useEffect(() => {
    if (!targets.includes(cur)) setCur(targets[0]);
  }, [targets, cur]);
  return (
    <>
      {targets.length > 1 && (
        <div className="bible-targets">
          <Segmented value={cur} options={targets.map((t) => ({ value: t, label: m.bibleFor(LANG_LABEL[t]) }))} onChange={setCur} />
        </div>
      )}
      <BibleView key={cur} workId={workId} target={cur} file={file} onOpenPage={onOpenPage} />
    </>
  );
}

export function BibleView({
  workId,
  target,
  file,
  onOpenPage,
}: {
  workId: number;
  target: Lang;
  file?: PickedBibleFile;
  onOpenPage: OpenScene;
}) {
  const m = useT(M);
  const qc = useQueryClient();
  const { data: work } = useWork(workId);
  const { data: bible, refetch } = useBible(workId, target);
  const [draft, setDraft] = useState<BibleData | null>(null);
  const [base, setBase] = useState<number | null>(null);
  const [preview, setPreview] = useState<EditSummary | null>(null);
  const [conflict, setConflict] = useState(false);
  const [applied, setApplied] = useState<{ summary: EditSummary; data: BibleData } | null>(null);
  const seq = useRef(0);
  const [importing, setImporting] = useState<PickedBibleFile | null>(file ?? null);

  const server = bible?.data ?? null;
  // 설정집이 아직 없을 때 파일에서 불러온 초안도 고친 것으로 친다 (적용해야 저장된다)
  const dirty = !!draft && (server ? !same(draft, server) : true);

  // 서버의 새 버전을 받으면 (고치는 중이 아닐 때만) 초안을 새로
  useEffect(() => {
    if (server && (!draft || !dirty || base === null)) {
      setDraft(structuredClone(server));
      setBase(bible?.version ?? null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bible?.version]);

  // 고친 내용이 무엇을 다시 번역하게 하는지 (적용 전에 미리)
  useEffect(() => {
    if (!dirty || !draft) {
      setPreview(null);
      return;
    }
    const n = ++seq.current;
    const t = window.setTimeout(async () => {
      try {
        const r = await api<EditSummary>(`/works/${workId}/bible/preview`, { json: { data: draft, base, target } });
        if (n === seq.current) setPreview(r);
      } catch (e) {
        if (n === seq.current && String(e).startsWith("Error: 409")) setConflict(true);
      }
    }, 350);
    return () => window.clearTimeout(t);
  }, [draft, dirty, base, workId, target]);

  const apply = useMutation({
    mutationFn: () => api<EditSummary & { version: number }>(`/works/${workId}/bible`, { json: { data: draft, base, target } }),
    onSuccess: (r) => {
      if (draft) setApplied({ summary: r, data: draft });
      setBase(r.version);
      setPreview(null);
      qc.invalidateQueries();
    },
    onError: (e) => String(e).startsWith("Error: 409") && setConflict(true),
  });
  useEffect(() => {
    if (!applied) return;
    const t = window.setTimeout(() => setApplied(null), 6000);
    return () => window.clearTimeout(t);
  }, [applied]);

  const reload = async () => {
    const r = await refetch();
    if (r.data?.data) {
      setDraft(structuredClone(r.data.data));
      setBase(r.data.version);
    }
    setConflict(false);
  };

  const byId = useMemo(() => new Map((draft?.characters ?? []).map((c) => [c.id, c])), [draft]);
  const wasById = useMemo(() => new Map((server?.characters ?? []).map((c) => [c.id, c])), [server]);

  const importSheet = importing && (
    <ImportBibleSheet
      file={importing}
      workId={workId}
      workTitle={work?.title ?? ""}
      target={target}
      hasCurrent={!!server}
      onClose={() => setImporting(null)}
      onLoaded={(data) => {
        setApplied(null);
        setDraft(data);
        notify(m.loaded);
      }}
    />
  );

  if (!bible) return <div className="loading" />;
  if (!draft) {
    return (
      <section className="page">
        <header className="section-head">
          <h1>{m.title}</h1>
        </header>
        <div className="glass panel pad muted">{m.empty}</div>
        <BibleFileActions workId={workId} canExport={false} onPick={setImporting} />
        {importSheet}
      </section>
    );
  }

  const scenes = bible.scenes;
  const openScene = (s: Scene) => s.job_id && onOpenPage(s.job_id, s.canvas_id);
  const set = (patch: Partial<BibleData>) => setDraft({ ...draft, ...patch });
  const stories = draft.stories.length ? draft.stories : [{ id: "", title: "", summary: "" }];
  const relsOf = (sid: string) =>
    draft.address_relations
      .map((r, i) => ({ r, i }))
      .filter(({ r }) => (draft.stories.length ? r.story === sid || (!r.story && sid === stories[0].id) : true));
  const multi = draft.stories.length > 1;
  const name = (id: string) => byId.get(id)?.name_target || byId.get(id)?.name_source || id;

  return (
    <section className="page bible">
      <header className="bible-head">
        <div>
          <h1>{m.title}</h1>
          <div className="muted">
            {work?.title} · {m.meta(LANG_LABEL[target], bible.origin === "edit", bible.version)}
          </div>
          <BibleFileActions workId={workId} canExport={!!server} onPick={setImporting} />
        </div>
        <p className="bible-lede muted">{m.lede}</p>
      </header>

      {draft.summary && (
        <div className="glass panel bible-section">
          <div className="bible-section-head">
            <h2>{m.summary}</h2>
          </div>
          <p className="prose">{draft.summary}</p>
        </div>
      )}

      <div className="glass panel bible-section">
        <div className="bible-section-head">
          <h2>{m.characters}</h2>
          <span className="muted small">{m.charactersHint}</span>
        </div>
        <div className="people">
          {draft.characters.map((c, i) => (
            <PersonCard
              key={c.id}
              c={c}
              was={wasById.get(c.id)}
              scenes={scenes[c.id] ?? []}
              onChange={(nc) => set({ characters: draft.characters.map((x, j) => (j === i ? nc : x)) })}
              onOpen={openScene}
            />
          ))}
          {draft.characters.length === 0 && <div className="muted small pad">{m.noCharacters}</div>}
        </div>
      </div>

      {draft.address_relations.length > 0 && (
        <div className="glass panel bible-section">
          <div className="bible-section-head">
            <h2>{m.relations}</h2>
            <span className="muted small">{m.relationsHint}</span>
          </div>
          {stories.map((st) => {
            const rows = relsOf(st.id);
            if (!rows.length) return null;
            return (
              <div key={st.id} className="rel-group">
                {multi && <div className="rel-story">{st.title || m.story(st.id)}</div>}
                {rows.map(({ r, i }) => {
                  const was = server?.address_relations[i];
                  const edited = was && was.target_rendering !== r.target_rendering;
                  return (
                    <div key={i} className={`rel-row${edited ? " edited" : ""}`}>
                      <div className="rel-who">
                        <Face c={byId.get(r.from)} scenes={scenes[r.from] ?? []} size={26} />
                        <span className="rel-name">{name(r.from)}</span>
                        <Icon name="next" size={14} />
                        <Face c={byId.get(r.to)} scenes={scenes[r.to] ?? []} size={26} />
                        <span className="rel-name">{name(r.to)}</span>
                      </div>
                      <div className="rel-edit">
                        <input
                          className="field"
                          value={r.target_rendering}
                          placeholder={m.relationPlaceholder}
                          onChange={(e) =>
                            set({
                              address_relations: draft.address_relations.map((x, j) =>
                                j === i ? { ...x, target_rendering: e.target.value } : x,
                              ),
                            })
                          }
                        />
                        <div className="muted small ellipsis" title={`${r.form_of_address} · ${r.speech_level}`}>
                          {m.source(r.form_of_address || "–")}
                          {r.speech_level && ` · ${r.speech_level}`}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            );
          })}
        </div>
      )}

      {draft.terms.length > 0 && (
        <div className="glass panel bible-section">
          <div className="bible-section-head">
            <h2>{m.terms}</h2>
            <span className="muted small">{m.termsHint}</span>
          </div>
          {draft.terms.map((t, i) => {
            const edited = server?.terms[i] && server.terms[i].target !== t.target;
            return (
              <div key={t.source} className={`term-row${edited ? " edited" : ""}`}>
                <span className="term-src">{t.source}</span>
                <Icon name="next" size={14} />
                <input
                  className="field"
                  value={t.target}
                  onChange={(e) => set({ terms: draft.terms.map((x, j) => (j === i ? { ...x, target: e.target.value } : x)) })}
                />
                {t.note && <span className="muted small term-note">{t.note}</span>}
              </div>
            );
          })}
        </div>
      )}

      <div className="glass panel bible-section">
        <div className="bible-section-head">
          <h2>{m.style}</h2>
          <span className="muted small">{m.styleHint}</span>
        </div>
        <textarea
          className="field prose-field"
          rows={3}
          value={draft.style_notes}
          placeholder={m.stylePlaceholder}
          onChange={(e) => set({ style_notes: e.target.value })}
        />
      </div>

      {draft.stories.length > 0 && (
        <div className="glass panel bible-section">
          <div className="bible-section-head">
            <h2>{m.stories}</h2>
            <span className="muted small">{m.storiesHint}</span>
          </div>
          {draft.stories.map((st) => (
            <div key={st.id} className="story-row">
              <div className="story-title">{st.title || m.story(st.id)}</div>
              <div className="muted small">{(bible.story_pages[st.id] ?? []).map(spanLabel).join(" · ") || m.noVolumes}</div>
              {st.summary && <p className="prose small">{st.summary}</p>}
            </div>
          ))}
        </div>
      )}

      {(dirty || applied || conflict) && (
        <div className="glass edit-bar" role="status">
          {conflict ? (
            <>
              <Icon name="alert" size={18} />
              <span className="grow">{m.conflict}</span>
              <Button size="sm" kind="primary" onClick={reload}>
                {m.reload}
              </Button>
            </>
          ) : applied && same(draft, applied.data) ? (
            <>
              <Icon name="check" size={18} />
              <span className="grow">
                {applied.summary.lines > 0
                  ? m.applied(applied.summary.lines, applied.summary.pages)
                  : m.appliedNone}
              </span>
            </>
          ) : (
            <>
              <div className="grow min0">
                <div className="edit-bar-title">{changeSummary(preview?.changes ?? [])}</div>
                <div className="muted small">
                  {!preview
                    ? m.counting
                    : preview.lines > 0
                      ? m.willRedo(preview.lines, preview.pages)
                      : m.noEffect}
                </div>
              </div>
              {apply.error && !conflict && <span className="err small">{(apply.error as Error).message}</span>}
              <Button size="sm" icon="undo" onClick={() => setDraft(server ? structuredClone(server) : null)}>
                {m.revert}
              </Button>
              <Button size="sm" kind="primary" onClick={() => apply.mutate()} disabled={apply.isPending || !preview}>
                {m.apply}
              </Button>
            </>
          )}
        </div>
      )}
      {importSheet}
    </section>
  );
}
