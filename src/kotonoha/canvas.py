"""캔버스: 페이지 만화와 웹툰의 차이를 숨기는 이음매 (v1-plan 2.2).

아래쪽 모듈(시각 처리, 지우기, 식자)은 캔버스 좌표로만 일한다.
- 페이지 만화: 원본 이미지 1장 = 캔버스 1개
- 웹툰: 화마다 조각들을 위에서 아래로 이어 붙인 스트립 1개 (폭이 다른 조각은 오른쪽을 흰색으로 채운다)

불변 조건: write_back 결과는 원본 이미지와 경로(파일명), 크기가 같다. 형식도 같다(내보내기 설정으로 바꾸지 않으면). 스트립은 바뀐 조각만 돌려준다
(바뀌지 않은 조각은 내보낼 때 원본을 바이트 그대로 복사한다).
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
    def __init__(self, source: SourceImage | list[SourceImage], data: bytes | list[bytes] | None = None):
        """source: 원본 이미지 하나 또는 스트립의 조각들(위에서 아래로).
        data: 이미 읽어 둔 원본 바이트 (원본이 바뀌지 않았는지 확인하려고 먼저 읽은 경우)."""
        self.sources = source if isinstance(source, list) else [source]
        datas = data if isinstance(data, list) else [data] * len(self.sources)
        self._data: list[bytes | None] = list(datas)
        self._originals: list[Image.Image] | None = None

    @property
    def name(self) -> str:
        return str(self.sources[0].rel_path)

    @property
    def is_strip(self) -> bool:
        return len(self.sources) > 1

    def _open_all(self) -> list[Image.Image]:
        if self._originals is None:
            out = []
            for src, data in zip(self.sources, self._data, strict=True):
                im = Image.open(io.BytesIO(data if data is not None else src.read_bytes()))
                im.load()
                out.append(im)
            self._originals = out
        return self._originals

    def _open(self) -> Image.Image:
        return self._open_all()[0]

    def bounds(self) -> list[int]:
        """조각 경계 y (0, 첫 조각 끝, …, 전체 높이)."""
        ys = [0]
        for im in self._open_all():
            ys.append(ys[-1] + im.size[1])
        return ys

    def image(self) -> np.ndarray:
        """RGB uint8 (H, W, 3). 읽을 때마다 새 배열이라 고쳐도 원본에 영향이 없다."""
        ims = self._open_all()
        if len(ims) == 1:
            return np.array(rgb(ims[0]))
        w = max(im.size[0] for im in ims)
        out = np.full((sum(im.size[1] for im in ims), w, 3), 255, np.uint8)
        y = 0
        for im in ims:
            out[y : y + im.size[1], : im.size[0]] = np.array(rgb(im))
            y += im.size[1]
        return out

    @property
    def size(self) -> tuple[int, int]:
        ims = self._open_all()
        return max(im.size[0] for im in ims), sum(im.size[1] for im in ims)

    def windows(self, max_h: int | None = None) -> list[Window]:
        return [Window(0, self.size[1])]

    def write_back(self, edited: np.ndarray, opts=None) -> list[OutputImage]:
        """고친 캔버스를 원본과 같은 경로, 크기로 인코딩한다. 형식은 원본과 같게, 또는 내보내기 설정
        (export.ExportOptions의 image, quality)대로. 스트립은 조각 경계에서 다시 자르고, 픽셀이 바뀐 조각만 돌려준다."""
        image, quality = opts.encoding if opts is not None else ("same", 0)
        ims = self._open_all()
        w, h = self.size
        if edited.shape[:2] != (h, w):
            raise ValueError(f"size changed: {edited.shape[:2]} vs {(h, w)}")
        if len(ims) == 1:
            return [OutputImage(self.sources[0].rel_path, _encode_piece(edited, ims[0], image, quality))]
        out = []
        ys = self.bounds()
        for src, im, y0, y1 in zip(self.sources, ims, ys, ys[1:], strict=False):
            piece = edited[y0:y1, : im.size[0]]
            if np.array_equal(piece, np.array(rgb(im))):
                continue
            out.append(OutputImage(src.rel_path, _encode_piece(np.ascontiguousarray(piece), im, image, quality)))
        return out


WIDE = ("I;16", "I;16B", "I;16L", "I;16N", "I", "F")


def eight_bit(im: Image.Image) -> Image.Image:
    """16비트 흑백 PNG 같은 넓은 흑백(I;16, I, F)을 8비트 흑백으로. convert("RGB")는 255에서 잘라 거의 흰 페이지가 된다."""
    if im.mode not in WIDE:
        return im
    a = np.asarray(im).astype(np.float64)
    if im.mode.startswith("I;16") or (a.size and a.max() > 255):  # 16비트는 늘 0~65535. I·F는 값 범위로 짐작한다
        a = a / 257
    return Image.fromarray(np.clip(a, 0, 255).round().astype(np.uint8), "L")


def rgb(im: Image.Image) -> Image.Image:
    return eight_bit(im).convert("RGB")


def _encode_piece(edited: np.ndarray, orig: Image.Image, image: str = "same", quality: int = 0) -> bytes:
    out = Image.fromarray(edited, "RGB")
    has_alpha = orig.mode in ("LA", "RGBA") or (orig.mode == "P" and "transparency" in orig.info)
    if has_alpha:  # 투명도는 원본 그대로 둔다
        out = out.convert("RGBA")
        out.putalpha(orig.convert("RGBA").getchannel("A"))
    if orig.mode in ("L", "LA", *WIDE):
        out = out.convert("LA" if orig.mode == "LA" else "L")
    return encode(out, orig, image, quality)


FORMAT = {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP"}


def encode(img: Image.Image, orig: Image.Image, image: str = "same", quality: int = 0) -> bytes:
    """image: same(원본과 같은 형식) | png | jpeg | webp. quality 0은 원본에 맞춤: JPEG 원본을 JPEG로 쓰면
    원본의 양자화 표와 크로마 서브샘플링을 그대로 써서 원본과 같은 품질로 저장한다."""
    buf = io.BytesIO()
    fmt = FORMAT.get(image) or {"MPO": "JPEG"}.get(orig.format or "", orig.format) or "PNG"  # MPO: 폰 사진 JPEG
    icc = orig.info.get("icc_profile")
    exif = orig.info.get("exif") or b""  # 사진으로 찍은 페이지의 회전 정보(Orientation)를 남긴다: 안 그러면 고친 페이지만 눕는다
    if fmt != "PNG" or img.mode in WIDE:
        img = eight_bit(img)
    if fmt in ("PNG", "WEBP") and img.mode not in ("1", "L", "LA", "P", "RGB", "RGBA", *WIDE):
        img = img.convert("RGB")  # CMYK 등은 PNG·WebP로 쓸 수 없다
    if fmt == "JPEG":
        if img.mode not in ("L", "RGB"):  # JPEG에는 투명도가 없다: 흰 바탕에 얹는다
            rgba = img.convert("RGBA")
            img = Image.new("RGB", img.size, (255, 255, 255))
            img.paste(rgba, mask=rgba.getchannel("A"))
        if len(exif) > 65533:  # JPEG의 EXIF 칸에 들어가지 않는다 (PNG·WebP 원본에서 올 수 있다)
            exif = b""
        if quality == 0 and orig.format in ("JPEG", "MPO"):
            img.save(buf, "JPEG", qtables=orig.quantization, subsampling=JpegImagePlugin.get_sampling(orig),
                     icc_profile=icc, exif=exif)
        else:
            img.save(buf, "JPEG", quality=quality or 92, icc_profile=icc, exif=exif)
    elif fmt == "PNG":
        img.save(buf, "PNG", optimize=True, icc_profile=icc, exif=exif)
    elif fmt == "WEBP":
        img.save(buf, "WEBP", quality=quality or 92, method=4, icc_profile=icc, exif=exif)
    elif fmt == "AVIF":
        img.save(buf, "AVIF", quality=quality or 85)
    else:
        img.save(buf, fmt)
    return buf.getvalue()


def canvases(bundle) -> list[Canvas]:
    return [Canvas(src) for src in bundle.images]
