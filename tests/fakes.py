"""테스트용 가짜 제공자·가짜 감지와 합성 원고 (v1-plan 5. 테스트 방침: 기록된 응답을 재생해 결정적으로)."""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from kotonoha.ai.provider import Completion
from kotonoha.vision import DetectedRegion, GlyphMask


class FakeProvider:
    """미리 정한 응답을 차례로 돌려주고, 받은 요청을 기록한다.

    응답은 dict(구조화 출력), 예외(던짐), 또는 인자 없는 함수(부른 결과를 다시 응답으로 본다)다.
    """

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def complete(self, system, content, schema, model, effort):
        self.requests.append({"system": system, "content": content, "model": model})
        if not self.responses:
            raise AssertionError(f"unexpected call #{len(self.requests)}: {texts(self.requests[-1])[:200]}")
        r = self.responses.pop(0)
        if callable(r):
            r = r()
        if isinstance(r, Exception):
            raise r
        return Completion(r, model, wall_s=1.0, cost_usd=0.01)


def region(id_, **kw):
    base = {
        "id": id_,
        "is_text": True,
        "reading_order": id_,
        "kind": "dialogue",
        "tone": "normal",
        "speaker": "mayu",
        "speaker_confidence": "high",
        "addressee": "ani",
        "source_text": f"src{id_}",
        "translation": f"번역 {id_}",
        "memo": "",
    }
    return base | kw


def texts(req) -> str:
    return "\n".join(b["text"] for b in req["content"] if b["type"] == "text")


def has_image(req) -> bool:
    return any(b["type"] == "image" for b in req["content"])


# ---------- 합성 원고 ----------
FONT = ImageFont.load_default(40)


def bubble_page(text: str | None) -> tuple[bytes, list[DetectedRegion]]:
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
    x0, y0, x1, y1 = int(box[0]) - 8, int(box[1]) - 8, int(box[2]) + 8, int(box[3]) + 8
    g = GlyphMask(x0, y0, glyph[y0:y1, x0:x1])
    return _png(im), [DetectedRegion(box, "bubble_text", 0.9, (100.0, 150.0, 500.0, 650.0), text, g)]


def _png(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


PAGES = {"1.png": "ABCD", "2.png": None, "3.png": "XYZ"}  # 2쪽은 글자 없음


def make_bundle(root: Path) -> tuple[Path, list[list[DetectedRegion]]]:
    """3쪽짜리 폴더 묶음. 반환: (폴더, 페이지별 감지 결과)."""
    root.mkdir(parents=True)
    dets = []
    for name, text in PAGES.items():
        data, d = bubble_page(text)
        (root / name).write_bytes(data)
        dets.append(d)
    return root, dets


class FakeVision:
    def __init__(self, per_page):
        self.per_page = list(per_page)

    def find_text(self, img):
        return self.per_page.pop(0)


def no_inpaint(crop, mask):
    raise AssertionError("LaMa should not be needed for flat bubbles")


# 시험 묶음에 대한 응답 (작품 분석 → 1쪽 → 3쪽. 2쪽은 글자가 없어 호출하지 않는다)
BIBLE = {"summary": "s", "characters": [{"id": "mayu"}]}
PAGE1 = {"regions": [region(1, translation="오늘은 일찍 들어가고 싶은데", speaker_confidence="low")], "missing_regions": []}
PAGE3 = {"regions": [region(1, is_text=False)], "missing_regions": []}  # 3쪽: 오검출


# ---------- 편집 (M5): 감지가 말풍선 하나를 놓친 페이지 ----------
BUBBLE_A = (60.0, 40.0, 540.0, 360.0)  # 감지한 말풍선
BUBBLE_B = (60.0, 420.0, 540.0, 760.0)  # 감지가 놓친 말풍선
DRAWN_B = (110.0, 470.0, 490.0, 710.0)  # 사람이 그려 넣는 상자 (말풍선 B 안쪽)


def two_bubble_page() -> tuple[bytes, list[DetectedRegion]]:
    """말풍선 둘. 감지 결과에는 위(A)만 있다."""
    im = Image.new("RGB", (600, 800), (180, 190, 200))
    d = ImageDraw.Draw(im)
    mask = Image.new("L", im.size, 0)
    md = ImageDraw.Draw(mask)
    for b in (BUBBLE_A, BUBBLE_B):
        d.ellipse(b, fill="white", outline="black", width=4)
    for (cx, cy), text in (((300, 200), "ABCD"), ((300, 590), "EFG")):
        d.text((cx, cy), text, font=FONT, anchor="mm", fill="black")
        md.text((cx, cy), text, font=FONT, anchor="mm", fill=255)
    glyph = np.array(mask) > 0
    glyph[400:] = False  # A의 글자만
    ys, xs = np.nonzero(glyph)
    box = (float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1))
    x0, y0, x1, y1 = int(box[0]) - 8, int(box[1]) - 8, int(box[2]) + 8, int(box[3]) + 8
    return _png(im), [DetectedRegion(box, "bubble_text", 0.9, BUBBLE_A, "ABCD", GlyphMask(x0, y0, glyph[y0:y1, x0:x1]))]


