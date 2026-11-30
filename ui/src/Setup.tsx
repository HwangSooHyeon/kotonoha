// 연결 (M7): 첫 실행부터 번역까지 터미널 없이. 모델 받기 → Claude 연결(설치·로그인 또는 API 키) → 데이터 안내 → 기본 조합.
// 앱은 로그인 정보를 다루지 않는다: Claude Code 자체 로그인을 띄우고, 나온 주소를 보여 줄 뿐이다(ADR-0001).
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { api, comboLabel, useConnect, type Connect } from "./api";
import { Button, Icon, Progress, Segmented } from "./components";

const MB = (n: number) => `${Math.round(n / 1e6).toLocaleString()}MB`;
const PLAN_LABEL: Record<string, string> = { max_5x: "Max (5x)", max_20x: "Max (20x)", pro: "Pro", team: "Team", enterprise: "Enterprise" };
const planLabel = (c: Connect["claude"]) => PLAN_LABEL[c.plan ?? ""] ?? (c.plan || c.subscription || "로그인됨");
const date = (t?: number) => (t ? new Date(t * 1000).toLocaleDateString("ko-KR", { month: "long", day: "numeric" }) : "");

function useAct() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ path, method = "POST", json }: { path: string; method?: string; json?: unknown }) =>
      api<Connect>(path, { method, json }),
    onSuccess: (d) => {
      qc.setQueryData(["connect"], d);
      qc.invalidateQueries({ queryKey: ["status"] });
    },
  });
}

function Step({ n, title, done, children }: { n: number; title: string; done: boolean; children: ReactNode }) {
  return (
    <section className={`glass setup-step${done ? " done" : ""}`}>
      <div className="setup-num">{done ? <Icon name="check" size={16} /> : n}</div>
      <div className="setup-body">
        <h2>{title}</h2>
        {children}
      </div>
    </section>
  );
}

function Log({ text }: { text: string }) {
  if (!text.trim()) return null;
  return (
    <details className="setup-log">
      <summary className="muted small">자세한 출력</summary>
      <pre>{text.trim().split("\n").slice(-20).join("\n")}</pre>
    </details>
  );
}

function ClaudeCode({ c, act }: { c: Connect; act: ReturnType<typeof useAct> }) {
  const [code, setCode] = useState("");
  const [consent, setConsent] = useState(false);
  const cl = c.claude;
  if (!cl.installed) {
    const busy = c.install.state === "running";
    return (
      <div className="setup-col">
        <p>
          구독으로 번역하려면 Claude Code가 필요해요. Anthropic의 공식 설치 프로그램(claude.ai)을 내려받아 실행해요. 관리자 권한은 필요
          없어요.
        </p>
        <label className="check-line small">
          <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} disabled={busy} />
          <span>공식 설치 프로그램을 내려받아 이 PC에 Claude Code를 설치하는 데 동의해요</span>
        </label>
        <div className="row gap-sm">
          <Button kind="primary" icon="plus" disabled={!consent || busy} onClick={() => act.mutate({ path: "/connect/install" })}>
            {busy ? "설치하는 중…" : "Claude Code 설치"}
          </Button>
          {busy && <span className="spinner" />}
        </div>
        {c.install.state === "failed" && <div className="err small">설치하지 못했어요: {c.install.error}</div>}
        <Log text={c.install.output} />
      </div>
    );
  }
  if (cl.logged_in && c.login.state !== "waiting") {
    return (
      <div className="setup-col">
        <div className="setup-ok">
          <Icon name="check" size={16} /> Claude Code {cl.version} · {planLabel(cl)}
          {cl.expires_at && <span className="muted"> · 로그인은 {date(cl.expires_at)}까지</span>}
        </div>
        {cl.expiring && <div className="warn-text small">로그인이 곧 만료돼요. 번역이 멈추지 않게 미리 다시 로그인하세요.</div>}
        <div className="row gap-sm">
          <Button size="sm" onClick={() => act.mutate({ path: "/connect/login" })}>
            다시 로그인
          </Button>
        </div>
      </div>
    );
  }
  const L = c.login;
  return (
    <div className="setup-col">
      <p>Claude 구독 계정(Pro, Max, Team, Enterprise)으로 로그인해요. 무료 요금제에는 Claude Code가 포함되지 않아요.</p>
      {L.state === "waiting" ? (
        <>
          <div className="setup-wait">
            <span className="spinner" /> 브라우저에서 로그인을 마치면 자동으로 넘어가요.
          </div>
          {L.url && (
            <div className="small muted">
              브라우저가 열리지 않았으면 이 주소를 여세요: <span className="setup-url">{L.url}</span>
            </div>
          )}
          <div className="row gap-sm">
            <input
              className="field grow"
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="브라우저에 코드가 보이면 여기에 붙여 넣으세요"
            />
            <Button size="sm" onClick={() => act.mutate({ path: "/connect/login/code", json: { code } })} disabled={!code.trim()}>
              보내기
            </Button>
            <Button size="sm" kind="plain" onClick={() => act.mutate({ path: "/connect/login", method: "DELETE" })}>
              취소
            </Button>
          </div>
        </>
      ) : (
        <div className="row gap-sm">
          <Button kind="primary" onClick={() => act.mutate({ path: "/connect/login" })} disabled={L.state === "running"}>
            브라우저로 로그인
          </Button>
          {L.state === "running" && <span className="spinner" />}
        </div>
      )}
      {L.state === "failed" && <div className="err small">로그인하지 못했어요: {L.error}</div>}
    </div>
  );
}

