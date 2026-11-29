"""가져오기 → 캔버스 → 내보내기: 원본과 같은 개수·경로·크기·형식, 바뀌지 않은 파일은 바이트 그대로."""

import io
import zipfile
from pathlib import PurePosixPath

import numpy as np
import pytest
from PIL import Image

from kotonoha import assets
from kotonoha.canvas import canvases
from kotonoha.export import collect, default_output, export
from kotonoha.importing import ImportError_, natural_key, read_bundle, safe_rel_path


def jpeg_bytes(w=60, h=80, color=(200, 200, 200), mode="RGB", quality=75) -> bytes:
    buf = io.BytesIO()
    Image.new(mode, (w, h), color if mode == "RGB" else color[0]).save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def png_bytes(w=40, h=40) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (w, h), (10, 20, 30, 128)).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "vol1"
    (root / "ch1").mkdir(parents=True)
    (root / "ch1" / "10.jpg").write_bytes(jpeg_bytes())
    (root / "ch1" / "2.jpg").write_bytes(jpeg_bytes(mode="L", color=(90,)))
    (root / "ch1" / "3.png").write_bytes(png_bytes())
    (root / "ComicInfo.xml").write_text("<ComicInfo/>")
    (root / ".DS_Store").write_bytes(b"x")
    return root


def test_natural_order_and_hidden_files_skipped(folder):
    b = read_bundle(folder)
    assert [str(n) for n in b.names] == ["ch1/2.jpg", "ch1/3.png", "ch1/10.jpg"]
    assert [str(n) for n in b.other_files()] == ["ComicInfo.xml"]
    assert natural_key("a2") < natural_key("a10")


@pytest.mark.parametrize("bad", ["../evil.jpg", "/abs.jpg", "a/../../b.jpg", "C:/x.jpg"])
def test_unsafe_paths_rejected(bad):
    with pytest.raises(ImportError_):
        safe_rel_path(bad)


def test_zip_with_traversal_entry_is_rejected(tmp_path):
    z = tmp_path / "bad.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("../escape.jpg", jpeg_bytes())
    with pytest.raises(ImportError_):
        read_bundle(z)


def test_write_back_keeps_size_mode_and_jpeg_tables(folder):
    for c in canvases(read_bundle(folder)):
        img = c.image()
        img[5:10, 5:10] = 0  # 고친 흔적
        (out,) = c.write_back(img)
        orig = Image.open(io.BytesIO(c.sources[0].read_bytes()))
        new = Image.open(io.BytesIO(out.data))
        assert out.rel_path == c.sources[0].rel_path
        assert (new.size, new.mode, new.format) == (orig.size, orig.mode, orig.format)
        if orig.format == "JPEG":
            assert new.quantization == orig.quantization


def test_write_back_refuses_size_change(folder):
    c = canvases(read_bundle(folder))[0]
    with pytest.raises(ValueError):
        c.write_back(np.zeros((1, 1, 3), np.uint8))


@pytest.mark.parametrize("as_zip", [False, True])
def test_export_copies_unchanged_files_byte_for_byte(folder, tmp_path, as_zip):
    src = folder
    if as_zip:
        src = tmp_path / "vol1.cbz"
        with zipfile.ZipFile(src, "w") as z:
            for p in sorted(folder.rglob("*")):
                if p.is_file():
                    z.write(p, p.relative_to(folder).as_posix())
    b = read_bundle(src)
    first = canvases(b)[0]
    changed = collect(first.write_back(first.image()))
    out = export(b, changed, default_output(b, "ko"))
    assert out.name == ("vol1 [ko].cbz" if as_zip else "vol1 [ko]")

    def read_out(n: PurePosixPath) -> bytes:
        if as_zip:
            with zipfile.ZipFile(out) as z:
                return z.read(str(n))
        return out.joinpath(*n.parts).read_bytes()

    for n in list(b.names) + b.other_files():
        expected = changed[n] if n in changed else b.read(n)
        assert read_out(n) == expected


def test_export_never_overwrites_source(folder):
    b = read_bundle(folder)
    with pytest.raises(ValueError):
        export(b, {}, folder)


def test_fetch_verifies_checksum(tmp_path, monkeypatch):
    monkeypatch.setenv("KOTONOHA_DATA_DIR", str(tmp_path / "data"))
    src = tmp_path / "cache"
    (src / "models").mkdir(parents=True)
    (src / "models" / "m.bin").write_bytes(b"hello")
    good = assets.Asset("models/m.bin", "unused://", assets._sha256(src / "models" / "m.bin"), 5, "MIT")
    bad = assets.Asset("models/m.bin", "unused://", "0" * 64, 5, "MIT")

    with pytest.raises(assets.ChecksumMismatch):
        assets.fetch([bad], source_dir=src)
    assert assets.missing([bad]) == [bad]  # 체크섬이 틀리면 제자리에 남기지 않는다

    assets.fetch([good], source_dir=src)
    assert assets.missing([good]) == [] and assets.path(good).read_bytes() == b"hello"
