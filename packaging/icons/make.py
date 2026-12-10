"""앱 아이콘 만들기: Figma의 앱 아이콘 원본(app-icon-1024.png, 모서리 없는 1024px 정사각형)에서 운영체제별 파일을 만든다.

    uv run python packaging/icons/make.py

- icon.icns (macOS): Apple 앱 아이콘 틀. 1024 캔버스 가운데 824px 둥근 사각형 + 옅은 그림자 (다른 앱과 같은 크기로 보이게).
- icon.ico (Windows): 둥근 사각형을 캔버스에 가득. 16~256px.
- icon-512.png (Linux): AppImage·창 아이콘. Windows와 같은 모양.
- ui/public/app-icon.png: 로그인 확인 페이지(브라우저)의 168px 아이콘. 모서리 반지름 40 (Figma 화면과 같다).

원본을 바꾸면(Figma 51:309, kotonoha-figma/scripts/37-export-app-icon-1024.js) 이것을 다시 돌려 결과를 함께 커밋한다.
2026-12-11: 마스코트가 작다는 의견에 따라 원본을 마스코트 가운데 기준 1.4배 판으로 바꿨다 (Figma에도 반영, kotonoha-figma/scripts/39).
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

HERE = Path(__file__).parent
SS = 4  # 둥근 모서리를 매끄럽게: 4배로 그려 줄인다


def rounded_mask(size: int, radius: float) -> Image.Image:
    big = Image.new("L", (size * SS, size * SS), 0)
    ImageDraw.Draw(big).rounded_rectangle((0, 0, size * SS - 1, size * SS - 1), radius=radius * SS, fill=255)
    return big.resize((size, size), Image.LANCZOS)


def rounded(src: Image.Image, size: int, radius_ratio: float) -> Image.Image:
    body = src.resize((size, size), Image.LANCZOS).convert("RGBA")
    alpha = ImageChops.multiply(body.getchannel("A"), rounded_mask(size, size * radius_ratio))
    body.putalpha(alpha)
    return body


def macos(src: Image.Image) -> Image.Image:
    # Apple 앱 아이콘 틀 (macOS 11+): 1024 캔버스, 몸체 824px(가장자리 100px), 모서리 반지름 약 185px
    canvas = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    body = rounded(src, 824, 185.4 / 824)
    shadow = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    shade = Image.new("RGBA", (824, 824), (0, 0, 0, 77))  # 30%
    shade.putalpha(ImageChops.multiply(shade.getchannel("A"), body.getchannel("A")))
    shadow.alpha_composite(shade, (100, 110))
    canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(12)))
    canvas.alpha_composite(body, (100, 100))
    return canvas


def main() -> None:
    src = Image.open(HERE / "app-icon-1024.png").convert("RGBA")
    assert src.size == (1024, 1024), src.size
    mac = macos(src)
    if shutil.which("iconutil"):  # macOS: 16~1024px 열 가지 모두 (Pillow는 16·32px 1배를 빼먹는다)
        with tempfile.TemporaryDirectory() as tmp:
            iconset = Path(tmp) / "icon.iconset"
            iconset.mkdir()
            for s in (16, 32, 128, 256, 512):
                mac.resize((s, s), Image.LANCZOS).save(iconset / f"icon_{s}x{s}.png")
                mac.resize((s * 2, s * 2), Image.LANCZOS).save(iconset / f"icon_{s}x{s}@2x.png")
            subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(HERE / "icon.icns")], check=True)
    else:
        mac.save(HERE / "icon.icns")
    flat = rounded(src, 1024, 30 / 132)  # Windows·Linux: 캔버스에 가득 찬 둥근 사각형 (Figma 아이콘과 같은 비율 30/132)
    flat.save(HERE / "icon.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    flat.resize((512, 512), Image.LANCZOS).save(HERE / "icon-512.png", optimize=True)
    rounded(src, 168, 40 / 168).save(HERE.parents[1] / "ui" / "public" / "app-icon.png", optimize=True)
    print("icon.icns, icon.ico, icon-512.png, ui/public/app-icon.png")


if __name__ == "__main__":
    main()
