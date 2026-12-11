"""다운로드 배지: 앱 설치 파일만 센다 (packaging/download_badge.py, .github/workflows/badges.yml)."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packaging"))
from download_badge import count, releases_from, short


def rel(tag, *assets):
    return {"tag_name": tag, "assets": [{"name": n, "download_count": c} for n, c in assets]}


def test_counts_only_app_installers_of_app_releases():
    releases = [
        rel("assets-v1", ("fonts__ComicNeue-Bold.ttf", 248), ("models__lama__lama-manga-dynamic.onnx", 4)),
        rel(
            "v1.0.0rc6",
            ("Kotonoha-1.0.0rc6-macos-arm64.dmg", 6),
            ("Kotonoha-1.0.0rc6-windows-x64-setup.exe", 2),
            ("Kotonoha-1.0.0rc6-windows-x64-portable.zip", 2),
            ("Kotonoha-1.0.0rc6-linux-x86_64.AppImage", 2),
            ("Kotonoha-1.0.0rc6-linux-lgpl-sources.tar.gz", 2),
            ("SHA256SUMS.txt", 3),
        ),
    ]
    assert count(releases) == 12


def test_short_numbers_like_shields():
    assert [short(n) for n in (0, 22, 999, 1000, 1109, 12345)] == ["0", "22", "999", "1k", "1.1k", "12.3k"]


def test_reads_paginated_lines_and_arrays():
    lines = "\n".join(json.dumps(rel(f"v{i}", ("a.dmg", i))) for i in (1, 2))
    assert count(releases_from(lines)) == 3
    assert count(releases_from(json.dumps([rel("v1", ("a.dmg", 5))]))) == 5


def test_readmes_use_the_counted_badge():
    for name in ("README.md", "README.en.md", "README.ja.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "img.shields.io/github/downloads/" not in text  # 보관용 릴리스까지 세던 배지
        assert "kotonoha%2Fbadges%2Fdownloads.json" in text


def test_ignores_installer_names_outside_app_releases():
    """보관용·시험용 릴리스에 설치 파일 이름이 있어도 세지 않는다."""
    assert (
        count(
            [rel("assets-v2", ("Kotonoha-x-macos-arm64.dmg", 50)), rel("v1.0.0", ("Kotonoha-1.0.0-macos-arm64.dmg", 1))]
        )
        == 1
    )
