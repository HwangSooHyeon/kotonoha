"""DMG 창 배경 만들기: 남색 빛 배경 + 배너 화살표(색을 뒤집어 흰 원·남색 화살표).

    uv run python packaging/macos/dmg/make_background.py

- 결과: background.png (660×400 pt) · background@2x.png. dmgbuild가 둘을 묶어 레티나용 TIFF로 넣는다.
- 배경이 남색인 이유: 사람이 고른 디자인(B)이다. macOS 26에서는 그림 배경이면 Finder가 라이트·다크 모드 모두
  이름을 검정으로 그렸다(2026-12-11). 옛 macOS는 다크 모드에서 흰색으로 그릴 수도 있어(확인 못 함) 두 색이 모두
  읽히는 남색으로 했다: 검정 약 3.9, 흰색 약 5.1 (2026-12-11 측정).
- 화살표: 소셜 프리뷰의 Arrow 층을 Figma에서 2배로 내보낸 그림(arrow-banner@2x.png, 그림자 포함 232px)
  (kotonoha-figma/scripts/35-banner-layers.tmpl.js). 배경이 남색이라 배너의 남색 원을 흰 원으로 뒤집는다.
- 자리는 settings.py와 같다: 앱 (170, 190) · Applications (490, 190), 화살표는 그 가운데.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).parent
W, H = 660, 400
ARROW_CENTER = (330, 190)  # 원의 중심 (settings.py 의 아이콘 높이와 같게)
ARROW_SCALE = 1.15  # 배너의 원 52pt → 약 60pt (128pt 아이콘 옆)
INDIGO = (87, 100, 242)  # 배너 화살표 원 색


def glow(k: int) -> Image.Image:
    im = Image.new("RGB", (W * k, H * k), (64, 92, 200))
    for cx, cy, rx, ry, col, a in [
        (40, 20, 300, 220, (92, 112, 240), 255),
        (660, 60, 260, 200, (120, 90, 200), 200),
        (330, 430, 320, 180, (40, 120, 190), 220),
    ]:
        mask = Image.new("L", im.size, 0)
        ImageDraw.Draw(mask).ellipse(((cx - rx) * k, (cy - ry) * k, (cx + rx) * k, (cy + ry) * k), fill=a)
        im.paste(Image.new("RGB", im.size, col), (0, 0), mask.filter(ImageFilter.GaussianBlur(90 * k)))
    return im


def inverted_arrow() -> tuple[Image.Image, tuple[float, float]]:
    """배너 화살표의 원·화살표 색을 맞바꾼다. 돌려주는 두 번째 값은 원의 중심(2배 픽셀)."""
    a = Image.open(HERE / "arrow-banner@2x.png").convert("RGBA")
    px = a.load()
    xs, ys = [], []
    for y in range(a.height):
        for x in range(a.width):
            r, g, b, al = px[x, y]
            if al == 0:
                continue
            if b > 200 and r < 200:  # 남색 원(가장자리의 섞인 색까지) → 흰색 쪽으로
                if al == 255:
                    xs.append(x)
                    ys.append(y)
                t = max(0.0, (r - INDIGO[0]) / (255 - INDIGO[0]))
                px[x, y] = tuple(255 - round((255 - c) * t) for c in INDIGO) + (al,)
            elif r > 200 and g > 200 and b > 200:  # 흰 화살표 → 남색
                px[x, y] = INDIGO + (al,)
    return a, ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)


def main() -> None:
    arrow, (acx, acy) = inverted_arrow()
    for k, name in ((1, "background.png"), (2, "background@2x.png")):
        im = glow(k).convert("RGBA")
        s = ARROW_SCALE * k / 2  # 화살표 그림은 2배 픽셀
        a = arrow.resize((round(arrow.width * s), round(arrow.height * s)), Image.LANCZOS)
        im.alpha_composite(a, (round(ARROW_CENTER[0] * k - acx * s), round(ARROW_CENTER[1] * k - acy * s)))
        im.convert("RGB").save(HERE / name, optimize=True)
    print("background.png, background@2x.png")


if __name__ == "__main__":
    main()
