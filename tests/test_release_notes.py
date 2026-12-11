"""릴리스 본문: 맨 위 표의 파일 이름이 그 릴리스의 실제 다운로드 링크가 되는지 (packaging/release_notes.py)."""

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packaging"))
from release_notes import render

# v1.0.0rc6 릴리스에 실제로 올라간 파일 (2026-12-11, gh release view). 빌드가 파일 이름을 바꾸면 여기와 본문을 같이 고친다.
ASSETS = {
    "Kotonoha-1.0.0rc6-macos-arm64.dmg",
    "Kotonoha-1.0.0rc6-windows-x64-setup.exe",
    "Kotonoha-1.0.0rc6-windows-x64-portable.zip",
    "Kotonoha-1.0.0rc6-linux-x86_64.AppImage",
    "Kotonoha-1.0.0rc6-linux-lgpl-sources.tar.gz",
    "SHA256SUMS.txt",
}
BASE = "https://github.com/HwangSooHyeon/kotonoha/releases/download/v1.0.0rc6/"


def test_every_link_points_at_a_real_asset_of_that_release():
    notes = render("v1.0.0rc6")
    links = re.findall(r"\]\((https://[^)]+)\)", notes)
    assert links and all(u.startswith(BASE) for u in links)
    assert {u[len(BASE) :] for u in links} == ASSETS  # 받을 파일 다섯과 체크섬 모두에 링크가 있다
    assert "<version>" not in notes and "{" not in notes


def test_download_table_comes_first_and_links_the_file_names():
    notes = render("v1.0.0rc6")
    table = notes[notes.index("## 받기") : notes.index("## 받기") + 1200]
    for name in ("macos-arm64.dmg", "windows-x64-setup.exe", "windows-x64-portable.zip", "linux-x86_64.AppImage"):
        assert f"[`Kotonoha-1.0.0rc6-{name}`]({BASE}Kotonoha-1.0.0rc6-{name})" in table
    assert notes.index("## 받기") < 200  # 본문 맨 위


def test_ci_builds_the_notes_from_the_tag():
    wf = (ROOT / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
    assert 'python3 packaging/release_notes.py "$GITHUB_REF_NAME" > notes.md' in wf
    assert "--notes-file notes.md" in wf and "--notes-file packaging/release-notes.md" not in wf


def test_rejects_a_tag_without_v():
    with pytest.raises(SystemExit):
        render("1.0.0")
