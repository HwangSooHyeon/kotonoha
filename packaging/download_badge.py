"""다운로드 배지 숫자: 앱 설치 파일을 받은 횟수만 더해 shields.io endpoint JSON으로 쓴다.

    gh api repos/OWNER/REPO/releases --paginate --jq '.[]' > releases.jsonl
    python3 packaging/download_badge.py releases.jsonl > downloads.json

세는 것: `v`로 시작하는 릴리스의 dmg · setup.exe · portable.zip · AppImage.
세지 않는 것: 모델·글꼴 보관용 릴리스(assets-v1. 앱과 CI가 받아 간다), 체크섬, LGPL 소스 묶음.
.github/workflows/badges.yml 이 몇 시간마다 돌린다.
"""

import json
import re
import sys
from pathlib import Path

APP = re.compile(r"\.(dmg|AppImage)$|-setup\.exe$|-portable\.zip$")


def count(releases: list[dict]) -> int:
    return sum(
        a["download_count"]
        for r in releases
        if r["tag_name"].startswith("v")
        for a in r["assets"]
        if APP.search(a["name"])
    )


def short(n: int) -> str:
    """1234 → 1.2k (shields.io 기본 배지와 같은 모양)."""
    if n < 1000:
        return str(n)
    return f"{n / 1000:.1f}".rstrip("0").rstrip(".") + "k"


def releases_from(text: str) -> list[dict]:
    """gh api --paginate --jq '.[]' 는 한 줄에 릴리스 하나. 배열 하나(JSON)도 받는다."""
    text = text.strip()
    if text.startswith("["):
        return json.loads(text)
    return [json.loads(line) for line in text.splitlines() if line.strip()]


if __name__ == "__main__":
    n = count(releases_from(Path(sys.argv[1]).read_text(encoding="utf-8")))
    json.dump({"schemaVersion": 1, "label": "downloads", "message": short(n), "color": "blue"}, sys.stdout)
    sys.stdout.write("\n")
