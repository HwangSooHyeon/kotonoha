"""모델·글꼴 미러를 우리 GitHub 릴리스(assets.ASSETS_TAG)에 올린다 (product-decisions "AI 모델 파일").

    uv run python packaging/mirror-assets.py            # 확인만: 무엇을 올릴지, 체크섬
    uv run python packaging/mirror-assets.py --upload   # 공개 릴리스를 만들고 올린다 (gh 로그인 필요)

- 원래 배포처의 고정 커밋에서 받아(체크섬 확인) 같은 내용을 올린다. zip 안의 글꼴은 꺼낸 파일을 올린다.
- 라이선스: 각 파일의 출처와 라이선스를 적은 README와, 원래 배포처에 있는 라이선스 원문을 함께 올린다
  (Apache-2.0 원문은 이 저장소의 LICENSE, OFL은 각 글꼴의 라이선스 파일).
- 올린 뒤 src/kotonoha/assets.py 의 MIRRORED를 True로 바꾸고, 빈 데이터 폴더에서 받기를 확인한다.
- 시험판(prerelease)으로 올린다: 앱의 업데이트 확인(releases/latest)이 이 릴리스를 새 버전으로 보지 않게.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from kotonoha import assets

# 글꼴 라이선스 원문 (OFL은 글꼴과 함께 배포해야 한다)
LICENSE_URLS = {
    "NotoSerifKR-OFL.txt": "https://raw.githubusercontent.com/notofonts/noto-cjk/f8d157532fbfaeda587e826d4cd5b21a49186f7c/Serif/LICENSE",
    "NotoSansKR-OFL.txt": "https://raw.githubusercontent.com/notofonts/noto-cjk/f8d157532fbfaeda587e826d4cd5b21a49186f7c/Sans/LICENSE",
    "BlackHanSans-OFL.txt": "https://raw.githubusercontent.com/google/fonts/5026800714d07231937d92eb4cceabf06e05d74e/ofl/blackhansans/OFL.txt",
    "ComicNeue-OFL.txt": "https://raw.githubusercontent.com/google/fonts/5026800714d07231937d92eb4cceabf06e05d74e/ofl/comicneue/OFL.txt",
}


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Kotonoha"}), timeout=120) as r:
        return r.read()


def collect(out: Path) -> list[Path]:
    files = []
    zips: dict[str, bytes] = {}
    for a in assets.ALL:
        dest = out / assets.mirror_name(a)
        local = assets.path(a)
        if local.exists() and hashlib.sha256(local.read_bytes()).hexdigest() == a.sha256:
            dest.write_bytes(local.read_bytes())
        elif a.member:
            zips.setdefault(a.url, get(a.url))
            with zipfile.ZipFile(io.BytesIO(zips[a.url])) as z:
                dest.write_bytes(z.read(a.member))
        else:
            dest.write_bytes(get(a.url))
        got = hashlib.sha256(dest.read_bytes()).hexdigest()
        if got != a.sha256:
            raise SystemExit(f"checksum mismatch: {a.name}")
        files.append(dest)
    # GenEi 안틱체 zip 안의 라이선스 파일
    for url in dict.fromkeys(a.url for a in assets.ALL if a.member):
        data = zips.get(url) or get(url)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for n in z.namelist():
                if "licen" in n.lower() or "ofl" in n.lower():
                    p = out / ("GenEiAntique-" + Path(n).name)
                    p.write_bytes(z.read(n))
                    files.append(p)
    for name, url in LICENSE_URLS.items():
        (out / name).write_bytes(get(url))
        files.append(out / name)
    (out / "Apache-2.0.txt").write_bytes((ROOT / "LICENSE").read_bytes())
    files.append(out / "Apache-2.0.txt")
    readme = ["# Kotonoha model and font mirror", "",
              "Unmodified copies of the files Kotonoha downloads, pinned by SHA-256. Each keeps its original license.",
              "", "| file | license | original source | sha256 |", "|---|---|---|---|"]
    for a in assets.ALL:
        src = a.url + (f" ({a.member})" if a.member else "")
        readme.append(f"| {assets.mirror_name(a)} | {a.license} | {src} | `{a.sha256}` |")
    (out / "README.md").write_text("\n".join(readme) + "\n", encoding="utf-8")
    files.append(out / "README.md")
    sums = "".join(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}\n" for f in files)
    (out / "SHA256SUMS.txt").write_text(sums)
    return files + [out / "SHA256SUMS.txt"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--upload", action="store_true", help="공개 릴리스를 만들고 올린다")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as d:
        files = collect(Path(d))
        total = sum(f.stat().st_size for f in files)
        for f in files:
            print(f"{f.stat().st_size / 1e6:9.1f} MB  {f.name}")
        print(f"{total / 1e6:9.1f} MB  합계 → 태그 {assets.ASSETS_TAG}")
        if not a.upload:
            print("확인만 했습니다. 올리려면 --upload")
            return 0
        notes = (Path(d) / "README.md").read_text(encoding="utf-8")
        subprocess.run(["gh", "release", "create", assets.ASSETS_TAG, "--title", f"Model and font mirror ({assets.ASSETS_TAG})",
                        "--notes", notes, "--latest=false", "--prerelease", *map(str, files)], check=True)
    print("올렸습니다. assets.py 의 MIRRORED = True 로 바꾸고 빈 데이터 폴더에서 받기를 확인하세요.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
