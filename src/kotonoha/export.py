"""내보내기 (product-decisions "출력"): 번역한 묶음을 고른 형태와 이미지 포맷으로 쓴다.

    opts = ExportOptions.parse({"form": "cbz", "image": "same", "quality": 0, "scope": "changed", "folder": ""})
    out = output_path(bundle, "ko", opts)          # <원본 옆이나 고른 폴더>/<이름> [ko].cbz
    canvas.write_back(edited, opts)                # 바뀐 페이지를 고른 포맷으로 인코딩 (그릴 때)
    export(bundle, changed, out, opts, lang="ko")  # 나머지는 원본을 바이트 그대로 (scope=all이면 다시 저장)

- 원본은 덮어쓰지 않는다. 쓰는 도중에 실패해도 반쯤 쓴 출력이 남지 않게 임시 이름으로 쓴 뒤 바꿔치기한다.
- ComicInfo.xml이 있으면 언어 항목(LanguageISO)만 번역 언어로 바꾸고 나머지는 그대로 둔다. CBZ로 내보내는데
  ComicInfo.xml이 없으면 새로 만든다.
- PDF는 페이지마다 이미지 하나다. JPEG는 다시 압축하지 않고 그대로 넣고, 나머지는 무손실(Flate)로 넣는다.
"""

from __future__ import annotations

import io
import os
import re
import shutil
import struct
import tempfile
import zipfile
import zlib
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from xml.sax.saxutils import escape

from PIL import Image, ImageOps

from .canvas import OutputImage, eight_bit, encode
from .i18n import tr
from .importing import Bundle

FORMS = ("same", "folder", "zip", "cbz", "pdf")  # 묶음 형태
IMAGES = ("same", "png", "jpeg", "webp")  # 이미지 포맷
SCOPES = ("changed", "all")  # 바뀐 페이지만 다시 저장 / 전체 다시 저장
EXT = {"png": ".png", "jpeg": ".jpg", "webp": ".webp"}

ORIENTATION = 0x0112  # EXIF 회전 정보


@dataclass(frozen=True)
class ExportOptions:
    form: str = "same"
    image: str = "same"
    quality: int = 0  # 0: 원본에 맞춤 (JPEG 원본이면 원본 양자화 표) / 1~100
    scope: str = "changed"
    folder: str = ""  # 출력 위치. 비어 있으면 원본 옆

    @classmethod
    def parse(cls, d: Mapping | None) -> ExportOptions:
        """화면·저장소에서 온 값을 검사한다. 모르는 값이면 ValueError."""
        d = d or {}
        try:
            o = cls(str(d.get("form") or "same"), str(d.get("image") or "same"), int(d.get("quality") or 0),
                    str(d.get("scope") or "changed"), str(d.get("folder") or ""))
        except (TypeError, ValueError) as e:
            raise ValueError(f"bad export options: {e}") from e
        if o.form not in FORMS or o.image not in IMAGES or o.scope not in SCOPES or not 0 <= o.quality <= 100:
            raise ValueError(f"bad export options: {dict(d)}")
        if o.form == "pdf" and o.image == "webp":
            raise ValueError(tr("PDF에는 WebP 이미지를 넣을 수 없습니다.", "A PDF can't hold WebP images.",
                                 "PDFにはWebP画像を入れられません。"))
        if o.folder and not Path(o.folder).is_absolute():
            raise ValueError(tr("저장할 폴더는 전체 경로로 적어 주세요 (예: /Users/…).",
                                 "Enter the full path of the folder to save to (e.g. /Users/…).",
                                 "保存先フォルダーはフルパスで入力してください(例: /Users/…)。"))
        return o

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def encoding(self) -> tuple[str, int]:
        """바뀌면 다 그린 페이지를 다시 그려야 하는 부분 (그릴 때 이 포맷으로 인코딩한다)."""
        return self.image, self.quality

    def reencodes(self) -> bool:
        """원본 그대로가 아닌 인코딩인가 (전체 다시 저장일 때 바뀌지 않은 페이지도 다시 쓴다)."""
        return self.image != "same" or self.quality != 0


