"""가져오기 미리보기: 묶음 나누기, 작품 정보 읽기, 형식 추정, 기존 작품 찾기, 대기열에 넣기."""

import io
import zipfile

import pytest
from PIL import Image

from kotonoha.importing import read_bundle
from kotonoha.importplan import commit_import, discover, estimate_format, parse_name, plan_import, read_comic_info
from kotonoha.library import DONE, QUEUED, JobSpec, Library


@pytest.mark.parametrize(
    ("name", "title", "author", "volume"),
    [
        ("(一般コミック) [山田太郎] 星の海 第03巻", "星の海", "山田太郎", 3),
        ("[サークル名 (作者名)] ふたりの夏 [DL版]", "ふたりの夏", "作者名", None),
        ("［山田太郎］ 星の海　第１２巻", "星の海", "山田太郎", 12),  # 전각 괄호·숫자·공백
        ("星の海 3巻 [DL版]", "星の海", "", 3),
        ("Star Sea v05", "Star Sea", "", 5),
        ("Star Sea Vol.2", "Star Sea", "", 2),
        ("별의 바다 제4권", "별의 바다", "", 4),
        ("星の海 (7)", "星の海", "", 7),
        ("星の海_08", "星の海", "", 8),
        ("星の海 上", "星の海", "", 1),
        ("星の海 2024", "星の海 2024", "", None),  # 연도처럼 보이는 4자리는 권수가 아니다
        ("mayu-sample", "mayu-sample", "", None),
    ],
)
def test_parse_name(name, title, author, volume):
    m = parse_name(name)
    assert (m.title, m.author, m.volume) == (title, author, volume)


def png(w=600, h=850) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(buf, "PNG")
    return buf.getvalue()


def make_zip(path, n=3, comic_info: str | None = None, size=(600, 850)):
    with zipfile.ZipFile(path, "w") as z:
        for i in range(1, n + 1):
            z.writestr(f"{i:03d}.png", png(*size))
        if comic_info is not None:
            z.writestr("ComicInfo.xml", comic_info)
    return path


def make_folder(path, n=3, sub=None, size=(600, 850)):
    for i in range(1, n + 1):
        d = path / sub if sub else path
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{i:03d}.png").write_bytes(png(*size))
    return path


COMIC_INFO = """<?xml version="1.0" encoding="utf-8"?>
<ComicInfo><Series>星の海</Series><Title>第1話</Title><Volume>2</Volume><Writer>山田太郎</Writer>
<LanguageISO>ja</LanguageISO></ComicInfo>"""


def test_comic_info_wins_over_file_name(tmp_path):
    b = read_bundle(make_zip(tmp_path / "random name.cbz", comic_info=COMIC_INFO))
    m = read_comic_info(b)
    assert (m.title, m.author, m.volume, m.source_lang) == ("星の海", "山田太郎", 2.0, "ja")


def test_comic_info_with_a_dtd_is_not_parsed(tmp_path):
    evil = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><ComicInfo><Series>&a;</Series></ComicInfo>'
    assert read_comic_info(read_bundle(make_zip(tmp_path / "x.zip", comic_info=evil))) is None


def test_discover_splits_paths_into_bundles(tmp_path):
    vol = make_folder(tmp_path / "series" / "vol1")  # zip과 함께 있는 이미지 폴더 = 묶음
    make_zip(tmp_path / "series" / "extra.zip")  # 폴더 안의 zip = 묶음
    z = make_zip(tmp_path / "single.zip")
    (tmp_path / "notes.txt").write_text("x")
    empty = tmp_path / "empty"
    empty.mkdir()
    sources, skipped = discover([tmp_path / "series", z, tmp_path / "notes.txt", empty, tmp_path / "nope.zip"])
    assert sources == [vol.resolve(), (tmp_path / "series" / "extra.zip").resolve(), z.resolve()]
    assert len(skipped) == 3


