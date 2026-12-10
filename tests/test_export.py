"""M8 내보내기 선택지 (product-decisions "출력"): 형태, 이미지 포맷, 품질, 처리 범위, 위치. 작품마다 기억한다."""

import io
import re
import shutil
import zipfile

import numpy as np
import pytest
from PIL import Image

from kotonoha.canvas import canvases
from kotonoha.export import ExportOptions, collect, comic_info, export, output_path
from kotonoha.importing import read_bundle
from kotonoha.jobs import EditWorker, Runner, enqueue
from kotonoha.library import DONE, JobSpec, Library
from kotonoha.typesetting import FontBook

from .fakes import BIBLE, PAGE1, PAGE3, FakeProvider, FakeVision, make_bundle, no_inpaint


def jpeg(w=60, h=80, color=(200, 180, 160), quality=75) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def png(w=40, h=50) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (w, h), (10, 20, 30, 128)).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def vol(tmp_path):
    root = tmp_path / "src" / "vol1"
    root.mkdir(parents=True)
    (root / "1.jpg").write_bytes(jpeg())
    (root / "2.png").write_bytes(png())
    (root / "3.jpg").write_bytes(jpeg(color=(20, 40, 60)))
    return root


def edited(bundle, i=0):
    c = canvases(bundle)[i]
    img = c.image()
    img[2:6, 2:6] = 0
    return c, img


def test_options_are_validated():
    assert ExportOptions.parse(None) == ExportOptions()
    assert ExportOptions.parse({"form": "cbz", "quality": "85"}).quality == 85
    for bad in ({"form": "rar"}, {"image": "gif"}, {"scope": "some"}, {"quality": 101},
                {"form": "pdf", "image": "webp"}, {"folder": "relative/dir"}):
        with pytest.raises(ValueError):
            ExportOptions.parse(bad)


def test_output_name_follows_form_and_folder(vol, tmp_path):
    b = read_bundle(vol)
    assert output_path(b, "ko") == vol.parent / "vol1 [ko]"
    assert output_path(b, "en", ExportOptions(form="cbz")) == vol.parent / "vol1 [en].cbz"
    assert output_path(b, "ja", ExportOptions(form="pdf", folder=str(tmp_path / "out"))) == tmp_path / "out" / "vol1 [ja].pdf"


def test_changed_pages_take_the_chosen_format_and_the_rest_stay_byte_for_byte(vol, tmp_path):
    b = read_bundle(vol)
    opts = ExportOptions(form="zip", image="webp", quality=80)
    c, img = edited(b)
    changed = collect(c.write_back(img, opts))
    out = export(b, changed, tmp_path / "o.zip", opts)
    with zipfile.ZipFile(out) as z:
        assert sorted(z.namelist()) == ["1.webp", "2.png", "3.jpg"]
        assert Image.open(io.BytesIO(z.read("1.webp"))).format == "WEBP"
        assert z.read("2.png") == (vol / "2.png").read_bytes()
        assert z.read("3.jpg") == (vol / "3.jpg").read_bytes()


def test_resave_all_reencodes_every_page(vol, tmp_path):
    b = read_bundle(vol)
    opts = ExportOptions(form="folder", image="jpeg", quality=60, scope="all")
    c, img = edited(b)
    out = export(b, collect(c.write_back(img, opts)), tmp_path / "all", opts)
    names = sorted(p.name for p in out.iterdir())
    assert names == ["1.jpg", "2.jpg", "3.jpg"]
    assert (out / "3.jpg").read_bytes() != (vol / "3.jpg").read_bytes()  # 바뀌지 않은 페이지도 다시 저장
    two = Image.open(out / "2.jpg")
    assert two.mode == "RGB" and two.getpixel((0, 0))[0] > 100  # 투명한 PNG는 흰 바탕에 얹는다


def test_same_format_and_quality_keeps_jpeg_tables(vol, tmp_path):
    b = read_bundle(vol)
    c, img = edited(b)
    (o,) = c.write_back(img, ExportOptions())
    assert Image.open(io.BytesIO(o.data)).quantization == Image.open(vol / "1.jpg").quantization