def container(bundle: Bundle, opts: ExportOptions) -> str:
    """folder | zip | pdf"""
    if opts.form == "same":
        return "folder" if bundle.kind == "folder" else "zip"
    return {"folder": "folder", "zip": "zip", "cbz": "zip", "pdf": "pdf"}[opts.form]


def output_path(bundle, target_lang: str, opts: ExportOptions | None = None) -> Path:
    """`<원본 옆이나 고른 폴더>/<이름> [<번역 언어>]<확장자>`. bundle: source와 kind가 있는 것 (묶음이나 저장소 행)."""
    opts = opts or ExportOptions()
    src = bundle.source
    stem = src.name if bundle.kind == "folder" else src.stem
    suffix = {"same": "" if bundle.kind == "folder" else src.suffix, "folder": "", "zip": ".zip", "cbz": ".cbz",
              "pdf": ".pdf"}[opts.form]
    base = Path(opts.folder) if opts.folder else src.parent
    return base / f"{stem} [{target_lang}]{suffix}"


def default_output(bundle: Bundle, target_lang: str) -> Path:
    return output_path(bundle, target_lang)


def out_name(rel: PurePosixPath, opts: ExportOptions) -> PurePosixPath:
    """다시 인코딩한 페이지의 출력 이름 (포맷을 바꾸면 확장자만 바뀐다)."""
    return rel if opts.image == "same" else rel.with_suffix(EXT[opts.image])


def export(bundle: Bundle, changed: Mapping[PurePosixPath, bytes | Path], out: Path,
           opts: ExportOptions | None = None, lang: str = "", title: str = "") -> Path:
    """changed: 바뀐 이미지의 원본 경로 → 그릴 때 인코딩한 바이트, 또는 그 바이트를 담은 파일.
    나머지는 원본을 복사한다(전체 다시 저장이면 고른 포맷으로 다시 인코딩)."""
    opts = opts or ExportOptions()
    out = Path(out)
    if out.resolve() == bundle.source.resolve():
        raise ValueError(tr("원본을 덮어쓸 수 없습니다. 다른 위치를 골라 주세요.",
                             "Can't overwrite the original. Choose another location.",
                             "元ファイルは上書きできません。別の場所を選んでください。"))
    out.parent.mkdir(parents=True, exist_ok=True)
    kind = container(bundle, opts)
    files = _files(bundle, changed, opts, lang, title, pages_only=kind == "pdf")
    if kind == "folder":
        # 임시 폴더에 다 쓴 뒤 바꿔치기: 중간에 실패해도 반쯤 쓴 출력이 남지 않는다
        tmp = Path(tempfile.mkdtemp(dir=out.parent, prefix=f".{out.name}.part-"))
        try:
            for n, data in files:
                dest = tmp.joinpath(*n.parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
            if out.exists():
                shutil.rmtree(out) if out.is_dir() else out.unlink()
            tmp.rename(out)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return out
    tmp = out.with_name(f".{out.name}.part")
    try:
        if kind == "zip":
            with zipfile.ZipFile(tmp, "w") as z:
                for n, data in files:
                    # 이미지는 이미 압축된 형식이라 다시 압축하지 않는다
                    z.writestr(str(n), data, compress_type=zipfile.ZIP_STORED if _is_image(n) else zipfile.ZIP_DEFLATED)
        else:
            with tmp.open("wb") as f:
                pdf = _Pdf(f)
                for _, data in files:
                    pdf.page(data)
                pdf.close()
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)
    return out


def collect(outputs: list[OutputImage]) -> dict[PurePosixPath, bytes]:
    return {o.rel_path: o.data for o in outputs}


def _is_image(n: PurePosixPath) -> bool:
    return n.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".avif"}


