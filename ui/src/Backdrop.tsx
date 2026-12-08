// 배경. 설정에서 셋 중 하나를 고른다(src/kotonoha/backdrop.py).
// - 표지 따라가기: 작품 화면·설정집에서는 그 작품 표지를 크게 흐려 깔고, 결과 보기에서는 표지의 색만 가져와 기본 배경의
//   빛 자리를 물들인다(만화를 판단하는 화면이라 그림을 깔지 않는다). 서재·설정은 기본 배경.
//   표지가 흑백이면(만화 페이지가 표지인 경우가 많다) 둘 다 기본 배경 그대로 둔다: 흐린 흑백은 회색 덩어리가 된다.
// - 내 이미지: 고른 이미지를 모든 화면에 깐다. 결과 보기만은 같은 이유로 이미지의 색만 쓴다.
// - 기본: 아무것도 깔지 않는다.
import { useEffect, useState } from "react";
import { imageUrl, type Status, useWork } from "./api";
import { coverColors, glow, type Rgb } from "./coverColors";

export type BackdropMode = "cover" | "tint" | "none";

function useDark(): boolean {
  const q = "(prefers-color-scheme: dark)";
  const [dark, setDark] = useState(() => window.matchMedia(q).matches);
  useEffect(() => {
    const mq = window.matchMedia(q);
    const on = () => setDark(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return dark;
}

function useCoverColors(src: string | null): Rgb[] | null {
  const [cols, setCols] = useState<Rgb[] | null>(null);
  useEffect(() => {
    setCols(null);
    if (!src) return;
    let alive = true;
    const img = new Image();
    img.onload = () => {
      const c = document.createElement("canvas");
      c.width = c.height = 40;
      const ctx = c.getContext("2d", { willReadFrequently: true });
      if (!ctx || !alive) return;
      ctx.drawImage(img, 0, 0, 40, 40);
      setCols(coverColors(ctx.getImageData(0, 0, 40, 40).data));
    };
    img.src = src;
    return () => {
      alive = false;
    };
  }, [src]);
  return cols;
}

/** 고른 배경 이미지의 주소. 판(v)이 바뀌면 새로 받는다. */
export function backdropImageUrl(v: number): string {
  return `${imageUrl("/backdrop/image", 0)}&v=${v}`;
}

export function Backdrop({ workId, mode, pref }: { workId: number; mode: BackdropMode; pref: Status["backdrop"] }) {
  const follow = pref.mode === "cover" && mode !== "none"; // 표지를 따라가는 화면
  const mine = pref.mode === "image" && pref.image ? backdropImageUrl(pref.image) : null; // 고른 이미지 (모든 화면)
  const { data: work } = useWork(follow ? workId : -1);
  const cover = follow && work?.cover ? work.cover : null;
  const dark = useDark();
  const colors = useCoverColors(mine ?? (cover ? imageUrl(`/canvases/${cover}/image`, 160) : null));
  // 결과 보기(tint)는 그림 없이 색만. 그 밖에는 고른 이미지(흑백이어도), 아니면 색이 있는 표지
  const picture =
    mode === "tint" ? null : (mine ?? (mode === "cover" && cover && colors ? imageUrl(`/canvases/${cover}/image`, 480) : null));
  useEffect(() => {
    // 그림이 깔린 동안: 밝은 모드에서 흐린 글자를 진하게 한다 (styles.css :root[data-backdrop])
    document.documentElement.toggleAttribute("data-backdrop", !!picture);
    return () => document.documentElement.removeAttribute("data-backdrop");
  }, [picture]);
  if (mode === "tint") {
    if (!colors) return null; // 흑백이면 기본 배경
    const [a, b, c] = colors.map((x) => glow(x, dark));
    const bg =
      `radial-gradient(1100px 620px at 8% -12%, ${a} 0%, transparent 62%),` +
      `radial-gradient(900px 520px at 108% 4%, ${b} 0%, transparent 58%),` +
      `radial-gradient(800px 600px at 50% 120%, ${c} 0%, transparent 60%)`;
    return <div className="backdrop tint" aria-hidden key={mine ?? cover ?? 0} style={{ background: `${bg}, var(--bg)` }} />;
  }
  if (!picture) return null;
  return (
    <div className="backdrop" aria-hidden key={picture}>
      <img src={picture} alt="" />
    </div>
  );
}