def make_edit_bundle(root: Path) -> tuple[Path, list[list[DetectedRegion]]]:
    """3쪽: 1쪽 말풍선 둘(하나만 감지), 2쪽 글자 없음, 3쪽 말풍선 하나."""
    root.mkdir(parents=True)
    pages = [two_bubble_page(), bubble_page(None), bubble_page("XYZ")]
    for name, (data, _) in zip(["1.png", "2.png", "3.png"], pages, strict=True):
        (root / name).write_bytes(data)
    return root, [d for _, d in pages]


class EditVision(FakeVision):
    """감지는 미리 정한 결과, 그려 넣은 상자는 어두운 픽셀을 글자로 읽는다."""

    def __init__(self, per_page=(), text="EFG"):
        super().__init__(per_page)
        self.text = text
        self.reads = []

    def read_region(self, img, area):
        """가운데 60% 안의 어두운 픽셀 (실제 글자 분할 모델처럼 말풍선 외곽선은 빼려고)."""
        x0, y0, x1, y1 = (round(v) for v in area)
        crop = img[y0:y1, x0:x1]
        mask = crop.max(axis=2) < 100
        h, w = mask.shape
        inner = np.zeros_like(mask)
        inner[int(h * 0.2) : int(h * 0.8), int(w * 0.2) : int(w * 0.8)] = True
        mask &= inner
        ys, xs = np.nonzero(mask)
        box = (float(x0 + xs.min()), float(y0 + ys.min()), float(x0 + xs.max() + 1), float(y0 + ys.max() + 1))
        self.reads.append(area)
        return DetectedRegion(box, "bubble_text", 1.0, tuple(area), self.text, GlyphMask(x0, y0, mask))


# ---------- 웹툰 (M6): 화 하나 = 조각 4개 (600×1600), 조각 경계에 걸친 말풍선 하나, 글자 없는 조각 하나 ----------
TOON_W, TOON_PIECE = 600, 1600
TOON_BUBBLES = [  # (말풍선, 글자 가운데, 글자)
    ((100, 200, 500, 500), (300, 350), "AB"),
    ((100, 1450, 500, 1760), (300, 1605), "CD"),  # 1·2번 조각 경계(1600)에 걸침
    ((100, 3900, 500, 4200), (300, 4050), "EF"),
]


def toon_strip() -> tuple[Image.Image, list[DetectedRegion]]:
    im = Image.new("RGB", (TOON_W, TOON_PIECE * 4), (200, 215, 230))
    d = ImageDraw.Draw(im)
    regions = []
    for bubble, (cx, cy), text in TOON_BUBBLES:
        d.ellipse(bubble, fill="white", outline="black", width=4)
        mask = Image.new("L", im.size, 0)
        for target, fill in ((d, "black"), (ImageDraw.Draw(mask), 255)):
            target.text((cx, cy), text, font=FONT, anchor="mm", fill=fill)
        glyph = np.array(mask) > 0
        ys, xs = np.nonzero(glyph)
        box = (float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1))
        x0, y0, x1, y1 = int(box[0]) - 8, int(box[1]) - 8, int(box[2]) + 8, int(box[3]) + 8
        regions.append(DetectedRegion(box, "bubble_text", 0.9, tuple(float(v) for v in bubble), text,
                                      GlyphMask(x0, y0, glyph[y0:y1, x0:x1])))
    return im, regions


def make_toon_bundle(root: Path) -> tuple[Path, list[list[DetectedRegion]]]:
    """웹툰 묶음: ep1/ 아래 조각 4개 (4번째는 글자 없음). 반환: (폴더, 스트립 하나의 감지 결과)."""
    strip, regions = toon_strip()
    (root / "ep1").mkdir(parents=True)
    for i in range(4):
        strip.crop((0, i * TOON_PIECE, TOON_W, (i + 1) * TOON_PIECE)).save(root / "ep1" / f"{i + 1:03}.png")
    return root, [regions]
