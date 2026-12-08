// 띠의 검색. 서재가 아닌 화면에서 검색하면 서재를 그 위에 덮어 보이고(밑 화면은 그대로 살려 둔다), 검색어를 지우면
// 덮개만 걷는다: 밑 화면이 편집 중이던 것·고른 영역·스크롤까지 그대로 돌아온다 (내비게이션의 pop처럼).
// 검색 결과에서 작품을 열거나 다른 화면으로 옮기면 덮개와 밑 화면을 함께 바꾼다 (App.tsx setView).

/** 검색어와 견줄 꼴: 대소문자·전각/반각을 가리지 않고, 띄어쓰기와 문장 부호는 뺀다 ("Black Jack" = "blackjack"). */
export function searchKey(t: string): string {
  return t.normalize("NFKC").toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
}

/** 제목·지은이, 그리고 작품 분석이 정한 다른 언어 제목·지은이(names)에 검색어가 들어 있는가.
 *  원문 제목(ブラックジャックによろしく)을 「블랙잭」이나 「black jack」으로도 찾게 한다. */
export function matches(w: { title: string; author?: string; names?: string[] }, query: string): boolean {
  const q = searchKey(query);
  return !q || [w.title, w.author ?? "", ...(w.names ?? [])].some((t) => searchKey(t).includes(q));
}

/** 검색어가 q로 바뀔 때 서재를 덮어 보일지. kind: 밑에 있는(덮개가 아닌) 화면. */
export function searchOver(kind: string, q: string): boolean {
  return !!q && kind !== "library";
}
