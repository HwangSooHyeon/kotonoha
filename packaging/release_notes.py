"""릴리스 본문을 만든다: packaging/release-notes.md 의 {version}·{download} 자리를 태그로 채운다.

    python3 packaging/release_notes.py v1.0.0rc6 > notes.md

GitHub 릴리스 페이지는 파일 목록(Assets)을 늘 본문 아래에 둔다. 그래서 본문 맨 위 표에서 바로 받을 수 있게
파일 이름마다 그 릴리스의 다운로드 링크를 건다. CI(.github/workflows/build.yml)의 release 단계가 쓴다.
"""

import os
import sys
from pathlib import Path

TEMPLATE = Path(__file__).with_name("release-notes.md")


def render(tag: str, repo: str = "HwangSooHyeon/kotonoha") -> str:
    if not tag.startswith("v"):
        raise SystemExit(f"tag must look like v1.2.3: {tag}")
    text = TEMPLATE.read_text(encoding="utf-8")
    return text.replace("{version}", tag[1:]).replace(
        "{download}", f"https://github.com/{repo}/releases/download/{tag}"
    )


if __name__ == "__main__":
    sys.stdout.write(render(sys.argv[1], os.environ.get("GITHUB_REPOSITORY") or "HwangSooHyeon/kotonoha"))
