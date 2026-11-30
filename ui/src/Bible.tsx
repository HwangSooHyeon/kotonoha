import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  cropUrl,
  LANG_LABEL,
  useBible,
  useWork,
  type BibleData,
  type Character,
  type EditSummary,
  type Lang,
  type Scene,
  type StorySpan,
} from "./api";
import { Button, Icon, Segmented } from "./components";
import { changeSummary, volumeLabel } from "./format";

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
            placeholder="이름 표기"
            onChange={(e) => onChange({ ...c, name_target: e.target.value })}
            aria-label={`${c.name_source || c.id}의 이름 표기`}
          />
          <div className="muted small ellipsis" title={[c.name_source, ...c.aliases].join(", ")}>
            {c.name_source}
            {c.aliases.length > 0 && <span> · {c.aliases.join(", ")}</span>}
          </div>
          {renamed && (
            <div className="edit-note small">
              {was.name_target || "(없음)"} → {c.name_target || "(없음)"}
            </div>
          )}
        </div>
      </div>
      {c.description && <p className="person-desc">{c.description}</p>}
      {lines.length > 0 && (
        <div className="person-scenes">
          {lines.map((s, i) => (
            <button key={i} type="button" className="scene" onClick={() => onOpen?.(s)} title="이 장면의 페이지 열기" disabled={!onOpen}>
              <img src={cropUrl(s, 360)} alt="" loading="lazy" />
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function spanLabel(s: StorySpan): string {
  const pages = s.first === s.last ? `${s.first}쪽` : `${s.first}–${s.last}쪽`;
  return `${volumeLabel(s.volume, s.bundle)} ${pages}${s.pilot ? ` · 시험 번역 ${s.pilot}쪽` : ""}`;
}

/** 설정집은 (작품, 번역 언어)마다 하나: 번역 언어가 여럿이면 고른다 */
export function BibleScreen({ workId, target, onOpenPage }: { workId: number; target?: Lang; onOpenPage: OpenScene }) {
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
          <Segmented value={cur} options={targets.map((t) => ({ value: t, label: `${LANG_LABEL[t]} 설정집` }))} onChange={setCur} />
        </div>
      )}
      <BibleView key={cur} workId={workId} target={cur} onOpenPage={onOpenPage} />
    </>
  );
}

export function BibleView({ workId, target, onOpenPage }: { workId: number; target: Lang; onOpenPage: OpenScene }) {
  const qc = useQueryClient();
  const { data: work } = useWork(workId);
  const { data: bible, refetch } = useBible(workId, target);
  const [draft, setDraft] = useState<BibleData | null>(null);
  const [base, setBase] = useState<number | null>(null);
  const [preview, setPreview] = useState<EditSummary | null>(null);
  const [conflict, setConflict] = useState(false);
  const [applied, setApplied] = useState<{ summary: EditSummary; data: BibleData } | null>(null);
  const seq = useRef(0);

  const server = bible?.data ?? null;
  const dirty = !!draft && !!server && !same(draft, server);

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

  if (!bible) return <div className="loading" />;
  if (!bible.data || !draft) {
    return (
      <section className="page">
        <header className="section-head">
          <h1>설정집</h1>
        </header>
        <div className="glass panel pad muted">작품 분석이 끝나면 등장인물, 호칭, 용어가 여기에 모여요.</div>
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
          <h1>설정집</h1>
          <div className="muted">
            {work?.title} · 한국어 번역 방침 · {bible.origin === "edit" ? "직접 고친" : "작품 분석"} {bible.version}판
          </div>
        </div>
        <p className="bible-lede muted">
          원문을 몰라도 판단할 수 있게 인물 얼굴과 대사가 나온 장면을 함께 보여 줘요. 고치고 적용하면, 고친 항목이 들어간 대사만 다시
          번역해요.
        </p>
      </header>

      {draft.summary && (
        <div className="glass panel bible-section">
          <div className="bible-section-head">
            <h2>줄거리</h2>
          </div>
          <p className="prose">{draft.summary}</p>
        </div>
      )}

      <div className="glass panel bible-section">
        <div className="bible-section-head">
          <h2>등장인물</h2>
          <span className="muted small">이름 표기를 바꾸면 그 이름이 나온 대사만 다시 번역해요. 조사도 받침에 맞게 바뀌어요.</span>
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
          {draft.characters.length === 0 && <div className="muted small pad">찾은 등장인물이 없어요.</div>}
        </div>
      </div>

      {draft.address_relations.length > 0 && (
        <div className="glass panel bible-section">
          <div className="bible-section-head">
            <h2>호칭과 말투</h2>
            <span className="muted small">누가 누구를 어떻게 부르고 어떤 말투로 말하는지예요. 바꾸면 그 두 사람 사이의 대사만 다시 번역해요.</span>
          </div>
          {stories.map((st) => {
            const rows = relsOf(st.id);
            if (!rows.length) return null;
            return (
              <div key={st.id} className="rel-group">
                {multi && <div className="rel-story">{st.title || `이야기 ${st.id}`}</div>}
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
                          placeholder="어떻게 부르고 어떤 말투로 말하는지"
                          onChange={(e) =>
                            set({
                              address_relations: draft.address_relations.map((x, j) =>
                                j === i ? { ...x, target_rendering: e.target.value } : x,
                              ),
                            })
                          }
                        />
                        <div className="muted small ellipsis" title={`${r.form_of_address} · ${r.speech_level}`}>
                          원문: {r.form_of_address || "–"}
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
            <h2>용어</h2>
            <span className="muted small">바꾸면 그 용어가 나온 대사만 다시 번역해요.</span>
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
          <h2>번역 방침 메모</h2>
          <span className="muted small">사투리, 말버릇, 전체 말투처럼 작품 전체에 적용할 방침이에요. 바꾸면 이미 번역한 대사를 모두 다시 번역해요.</span>
        </div>
        <textarea
          className="field prose-field"
          rows={3}
          value={draft.style_notes}
          placeholder="예: 마유의 간사이 사투리는 경상도 말투로 옮긴다"
          onChange={(e) => set({ style_notes: e.target.value })}
        />
      </div>

      {draft.stories.length > 0 && (
        <div className="glass panel bible-section">
          <div className="bible-section-head">
            <h2>이야기</h2>
            <span className="muted small">등장인물과 호칭을 함께 쓰는 화의 모음이에요. 새 이야기는 앞부분을 먼저 시험 번역해요.</span>
          </div>
          {draft.stories.map((st) => (
            <div key={st.id} className="story-row">
              <div className="story-title">{st.title || `이야기 ${st.id}`}</div>
              <div className="muted small">{(bible.story_pages[st.id] ?? []).map(spanLabel).join(" · ") || "아직 번역한 묶음이 없어요"}</div>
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
              <span className="grow">그사이 설정집이 바뀌었어요(다른 권의 작품 분석 등). 다시 불러와서 고쳐 주세요.</span>
              <Button size="sm" kind="primary" onClick={reload}>
                다시 불러오기
              </Button>
            </>
          ) : applied && same(draft, applied.data) ? (
            <>
              <Icon name="check" size={18} />
              <span className="grow">
                {applied.summary.lines > 0
                  ? `적용했어요. 대사 ${applied.summary.lines}개를 다시 번역하고 있어요 (${applied.summary.pages}쪽). 결과 보기에서 바뀐 대사를 확인하세요.`
                  : "적용했어요. 앞으로 번역할 페이지에 쓰여요."}
              </span>
            </>
          ) : (
            <>
              <div className="grow min0">
                <div className="edit-bar-title">{changeSummary(preview?.changes ?? [])}</div>
                <div className="muted small">
                  {!preview
                    ? "다시 번역할 대사를 세는 중…"
                    : preview.lines > 0
                      ? `다시 번역할 대사 ${preview.lines}개 · ${preview.pages}쪽 (이미지 없이 대사만 보내요)`
                      : "이미 번역한 대사에는 영향이 없어요. 앞으로 번역할 페이지에 쓰여요."}
                </div>
              </div>
              {apply.error && !conflict && <span className="err small">{(apply.error as Error).message}</span>}
              <Button size="sm" icon="undo" onClick={() => setDraft(structuredClone(server))}>
                되돌리기
              </Button>
              <Button size="sm" kind="primary" onClick={() => apply.mutate()} disabled={apply.isPending || !preview}>
                적용
              </Button>
            </>
          )}
        </div>
      )}
    </section>
  );
}