def _files(bundle: Bundle, changed: Mapping[PurePosixPath, bytes | Path], opts: ExportOptions, lang: str,
           title: str, pages_only: bool) -> Iterator[tuple[PurePosixPath, bytes]]:
    """출력할 (이름, 바이트)를 읽는 순서대로. 하나씩 읽어 메모리에 한꺼번에 올리지 않는다."""
    used: set[str] = set()

    def unique(n: PurePosixPath) -> PurePosixPath:
        # 포맷을 바꾸면 a.png와 a.jpg가 둘 다 a.webp가 될 수 있다: 뒤의 것은 원래 확장자를 이름에 남긴다.
        # 대소문자만 다른 이름(P1.png, p1.png)도 macOS·Windows에서는 같은 파일이다
        if str(n).casefold() in used:
            n = n.with_name(f"{n.stem}_{n.suffix.lstrip('.')}{n.suffix}")
        k = 2
        while str(n).casefold() in used:
            n = n.with_name(f"{n.stem}_{k}{n.suffix}")
            k += 1
        used.add(str(n).casefold())
        return n

    for n in bundle.names:
        if n in changed:
            v = changed[n]
            yield unique(out_name(n, opts)), (v.read_bytes() if isinstance(v, Path) else v)
        elif opts.scope == "all" and opts.reencodes():
            yield unique(out_name(n, opts)), _reencode(bundle.read(n), opts)
        else:
            yield unique(n), bundle.read(n)
    if pages_only:
        return
    has_info = False
    for n in bundle.other_files():
        data = bundle.read(n)
        if n.name.lower() == "comicinfo.xml":
            has_info = True
            data = comic_info(data, lang) if lang else data
        yield unique(n), data
    if opts.form == "cbz" and not has_info and lang:
        yield unique(PurePosixPath("ComicInfo.xml")), comic_info(None, lang, title)


def _reencode(data: bytes, opts: ExportOptions) -> bytes:
    with Image.open(io.BytesIO(data)) as im:
        im.load()
        return encode(im, im, opts.image, opts.quality)


# ---------- ComicInfo.xml ----------
_LANG = re.compile(r"<LanguageISO\s*/>|<LanguageISO>[^<]*</LanguageISO>")


def comic_info(data: bytes | None, lang: str, title: str = "") -> bytes:
    """LanguageISO만 바꾼다. 다른 항목과 서식은 바이트 그대로 둔다. data가 없으면 최소한의 ComicInfo를 만든다."""
    tag = f"<LanguageISO>{escape(lang)}</LanguageISO>"
    if data is None:
        body = (f"  <Title>{escape(title)}</Title>\n" if title else "") + f"  {tag}\n"
        return ('<?xml version="1.0" encoding="utf-8"?>\n<ComicInfo xmlns:xsd="http://www.w3.org/2001/XMLSchema" '
                f'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n{body}</ComicInfo>\n').encode()
    try:
        doc = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data  # 읽을 수 없으면 그대로 둔다
    bom = data.startswith(b"\xef\xbb\xbf")
    if _LANG.search(doc):
        doc = _LANG.sub(tag, doc, count=1)
    elif "</ComicInfo>" in doc:
        doc = doc.replace("</ComicInfo>", f"  {tag}\n</ComicInfo>", 1)
    elif m := re.search(r"<ComicInfo(\s[^>]*)?/>", doc):
        doc = doc[: m.start()] + f"<ComicInfo{m.group(1) or ''}>\n  {tag}\n</ComicInfo>" + doc[m.end():]
    else:
        return data
    return (b"\xef\xbb\xbf" if bom else b"") + doc.encode("utf-8")


# ---------- PDF ----------
PDF_DPI = 150  # 해상도 정보가 없는 스캔본은 이 해상도로 본다 (화면에서 보기 좋은 페이지 크기)
PDF_MAX_PT = 14400  # PDF 페이지 한 변의 최대 길이 (200인치)