def test_comic_info_language_only_changes_that_field():
    src = b'<?xml version="1.0"?>\n<ComicInfo>\n  <Series>S</Series>\n  <LanguageISO>ja</LanguageISO>\n</ComicInfo>'
    assert comic_info(src, "ko") == src.replace(b">ja<", b">ko<")
    assert b"<LanguageISO>en</LanguageISO>\n</ComicInfo>" in comic_info(b"<ComicInfo><Series>S</Series></ComicInfo>", "en")
    assert comic_info(b"<ComicInfo/>", "ko") == b"<ComicInfo>\n  <LanguageISO>ko</LanguageISO>\n</ComicInfo>"
    made = comic_info(None, "ko", "제목 & 부제")
    assert b"<Title>\xec\xa0\x9c\xeb\xaa\xa9 &amp; \xeb\xb6\x80\xec\xa0\x9c</Title>" in made
    assert b"<LanguageISO>ko</LanguageISO>" in made


def test_cbz_gets_a_comic_info_with_the_target_language(vol, tmp_path):
    b = read_bundle(vol)
    out = export(b, {}, tmp_path / "v.cbz", ExportOptions(form="cbz"), lang="ko", title="T")
    with zipfile.ZipFile(out) as z:
        assert b"<LanguageISO>ko</LanguageISO>" in z.read("ComicInfo.xml")


def pdf_pages(data: bytes) -> list[dict]:
    """xref가 가리키는 자리마다 객체가 있는지 보고, 페이지(크기)와 이미지(필터)를 꺼낸다."""
    xref = int(re.search(rb"startxref\n(\d+)", data).group(1))
    head, count = re.match(rb"xref\n0 (\d+)\n", data[xref:]).group(0), int(re.match(rb"xref\n0 (\d+)", data[xref:]).group(1))
    rows = data[xref + len(head):].split(b"\n")[:count]
    for n, row in enumerate(rows[1:], 1):
        off = int(row[:10])
        assert data[off:].startswith(b"%d 0 obj" % n)
    pages = re.findall(rb"/Type /Page /Parent 2 0 R /MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", data)
    filters = re.findall(rb"/Subtype /Image /Width (\d+) /Height (\d+) /ColorSpace /(\w+) .*?/Filter /(\w+)", data)
    assert re.search(rb"/Count %d" % len(pages), data)
    return [{"size": (float(w), float(h)), "image": (int(iw), int(ih), cs.decode(), f.decode())}
            for (w, h), (iw, ih, cs, f) in zip(pages, filters, strict=True)]


def test_pdf_has_one_page_per_image_and_embeds_jpeg_as_is(vol, tmp_path):
    b = read_bundle(vol)
    out = export(b, {}, tmp_path / "v.pdf", ExportOptions(form="pdf"))
    data = out.read_bytes()
    pages = pdf_pages(data)
    assert [p["image"] for p in pages] == [(60, 80, "DeviceRGB", "DCTDecode"), (40, 50, "DeviceRGB", "FlateDecode"),
                                           (60, 80, "DeviceRGB", "DCTDecode")]
    assert pages[0]["size"] == (60 * 72 / 150, 80 * 72 / 150)
    assert (vol / "3.jpg").read_bytes() in data  # 다시 압축하지 않음


# ---------- 끝난 작업의 설정을 바꿔 다시 내보내기 ----------
@pytest.fixture
def done(tmp_path):
    root, dets = make_bundle(tmp_path / "vol")
    lib = Library(tmp_path / "lib")
    job, _ = enqueue(lib, root, JobSpec(pilot=0))
    Runner(lib, FakeProvider(BIBLE, PAGE1, PAGE3), vision=lambda _: FakeVision(dets), fonts=FontBook.for_target,
           inpaint=no_inpaint, sleep=lambda s: None).run()
    assert lib.job(job.id).status == DONE
    yield lib, lib.job(job.id), root
    lib.close()


def worker(lib):
    runner = Runner(lib, FakeProvider(), vision=lambda _: FakeVision([]), fonts=FontBook.for_target,
                    inpaint=no_inpaint, sleep=lambda s: None)
    return EditWorker(runner, can_run=lambda: True)