function ApiKey({ c, act }: { c: Connect; act: ReturnType<typeof useAct> }) {
  const [key, setKey] = useState("");
  return (
    <div className="setup-col">
      <p>Anthropic API 키로 연결해요(console.anthropic.com에서 발급). 사용한 만큼 키에 청구돼요. 키는 이 PC의 키체인에만 저장해요.</p>
      {c.api_key.saved && (
        <div className="setup-ok">
          <Icon name="check" size={16} /> 저장된 키 {c.api_key.hint}
          <Button size="sm" kind="plain" onClick={() => act.mutate({ path: "/connect/api-key", method: "DELETE" })}>
            지우기
          </Button>
        </div>
      )}
      <div className="row gap-sm">
        <input
          className="field grow"
          type="password"
          autoComplete="off"
          value={key}
          onChange={(e) => setKey(e.target.value)}
          placeholder={c.api_key.saved ? "새 키로 바꾸기" : "sk-ant-…"}
        />
        <Button
          kind="primary"
          size="sm"
          disabled={!key.trim() || act.isPending}
          onClick={() => act.mutate({ path: "/connect/api-key", method: "PUT", json: { key } }, { onSuccess: () => setKey("") })}
        >
          {act.isPending ? "확인하는 중…" : "확인하고 저장"}
        </Button>
      </div>
    </div>
  );
}

