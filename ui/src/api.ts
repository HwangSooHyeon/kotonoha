// 엔진과의 통신. 토큰은 앱 창을 열 때 URL(?token=)로 받는다. 개발 중 브라우저에서 바로 열면 'dev'.
const params = new URLSearchParams(window.location.search);
const token = params.get("token") ?? "dev";

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: { ...(init?.headers ?? {}), "X-Kotonoha-Token": token },
  });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return (await res.json()) as T;
}

export type Health = { name: string; version: string; python: string; platform: string; frozen: boolean };
