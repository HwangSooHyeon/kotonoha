"""끝에서 끝까지 (M1 완료 기준): 시험용 페이지 묶음 → 번역된 폴더.

가짜 감지와 가짜 AI로 결정적으로 돌린다. 지우기(단색 채우기)와 식자(Pretendard)는 실제 코드다.
"""

import io

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from kotonoha.ai import FLAG_SPEAKER, ModelChoice
from kotonoha.importing import read_bundle
from kotonoha.pipeline import Options, already_target, run
from kotonoha.vision import DetectedRegion, GlyphMask

from .test_ai import FakeProvider, region

pytestmark = pytest.mark.fonts
FONT = ImageFont.load_default(40)


def bubble_page(text: str | None):
    """흰 말풍선 하나(글자는 라틴 문자로 대신). 반환: (PNG 바이트, 감지 결과)."""
    im = Image.new("RGB", (600, 800), (180, 190, 200))
    d = ImageDraw.Draw(im)
    if text is None:
        return _png(im), []
    d.ellipse([100, 150, 500, 650], fill="white", outline="black", width=4)
    mask = Image.new("L", im.size, 0)
    for target, fill in ((d, "black"), (ImageDraw.Draw(mask), 255)):
        target.text((300, 400), text, font=FONT, anchor="mm", fill=fill)
    glyph = np.array(mask) > 0
    ys, xs = np.nonzero(glyph)
    box = (float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1))
    g = GlyphMask(int(box[0]) - 8, int(box[1]) - 8, glyph[int(box[1]) - 8 : int(box[3]) + 8, int(box[0]) - 8 : int(box[2]) + 8])
    return _png(im), [DetectedRegion(box, "bubble_text", 0.9, (100.0, 150.0, 500.0, 650.0), text, g)]


def _png(im):
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


class FakeVision:
    def __init__(self, per_page):
        self.per_page = list(per_page)

    def find_text(self, img):
        return self.per_page.pop(0)


@pytest.fixture
def bundle(tmp_path):
    root = tmp_path / "vol"
    root.mkdir()
    pages = {"1.png": bubble_page("ABCD"), "2.png": bubble_page(None), "3.png": bubble_page("XYZ")}
    for name, (data, _) in pages.items():
        (root / name).write_bytes(data)
    return root, [pages[n][1] for n in ("1.png", "2.png", "3.png")]


def test_bundle_to_translated_folder(bundle):
    root, dets = bundle
    fake = FakeProvider(
        {"summary": "s", "characters": [{"id": "mayu"}]},  # 작품 분석
        {"regions": [region(1, translation="오늘은 일찍 들어가고 싶은데", speaker_confidence="low")], "missing_regions": []},
        {"regions": [region(2, is_text=False)], "missing_regions": []},  # 3페이지: 오검출
    )
    opts = Options(analysis=ModelChoice("opus", "high"), translation=ModelChoice("sonnet", "medium"))
    report = run(root, opts, fake, vision=FakeVision(dets), log=lambda _: None)

    out = report.output
    assert out.name == "vol [ko]" and sorted(p.name for p in out.iterdir()) == ["1.png", "2.png", "3.png"]
    # 바뀌지 않은 페이지는 바이트 그대로
    assert (out / "2.png").read_bytes() == (root / "2.png").read_bytes()
    assert (out / "3.png").read_bytes() == (root / "3.png").read_bytes()
    # 바뀐 페이지: 지운 자리와 새 글자 밖의 픽셀은 그대로 (PNG라 디코딩 결과로 비교 가능)
    p1 = report.pages[0]
    before = np.array(Image.open(root / "1.png").convert("RGB"))
    after = np.array(Image.open(out / "1.png").convert("RGB"))
    changed = (after != before).any(axis=2)
    assert changed.any() and not (changed & ~p1.allowed()).any()

    by_id = {r.id: r for r in report.regions}
    assert by_id[1].treatment == "replace" and by_id[1].clean_method == "fill" and FLAG_SPEAKER in by_id[1].flags
    assert by_id[2].treatment == "ignore"
    # 번역 호출에 설정집과 영역 번호가 들어간다
    assert '"mayu"' in fake.requests[1]["system"] and "#1 [bubble_text]" in str(fake.requests[1]["content"])
    # 2페이지 번역 호출에는 1페이지 번역문이 흐름용으로 들어간다
    assert "오늘은 일찍 들어가고 싶은데" in str(fake.requests[2]["content"])


def test_source_is_never_modified(bundle):
    root, dets = bundle
    before = {p.name: p.read_bytes() for p in root.iterdir()}
    fake = FakeProvider({"summary": "", "characters": []},
                        {"regions": [region(1)], "missing_regions": []}, {"regions": [region(2)], "missing_regions": []})
    run(root, Options(), fake, vision=FakeVision(dets), log=lambda _: None)
    assert {p.name: p.read_bytes() for p in root.iterdir()} == before
    assert read_bundle(root).names  # 원본 묶음은 그대로 읽힌다


def test_text_already_in_target_language_is_ignored():
    assert already_target("안녕하세요", "ko") and not already_target("こんにちは", "ko") and not already_target("...", "ko")
