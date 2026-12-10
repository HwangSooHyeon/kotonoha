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


@pytest.mark.parametrize("bad", ["../evil.jpg", "/abs.jpg", "a/../../b.jpg", "C:/x.jpg", "x/D:/planted.png", "x/C:version.dll", "a\0b.jpg", "\\\\host\\share\\a.jpg"])
def test_unsafe_paths_rejected(bad):
    with pytest.raises(ImportError_):
        safe_rel_path(bad)


def sjis_zip(path, names: list[str], enc: str = "cp932") -> None:
    """일본어 윈도우가 만드는 zip: 이름이 UTF-8 표시 없이 cp932 바이트다 (zipfile은 이런 zip을 쓰지 못해 바이트를 바꿔 넣는다).
    enc="utf-8": 표시 없이 UTF-8 바이트를 쓰는 zip (macOS ditto·Finder 압축)."""
    raw = [n.encode(enc) for n in names]
    holders = [(chr(ord("A") + k) * len(r)).encode() for k, r in enumerate(raw)]  # 서로 겹치지 않는 자리표시
    with zipfile.ZipFile(path, "w") as f:
        for h, n in zip(holders, names, strict=True):
            f.writestr(h.decode(), b"<ComicInfo/>" if n.endswith(".xml") else jpeg_bytes(w=40, h=70))
    data = path.read_bytes()
    for h, r in zip(holders, raw, strict=True):
        assert data.count(h) == 2  # 로컬 헤더와 중앙 디렉터리
        data = data.replace(h, r)
    path.write_bytes(data)


def test_japanese_windows_zip_names_are_read_and_kept(tmp_path):
    """「ソ」「表」의 cp932 둘째 바이트가 '\\'여서, 예전에는 경로가 깨지고 그 페이지를 읽지 못했다."""
    from kotonoha.importing import strips
    from kotonoha.previews import read_member

    z = tmp_path / "sjis.zip"
    names = ["ソードアート/001.jpg", "表紙/002.jpg", "plain/003.jpg"]
    sjis_zip(z, [*names, "ソードアート/ComicInfo.xml"])
    with zipfile.ZipFile(z) as f:
        assert not any(i.flag_bits & 0x800 for i in f.infolist())
    b = read_bundle(z)
    assert sorted(map(str, b.names)) == sorted(names)
    for n in b.names:
        assert b.read(n)[:2] == b"\xff\xd8"
        assert read_member(z, "zip", n)[:2] == b"\xff\xd8"  # 미리보기도 같은 이름으로 읽는다
    assert b.other_files() == [PurePosixPath("ソードアート/ComicInfo.xml")]  # 페이지가 '그 밖의 파일'로 두 번 나가지 않는다
    assert {(str(n), w, h) for g in strips(b) for n, w, h in g} == {(n, 40, 70) for n in names}  # 웹툰: 조각 크기
    # 1.0.0rc2까지 가져온 작업은 cp437로 읽은 이름을 기억한다: 그 이름으로도 읽힌다
    old = PurePosixPath("ソードアート/001.jpg".encode("cp932").decode("cp437").replace("\\", "/"))
    assert b.read(old)[:2] == b"\xff\xd8"


def test_utf8_names_without_the_flag_stay_utf8(tmp_path):
    """macOS 압축은 UTF-8 바이트에 표시를 붙이지 않는다. 이런 바이트는 cp932로도 읽혀 버려서 UTF-8을 먼저 본다."""
    z = tmp_path / "mac.zip"
    sjis_zip(z, ["漫画/第1話.jpg"], enc="utf-8")
    assert [str(n) for n in read_bundle(z).names] == ["漫画/第1話.jpg"]


def test_backslash_zip_names_are_read(tmp_path):
    """PowerShell 5.1 Compress-Archive는 구분자로 '\\'를 쓴다."""
    z = tmp_path / "ps.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr(zipfile.ZipInfo("ch1\\001.jpg"), jpeg_bytes())
    b = read_bundle(z)
    assert [str(n) for n in b.names] == ["ch1/001.jpg"]
    assert b.read(b.names[0])[:2] == b"\xff\xd8"


@pytest.mark.parametrize("ok", ["Re:ゼロ 第1巻/001.jpg", "Fate:stay night/01.jpg", "a/vol:2.jpg"])
def test_colons_that_are_not_drives_are_kept(ok):
    """macOS 이름의 ':'(Finder의 '/')는 흔하다. 드라이브 모양(`C:`)만 거부한다."""
    assert str(safe_rel_path(ok)) == ok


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


