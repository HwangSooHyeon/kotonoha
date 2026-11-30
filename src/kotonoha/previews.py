"""화면에 보여 줄 페이지 이미지: 원본, 번역본, 가져오기 전 묶음의 표지.

줄인 JPEG을 만들어 저장소의 `cache/previews/`에 둔다. 열쇠에 원본 파일의 수정 시각을 넣으므로, 원본이나
번역본이 바뀌면 새로 만든다. 지우기·식자는 엔진 한 곳에서만 하고(ADR-0007), 화면은 이 결과를 보여 준다.
"""

from __future__ import annotations

import hashlib
import io
import os
import zipfile
from pathlib import Path, PurePosixPath

from PIL import Image

from .export import out_name
from .importing import read_bundle
from .library import Library

MAX_EDGE = 2400  # 원본이 더 커도 화면에는 이 이하로
QUALITY = 86


def read_member(source: Path, kind: str, rel: PurePosixPath) -> bytes:
    """묶음 안의 파일 하나 (묶음 전체를 다시 훑지 않고)."""
    if kind == "folder":
        return source.joinpath(*rel.parts).read_bytes()
    with zipfile.ZipFile(source) as z:
        return z.read(str(rel))


def scaled_jpeg(data: bytes, width: int) -> bytes:
    width = max(64, min(width or MAX_EDGE, MAX_EDGE))
    im = Image.open(io.BytesIO(data))
    if im.format == "JPEG":
        im.draft("RGB", (width, width * 8))  # JPEG은 줄여서 풀 수 있어 큰 원고도 빠르다
    im = im.convert("RGB")
    if im.width > width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=QUALITY, optimize=True)
    return buf.getvalue()


def _crop(data: bytes, box: tuple[int, int, int, int]) -> bytes:
    im = Image.open(io.BytesIO(data)).convert("RGB").crop(box)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def brush_png(mask) -> bytes:
    """붓 자국 crop(255 지울 곳, 128 남길 곳) → 반투명 색 PNG."""
    import numpy as np

    from .cleaning import ERASE, KEEP

    rgba = np.zeros((*mask.shape, 4), np.uint8)
    rgba[mask == ERASE] = (255, 69, 58, 120)
    rgba[mask == KEEP] = (48, 209, 88, 120)
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _strip_crop(b, parts, box: tuple[int, int, int, int]) -> bytes:
    """웹툰 스트립에서 상자가 걸친 조각들만 읽어 이어 붙이고 자른다."""
    x0, y0, x1, y1 = box
    out = Image.new("RGB", (max(1, x1 - x0), max(1, y1 - y0)), "white")
    top = 0
    for rel, _, h in parts:
        if top < y1 and top + h > y0:
            im = Image.open(io.BytesIO(read_member(b.source, b.kind, rel))).convert("RGB")
            out.paste(im.crop((x0, max(0, y0 - top), x1, min(h, y1 - top))), (0, max(0, top - y0)))
        top += h
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()


def _mtime(p: Path) -> int:
    try:
        return os.stat(p).st_mtime_ns
    except OSError:
        return 0


class Previews:
    def __init__(self, lib: Library):
        self.lib = lib
        self.dir = lib.root / "cache" / "previews"

    def _cached(self, key: str, make) -> bytes:
        path = self.dir / (hashlib.sha1(key.encode()).hexdigest() + ".jpg")
        if path.exists():
            return path.read_bytes()
        data = scaled_jpeg(make(), int(key.rsplit(":", 1)[1]))
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.part")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        return data

    def original(self, canvas_id: int, width: int, crop: tuple[int, int, int, int] | None = None,
                 part: int | None = None) -> bytes:
        """crop: 캔버스 픽셀 상자 (설정집 화면의 얼굴과 장면). part: 웹툰 스트립의 조각 번호(0부터).
        스트립에서 둘 다 없으면 첫 조각 (목록의 작은 그림)."""
        c = self.lib.canvas(canvas_id)
        b = self.lib.bundle(c.bundle_id)
        rel = c.files[part or 0]
        stamp = _mtime(b.source if b.kind != "folder" else b.source.joinpath(*rel.parts))
        if crop is None:
            key = f"o:{b.source}:{rel}:{stamp}:{width}"
            return self._cached(key, lambda: read_member(b.source, b.kind, rel))
        key = f"oc:{b.source}:{c.rel_path}:{stamp}:{','.join(map(str, crop))}:{width}"
        if not c.parts:
            return self._cached(key, lambda: _crop(read_member(b.source, b.kind, rel), crop))
        return self._cached(key, lambda: _strip_crop(b, c.parts, crop))

    def translated(self, job_id: int, canvas_id: int, width: int, part: int | None = None) -> bytes | None:
        """다 그린 페이지. 바꿀 것이 없던 페이지는 원본. 고쳐서 다시 그리는 중이면 지난번 것.
        part: 웹툰 스트립의 조각 번호 (그 조각을 고치지 않았으면 원본 조각).
        아직 한 번도 그리지 않았거나 번역본을 찾을 수 없으면 None."""
        job = self.lib.job(job_id)
        jc = next((p for p in self.lib.job_canvases(job_id) if p.canvas.id == canvas_id), None)
        if jc is None or not (jc.rendered or jc.version > 0):
            return None
        want = str(jc.canvas.files[part or 0])
        if want not in jc.staged:
            return self.original(canvas_id, width, part=part)
        rel = PurePosixPath(want)
        staged = self.lib.staging_dir(job_id).joinpath(*rel.parts)
        if staged.exists():  # 작업 중: 내보내기 전
            return self._cached(f"s:{staged}:{_mtime(staged)}:{width}", staged.read_bytes)
        out = job.output
        if not out.exists() or out.suffix.lower() == ".pdf":  # PDF면 다 그린 페이지를 남겨 두므로 위에서 읽었다
            return None
        rel = out_name(rel, job.spec.export)
        kind = "folder" if out.is_dir() else "zip"
        stamp = _mtime(out.joinpath(*rel.parts) if kind == "folder" else out)
        try:
            return self._cached(f"t:{out}:{rel}:{stamp}:{width}", lambda: read_member(out, kind, rel))
        except (OSError, KeyError):
            return None

    def cover(self, source: Path, width: int) -> bytes:
        """가져오기 전 묶음의 첫 이미지 (미리보기 화면용)."""
        b = read_bundle(source)
        rel = b.names[0]
        key = f"c:{source}:{rel}:{_mtime(source if b.kind != 'folder' else source.joinpath(*rel.parts))}:{width}"
        return self._cached(key, lambda: b.read(rel))
