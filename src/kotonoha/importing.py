"""가져오기: zip/CBZ/폴더에서 원본 이미지를 읽는 순서대로 찾는다.

M1에서는 묶음 하나를 읽는 것까지만 한다. 여러 묶음을 작품별로 묶는 가져오기 미리보기(plan_import)는 M3에서 붙인다.
원본은 압축을 풀지 않고 필요할 때 읽는다. 출력 경로는 `safe_rel_path`로 검사한 상대 경로만 쓴다(zip slip 방지).
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".avif"}
ARCHIVE_EXTS = {".zip", ".cbz"}


class ImportError_(Exception):  # 내장 ImportError와 이름이 겹치지 않게
    pass


def natural_key(s: str) -> list:
    """'2.jpg' < '10.jpg' 처럼 숫자를 숫자로 비교한다."""
    return [int(t) if t.isdigit() else t.casefold() for t in re.split(r"(\d+)", s)]


def safe_rel_path(name: str) -> PurePosixPath:
    """묶음 안의 경로를 출력에 써도 되는 상대 경로로 바꾼다. 위로 올라가거나 절대 경로면 거부한다."""
    p = PurePosixPath(name.replace("\\", "/"))
    if p.is_absolute() or ".." in p.parts or (p.parts and p.parts[0].endswith(":")):
        raise ImportError_(f"unsafe path in bundle: {name!r}")
    return p


def _is_hidden(p: PurePosixPath) -> bool:
    return any(part.startswith(".") or part == "__MACOSX" for part in p.parts)


@dataclass(frozen=True)
class SourceImage:
    bundle: Bundle
    rel_path: PurePosixPath  # 묶음 안의 경로. 출력도 같은 경로로 쓴다.

    def read_bytes(self) -> bytes:
        return self.bundle.read(self.rel_path)


@dataclass(frozen=True)
class Bundle:
    source: Path
    kind: str  # "folder" | "zip"
    names: tuple[PurePosixPath, ...]

    @property
    def images(self) -> list[SourceImage]:
        return [SourceImage(self, n) for n in self.names]

    def read(self, rel: PurePosixPath) -> bytes:
        if self.kind == "folder":
            return (self.source / rel).read_bytes()
        with zipfile.ZipFile(self.source) as z:
            return z.read(str(rel))

    def other_files(self) -> list[PurePosixPath]:
        """이미지가 아닌 파일(ComicInfo.xml 등). 출력에 그대로 복사한다."""
        if self.kind == "folder":
            all_names = [PurePosixPath(p.relative_to(self.source).as_posix()) for p in self.source.rglob("*") if p.is_file()]
        else:
            with zipfile.ZipFile(self.source) as z:
                all_names = [safe_rel_path(i.filename) for i in z.infolist() if not i.is_dir()]
        keep = set(self.names)
        return sorted((n for n in all_names if n not in keep and not _is_hidden(n)), key=lambda n: natural_key(str(n)))


def read_bundle(source: Path) -> Bundle:
    source = Path(source)
    if source.is_dir():
        names = [PurePosixPath(p.relative_to(source).as_posix()) for p in source.rglob("*") if p.is_file()]
        kind = "folder"
    elif source.suffix.lower() in ARCHIVE_EXTS:
        try:
            with zipfile.ZipFile(source) as z:
                names = [safe_rel_path(i.filename) for i in z.infolist() if not i.is_dir()]
        except zipfile.BadZipFile as e:
            raise ImportError_(f"not a zip file: {source}") from e
        kind = "zip"
    else:
        raise ImportError_(f"unsupported input (folder, .zip, .cbz): {source}")
    images = [n for n in names if n.suffix.lower() in IMAGE_EXTS and not _is_hidden(n)]
    if not images:
        raise ImportError_(f"no images in {source}")
    images.sort(key=lambda n: natural_key(str(n)))
    return Bundle(source, kind, tuple(images))