@pytest.mark.fonts
def test_changing_the_form_reuses_the_rendered_pages_and_is_remembered_for_the_work(done, tmp_path):
    lib, job, root = done
    before = {p.name: p.read_bytes() for p in job.output.iterdir()}
    assert lib.shown_export(job) == job.spec.export  # 작품에 아직 설정이 없으면 그 작업의 것
    versions = [p.version for p in lib.job_canvases(job.id)]
    opts = ExportOptions(form="cbz", folder=str(tmp_path / "exports"))
    out = output_path(lib.bundle(job.bundle_id), "ko", opts)
    lib.set_export(job.id, opts, out)
    worker(lib).drain(job.id)

    j = lib.job(job.id)
    assert j.exported and j.output == tmp_path / "exports" / "vol [ko].cbz" and j.prev_output is None
    assert [p.version for p in lib.job_canvases(job.id)] == versions  # 다시 그리지 않음
    with zipfile.ZipFile(j.output) as z:
        assert {n: z.read(n) for n in z.namelist() if n.endswith(".png")} == before
        assert b"<LanguageISO>ko</LanguageISO>" in z.read("ComicInfo.xml")
    assert lib.work_export(j.work_id) == opts

    # 같은 작품에 새로 넣는 묶음은 이 설정을 받는다
    other = tmp_path / "vol2"
    other.mkdir()
    (other / "1.png").write_bytes((root / "2.png").read_bytes())
    j2, _ = enqueue(lib, other, JobSpec(pilot=0), work_id=j.work_id)
    assert j2.spec.export == opts and j2.output.suffix == ".cbz"

    # 설정은 작품 전체에 같다 (12-11 결정): 다른 권에서 바꾸면 이미 마친 권의 시트에도 그 설정이 보인다.
    # 이미 만든 파일은 그대로다 (그 권에서 내보내기를 누르면 새 설정으로 나온다)
    zipped = ExportOptions(form="zip")
    lib.set_export(j2.id, zipped, output_path(lib.bundle(j2.bundle_id), "ko", zipped))
    assert lib.shown_export(lib.job(job.id)) == zipped and lib.job(job.id).spec.export == opts
    assert lib.job(job.id).output == j.output
    with lib._tx() as db:  # 작품에 저장한 설정이 없으면(또는 읽을 수 없으면) 그 권이 쓰던 설정을 보인다 (기본값이 아니라)
        db.execute("UPDATE work SET export='{}' WHERE id=?", (j.work_id,))
    assert lib.shown_export(lib.job(job.id)) == opts
    with lib._tx() as db:
        db.execute("""UPDATE work SET export='{"form": "pdf", "image": "webp"}' WHERE id=?""", (j.work_id,))
    assert lib.shown_export(lib.job(job.id)) == opts


@pytest.mark.fonts
def test_exporting_again_with_the_same_settings_after_the_output_was_deleted(done):
    # 12-11 리뷰: 결과를 지운 뒤 「이 설정으로 내보내기」를 눌러도 설정이 같으면 아무것도 하지 않았다
    lib, job, _ = done
    before = {p.name: p.read_bytes() for p in job.output.iterdir()}
    shutil.rmtree(job.output)
    lib.set_export(job.id, lib.shown_export(job), job.output)
    assert not lib.job(job.id).exported
    worker(lib).drain(job.id)
    j = lib.job(job.id)
    # 빠진 페이지는 저장해 둔 번역으로 다시 그린다: 원문 페이지가 섞여 나오지 않는다 (지우기 전과 같다)
    assert j.exported and {p.name: p.read_bytes() for p in j.output.iterdir()} == before
    # 결과가 그대로 있고 바뀐 것이 없으면 다시 내보내지 않는다
    lib.set_export(job.id, lib.shown_export(j), j.output)
    assert lib.job(job.id).exported


@pytest.mark.fonts
def test_changing_the_image_format_redraws_only_the_changed_pages(done):
    lib, job, root = done
    opts = ExportOptions(image="jpeg", quality=90)
    versions = {p.canvas.rel_path.name: p.version for p in lib.job_canvases(job.id)}
    lib.set_export(job.id, opts, output_path(lib.bundle(job.bundle_id), "ko", opts))
    worker(lib).drain(job.id)
    j = lib.job(job.id)
    names = sorted(p.name for p in j.output.iterdir())
    assert names == ["1.jpg", "2.png", "3.png"]  # 1쪽만 글자를 바꿨다. 나머지는 원본 그대로
    assert (j.output / "2.png").read_bytes() == (root / "2.png").read_bytes()
    after = {p.canvas.rel_path.name: p.version for p in lib.job_canvases(job.id)}
    assert after["1.png"] == versions["1.png"] + 1
    assert np.array(Image.open(j.output / "1.jpg")).shape == np.array(Image.open(root / "1.png").convert("RGB")).shape


