"""모델과 글꼴 파일: 검증한 버전을 고정해 두고, 필요할 때 받아서 체크섬을 확인한다.

받은 파일은 앱 데이터 폴더(`data_dir()`) 아래 `assets/<이름>`에 둔다.
TODO(M8): 받는 곳을 우리 GitHub Releases로 옮긴다 (product-decisions "AI 모델 파일"). 지금은 원래 배포처의 고정 커밋.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

HF = "https://huggingface.co"


@dataclass(frozen=True)
class Asset:
    name: str  # 데이터 폴더 안의 상대 경로
    url: str
    sha256: str
    size: int
    license: str


def _hf(repo: str, commit: str, path: str, name: str, sha256: str, size: int, license: str) -> Asset:
    return Asset(name, f"{HF}/{repo}/resolve/{commit}/{path}", sha256, size, license)


# 0단계에서 검증한 파일들 (docs/research/2026-11-29-phase0-results.md)
DETECTOR = _hf(
    "ogkalu/comic-text-and-bubble-detector", "16e8a622f91fabc6b5b65c96d32d1183f8843546", "detector.onnx",
    "models/detector/detector.onnx",
    "065744e91c0594ad8663aa8b870ce3fb27222942eded5a3cc388ce23421bd195", 168481531, "Apache-2.0",
)
_BABERU = ("genshiai-daichi/baberu-ocr", "b9868433dbda3ed9ba1357d008599ff4ada873d5")
BABERU_VISION = _hf(
    *_BABERU, "onnx/vision_fp16.onnx", "models/baberu/vision_fp16.onnx",
    "12dd22685ea75c0da3166be9dc3c2622a21d99a9919320d9192702f388e55e5c", 172917304, "Apache-2.0",
)
BABERU_PREFILL = _hf(
    *_BABERU, "onnx/decoder_prefill_int8.onnx", "models/baberu/decoder_prefill_int8.onnx",
    "187a59cb61d3870f1f97c9eb027eb34ff19d023fba801cda113a13870be0b724", 35133596, "Apache-2.0",
)
BABERU_STEP = _hf(
    *_BABERU, "onnx/decoder_step_int8.onnx", "models/baberu/decoder_step_int8.onnx",
    "46640b0b3db77f0f0eef660bbe5dc9126a5e0fb49eb2786b2edba7b0371d9769", 34715466, "Apache-2.0",
)
BABERU_VOCAB = _hf(
    *_BABERU, "tokenizer/vocab.json", "models/baberu/vocab.json",
    "681de4eb83154a397af49e2ddae4705041b12a22e16fe00860b829e889e5f47c", 130761, "Apache-2.0",
)
TEXT_MASK = _hf(
    "DeWoke/comic-text-mask-onnx", "5ca918781da8ebfecacb4fa6f515138c898d7f94", "model.onnx",
    "models/textmask/model.onnx",
    "39bc654215441407f2df02177af0143c176af338770ae0da6cd9fad3197dc853", 57312337, "MIT",
)
LAMA = _hf(
    "ogkalu/lama-manga-onnx-dynamic", "ee4ed4a8447b6730fc41d34f90876b6c48af925a", "lama-manga-dynamic.onnx",
    "models/lama/lama-manga-dynamic.onnx",
    "de31ffa5ba26916b8ea35319f6c12151ff9654d4261bccf0583a69bb095315f9", 206291843, "Apache-2.0",
)
_PRETENDARD = "https://cdn.jsdelivr.net/npm/pretendard@1.3.9/dist/public/static"
PRETENDARD_SEMIBOLD = Asset(
    "fonts/Pretendard-SemiBold.otf", f"{_PRETENDARD}/Pretendard-SemiBold.otf",
    "c89bc43027dc7cde5726e96223376f8eec09302b2fc1f8147fd5b57cfc376118", 1583704, "OFL-1.1",
)
PRETENDARD_EXTRABOLD = Asset(
    "fonts/Pretendard-ExtraBold.otf", f"{_PRETENDARD}/Pretendard-ExtraBold.otf",
    "c35fe941b7568d52a96010561540e47f9d3948dfde66ba25bc1908233e0a40cd", 1568512, "OFL-1.1",
)

# 원문 언어 → 그 파이프라인에 필요한 파일
FOR_JA = [DETECTOR, BABERU_VISION, BABERU_PREFILL, BABERU_STEP, BABERU_VOCAB, TEXT_MASK, LAMA]
FOR_KO_TYPESETTING = [PRETENDARD_SEMIBOLD, PRETENDARD_EXTRABOLD]
ALL = FOR_JA + FOR_KO_TYPESETTING


def data_dir() -> Path:
    """앱 데이터 폴더. KOTONOHA_DATA_DIR 로 바꿀 수 있다."""
    if env := os.environ.get("KOTONOHA_DATA_DIR"):
        return Path(env)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Kotonoha"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Kotonoha"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "kotonoha"


def path(asset: Asset) -> Path:
    return data_dir() / "assets" / asset.name


def missing(assets: list[Asset]) -> list[Asset]:
    """아직 받지 않은 파일. 크기만 본다(체크섬은 받을 때 확인했다)."""
    return [a for a in assets if not (p := path(a)).exists() or p.stat().st_size != a.size]


class ChecksumMismatch(Exception):
    pass


def _sha256(file: Path) -> str:
    h = hashlib.sha256()
    with file.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(
    assets: list[Asset],
    progress: Callable[[Asset, int, int], None] | None = None,
    source_dir: Path | None = None,
) -> None:
    """빠진 파일을 받는다. 임시 파일로 받아 체크섬이 맞을 때만 제자리로 옮긴다.

    source_dir: 같은 이름의 파일이 이미 있는 폴더(예: 개발용 캐시)에서 복사한다. 체크섬은 똑같이 확인한다.
    """
    for a in missing(assets):
        dest = path(a)
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=dest.parent, prefix=".part-")
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as out:
                local = source_dir / a.name if source_dir else None
                if local and local.exists():
                    with local.open("rb") as src:
                        shutil.copyfileobj(src, out)
                else:
                    req = urllib.request.Request(a.url, headers={"User-Agent": "Kotonoha"})
                    with urllib.request.urlopen(req, timeout=60) as r:
                        done = 0
                        while chunk := r.read(1 << 20):
                            out.write(chunk)
                            done += len(chunk)
                            if progress:
                                progress(a, done, a.size)
            if (got := _sha256(tmp)) != a.sha256:
                raise ChecksumMismatch(f"{a.name}: expected {a.sha256}, got {got}")
            tmp.replace(dest)
        finally:
            tmp.unlink(missing_ok=True)