export function Setup({ onDone, first }: { onDone: () => void; first: boolean }) {
  const { data: c, error } = useConnect();
  const act = useAct();
  if (error) return <div className="page err">연결 정보를 읽지 못했어요: {(error as Error).message}</div>;
  if (!c) return <div className="loading" />;
  const a = c.assets;
  const assetsDone = a.missing.length === 0;
  const frac = a.total_bytes ? a.done_bytes / a.total_bytes : 0;
  const allDone = assetsDone && c.ready && c.notice_seen;
  return (
    <section className="page setup">
      <header className="setup-head">
        <h1>{first ? "시작하기" : "연결과 모델"}</h1>
        <p className="muted">
          {first ? "번역에 필요한 것을 차례로 준비해요. 터미널은 필요 없어요." : "연결 방식과 기본 모델 조합을 바꿀 수 있어요."}
        </p>
      </header>

      <Step n={1} title="모델과 글꼴 받기" done={assetsDone}>
        {assetsDone ? (
          <div className="setup-ok">
            <Icon name="check" size={16} /> 글자 감지·인식·지우기 모델과 글꼴이 준비됐어요.
          </div>
        ) : (
          <div className="setup-col">
            <p>글자를 찾고 지우는 모델과 식자 글꼴을 한 번만 받아요 ({MB(a.missing_bytes)}). 검증한 버전을 받아 체크섬을 확인해요.</p>
            {a.state === "running" ? (
              <>
                <Progress value={frac} status="running" />
                <div className="muted small">
                  {MB(a.done_bytes)} / {MB(a.total_bytes)} · {a.current.split("/").pop()}
                </div>
              </>
            ) : (
              <div className="row gap-sm">
                <Button kind="primary" icon="plus" onClick={() => act.mutate({ path: "/assets/fetch" })}>
                  {a.state === "failed" ? "다시 받기" : "받기"}
                </Button>
              </div>
            )}
            {a.state === "failed" && <div className="err small">받지 못했어요: {a.error}</div>}
          </div>
        )}
      </Step>

      <Step n={2} title="Claude 연결" done={c.ready}>
        <Segmented
          value={c.connection}
          options={[
            { value: "claude_code", label: "Claude 구독 (Claude Code)" },
            { value: "api_key", label: "API 키" },
          ]}
          onChange={(v) => act.mutate({ path: "/connect", method: "PATCH", json: { connection: v } })}
        />
        {c.connection === "claude_code" ? <ClaudeCode c={c} act={act} /> : <ApiKey c={c} act={act} />}
        {act.error && <div className="err small">{String((act.error as Error).message).replace(/^\d+ /, "")}</div>}
      </Step>

      <Step n={3} title="보내는 데이터" done={c.notice_seen}>
        <div className="setup-col">
          <p>
            번역할 때 <b>페이지 이미지(줄인 것)와 인식한 글자</b>가 Anthropic으로 전송돼요. 앱은 그 밖에 아무것도 수집하지 않아요. 전송된
            데이터를 모델 학습에 쓸지는 Claude 계정의 개인정보 설정(claude.ai → 설정 → 개인정보)이나 API 조직 설정을 따르니, 필요하면 먼저
            확인하세요.
          </p>
          {!c.notice_seen && (
            <div className="row gap-sm">
              <Button kind="primary" onClick={() => act.mutate({ path: "/connect", method: "PATCH", json: { notice_seen: true } })}>
                확인했어요
              </Button>
            </div>
          )}
        </div>
      </Step>

      <Step n={4} title="기본 모델 조합" done={!!c.preset}>
        <div className="setup-col">
          <div className="preset-cards">
            {c.presets.map((p) => (
              <button
                key={p.id}
                type="button"
                className={`preset-card${c.preset === p.id && !c.custom ? " on" : ""}`}
                onClick={() => act.mutate({ path: "/connect", method: "PATCH", json: { preset: p.id, custom: null } })}
              >
                <div className="row gap-sm baseline">
                  <b>{p.label}</b>
                  {p.id === c.recommended && <span className="lang-tag">추천</span>}
                </div>
                <div className="small muted">
                  분석 {comboLabel(p.analysis)} · 번역 {comboLabel(p.translation)}
                </div>
                <div className="small">{p.help}</div>
              </button>
            ))}
          </div>
          <div className="small muted">
            {c.connection === "api_key"
              ? "API 키는 사용한 만큼 청구돼서 균형을 추천해요."
              : `요금제(${planLabel(c.claude)})에 맞춰 추천했어요.`}{" "}
            가져오기 화면에서 작품마다 바꾸거나, 샘플 몇 쪽으로 조합을 비교해 볼 수 있어요.
          </div>
        </div>
      </Step>

      <footer className="setup-foot">
        <Button kind={allDone ? "primary" : "glass"} onClick={onDone}>
          {allDone ? "서재로" : first ? "나중에 하기" : "닫기"}
        </Button>
      </footer>
    </section>
  );
}
