// 일본어 줄바꿈: 일본어는 띄어쓰기가 없어 브라우저가 아무 글자 사이에서나 꺾는다 (サイ|ズ, 組|み合わせ).
// 단어 나누기(Intl.Segmenter, 웹뷰 내장)로 낱말을 찾고, 조사·어미(히라가나만인 조각)와 문장부호는 앞 낱말에,
// 복합어(作品分析, 吹き出し)는 서로 붙여 구절(文節에 가까운 덩어리)을 만든 뒤, 구절 사이에만 줄바꿈 기회(ZWSP)를
// 넣는다. CSS는 word-break: keep-all이라 그 밖의 자리에서는 꺾지 않는다 (styles.css html).
// 한글이 섞인 글은 띄어쓰기로 꺾으므로 그대로 둔다.
const JA = /[\u3040-\u30ff\u3400-\u9fff]/;
const HANGUL = /[\uac00-\ud7a3\u1100-\u11ff\u3130-\u318f]/;
const HIRA = /^[\u3040-\u309f\u30fc]+$/; // 히라가나(와 장음)만: 조사·어미·보조 동사
const NOUN = /[\u30a0-\u30ff\u3400-\u9fff]/; // 가타카나·한자
const KATA = /[\u30a0-\u30ff]/; // 가타카나
// 한자 + 오쿠리가나 한 글자 (吹き, 読み)로 끝나면 뒤 한자와 한 낱말일 수 있다. 조사(の, を…)로 끝나면 아니다
const OKURI = /[\u3400-\u9fff][\u3040-\u309f]$/;
const PARTICLE = /[のをがはにでとへもやかね]$/;
const OPEN = /[「『（(【［[〈《“‘]$/; // 여는 괄호는 뒤 구절에 붙인다
const STOP = /[。、！？!?．，]$/; // 문장부호 뒤의 히라가나 낱말(その)은 새 구절
const ZWSP = "\u200b";

const seg: Intl.Segmenter | null =
  typeof Intl !== "undefined" && "Segmenter" in Intl ? new Intl.Segmenter("ja", { granularity: "word" }) : null;
const cache = new Map<string, string>();

export function phrase(s: string): string {
  if (!seg || !s || !JA.test(s) || HANGUL.test(s)) return s;
  // 이미 꺾은 글이 다른 문구 안에 들어오면(m.cantImport(errText(e))) 기회를 지우고 처음부터: 두 번 넣지 않는다
  if (s.includes(ZWSP)) s = s.split(ZWSP).join("");
  const hit = cache.get(s);
  if (hit !== undefined) return hit;
  const parts: string[] = [];
  for (const { segment, isWordLike } of seg.segment(s)) {
    const last = parts.length - 1;
    const prev = last >= 0 ? parts[last] : "";
    const space = /^\s+$/.test(segment);
    const opening = !isWordLike && OPEN.test(segment);
    const glue =
      last >= 0 &&
      !space &&
      !opening &&
      !/\s$/.test(prev) &&
      (OPEN.test(prev) || // 여는 괄호 바로 뒤
        (!isWordLike && !opening) || // 문장부호·기호
        (HIRA.test(segment) && !STOP.test(prev)) || // 조사·어미
        (NOUN.test(prev.slice(-1)) && NOUN.test(segment[0])) || // 복합어 (作品分析, 元ファイル)
        (/[A-Za-z0-9]$/.test(prev) && KATA.test(segment[0])) || // 로마자 + 가타카나 (APIキー)
        (OKURI.test(prev) && !PARTICLE.test(prev) && /^[\u3400-\u9fff]/.test(segment)) || // 吹き出し, 読み取る
        (/[0-9０-９]$/.test(prev) && JA.test(segment[0])) || // 숫자 뒤 단위 (2巻)
        (/(第|[0-9０-９][/／:：.．])$/.test(prev) && /^[0-9０-９]/.test(segment))); // 第3版, 1/2
    if (glue) parts[last] = prev + segment;
    else parts.push(segment);
  }
  const out = parts.reduce((acc, p) => (acc && !/\s$/.test(acc) && !/^\s/.test(p) ? acc + ZWSP + p : acc + p), "");
  if (cache.size > 2000) cache.clear();
  cache.set(s, out);
  return out;
}

/** 문구 묶음의 일본어 값에 phrase를 입힌다: 글은 바로, 함수는 결과가 글이면, 객체·배열은 안쪽까지 */
export function phraseDeep<T>(v: T): T {
  if (typeof v === "string") return phrase(v) as T;
  if (typeof v === "function") {
    const f = v as unknown as (...a: unknown[]) => unknown;
    return ((...a: unknown[]) => phraseDeep(f(...a))) as T;
  }
  if (Array.isArray(v)) return v.map(phraseDeep) as T;
  // React 요소(JSX)는 건드리지 않는다
  if (v && typeof v === "object" && Object.getPrototypeOf(v) === Object.prototype && !("$$typeof" in v)) {
    return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, phraseDeep(x)])) as T;
  }
  return v;
}

/** 파일 경로: 폴더 구분자(/, \\) 뒤에서만 꺾는다 (번|역처럼 이름 가운데서 꺾지 않게). 이름이 칸보다 길면 그 안에서 끊는다 */
export function pathBreaks(p: string): string {
  return p.replace(/([/\\])(?=.)/g, "$1" + ZWSP);
}

/** 두 결과 경로가 같은 곳인가. 엔진이 이름이 겹쳐 붙인 " (2)"는 빼고 견준다 (미리보기는 그것을 모른다).
 *  구분자는 /·\ 를 같게, 겹친 것은 하나로 본다 (적어 넣은 「C:/x」와 엔진의 「C:\x」, 「out//이름」) */
export function sameOutput(a: string, b: string): boolean {
  const norm = (p: string) =>
    p.replace(/[/\\]+/g, "/").replace(/\/$/, "").replace(/ \(\d+\)(?=(\.[^./]*)?$)/, "");
  return norm(a) === norm(b);
}