def test_folder_of_zips_and_image_folders_is_a_collection(tmp_path):
    """zip이 든 폴더를 놓으면 모음으로 본다: 이미지 하위 폴더도 각각 묶음 (폴더 자체가 묶음이 되지 않는다)."""
    (tmp_path / "drop").mkdir()
    make_zip(tmp_path / "drop" / "a.zip")
    toon = make_folder(tmp_path / "drop" / "toon_ep1")
    only_images = make_folder(tmp_path / "vol", sub="ch1")  # zip 없이 하위 폴더에만 이미지: 묶음 하나 (하위 폴더 = 화)
    make_folder(only_images, sub="ch2")
    sources, _ = discover([tmp_path / "drop", only_images])
    assert sources == [toon.resolve(), (tmp_path / "drop" / "a.zip").resolve(), only_images.resolve()]


def test_webtoon_is_detected_from_tall_slices_of_equal_width(tmp_path):
    paged = read_bundle(make_folder(tmp_path / "p", n=4))
    toon = read_bundle(make_folder(tmp_path / "w", n=4, size=(720, 2400)))
    assert estimate_format(paged) == "paged" and estimate_format(toon) == "webtoon"


@pytest.fixture
def lib(tmp_path):
    lib = Library(tmp_path / "lib")
    yield lib
    lib.close()


def test_plan_groups_volumes_of_one_work_in_order_and_finds_existing_work(tmp_path, lib):
    d = tmp_path / "in"
    d.mkdir()
    make_zip(d / "[山田太郎] 星の海 第02巻.zip")
    make_zip(d / "[山田太郎] 星の海 第01巻.zip")
    make_zip(d / "別の作品.zip")
    toon_dir = make_folder(tmp_path / "webtoon", size=(720, 2400))
    old = lib.create_work("星の海", "山田太郎")

    plan = plan_import([d, toon_dir], lib)
    by_title = {w.title: w for w in plan.works}
    star = by_title["星の海"]
    assert [b.volume for b in star.bundles] == [1, 2]  # 권수 순서
    assert star.work_id == old and star.candidates[0].id == old  # 같은 제목의 기존 작품을 미리 고른다
    assert by_title["別の作品"].work_id is None
    toon = by_title["webtoon"].bundles[0]
    assert toon.format == "webtoon" and toon.include  # 웹툰도 번역한다 (M6)
    assert [w.id for w in lib.works(kept=True)] == [old]  # 계획은 저장소를 바꾸지 않는다 (권 없는 작품이라 서재 목록에는 없다)


def test_commit_creates_works_and_queues_jobs_then_replan_marks_them_done(tmp_path, lib):
    a1 = make_zip(tmp_path / "星の海 1巻.zip")
    a2 = make_zip(tmp_path / "星の海 2巻.zip")
    plan = plan_import([a2, a1], lib).to_dict()
    plan["works"][0]["title"] = "星の海 (改題)"  # 사용자가 고친 제목
    jobs = commit_import(lib, plan, JobSpec())
    assert [j.status for j in jobs] == [QUEUED, QUEUED]
    (work,) = lib.works()
    assert work.title == "星の海 (改題)" and [b.volume for b in lib.bundles(work.id)] == [1, 2]

    for j in jobs:  # 번역이 끝났다고 치면
        lib.claim(j.id)
        lib.finish(j.id)
    again = plan_import([a1], lib)
    (w,) = again.works
    assert w.work_id == work.id and w.bundles[0].existing_status == DONE and not w.bundles[0].include


@pytest.mark.parametrize("bad", ["-1", "nan", "inf"])
def test_unknown_comic_info_volume_falls_back_to_the_file_name(tmp_path, bad):
    """ComicInfo의 -1은 '모름'이다. NaN·무한대와 함께 버려서 파일 이름의 권수(v02)가 권 순서를 정한다."""
    info = COMIC_INFO.replace("<Volume>2</Volume>", f"<Volume>{bad}</Volume>")
    assert read_comic_info(read_bundle(make_zip(tmp_path / "Foo v02.cbz", comic_info=info))).volume is None


def test_volume_zero_from_comic_info_is_kept(tmp_path):
    """0권(프롤로그 등)은 실제로 있는 권이다."""
    info = COMIC_INFO.replace("<Volume>2</Volume>", "<Volume>0</Volume>")
    assert read_comic_info(read_bundle(make_zip(tmp_path / "Foo v02.cbz", comic_info=info))).volume == 0
