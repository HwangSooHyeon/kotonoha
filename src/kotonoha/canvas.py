"""캔버스: 페이지 만화와 웹툰의 차이를 숨기는 이음매 (v1-plan 2.2).

아래쪽 모듈(시각 처리, 지우기, 식자)은 캔버스 좌표로만 일한다.
M1은 페이지 만화만: 원본 이미지 1장 = 캔버스 1개. 웹툰 스트립 캔버스는 M6에서 같은 인터페이스로 붙인다.

불변 조건: write_back 결과는 원본 이미지와 개수, 경로(파일명), 크기, 형식이 같다.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import PurePosixPath

import numpy as np
from PIL import Image, JpegImagePlugin

from .importing import SourceImage


@dataclass(frozen=True)
class Window:
    """감지와 AI 호출에 쓰는 캔버스의 한 부분 (y0..y1). 페이지 만화는 캔버스 전체 하나."""

    y0: int
    y1: int


@dataclass(frozen=True)
class OutputImage:
    rel_path: PurePosixPath
    data: bytes


class Canvas:
    def __init__(self, source: SourceImage, data: bytes | None = None):
        """data: 이미 읽어 둔 원본 바이트 (원본이 바뀌지 않았는지 확인하려고 먼저 읽은 경우)."""
        self.sources = [source]
        self._data = data
        self._original: Image.Image | None = None

    @property
    def name(self) -> str:
        return str(self.sources[0].rel_path)

    def _open(self) -> Image.Image:
        if self._original is None:
            data = self._data if self._data is not None else self.sources[0].read_bytes()
            self._original = Image.open(io.BytesIO(data))
            self._original.load()
        return self._original

    def image(self) -> np.ndarray:
        """RGB uint8 (H, W, 3). 읽을 때마다 새 배열이라 고쳐도 원본에 영향이 없다."""
        return np.array(self._open().convert("RGB"))

    @property
    def size(self) -> tuple[int, int]:
        return self._open().size

    def windows(self, max_h: int | None = None) -> list[Window]:
        return [Window(0, self.size[1])]

    def write_back(self, edited: np.ndarray) -> list[OutputImage]:
        """고친 캔버스를 원본과 같은 경로, 크기, 형식으로 인코딩한다."""
        orig = self._open()
        if edited.shape[:2] != (orig.size[1], orig.size[0]):
            raise ValueError(f"size changed: {edited.shape[:2]} vs {orig.size[::-1]}")
        out = Image.fromarray(edited, "RGB")
        has_alpha = orig.mode in ("LA", "RGBA") or (orig.mode == "P" and "transparency" in orig.info)
        if has_alpha:  # 투명도는 원본 그대로 둔다
            out = out.convert("RGBA")
            out.putalpha(orig.convert("RGBA").getchannel("A"))
        if orig.mode in ("L", "LA"):
            out = out.convert(orig.mode)
        return [OutputImage(self.sources[0].rel_path, _encode_like(out, orig))]


def _encode_like(img: Image.Image, orig: Image.Image) -> bytes:
    buf = io.BytesIO()
    fmt = orig.format or "PNG"
    if fmt == "JPEG":
        # 원본의 양자화 표와 크로마 서브샘플링을 그대로 써서 원본과 같은 품질로 저장한다
        img.save(buf, "JPEG", qtables=orig.quantization, subsampling=JpegImagePlugin.get_sampling(orig),
                 icc_profile=orig.info.get("icc_profile"))
    elif fmt == "PNG":
        img.save(buf, "PNG", optimize=True, icc_profile=orig.info.get("icc_profile"))
    elif fmt == "WEBP":
        img.save(buf, "WEBP", quality=92, method=4)
    elif fmt == "AVIF":
        img.save(buf, "AVIF", quality=85)
    else:
        img.save(buf, fmt)
    return buf.getvalue()


def canvases(bundle) -> list[Canvas]:
    return [Canvas(src) for src in bundle.images]
