"""배경: 표지에서 색을 뽑는 규칙(node로 실제 코드를 돌린다), 화면별 배선, 고른 배경 이미지(서버)."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui" / "src"
CSS = (UI / "styles.css").read_text(encoding="utf-8")
APP = (UI / "App.tsx").read_text(encoding="utf-8")
BACKDROP = (UI / "Backdrop.tsx").read_text(encoding="utf-8")


def run_ts(tmp_path, body: str):
    """ui/src/coverColors.ts를 그대로 불러 body를 돌리고 JSON 결과를 받는다."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node 없음")
    script = tmp_path / "run.mts"
    url = (UI / "coverColors.ts").as_uri()
    script.write_text(f'import {{ coverColors, glow }} from "{url}";\n{body}\n', encoding="utf-8")
    out = subprocess.run(
        [node, "--experimental-strip-types", "--no-warnings", str(script)],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return json.loads(out.stdout)


PIXELS = """
const px = (list) => new Uint8ClampedArray(list.flatMap(([rgb, n]) => Array(n).fill([...rgb, 255]).flat()));
const W = [250, 248, 240], K = [20, 20, 20], G = [128, 128, 128];
const Y = [235, 200, 40], B = [40, 90, 200], R = [200, 40, 40];
"""


def test_black_and_white_covers_get_no_colors(tmp_path):
    got = run_ts(
        tmp_path,
        PIXELS
        + """
console.log(JSON.stringify([
  coverColors(px([[W, 800], [K, 500], [G, 300]])),          // 흑백 원고
  coverColors(px([[W, 970], [Y, 30]])),                     // 색이 3%: 흑백으로 본다
  coverColors(px([[W, 900], [[30, 10, 10], 100]])),         // 아주 어두운 색은 색으로 세지 않는다
  coverColors(px([[W, 950], [Y, 50]])) !== null,            // 5%면 색 표지
]));""",
    )
    assert got == [None, None, None, True]


def test_colors_are_ranked_by_how_much_of_the_cover_they_fill(tmp_path):
    got = run_ts(
        tmp_path,
        PIXELS
        + """
console.log(JSON.stringify([
  coverColors(px([[W, 400], [Y, 400], [B, 150], [R, 50]])),
  coverColors(px([[K, 500], [Y, 500]])),                    // 한 색뿐이면 그 색으로 세 자리를 채운다
]));""",
    )
    (y, b, r), one = got
    assert y[0] > 200 and y[2] < 80 and b[2] > 150 and r[0] > 150 and r[1] < 80
    assert len(one) == 3 and one[0] == one[1] == one[2]


def test_glow_is_deep_on_dark_and_pale_on_light_with_bounded_saturation(tmp_path):
    got = run_ts(
        tmp_path,
        """
console.log(JSON.stringify([
  glow([235, 200, 40], true), glow([235, 200, 40], false),
  glow([255, 0, 0], true),                                  // 채도는 70%를 넘지 않는다
  glow([120, 110, 100], false),                             // 흐린 색도 35%까지는 올린다
]));""",
    )
    hsl = [tuple(map(int, re.findall(r"\d+", s))) for s in got]
    assert hsl[0][2] == 24 and hsl[1][2] == 84 and 40 <= hsl[0][0] <= 55
    assert hsl[2] == (0, 70, 24) and hsl[3][1] == 35


def test_each_view_gets_its_own_backdrop():
    # 작품·설정집: 표지를 깔고, 결과 보기: 색만, 서재·설정: 표지 없음 — 그 위에 설정(pref)이 고른 방식
    assert (
        'mode={shown.kind === "work" || shown.kind === "bible" ? "cover" : shown.kind === "viewer" ? "tint" : "none"}'
        in APP
    )
    assert 'pref={status?.backdrop ?? { mode: "cover", image: null }}' in APP
    assert APP.index("<Backdrop") < APP.index("<header")  # 맨 뒤에 깐다
    # 결과 보기는 어느 방식이든 그림 없이 색만 (흑백이면 기본 배경)
    assert 'if (mode === "tint") {' in BACKDROP and "if (!colors) return null;" in BACKDROP
    # 표지는 흑백이면 깔지 않고, 고른 이미지는 흑백이어도 모든 화면에 깐다
    assert 'mode === "tint" ? null : (mine ?? (mode === "cover" && cover && colors ?' in BACKDROP
    # 결과 보기의 색도 고른 이미지가 있으면 그 이미지에서 (표지가 아니라)
    assert "const colors = useCoverColors(mine ?? (cover ?" in BACKDROP
    assert 'const follow = pref.mode === "cover" && mode !== "none";' in BACKDROP
    assert 'const mine = pref.mode === "image" && pref.image ?' in BACKDROP


def test_settings_offer_three_backgrounds_and_ask_for_an_image_when_there_is_none():
    setup = (UI / "Setup.tsx").read_text(encoding="utf-8")
    assert "<BackdropPicker c={c} />" in setup
    assert 'if (v === "image" && !c.backdrop_image) choose();' in setup  # 고른 이미지가 없으면 바로 고르기
    for v in ("cover", "image", "none"):
        assert f'<option value="{v}"' in setup
    assert 'act.mutate({ path: "/backdrop/image", method: "DELETE" })' in setup
    desktop = (ROOT / "src" / "kotonoha" / "desktop.py").read_text(encoding="utf-8")
    assert 'elif kind == "image":' in desktop


# ---------- 서버: 고르기 · 보내기 · 지우기 ----------
H = {"X-Kotonoha-Token": "t"}


@pytest.fixture
def api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from kotonoha import connect as C
    from kotonoha.library import Library
    from kotonoha.server import AppState, create_app

    from .test_connect import MemoryKeys

    monkeypatch.setenv("KOTONOHA_DATA_DIR", str(tmp_path / "data"))
    lib = Library(tmp_path / "lib")
    st = AppState(lib)
    st.conn = C.Connection(keys=MemoryKeys(), status=lambda: {"installed": True, "logged_in": True})
    yield TestClient(create_app("t", state=st)), st
    lib.close()


def image(path: Path, size=(4000, 3000), mode="RGBA", **save) -> Path:
    from PIL import Image

    Image.new(mode, size, (200, 40, 40, 0) if mode == "RGBA" else (200, 40, 40)).save(path, **save)
    return path


def test_choosing_an_image_copies_it_small_and_switches_to_my_image(api, tmp_path):
    from PIL import Image

    from kotonoha import backdrop
    from kotonoha.connect import Settings

    client, st = api
    assert client.get("/api/status", headers=H).json()["backdrop"] == {"mode": "cover", "image": None}
    assert client.patch("/api/connect", json={"backdrop": "photo"}, headers=H).status_code == 400
    assert client.patch("/api/connect", json={"backdrop": "none"}, headers=H).json()["backdrop"] == "none"
    assert Settings.load().backdrop == "none"  # 다시 켜도 남는다

    asked = []
    st.pick = lambda kind: asked.append(kind) or []
    d = client.post("/api/backdrop/pick", headers=H).json()  # 취소: 그대로
    assert asked == ["image"] and d["backdrop"] == "none" and d["backdrop_image"] is None

    src = image(tmp_path / "wall.png")  # 큰 PNG, 투명
    st.pick = lambda kind: [str(src)]
    d = client.post("/api/backdrop/pick", headers=H).json()
    assert d["backdrop"] == "image" and d["backdrop_image"]
    src.unlink()  # 원본을 지워도 복사해 둔 것이 남는다
    r = client.get(f"/api/backdrop/image?v={d['backdrop_image']}", headers=H)
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    with Image.open(backdrop.image_path()) as im:
        assert im.format == "JPEG" and im.size == (1600, 1200)
        assert im.getpixel((5, 5)) == (128, 128, 128)  # 투명한 곳은 검게 되지 않고 중간 회색
    assert client.get("/api/status", headers=H).json()["backdrop"] == {"mode": "image", "image": d["backdrop_image"]}

    # 이미지가 아닌 파일: 422, 지금 이미지와 설정은 그대로
    bad = tmp_path / "notes.png"
    bad.write_text("hello")
    st.pick = lambda kind: [str(bad)]
    assert client.post("/api/backdrop/pick", headers=H).status_code == 422
    assert backdrop.version() == d["backdrop_image"] and Settings.load().backdrop == "image"

    # 지우면 표지 따라가기로 돌아간다
    d = client.delete("/api/backdrop/image", headers=H).json()
    assert d["backdrop"] == "cover" and d["backdrop_image"] is None
    assert client.get("/api/backdrop/image", headers=H).status_code == 404


def test_photo_orientation_is_applied_before_saving(tmp_path, monkeypatch):
    from PIL import Image

    from kotonoha import backdrop

    monkeypatch.setenv("KOTONOHA_DATA_DIR", str(tmp_path / "data"))
    exif = Image.Exif()
    exif[0x0112] = 6  # 오른쪽으로 90° 돌려 보는 사진
    src = image(tmp_path / "phone.jpg", size=(300, 100), mode="RGB", exif=exif.tobytes())
    backdrop.save(src)
    with Image.open(backdrop.image_path()) as im:
        assert im.size == (100, 300)


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS의 sips로 HEIC를 읽는다")
def test_heic_photos_open_on_macos(tmp_path, monkeypatch):
    from PIL import Image

    from kotonoha import backdrop

    monkeypatch.setenv("KOTONOHA_DATA_DIR", str(tmp_path / "data"))
    jpg = image(tmp_path / "p.jpg", size=(400, 300), mode="RGB")
    heic = tmp_path / "IMG_0001.HEIC"
    subprocess.run(
        ["/usr/bin/sips", "-s", "format", "heic", str(jpg), "--out", str(heic)], capture_output=True, check=True
    )
    backdrop.save(heic)
    with Image.open(backdrop.image_path()) as im:
        assert im.size == (400, 300)


def test_unknown_background_setting_falls_back_to_the_cover(tmp_path, monkeypatch):
    from kotonoha.connect import Settings

    monkeypatch.setenv("KOTONOHA_DATA_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text('{"backdrop": "video"}', encoding="utf-8")
    assert Settings.load().backdrop == "cover"


def block(sel: str) -> str:
    found = re.findall(r"(?m)^" + re.escape(sel) + r"\s*\{([^}]*)\}", CSS)
    assert len(found) == 1, (sel, len(found))  # 뒤에서 다시 쓰면 앞 규칙을 덮는다
    return found[0]


def test_backdrop_sits_behind_everything_and_keeps_text_readable():
    assert "z-index: -1" in block(".backdrop") and "pointer-events: none" in block(".backdrop")
    assert "blur(" in block(".backdrop img")
    # 바탕색으로 덮어 글자 대비를 지킨다. 결과 보기(tint)는 덮지 않는다(그림이 없다)
    assert "var(--bg)" in block(".backdrop::after") and "content: none" in block(".backdrop.tint::after")
    dark = re.search(r"prefers-color-scheme: dark\)\s*\{[^@]*?\.backdrop img\s*\{([^}]*)\}", CSS)
    assert dark and "brightness(" in dark.group(1)  # 어두운 모드에서 흰 종이가 떠오르지 않게
    motion = re.search(r"prefers-reduced-motion: reduce\)\s*\{[^@]*?\.backdrop\s*\{([^}]*)\}", CSS)
    assert motion and "animation: none" in motion.group(1)


def test_text_over_a_picture_stays_readable_in_light_mode():
    # 그림을 덮는 바탕색: 위 45% → 아래 82% (이보다 옅으면 글자가 묻힌다)
    after = block(".backdrop::after")
    assert "color-mix(in srgb, var(--bg) 45%, transparent)" in after
    assert "color-mix(in srgb, var(--bg) 82%, transparent) 75%" in after
    dark = re.search(r"prefers-color-scheme: dark\)\s*\{[^@]*?\.backdrop img\s*\{([^}]*)\}", CSS)
    assert "brightness(0.5)" in dark.group(1)
    # 그림이 깔린 동안(data-backdrop) 밝은 모드의 흐린 글자를 진하게. 뒤에 같은 규칙이 또 있으면 덮이므로 한 번씩만
    rules = dict(re.findall(r"(:root\[data-backdrop\][^{]*)\{\s*--muted: (#[0-9a-f]{6});\s*\}", CSS))
    assert CSS.count(":root[data-backdrop]") == len(rules) == 3, rules
    page, glass, solid = (
        rules[k]
        for k in (
            ":root[data-backdrop] ",
            ":root[data-backdrop] .glass ",
            ":root[data-backdrop] :is(.sheet, .menu, .popover) ",
        )
    )
    text = _hex(re.search(r"--text: (#[0-9a-f]{6})", CSS).group(1))
    black = (0, 0, 0)  # 가장 나쁜 경우: 흐리지 않은 순검정
    # 그림 바로 위: 맨 위 3:1, 창 높이 30%부터 4.5:1
    assert contrast(page, over_cover(black, overlay_at(0))) >= 3.0
    for h in (30, 50, 75):
        assert contrast(page, over_cover(black, overlay_at(h))) >= 4.5, h
    # 유리 안: 맨 위부터 4.5:1, 그리고 본문 글자와 구별된다(2:1 이상)
    for name, color, alpha in (("glass", glass, "--glass"), ("solid", solid, "--glass-strong")):
        a = float(re.search(alpha + r": rgba\(255, 255, 255, ([0-9.]+)\)", CSS).group(1))
        surface = [255 * a + c * (1 - a) for c in over_cover(black, overlay_at(0))]
        assert contrast(color, surface) >= 4.5, name
        assert contrast(color, text) >= 2.0, name
    # 화면: 그림이 생기고 없어질 때마다 다시 정하고, 떠날 때 지운다
    assert 'document.documentElement.toggleAttribute("data-backdrop", !!picture);' in BACKDROP
    assert 'return () => document.documentElement.removeAttribute("data-backdrop");\n  }, [picture]);' in BACKDROP


def overlay_at(percent: float) -> float:
    """.backdrop::after 의 바탕색 덮개 세기를 창 높이 percent% 에서 (CSS의 그라데이션을 읽어 셈)."""
    m = re.search(
        r"var\(--bg\) (\d+)%, transparent\), color-mix\(in srgb, var\(--bg\) (\d+)%, transparent\) (\d+)%",
        block(".backdrop::after"),
    )
    top, bottom, stop = int(m.group(1)) / 100, int(m.group(2)) / 100, int(m.group(3))
    return top + (bottom - top) * min(percent, stop) / stop


def _lin(c):
    c /= 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _lum(rgb):
    r, g, b = map(_lin, rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _hex(h):
    return tuple(int(h[i : i + 2], 16) for i in (1, 3, 5))


def over_cover(cover, overlay):
    """밝은 바탕(--bg) 위에 표지(불투명도 0.85)를 깔고 바탕색을 overlay만큼 덮은 색 (흐림은 무시: 가장 나쁜 경우)."""
    bg = _hex(re.search(r"--bg: (#[0-9a-f]{6})", CSS).group(1))
    px = [c * 0.85 + b * 0.15 for c, b in zip(cover, bg, strict=True)]
    return [b * overlay + p * (1 - overlay) for b, p in zip(bg, px, strict=True)]


def contrast(fg_hex, bg_rgb):
    a, b = sorted([_lum(_hex(fg_hex)), _lum(bg_rgb)], reverse=True)
    return (a + 0.05) / (b + 0.05)


def test_huge_image_files_are_refused(tmp_path, monkeypatch):
    from kotonoha import backdrop

    monkeypatch.setenv("KOTONOHA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(backdrop, "MAX_BYTES", 1000)
    big = tmp_path / "noise.bin"
    big.write_bytes(os.urandom(2000))
    with pytest.raises(ValueError, match="too large"):
        backdrop.save(big)
    assert backdrop.version() is None
