import { useEffect, useState } from "react";
import { api, type Health } from "./api";

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Health>("/health").then(setHealth, (e: Error) => setError(e.message));
  }, []);

  return (
    <main className="shell">
      <header className="glass bar">
        <span className="wordmark">言の葉 Kotonoha</span>
      </header>
      <section className="glass card" data-engine={health ? "ok" : error ? "error" : "pending"}>
        <h1>엔진 연결</h1>
        {health && (
          <p className="ok">
            ● {health.name} {health.version} · Python {health.python} · {health.platform}
            {health.frozen ? " · 배포본" : " · 개발"}
          </p>
        )}
        {error && <p className="err">● 엔진에 연결할 수 없어요: {error}</p>}
        {!health && !error && <p>확인 중…</p>}
      </section>
    </main>
  );
}