class _Pdf:
    """페이지마다 이미지 하나인 PDF를 차례로 쓴다 (페이지를 메모리에 모아 두지 않는다).
    객체 1 = 카탈로그, 2 = 페이지 목록. 둘 다 끝에서 쓴다."""

    def __init__(self, f) -> None:
        self.f = f
        self.offsets: dict[int, int] = {}
        self.pages: list[int] = []
        self.next = 3
        f.write(b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n")

    def _obj(self, body: bytes, stream: bytes | None = None, num: int | None = None) -> int:
        if num is None:
            num, self.next = self.next, self.next + 1
        self.offsets[num] = self.f.tell()
        self.f.write(b"%d 0 obj\n" % num)
        if stream is None:
            self.f.write(body + b"\nendobj\n")
        else:
            self.f.write(body[:-2] + b" /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream\nendobj\n")
        return num

    def page(self, data: bytes) -> None:
        with Image.open(io.BytesIO(data)) as im:
            dpi = im.info.get("dpi", (0, 0))[0] or 0
            fmt, mode = im.format, im.mode
            turned = im.getexif().get(ORIENTATION, 1) not in (0, 1)  # PDF 보기는 EXIF 회전을 모른다: 세워서 넣는다
            if turned:
                im = ImageOps.exif_transpose(im)
            w, h = im.size
            if fmt == "JPEG" and mode in ("L", "RGB") and not turned:
                stream, filt, colors = data, b"/DCTDecode", (1 if mode == "L" else 3)
                parms = b""
            else:  # 무손실: PNG로 인코딩해 그 IDAT(필터를 거친 줄 + zlib)를 그대로 FlateDecode로 넣는다
                flat = _flatten(im)
                colors = 1 if flat.mode == "L" else 3
                buf = io.BytesIO()
                flat.save(buf, "PNG", compress_level=6)
                stream, filt = _idat(buf.getvalue()), b"/FlateDecode"
                parms = b" /DecodeParms << /Predictor 15 /Colors %d /BitsPerComponent 8 /Columns %d >>" % (colors, w)
        cs = b"/DeviceGray" if colors == 1 else b"/DeviceRGB"
        img = self._obj(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace %s /BitsPerComponent 8 "
                        b"/Filter %s%s >>" % (w, h, cs, filt, parms), stream)
        dpi = dpi if 50 <= dpi <= 1200 else PDF_DPI
        scale = 72 / dpi
        scale = min(scale, PDF_MAX_PT / max(w, h))
        pw, ph = w * scale, h * scale
        content = b"q %.3f 0 0 %.3f 0 0 cm /Im0 Do Q" % (pw, ph)
        c = self._obj(b"<< /Filter /FlateDecode >>", zlib.compress(content))
        self.pages.append(self._obj(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.3f %.3f] /Resources << /XObject << /Im0 %d 0 R >> >> "
            b"/Contents %d 0 R >>" % (pw, ph, img, c)))

    def close(self) -> None:
        kids = b" ".join(b"%d 0 R" % p for p in self.pages)
        self._obj(b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, len(self.pages)), num=2)
        self._obj(b"<< /Type /Catalog /Pages 2 0 R >>", num=1)
        xref = self.f.tell()
        size = max(self.offsets) + 1
        self.f.write(b"xref\n0 %d\n0000000000 65535 f \n" % size)
        for n in range(1, size):
            self.f.write(b"%010d 00000 n \n" % self.offsets[n])
        self.f.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (size, xref))


def _flatten(im: Image.Image) -> Image.Image:
    """투명한 부분은 흰 바탕에 얹는다 (PDF 페이지는 종이)."""
    im = eight_bit(im)
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    return im.convert("L") if im.mode in ("L", "1") else im.convert("RGB")


def _idat(png: bytes) -> bytes:
    out, pos = [], 8
    while pos < len(png):
        (n,) = struct.unpack(">I", png[pos : pos + 4])
        kind = png[pos + 4 : pos + 8]
        if kind == b"IDAT":
            out.append(png[pos + 8 : pos + 8 + n])
        pos += 12 + n
    return b"".join(out)
