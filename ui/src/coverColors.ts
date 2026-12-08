// 표지에서 배경 빛으로 쓸 색을 뽑는다 (화면 없이 node로 시험할 수 있게 따로 둔다: tests/test_backdrop.py).

export type Rgb = [number, number, number];

/** 표지에서 빛으로 쓸 색 셋. 채도가 있는 픽셀이 거의 없으면 null (흑백 표지). */
export function coverColors(px: Uint8ClampedArray): Rgb[] | null {
  const buckets = new Map<number, { w: number; r: number; g: number; b: number }>();
  let colorful = 0;
  const n = px.length / 4;
  for (let i = 0; i < px.length; i += 4) {
    const [r, g, b] = [px[i], px[i + 1], px[i + 2]];
    const max = Math.max(r, g, b);
    const min = Math.min(r, g, b);
    const sat = max === 0 ? 0 : (max - min) / max;
    if (sat < 0.25 || max < 40) continue; // 흰 종이·검은 선·회색 망점은 빼고 색만 센다
    colorful++;
    const h = hue(r, g, b, max, min);
    const key = Math.floor(h / 30); // 12칸
    const e = buckets.get(key) ?? { w: 0, r: 0, g: 0, b: 0 };
    const w = sat * (max / 255);
    buckets.set(key, { w: e.w + w, r: e.r + r * w, g: e.g + g * w, b: e.b + b * w });
  }
  if (colorful / n < 0.04) return null;
  const top = [...buckets.values()].sort((a, b) => b.w - a.w).slice(0, 3);
  const cols = top.map((e) => [e.r / e.w, e.g / e.w, e.b / e.w] as Rgb);
  while (cols.length < 3) cols.push(cols[cols.length - 1]);
  return cols;
}

function hue(r: number, g: number, b: number, max: number, min: number): number {
  const d = max - min || 1;
  const h = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return (h * 60 + 360) % 360;
}

/** 빛으로 쓸 수 있게 밝기를 맞춘다: 어두운 화면에서는 어둡고 깊게, 밝은 화면에서는 옅게. */
export function glow([r, g, b]: Rgb, dark: boolean): string {
  const max = Math.max(r, g, b) / 255;
  const min = Math.min(r, g, b) / 255;
  const l = (max + min) / 2;
  const s = max === min ? 0 : (max - min) / (1 - Math.abs(2 * l - 1));
  const h = hue(r, g, b, max * 255, min * 255);
  const sat = Math.round(Math.min(0.7, Math.max(0.35, s)) * 100);
  return `hsl(${Math.round(h)} ${sat}% ${dark ? 24 : 84}%)`;
}
