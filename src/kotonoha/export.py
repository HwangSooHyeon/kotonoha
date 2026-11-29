"""내보내기: 번역한 묶음을 원본과 같은 형태(폴더/zip)로 쓴다.

- 바뀌지 않은 원본 이미지와 이미지가 아닌 파일(ComicInfo.xml 등)은 바이트 그대로 복사한다.
- 원본은 덮어쓰지 않는다. 기본 출력 위치는 원본 옆의 `<이름> [<번역 언어>]`.
TODO(M8): CBZ ComicInfo.xml 언어 항목 바꾸기, PDF, 형식 선택지.
"""

from __future__ import annotations

import shutil
import tempfile
import zipfile
from collections.abc import Mapping
from pathlib import Path, PurePosixPath

from .canvas import OutputImage
from .importing import Bundle


def default_output(bundle: Bundle, target_lang: str) -> Path:
    src = bundle.source
    stem = src.name if bundle.kind == "folder" else src.stem
    suffix = "" if bundle.kind == "folder" else src.suffix
    return src.parent / f"{stem} [{target_lang}]{suffix}"


def export(bundle: Bundle, changed: Mapping[PurePosixPath, bytes | Path], out: Path) -> Path:
    """changed: 바뀐 이미지의 경로 → 인코딩된 바이트, 또는 그 바이트를 담은 파일(다 그려 둔 페이지).
    나머지는 원본을 복사한다."""
    out = Path(out)
    if out.resolve() == bundle.source.resolve():
        raise ValueError("refusing to overwrite the source")
    names = list(bundle.names) + bundle.other_files()

    def content(n: PurePosixPath) -> bytes:
        if n not in changed:
            return bundle.read(n)
        v = changed[n]
        return v.read_bytes() if isinstance(v, Path) else v

    if bundle.kind == "folder":
        # 임시 폴더에 다 쓴 뒤 바꿔치기: 중간에 실패해도 반쯤 쓴 출력이 남지 않는다
        tmp = Path(tempfile.mkdtemp(dir=out.parent, prefix=f".{out.name}.part-"))
        try:
            for n in names:
                dest = tmp.joinpath(*n.parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(content(n))
            if out.exists():
                shutil.rmtree(out)
            tmp.rename(out)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    else:
        tmp = out.with_name(f".{out.name}.part")
        with zipfile.ZipFile(tmp, "w") as z:
            for n in names:
                # 이미지는 이미 압축된 형식이라 다시 압축하지 않는다
                z.writestr(str(n), content(n), compress_type=zipfile.ZIP_STORED)
        tmp.replace(out)
    return out


def collect(outputs: list[OutputImage]) -> dict[PurePosixPath, bytes]:
    return {o.rel_path: o.data for o in outputs}
