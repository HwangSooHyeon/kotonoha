"""가져오기: zip/CBZ/폴더에서 원본 이미지를 읽는 순서대로 찾는다.

M1에서는 묶음 하나를 읽는 것까지만 한다. 여러 묶음을 작품별로 묶는 가져오기 미리보기(plan_import)는 M3에서 붙인다.
원본은 압축을 풀지 않고 필요할 때 읽는다. 출력 경로는 `safe_rel_path`로 검사한 상대 경로만 쓴다(zip slip 방지).
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

from PIL import Image

from .i18n import tr

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".avif"}
ARCHIVE_EXTS = {".zip", ".cbz"}


class ImportError_(Exception):  # 내장 ImportError와 이름이 겹치지 않게
    pass


def natural_key(s: str) -> list:
    """'2.jpg' < '10.jpg' 처럼 숫자를 숫자로 비교한다."""
    return [int(t) if t.isdigit() else t.casefold() for t in re.split(r"(\d+)", s)]


def safe_rel_path(name: str) -> PurePosixPath:
    """묶음 안의 경로를 출력에 써도 되는 상대 경로로 바꾼다. 위로 올라가거나 절대 경로면 거부한다.
    중간에 드라이브(`x/D:/a.png`, `x/C:a.dll`)가 있어도 거부한다: 윈도우에서 이어 붙이면 다른 드라이브로 빠져나간다.
    드라이브가 아닌 ':'(`Re:ゼロ`)는 macOS 이름에 흔해서 받는다."""
    p = PurePosixPath(name.replace("\\", "/"))
    if (
        p.is_absolute()
        or ".." in p.parts
        or any(_DRIVE.match(part) or "\0" in part for part in p.parts)
        or PureWindowsPath(name).anchor
    ):
        raise ImportError_(tr("묶음 안에 안전하지 않은 경로가 있습니다: {n}", "The archive contains an unsafe path: {n}",
                              "アーカイブに安全でないパスがあります: {n}", n=repr(name)))
    return p


_DRIVE = re.compile(r"^[A-Za-z]:")


def _zip_name(info: zipfile.ZipInfo) -> str:
    """zip 항목 이름. UTF-8 표시가 없으면 zipfile이 cp437로 읽은 것이라, 원래 바이트를 UTF-8 → cp932(일본어 윈도우) 순서로
    다시 읽는다. cp932의 둘째 바이트 0x5C('\\')가 경로 구분자로 바뀌지 않게, 구분자를 고치기 전 이름(orig_filename)에서 한다."""
    if info.flag_bits & 0x800:
        return info.orig_filename
    raw = info.orig_filename.encode("cp437", errors="replace")
    for enc in ("utf-8", "cp932"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return info.orig_filename


def zip_entries(z: zipfile.ZipFile, legacy: bool = False) -> dict[PurePosixPath, zipfile.ZipInfo]:
    """묶음 안의 파일: 출력에 쓰는 상대 경로 → zip 항목. 읽을 때는 이 항목으로 읽는다(바꾼 이름으로 찾지 않는다).
    legacy: 1.0.0rc2까지의 이름(zipfile이 읽은 그대로). 그때 가져온 작업은 이 이름을 기억한다."""
    return {safe_rel_path(i.filename if legacy else _zip_name(i)): i for i in z.infolist() if not i.is_dir()}


def find_zip_entry(z: zipfile.ZipFile, rel: PurePosixPath) -> zipfile.ZipInfo | None:
    """rel에 해당하는 항목. 지금 이름으로 먼저, 없으면 1.0.0rc2까지의 이름으로 찾는다."""
    for legacy in (False, True):
        if (info := zip_entries(z, legacy).get(rel)) is not None:
            return info
    return None


def read_zip_member(source: Path, rel: PurePosixPath) -> bytes:
    with zipfile.ZipFile(source) as z:
        info = find_zip_entry(z, rel)
        if info is None:
            raise KeyError(str(rel))
        return z.read(info)


def folder_files(source: Path) -> list[PurePosixPath]:
    """폴더 묶음 안의 파일. 바로가기(심볼릭 링크)는 따라가지 않는다: 폴더 밖 파일이 AI로 가거나 결과에 복사되지 않게."""
    root = source.resolve()
    return [PurePosixPath(p.relative_to(source).as_posix()) for p in source.rglob("*")
            if p.is_file() and not p.is_symlink() and not p.is_junction() and p.resolve().is_relative_to(root)]


def folder_path(source: Path, rel: PurePosixPath) -> Path:
    """폴더 묶음 안의 파일 경로. 가져온 뒤 바로가기로 바뀌었거나 폴더 밖을 가리키면 없는 것으로 본다."""
    p = source / rel
    if p.is_symlink() or not p.resolve().is_relative_to(source.resolve()):
        raise FileNotFoundError(str(p))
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
    legacy: bool = False  # zip 이름을 1.0.0rc2까지의 방식으로 읽었다 (zip_entries)

    @property
    def images(self) -> list[SourceImage]:
        return [SourceImage(self, n) for n in self.names]

    def read(self, rel: PurePosixPath) -> bytes:
        if self.kind == "folder":
            return folder_path(self.source, rel).read_bytes()
        return read_zip_member(self.source, rel)

    def other_files(self) -> list[PurePosixPath]:
        """이미지가 아닌 파일(ComicInfo.xml 등). 출력에 그대로 복사한다."""
        if self.kind == "folder":
            all_names = folder_files(self.source)
        else:
            with zipfile.ZipFile(self.source) as z:
                all_names = list(zip_entries(z, self.legacy))
        keep = set(self.names)
        return sorted((n for n in all_names if n not in keep and not _is_hidden(n)), key=lambda n: natural_key(str(n)))


def image_size(bundle: Bundle, rel: PurePosixPath) -> tuple[int, int] | None:
    """머리만 읽어서 (폭, 높이). 읽을 수 없으면 None."""
    try:
        if bundle.kind == "folder":
            with Image.open(folder_path(bundle.source, rel)) as im:
                return im.size
        with zipfile.ZipFile(bundle.source) as z:
            info = find_zip_entry(z, rel)
            if info is None:
                return None
            with z.open(info) as f, Image.open(f) as im:
                return im.size
    except (OSError, KeyError, Image.DecompressionBombError):
        return None


STRIP_MAX = 30_000  # 스트립 하나의 최대 높이(px). 넘으면 조각 경계에서 나눈다 (메모리)


def strips(bundle: Bundle) -> list[list[tuple[PurePosixPath, int, int]]]:
    """웹툰: 조각을 화(폴더)마다 이어 붙일 스트립으로 묶는다. 반환: 스트립마다 [(경로, 폭, 높이)].
    화가 STRIP_MAX보다 길면 조각 경계에서 나눈다 (그 경계에 걸친 말풍선은 둘로 나뉜다)."""
    out: list[list[tuple[PurePosixPath, int, int]]] = []
    cur: list[tuple[PurePosixPath, int, int]] = []
    height, chapter = 0, None
    for n in bundle.names:
        w, h = image_size(bundle, n) or (0, 0)
        if cur and (n.parent != chapter or height + h > STRIP_MAX):
            out.append(cur)
            cur, height = [], 0
        cur.append((n, w, h))
        height += h
        chapter = n.parent
    if cur:
        out.append(cur)
    return out


def read_bundle(source: Path, legacy: bool = False) -> Bundle:
    source = Path(source)
    if source.is_dir():
        names = folder_files(source)
        kind = "folder"
    elif source.suffix.lower() in ARCHIVE_EXTS:
        try:
            with zipfile.ZipFile(source) as z:
                names = list(zip_entries(z, legacy))
        except zipfile.BadZipFile as e:
            raise ImportError_(tr("zip 파일이 아니거나 깨져 있습니다.", "Not a zip file, or the file is damaged.",
                                  "zip ファイルではないか、壊れています。")) from e
        kind = "zip"
    else:
        raise ImportError_(tr("폴더, .zip, .cbz만 가져올 수 있습니다.", "Only folders, .zip and .cbz can be imported.",
                              "取り込めるのはフォルダ、.zip、.cbz だけです。"))
    images = [n for n in names if n.suffix.lower() in IMAGE_EXTS and not _is_hidden(n)]
    if not images:
        raise ImportError_(tr("이미지가 없습니다.", "There are no images in it.", "画像がありません。"))
    images.sort(key=lambda n: natural_key(str(n)))
    return Bundle(source, kind, tuple(images), legacy and kind == "zip")