@pytest.mark.fonts
def test_pdf_jobs_keep_their_rendered_pages_for_later_edits(done):
    lib, job, _ = done
    opts = ExportOptions(form="pdf")
    lib.set_export(job.id, opts, output_path(lib.bundle(job.bundle_id), "ko", opts))
    worker(lib).drain(job.id)
    j = lib.job(job.id)
    assert j.output.suffix == ".pdf" and len(pdf_pages(j.output.read_bytes())) == 3
    staged = lib.staging_dir(job.id)
    assert "1.png" in {p.name for p in staged.rglob("*")}  # PDF에서는 페이지를 다시 꺼낼 수 없어서 남겨 둔다


def _odd_pages(root):
    """스캔·사진에서 흔한 형식: CMYK JPEG, 16비트 흑백 PNG, 세로로 찍어 EXIF 회전 정보가 있는 JPEG."""
    root.mkdir(parents=True)
    buf = io.BytesIO()
    Image.new("CMYK", (40, 60), (0, 0, 0, 255)).save(buf, "JPEG")
    (root / "1.jpg").write_bytes(buf.getvalue())
    ramp = (np.arange(50 * 40, dtype=np.uint32) * 65535 // (50 * 40 - 1)).astype(np.uint16).reshape(50, 40)
    buf = io.BytesIO()
    Image.fromarray(ramp).save(buf, "PNG")
    (root / "2.png").write_bytes(buf.getvalue())
    photo = Image.new("RGB", (80, 40), (90, 90, 90))
    photo.paste((255, 0, 0), (0, 0, 10, 40))  # 왼쪽 끝이 빨강: 6(시계 방향 90도)으로 세우면 위가 빨강
    ex = Image.Exif()
    ex[0x0112] = 6
    buf = io.BytesIO()
    photo.save(buf, "JPEG", exif=ex.tobytes(), quality=95)
    (root / "3.jpg").write_bytes(buf.getvalue())
    return read_bundle(root)


def test_sixteen_bit_gray_pages_are_not_washed_out(tmp_path):
    b = _odd_pages(tmp_path / "v")
    img = canvases(b)[1].image()
    assert 100 < img.mean() < 155  # 0~65535 그러데이션: 거의 흰색(254)이 아니라 가운데쯤


@pytest.mark.parametrize("image", ["png", "webp", "jpeg"])
def test_saving_all_pages_in_another_format_handles_cmyk_and_16_bit(tmp_path, image):
    b = _odd_pages(tmp_path / "v")
    out = export(b, {}, tmp_path / "out", ExportOptions(form="folder", image=image, scope="all"))
    ext = {"png": ".png", "webp": ".webp", "jpeg": ".jpg"}[image]
    with Image.open(out / f"2{ext}") as im:
        assert 100 < np.asarray(im.convert("L")).mean() < 155
    with Image.open(out / f"1{ext}") as im:
        assert np.asarray(im.convert("RGB")).mean() < 60  # CMYK 검정이 검정으로


def test_redrawn_photo_pages_keep_their_orientation_and_pdf_pages_stand_up(tmp_path):
    b = _odd_pages(tmp_path / "v")
    c = canvases(b)[2]
    img = c.image()
    img[20:24, 40:44] = 0
    (piece,) = c.write_back(img)
    with Image.open(io.BytesIO(piece.data)) as im:
        assert im.getexif().get(0x0112) == 6  # 고친 페이지만 눕지 않게
    out = export(b, {piece.rel_path: piece.data}, tmp_path / "o.pdf", ExportOptions(form="pdf"))
    boxes = re.findall(rb"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", out.read_bytes())
    w, h = (float(v) for v in boxes[2])
    assert h > w  # 가로로 찍힌 80x40을 세워서 40x80 페이지로


def test_names_differing_only_in_case_do_not_overwrite_each_other(tmp_path):
    root = tmp_path / "v"
    root.mkdir()
    (root / "P1.JPG").write_bytes(jpeg())
    (root / "p1.png").write_bytes(png())
    out = export(read_bundle(root), {}, tmp_path / "o.cbz", ExportOptions(form="cbz", image="png", scope="all"))
    names = [n.casefold() for n in zipfile.ZipFile(out).namelist()]
    assert len(names) == len(set(names)) == 2


def test_phone_photos_saved_as_mpo_keep_their_orientation(tmp_path):
    ex = Image.Exif()
    ex[0x0112] = 6
    frames = [Image.new("RGB", (80, 40), (90, 90, 90)), Image.new("RGB", (40, 20), (0, 0, 0))]
    buf = io.BytesIO()
    frames[0].save(buf, "MPO", save_all=True, append_images=frames[1:], exif=ex.tobytes())
    from kotonoha.canvas import encode

    with Image.open(io.BytesIO(buf.getvalue())) as orig:
        assert orig.format == "MPO"
        out = encode(orig.convert("RGB"), orig)
    with Image.open(io.BytesIO(out)) as im:
        assert im.format in ("JPEG", "MPO") and im.getexif().get(0x0112) == 6
        assert im.quantization == Image.open(io.BytesIO(buf.getvalue())).quantization  # 원본 품질 그대로


def test_a_huge_exif_does_not_stop_a_jpeg_export(tmp_path):
    from kotonoha.canvas import encode

    ex = Image.Exif()
    ex[0x010E] = "x" * 70_000  # ImageDescription
    buf = io.BytesIO()
    Image.new("RGB", (20, 20)).save(buf, "PNG", exif=ex.tobytes())
    with Image.open(io.BytesIO(buf.getvalue())) as orig:
        assert encode(orig.convert("RGB"), orig, "jpeg")[:2] == b"\xff\xd8"


def test_a_dark_16_bit_page_stays_dark():
    from kotonoha.canvas import eight_bit

    im = Image.fromarray(np.full((4, 4), 200, np.uint16)).convert("I;16")
    assert np.asarray(eight_bit(im)).max() <= 1  # 200/65535은 거의 검정


def test_rotated_photo_pages_are_redrawn_upright_in_pdf_not_passed_through(tmp_path):
    b = _odd_pages(tmp_path / "v")
    pdf = export(b, {}, tmp_path / "o.pdf", ExportOptions(form="pdf")).read_bytes()
    assert b"/DCTDecode" not in pdf  # 눕힌 JPEG 바이트를 그대로 넣지 않는다 (CMYK도 다시 그린다)


@pytest.mark.parametrize(("image", "quality"), [("png", 0), ("webp", 80), ("jpeg", 80)])
def test_photo_orientation_survives_every_output_format(tmp_path, image, quality):
    b = _odd_pages(tmp_path / "v")
    out = export(b, {}, tmp_path / "o", ExportOptions(form="folder", image=image, quality=quality, scope="all"))
    ext = {"png": ".png", "webp": ".webp", "jpeg": ".jpg"}[image]
    with Image.open(out / f"3{ext}") as im:
        assert im.getexif().get(0x0112) == 6


def test_sixteen_bit_pages_are_not_washed_out_in_pdf(tmp_path):
    from kotonoha.export import _flatten

    b = _odd_pages(tmp_path / "v")
    with Image.open(io.BytesIO(b.read(b.names[1]))) as im:
        assert im.mode.startswith("I")
        assert 100 < np.asarray(_flatten(im)).mean() < 155


@pytest.mark.parametrize("mode", ["P", "LA", "1"])
def test_re_encoding_keeps_transparency_and_bit_depth(mode):
    from kotonoha.canvas import encode

    if mode == "P":
        im = Image.new("P", (8, 8), 0)
        im.info["transparency"] = 0
    else:
        im = Image.new(mode, (8, 8))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    with Image.open(io.BytesIO(buf.getvalue())) as orig, Image.open(io.BytesIO(encode(orig, orig, "png"))) as out:
        assert out.mode == mode and ("transparency" in out.info) == (mode == "P")


def test_sixteen_bit_strip_pieces_are_read_and_left_alone(tmp_path):
    from kotonoha.canvas import Canvas
    from kotonoha.importing import SourceImage

    root = tmp_path / "w"
    root.mkdir()
    ramp = (np.arange(30 * 20, dtype=np.uint32) * 65535 // (30 * 20 - 1)).astype(np.uint16).reshape(30, 20)
    for n in ("1.png", "2.png"):
        Image.fromarray(ramp).save(root / n)
    b = read_bundle(root)
    c = Canvas([SourceImage(b, n) for n in b.names])
    img = c.image()
    assert 100 < img.mean() < 155
    assert c.write_back(img) == []  # 고치지 않은 조각은 다시 쓰지 않는다


def test_four_names_that_collide_all_survive(tmp_path):
    root = tmp_path / "v"
    root.mkdir()
    for n in ("a.png", "a.jpg", "a.jpeg", "a.webp"):  # 모두 a.webp가 된다
        (root / n).write_bytes(png() if n.endswith((".png", ".webp")) else jpeg())
    out = export(read_bundle(root), {}, tmp_path / "o.cbz", ExportOptions(form="cbz", image="webp", scope="all"))
    names = [n.casefold() for n in zipfile.ZipFile(out).namelist() if n.endswith(".webp")]
    assert len(names) == len(set(names)) == 4