def test_a_job_imported_with_the_old_zip_names_still_runs(tmp_path, monkeypatch):
    """1.0.0rc2까지는 UTF-8 표시 없는 이름을 cp437로 읽은 채 서재에 적었다 (macOS ditto·Finder 압축도 표시가 없다).
    그 작업이 업데이트 뒤에도 '묶음 구성이 바뀌었습니다'로 멈추지 않고, 그때 이름 그대로 읽혀야 한다."""
    from kotonoha import library as L
    from kotonoha.library import JobSpec, Library
    from kotonoha.pipeline import JobPipeline

    z = tmp_path / "vol.zip"
    sjis_zip(z, ["表紙たち/001.jpg", "表紙たち/002.jpg"])
    lib = Library(tmp_path / "lib")
    with monkeypatch.context() as m:  # 옛 판의 가져오기
        m.setattr(L, "read_bundle", lambda src: read_bundle(src, legacy=True))
        b = lib.add_bundle(z)
    old = [str(c.rel_path) for c in lib.canvases(b.id)]
    assert old != ["表紙たち/001.jpg", "表紙たち/002.jpg"]  # 깨진 이름으로 적혀 있다
    job = lib.create_job(b.id, JobSpec(), tmp_path / "vol [ko].zip")
    pipe = JobPipeline(lib, job.id, None, None, None)
    assert [str(n) for n in pipe.bundle.names] == old
    assert all(pipe.bundle.read(n)[:2] == b"\xff\xd8" for n in pipe.bundle.names)
    assert [str(n) for n in read_bundle(z).names] == ["表紙たち/001.jpg", "表紙たち/002.jpg"]  # 새로 가져오면 바른 이름


def test_folder_bundles_do_not_follow_shortcuts(tmp_path):
    """폴더 안의 바로가기(심볼릭 링크)는 건너뛴다: 폴더 밖의 이미지가 AI로 가거나 다른 파일이 결과에 복사되지 않게."""
    from kotonoha.previews import read_member

    vol = tmp_path / "vol"
    vol.mkdir()
    (vol / "001.jpg").write_bytes(jpeg_bytes())
    (tmp_path / "private.jpg").write_bytes(jpeg_bytes())
    (tmp_path / "secret.txt").write_text("secret")
    (vol / "002.jpg").symlink_to("../private.jpg")
    (vol / "notes.txt").symlink_to(tmp_path / "secret.txt")
    b = read_bundle(vol)
    assert [str(n) for n in b.names] == ["001.jpg"] and b.other_files() == []
    with pytest.raises(FileNotFoundError):  # 가져온 뒤 바로가기로 바뀌어도 읽지 않는다
        b.read(PurePosixPath("002.jpg"))
    with pytest.raises(FileNotFoundError):
        read_member(vol, "folder", PurePosixPath("002.jpg"))


def test_import_errors_follow_the_screen_language(tmp_path):
    from kotonoha import i18n

    empty = tmp_path / "empty.zip"
    with zipfile.ZipFile(empty, "w") as z:
        z.writestr("readme.txt", "x")
    bad = tmp_path / "bad.cbz"
    bad.write_bytes(b"not a zip")
    i18n.set_lang("ja")
    for src, text in ((empty, "画像がありません。"), (bad, "zip ファイルではないか、壊れています。")):
        with pytest.raises(ImportError_) as e:
            read_bundle(src)
        assert str(e.value) == text  # 경로는 화면이 따로 보인다
    with pytest.raises(ImportError_, match="^取り込めるのはフォルダ"):
        read_bundle(tmp_path / "a.rar")
    with pytest.raises(ImportError_, match="^アーカイブに安全でないパス"):
        safe_rel_path("../evil.jpg")
    i18n.set_lang("ko")


def test_files_that_resolve_outside_the_folder_are_skipped(tmp_path, monkeypatch):
    """Windows 연결 폴더(junction)처럼 링크로 보이지 않아도 폴더 밖으로 풀리는 파일은 건너뛴다."""
    from pathlib import Path

    from kotonoha.importing import folder_files

    root = tmp_path / "vol"
    (root / "j").mkdir(parents=True)
    for p in (root / "1.png", root / "j" / "secret.png"):
        p.write_bytes(b"x")
    real = Path.resolve

    def resolve(self, strict=False):
        return tmp_path / "elsewhere" / self.name if self.parent.name == "j" else real(self, strict)

    monkeypatch.setattr(Path, "resolve", resolve)
    assert [str(n) for n in folder_files(root)] == ["1.png"]
