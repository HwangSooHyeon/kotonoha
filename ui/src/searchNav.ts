// 띠의 검색과 화면 옮기기. 다른 화면에서 검색을 시작하면 서재로 가고, 서재에 있는 채로 검색어를 지우면
// 검색을 시작한 화면으로 돌아간다. 검색 결과에서 다른 화면으로 옮겼으면 돌아가지 않는다 (그 화면이 새 자리다).
type Kinded = { kind: string };

/** 검색어가 q로 바뀔 때: 옮겨 갈 화면(없으면 null)과 기억해 둘 "검색을 시작한 화면". */
export function searchStep<V extends Kinded>(view: V, q: string, from: V | null, library: V): { go: V | null; from: V | null } {
  if (q) return view.kind === "library" ? { go: null, from } : { go: library, from: view };
  return { go: from && view.kind === "library" ? from : null, from: null };
}

/** 화면이 바뀔 때: 서재를 떠났으면 시작한 화면은 잊는다. */
export function forgetOnLeave<V extends Kinded>(view: V, from: V | null): V | null {
  return view.kind === "library" ? from : null;
}
