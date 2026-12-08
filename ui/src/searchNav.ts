// 띠의 검색. 서재가 아닌 화면에서 검색하면 서재를 그 위에 덮어 보이고(밑 화면은 그대로 살려 둔다), 검색어를 지우면
// 덮개만 걷는다: 밑 화면이 편집 중이던 것·고른 영역·스크롤까지 그대로 돌아온다 (내비게이션의 pop처럼).
// 검색 결과에서 작품을 열거나 다른 화면으로 옮기면 덮개와 밑 화면을 함께 바꾼다 (App.tsx setView).

/** 검색어가 q로 바뀔 때 서재를 덮어 보일지. kind: 밑에 있는(덮개가 아닌) 화면. */
export function searchOver(kind: string, q: string): boolean {
  return !!q && kind !== "library";
}
