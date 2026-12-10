// 화면 언어 (M8, product-decisions "언어"): 한국어, 영어, 일본어. 처음에는 운영체제 언어를 따르고, 설정에서 바꿀 수 있다.
//
// 문구는 쓰는 파일 옆에 둔다 (세 언어를 한곳에서 보며 고치게):
//   const M = msgs({ ko: { title: "서재", count: (n: number) => `작품 ${n}개` }, en: {...}, ja: {...} });
//   function Library() { const m = useT(M); return <h1>{m.title}</h1>; }
// 세 언어의 열쇠와 모양이 다르면 타입 검사에서 걸린다. 모듈 수준의 표(상태 이름 등)는 live(), 훅을 못 쓰는 함수는 tr().
import { useSyncExternalStore } from "react";
import { phraseDeep } from "./phrase";

export type UiLang = "ko" | "en" | "ja";
export const UI_LANGS: UiLang[] = ["ko", "en", "ja"];
/** 언어 이름은 그 언어로 쓴다 (모르는 언어로 바뀌어도 되돌아갈 수 있게) */
export const UI_LANG_NAME: Record<UiLang, string> = { ko: "한국어", en: "English", ja: "日本語" };
export const LOCALE: Record<UiLang, string> = { ko: "ko-KR", en: "en-US", ja: "ja-JP" };

/** 운영체제(웹뷰) 언어에서 고른다. 셋 다 아니면 영어 */
export function detectLang(): UiLang {
  for (const l of navigator.languages?.length ? navigator.languages : [navigator.language]) {
    const p = (l || "").slice(0, 2).toLowerCase();
    if (p === "ko" || p === "en" || p === "ja") return p;
  }
  return "en";
}

const STORE = "kotonoha.uiLang"; // 다음에 켤 때 엔진 설정을 받기 전에도 같은 언어로 (깜빡임 방지)
function saved(): UiLang | "" {
  try {
    const v = localStorage.getItem(STORE);
    return v === "ko" || v === "en" || v === "ja" ? v : "";
  } catch {
    return "";
  }
}

let current: UiLang = saved() || detectLang();
document.documentElement.lang = current;
const subs = new Set<() => void>();

/** choice "": 운영체제 언어를 따름 */
export function setUiLang(choice: UiLang | "") {
  try {
    if (choice) localStorage.setItem(STORE, choice);
    else localStorage.removeItem(STORE);
  } catch {
    /* 저장소를 쓸 수 없어도 화면은 바뀐다 */
  }
  const next = choice || detectLang();
  if (next === current) return;
  current = next;
  document.documentElement.lang = next;
  subs.forEach((f) => f());
}

export const uiLang = () => current;

export function useUiLang(): UiLang {
  return useSyncExternalStore(
    (f) => (subs.add(f), () => subs.delete(f)),
    () => current,
  );
}

export type Catalog<T> = { ko: T; en: NoInfer<T>; ja: NoInfer<T> };

/** 세 언어 문구 묶음. 모양(열쇠, 함수 인자)은 한국어 것을 따른다.
 *  일본어 문구에는 구절 사이에만 줄바꿈 기회를 넣는다 (phrase.ts: サイ|ズ처럼 낱말 가운데서 꺾이지 않게) */
export function msgs<T>(c: Catalog<T>): Catalog<T> {
  return { ...c, ja: phraseDeep(c.ja) };
}

/** 컴포넌트 안에서: 지금 화면 언어의 문구 (언어가 바뀌면 다시 그린다) */
export function useT<T>(c: Catalog<T>): T {
  return c[useUiLang()];
}

/** 훅을 쓸 수 없는 함수에서. 언어가 바뀌면 앱 전체가 다시 그려지므로 그때 다시 읽힌다 */
export function tr<T>(c: Catalog<T>): T {
  return c[current];
}

/** 모듈 수준의 표: 읽을 때마다 지금 언어의 값 (STATUS_LABEL[s], Object.entries(…) 모두 된다) */
export function live<T extends object>(cat: Catalog<T>): T {
  const c = msgs(cat);
  const now = () => c[current] as T;
  return new Proxy({} as T, {
    get: (_, k) => Reflect.get(now(), k),
    has: (_, k) => Reflect.has(now(), k),
    ownKeys: () => Reflect.ownKeys(now()),
    getOwnPropertyDescriptor: (_, k) => {
      const d = Reflect.getOwnPropertyDescriptor(now(), k);
      return d && { ...d, configurable: true };
    },
  });
}
