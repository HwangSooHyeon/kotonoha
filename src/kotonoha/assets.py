"""모델과 글꼴 파일: 검증한 버전을 고정해 두고, 필요할 때 받아서 체크섬을 확인한다.

받은 파일은 앱 데이터 폴더(`data_dir()`) 아래 `assets/<이름>`에 둔다. 파일은 묶음(PACKS)으로 받고 지운다:
공통(감지·글자 분할·지우기), 원문 언어별 인식, 번역 언어별 글꼴. 처음에는 쓸 것만 받고, 다른 언어의 작업을
시작하면 그때 받는다 (product-decisions "AI 모델 파일은 처음 실행할 때 필요한 것만 받는다").
받는 곳: 우리 GitHub Releases의 미러(MIRROR, packaging/mirror-assets.py로 올린다)를 먼저 보고, 안 되면 원래
배포처의 고정 커밋에서 받는다. 어디서 받든 체크섬이 같아야 쓴다 (product-decisions "AI 모델 파일").
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

HF = "https://huggingface.co"
ASSETS_TAG = "assets-v1"  # 미러 릴리스 태그. 파일을 바꾸면 새 태그로 올린다 (같은 이름에 다른 내용을 두지 않는다)
MIRROR = f"https://github.com/HwangSooHyeon/kotonoha/releases/download/{ASSETS_TAG}/"
MIRRORED = True  # 공개 저장소에 올리고 빈 데이터 폴더에서 16개 모두 받아 확인함 (2026-12-01). KOTONOHA_ASSETS_MIRROR로 시험


@dataclass(frozen=True)
class Asset:
    name: str  # 데이터 폴더 안의 상대 경로
    url: str
    sha256: str  # 받아 둘 파일의 체크섬 (zip이면 꺼낸 파일의 것)
    size: int
    license: str
    member: str = ""  # url이 zip이면 그 안의 파일 경로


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
# 말풍선 안 효과음을 지울 때 말풍선 모양을 잡는다: SAM 2.1 hiera-small (int8, Meta, Apache-2.0).
# 그래프(.onnx)와 가중치(.onnx_data)가 나뉘어 있고, 그래프가 가중치 파일을 이 이름으로 찾으므로 같은 폴더에 둔다.
# 무료로 쓸 수 있는 SAM 계열 12가지를 견준 결과 (research/2026-12-07-bubble-segmentation.md)
_SAM = ("onnx-community/sam2.1-hiera-small-ONNX", "e0218acf80c8609ba2c7e53ef9666927653193fa")
SAM_ENCODER = _hf(
    *_SAM, "onnx/vision_encoder_int8.onnx", "models/sam2/vision_encoder_int8.onnx",
    "7100280540d274d3b05551b452f8ee09254fcd98e0ec10f0696bf704a147291b", 577249, "Apache-2.0",
)
SAM_ENCODER_DATA = _hf(
    *_SAM, "onnx/vision_encoder_int8.onnx_data", "models/sam2/vision_encoder_int8.onnx_data",
    "95f8bf65fb498976bd76e7dc2fd3c7fc0dd1bd2dd38b939fbad2621666cb0967", 59730848, "Apache-2.0",
)
SAM_DECODER = _hf(
    *_SAM, "onnx/prompt_encoder_mask_decoder_int8.onnx", "models/sam2/prompt_encoder_mask_decoder_int8.onnx",
    "f627de5d0067bb0cecd4dedc47e3a402e0d746f9f46edd9169cd7bf3d5d0b638", 289885, "Apache-2.0",
)
SAM_DECODER_DATA = _hf(
    *_SAM, "onnx/prompt_encoder_mask_decoder_int8.onnx_data", "models/sam2/prompt_encoder_mask_decoder_int8.onnx_data",
    "95ffcc679712b94e038428fc7d4875bcfd9e42b068bd833f166db3526dfcb07c", 8662016, "Apache-2.0",
)
SAM = [SAM_ENCODER, SAM_ENCODER_DATA, SAM_DECODER, SAM_DECODER_DATA]
# 한국어 식자 (2026-12-07): 본명조(Noto Serif KR) 다섯 굵기 + 굵은 대사용 본고딕(Noto Sans KR) 두 굵기. 원문 획 굵기를 재서
# 가장 가까운 굵기를 고른다 (typesetting.FontBook.korean). 효과음·주석은 검은고딕(Black Han Sans). 모두 OFL-1.1
_NOTO = "https://raw.githubusercontent.com/notofonts/noto-cjk/f8d157532fbfaeda587e826d4cd5b21a49186f7c"
NOTO_SERIF_KR_LIGHT = Asset(
    "fonts/NotoSerifKR-Light.otf", f"{_NOTO}/Serif/SubsetOTF/KR/NotoSerifKR-Light.otf",
    "8430b8df32d70c54260027c45aee579840839da514d2b234bcd7c2c77bea7fa8", 7838800, "OFL-1.1",
)
NOTO_SERIF_KR_REGULAR = Asset(
    "fonts/NotoSerifKR-Regular.otf", f"{_NOTO}/Serif/SubsetOTF/KR/NotoSerifKR-Regular.otf",
    "5ea012e15cb7eacc1f680aee1703f3b164791b1443ea3e52b65080cca5d179cf", 7669020, "OFL-1.1",
)
NOTO_SERIF_KR_MEDIUM = Asset(
    "fonts/NotoSerifKR-Medium.otf", f"{_NOTO}/Serif/SubsetOTF/KR/NotoSerifKR-Medium.otf",
    "4635a54699624f9235ff4511e932dd8229edce678bdb00d43f46b4668b151062", 7769336, "OFL-1.1",
)
NOTO_SERIF_KR_SEMIBOLD = Asset(
    "fonts/NotoSerifKR-SemiBold.otf", f"{_NOTO}/Serif/SubsetOTF/KR/NotoSerifKR-SemiBold.otf",
    "a63051d299d7219132a98ff3c2b76a62022344e50e9f3b50fdb9b0ee4560f583", 7610748, "OFL-1.1",
)
NOTO_SERIF_KR_BOLD = Asset(
    "fonts/NotoSerifKR-Bold.otf", f"{_NOTO}/Serif/SubsetOTF/KR/NotoSerifKR-Bold.otf",
    "263408609ef416d597718ea91055379867d3e7086fa32f049996995d4e715e55", 7910236, "OFL-1.1",
)
NOTO_SANS_KR_BOLD = Asset(
    "fonts/NotoSansKR-Bold.otf", f"{_NOTO}/Sans/SubsetOTF/KR/NotoSansKR-Bold.otf",
    "5a6ceb287ed2fc6cfc6213144ebea68cbd94b20fc9eb873d8486493bf02d9bda", 4816044, "OFL-1.1",
)
NOTO_SANS_KR_BLACK = Asset(
    "fonts/NotoSansKR-Black.otf", f"{_NOTO}/Sans/SubsetOTF/KR/NotoSansKR-Black.otf",
    "a9977a588488d2a7f544bb2b589b01bed071dca64a4655d438696301b527884b", 5033248, "OFL-1.1",
)
BLACK_HAN_SANS = Asset(
    "fonts/BlackHanSans-Regular.ttf",
    "https://raw.githubusercontent.com/google/fonts/5026800714d07231937d92eb4cceabf06e05d74e/ofl/blackhansans/BlackHanSans-Regular.ttf",
    "31960809284026681774a8e52dc19ebcad26cf69b0ad9d560f288296fbb52739", 998424, "OFL-1.1",
)

# 한국어 원문 인식 (0단계 검증 5): PP-OCRv5 줄 감지 + 한국어 인식
_PPOCR = ("ogkalu/ppocr-v5-onnx", "3b76726c3606c4af92f5133b359ed14e0d30a455")
PPOCR_DET = _hf(
    *_PPOCR, "ch_PP-OCRv5_mobile_det.onnx", "models/ppocr/ch_PP-OCRv5_mobile_det.onnx",
    "4d97c44a20d30a81aad087d6a396b08f786c4635742afc391f6621f5c6ae78ae", 4819576, "Apache-2.0",
)
PPOCR_KO_REC = _hf(
    *_PPOCR, "korean_PP-OCRv5_rec_mobile_infer.onnx", "models/ppocr/korean_PP-OCRv5_rec_mobile_infer.onnx",
    "cd6e2ea50f6943ca7271eb8c56a877a5a90720b7047fe9c41a2e541a25773c9b", 13488748, "Apache-2.0",
)
PPOCR_KO_DICT = _hf(
    *_PPOCR, "ppocrv5_korean_dict.txt", "models/ppocr/ppocrv5_korean_dict.txt",
    "a88071c68c01707489baa79ebe0405b7beb5cca229f4fc94cc3ef992328802d7", 47451, "Apache-2.0",
)

# 일본어 식자: 源暎アンチック (만화용 안틱체, OFL, 예약 글꼴 이름이 있어 고치지 않고 그대로 쓴다)
_GENEI = "https://okoneya.jp/font/GenEiAntique_v6.0a.zip"
GENEI_ANTIQUE_N = Asset(
    "fonts/GenEiAntiqueNv6-M.ttf", _GENEI, "a04b166a260e67635bff99512355a14de459620df6451d1ee72b4d072370df55",
    5097622, "OFL-1.1", member="GenEiAntique_v6.0a/GenEiAntiqueNv6-M.ttf",
)  # 세로쓰기 (가나 고정폭)
GENEI_ANTIQUE_P = Asset(
    "fonts/GenEiAntiquePv6-M.ttf", _GENEI, "2e81165094a477202e3da1f5780eb42b2028fa3be761dc7ba665146785c1a75b",
    5096098, "OFL-1.1", member="GenEiAntique_v6.0a/GenEiAntiquePv6-M.ttf",
)  # 가로쓰기 (웹툰)
# 영어 식자: Comic Neue (OFL). Wild Words와 같은 무료 글꼴은 없다 (research/2026-11-28-typesetting-fonts.md)
_GF = "https://raw.githubusercontent.com/google/fonts/5026800714d07231937d92eb4cceabf06e05d74e/ofl/comicneue"
COMIC_NEUE_REGULAR = Asset(
    "fonts/ComicNeue-Regular.ttf", f"{_GF}/ComicNeue-Regular.ttf",
    "a0ee5a37c8b27c4db0700137d928598b1e23b0089e1546a8961909176b779360", 57248, "OFL-1.1",
)
COMIC_NEUE_BOLD = Asset(
    "fonts/ComicNeue-Bold.ttf", f"{_GF}/ComicNeue-Bold.ttf",
    "3e7e5fccfd7e0788f317b43312151c1bd5cf058c9697a8d83eac3939050bd61e", 55716, "OFL-1.1",
)

# 원문 언어 → 그 파이프라인에 필요한 파일
FOR_JA = [DETECTOR, BABERU_VISION, BABERU_PREFILL, BABERU_STEP, BABERU_VOCAB, TEXT_MASK, LAMA, *SAM]
FOR_KO = [DETECTOR, PPOCR_DET, PPOCR_KO_REC, PPOCR_KO_DICT, TEXT_MASK, LAMA, *SAM]
SOURCE = {"ja": FOR_JA, "ko": FOR_KO}
# 번역 언어 → 식자에 필요한 글꼴
FOR_KO_TYPESETTING = [
    NOTO_SERIF_KR_LIGHT, NOTO_SERIF_KR_REGULAR, NOTO_SERIF_KR_MEDIUM, NOTO_SERIF_KR_SEMIBOLD, NOTO_SERIF_KR_BOLD,
    NOTO_SANS_KR_BOLD, NOTO_SANS_KR_BLACK, BLACK_HAN_SANS,
]
FOR_JA_TYPESETTING = [GENEI_ANTIQUE_N, GENEI_ANTIQUE_P]
FOR_EN_TYPESETTING = [COMIC_NEUE_REGULAR, COMIC_NEUE_BOLD]
TYPESETTING = {"ko": FOR_KO_TYPESETTING, "ja": FOR_JA_TYPESETTING, "en": FOR_EN_TYPESETTING}
ALL = list(dict.fromkeys(FOR_JA + FOR_KO + FOR_KO_TYPESETTING + FOR_JA_TYPESETTING + FOR_EN_TYPESETTING))


BASE = [DETECTOR, TEXT_MASK, LAMA, *SAM]  # 원문 언어와 상관없이 쓰는 것
# 묶음: 받기·지우기 단위. 화면에는 이 순서로 보인다
PACKS: dict[str, list[Asset]] = {
    "base": BASE,
    "src_ja": [a for a in FOR_JA if a not in BASE],
    "src_ko": [a for a in FOR_KO if a not in BASE],
    "font_ko": FOR_KO_TYPESETTING,
    "font_ja": FOR_JA_TYPESETTING,
    "font_en": FOR_EN_TYPESETTING,
}


def needed(source: str, target: str) -> list[Asset]:
    """그 원문·번역 언어로 번역하는 데 필요한 파일."""
    return list(dict.fromkeys(SOURCE.get(source, []) + TYPESETTING.get(target, [])))


def packs_for(source: str, target: str) -> list[str]:
    return ["base", f"src_{source}", f"font_{target}"]


def pack_info(pid: str) -> dict:
    files = PACKS[pid]
    miss = missing(files)
    return {"id": pid, "size": sum(a.size for a in files), "missing_bytes": sum(a.size for a in miss),
            "ready": not miss, "partial": bool(miss) and len(miss) < len(files),
            "files": [{"name": a.name, "size": a.size, "license": a.license, "ready": a not in miss,
                       "source": a.url.split("/")[2]} for a in files]}


def remove(pid: str) -> None:
    """묶음을 지운다 (다시 받을 수 있다)."""
    for a in PACKS[pid]:
        path(a).unlink(missing_ok=True)


def verify(pid: str) -> list[str]:
    """받아 둔 파일의 체크섬을 다시 확인한다. 틀린 파일은 지우고(다시 받게) 이름을 돌려준다."""
    bad = []
    for a in PACKS[pid]:
        p = path(a)
        if p.exists() and _sha256(p) != a.sha256:
            p.unlink(missing_ok=True)
            bad.append(a.name)
    return bad


def data_dir() -> Path:
    """앱 데이터 폴더. KOTONOHA_DATA_DIR 로 바꿀 수 있다."""
    if env := os.environ.get("KOTONOHA_DATA_DIR"):
        return Path(env)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Kotonoha"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Kotonoha"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "kotonoha"


def mirror_name(asset: Asset) -> str:
    """미러 릴리스의 파일 이름 (릴리스 파일은 폴더가 없다): models/lama/x.onnx → models__lama__x.onnx"""
    return asset.name.replace("/", "__")


def sources(asset: Asset) -> list[tuple[str, str]]:
    """받을 곳 (주소, zip 안의 파일) 차례: 미러, 그다음 원래 배포처. 미러에는 zip에서 꺼낸 파일이 그대로 있다."""
    mirror = os.environ.get("KOTONOHA_ASSETS_MIRROR") or (MIRROR if MIRRORED else "")
    return ([(mirror.rstrip("/") + "/" + mirror_name(asset), "")] if mirror else []) + [(asset.url, asset.member)]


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
        os.close(fd)
        try:
            local = source_dir / a.name if source_dir else None
            if local and local.exists():
                shutil.copyfile(local, tmp)
                _check(a, tmp)
            else:
                errors: list[Exception] = []
                for url, member in sources(a):
                    try:
                        with tmp.open("wb") as out:
                            if member:  # zip 안의 파일: zip을 받아 그 파일만 꺼낸다
                                with tempfile.TemporaryFile() as z:
                                    _download(a, url, z, progress)
                                    z.seek(0)
                                    with zipfile.ZipFile(z) as zf, zf.open(member) as src:
                                        shutil.copyfileobj(src, out)
                            else:
                                _download(a, url, out, progress)
                        _check(a, tmp)
                        break
                    except (OSError, ChecksumMismatch, zipfile.BadZipFile) as e:  # 다음 받을 곳으로
                        errors.append(e)
                else:
                    raise errors[-1]
            tmp.replace(dest)
        finally:
            tmp.unlink(missing_ok=True)


def _check(a: Asset, file: Path) -> None:
    if (got := _sha256(file)) != a.sha256:
        raise ChecksumMismatch(f"{a.name}: expected {a.sha256}, got {got}")


def _download(a: Asset, url: str, out, progress: Callable[[Asset, int, int], None] | None) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "Kotonoha"})
    with urllib.request.urlopen(req, timeout=60) as r:
        done = 0
        while chunk := r.read(1 << 20):
            out.write(chunk)
            done += len(chunk)
            if progress:
                progress(a, done, a.size)
