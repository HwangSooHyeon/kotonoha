"""배경 이미지: 사용자가 고른 이미지를 앱 데이터 폴더에 줄여 복사해 둔다(원본을 옮기거나 지워도 남게).

배경 방식(설정 backdrop)은 셋이다.
- cover: 작품 화면·설정집은 그 작품 표지, 결과 보기는 표지 색(흑백 표지·서재·설정은 기본 배경)
- image: 고른 이미지를 모든 화면에 흐려 깐다. 결과 보기만은 그림 대신 이미지의 색을 빛에 쓴다
- none: 기본 배경
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
from pathlib import Path

MODES = ("cover", "image", "none")
MAX_SIDE = 1600  # 크게 흐려 깔기만 하므로 이보다 클 필요가 없다
MAX_BYTES = 80 * 1024 * 1024


def image_path() -> Path:
    from .assets import data_dir

    return data_dir() / "backdrop.jpg"


def version() -> int | None:
    """지금 이미지의 판(바뀌면 화면이 새로 받는다). 없으면 None."""
    try:
        return image_path().stat().st_mtime_ns
    except OSError:
        return None


def _readable(src: Path, tmp: Path) -> Path:
    """Pillow가 읽을 수 있는 파일. macOS의 HEIC(아이폰·Mac 사진 기본 형식)는 시스템의 sips로 JPEG로 바꿔 읽는다
    (HEIC를 읽는 라이브러리 libheif는 LGPL이라 넣지 않는다: ADR-0003)."""
    if sys.platform != "darwin" or src.suffix.lower() not in (".heic", ".heif"):
        return src
    out = tmp / "converted.jpg"
    try:
        r = subprocess.run(["/usr/bin/sips", "-s", "format", "jpeg", str(src), "--out", str(out)],
                           capture_output=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return src
    return out if r.returncode == 0 and out.exists() else src


def save(src: Path) -> int:
    """src를 읽어 줄인 JPEG로 저장한다. 이미지가 아니면 ValueError (저장해 둔 것은 그대로)."""
    from PIL import Image, ImageOps

    try:
        if src.stat().st_size > MAX_BYTES:
            raise ValueError("image is too large")
        with tempfile.TemporaryDirectory() as tmp, Image.open(_readable(src, Path(tmp))) as im:
            im.draft("RGB", (MAX_SIDE, MAX_SIDE))  # JPEG는 줄여서 읽는다
            im = ImageOps.exif_transpose(im)
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                flat = Image.new("RGB", im.size, (128, 128, 128))  # 투명한 곳은 중간 회색
                flat.paste(im, mask=im.getchannel("A"))
                im = flat
            im = im.convert("RGB")
            im.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=88)
    except (OSError, Image.DecompressionBombError) as e:  # 이미지가 아님 · 깨짐 · 너무 큼
        raise ValueError(f"not an image: {e}") from e
    dst = image_path()
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.name}.part")
    tmp.write_bytes(buf.getvalue())
    os.replace(tmp, dst)
    return version() or 0


def remove() -> None:
    image_path().unlink(missing_ok=True)
