// 창 맨 위 띠. macOS 앱 창에서는 신호등이 이 띠 안에 있고(titlebar.py), 띠의 빈 곳을 끌면 창이 움직인다.
// 웹뷰는 창을 끌 줄 모르므로, 띠 안에서 눌러 쓰는 것(버튼·메뉴)의 자리를 앱에 미리 알려 둔다. 누르는 순간의
// 판단은 앱이 그 자리표로 바로 한다 (포인터를 따라 신호를 보내면 빨리 옮겨 누를 때 신호가 늦어 버튼이 끌기로 먹힌다).
import { useEffect, useState, type RefObject } from "react";

type Rect = [number, number, number, number]; // x, y, 너비, 높이 (창 왼쪽 위 기준, CSS px = pt)
type BandApi = { api?: { drag_zone?: (holes: Rect[] | null) => unknown } };

// 눌러서 쓰는 것들. 이 위에서는 창을 끌지 않는다.
const NO_DRAG = 'button, a, input, select, textarea, label, [role="button"], .menu, .popover, [data-no-drag]';
// 띠를 덮는 것 (시트의 어두운 막). 열려 있으면 띠 어디서도 끌지 않는다.
const COVER = ".scrim, .drop-overlay";

export const insetFrame = () => document.documentElement.dataset.frame === "inset";

/** 띠 안에서 끌지 않을 자리들. 띠가 덮여 있으면 null (어디서도 끌지 않는다). */
export function dragHoles(band: Element, doc: Document = document): Rect[] | null {
  if (doc.querySelector(COVER)) return null;
  const holes: Rect[] = [];
  for (const el of band.querySelectorAll(NO_DRAG)) {
    const r = el.getBoundingClientRect();
    if (r.width > 0 && r.height > 0) holes.push([r.x, r.y, r.width, r.height]);
  }
  return holes;
}

export function useDragZone(band: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const el = band.current;
    if (!insetFrame() || !el) return;
    let frame = 0;
    let last = "";
    const report = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const holes = dragHoles(el);
        const key = JSON.stringify(holes);
        if (key === last) return;
        const api = (window.pywebview as BandApi | undefined)?.api;
        if (!api?.drag_zone) return; // 아직 준비 전: pywebviewready에서 다시
        last = key;
        api.drag_zone(holes);
      });
    };
    report();
    const resize = new ResizeObserver(report);
    resize.observe(el);
    const inBand = new MutationObserver(report);
    inBand.observe(el, { subtree: true, childList: true, attributes: true, characterData: true });
    const covers = new MutationObserver(report);
    covers.observe(document.body, { subtree: true, childList: true });
    window.addEventListener("resize", report);
    window.addEventListener("pywebviewready", report);
    el.addEventListener("transitionend", report);
    return () => {
      cancelAnimationFrame(frame);
      resize.disconnect();
      inBand.disconnect();
      covers.disconnect();
      window.removeEventListener("resize", report);
      window.removeEventListener("pywebviewready", report);
      el.removeEventListener("transitionend", report);
    };
  }, [band]);
}

/** 내용이 띠 밑으로 스크롤됐는가 (그때만 띠에 흐림과 가는 줄이 생긴다). key가 바뀌면(화면 전환) 다시 잰다. */
export function useScrolledUnder(scroller: RefObject<HTMLElement | null>, key: unknown): boolean {
  const [under, setUnder] = useState(false);
  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const check = () => setUnder(el.scrollTop > 0);
    check();
    el.addEventListener("scroll", check, { passive: true });
    return () => el.removeEventListener("scroll", check);
  }, [scroller, key]);
  return under;
}
