"""가져오기 미리보기 (v1-plan 2.1): 고른 파일·폴더 → 작품별로 묶고 권수 순서로 정렬한 계획 → 사용자가 고친 뒤 대기열로.

    plan = plan_import([Path("~/Downloads/vol1.zip"), ...], lib)   # 부수 효과 없음, 빠르고 결정적
    jobs = commit_import(lib, plan_edited_by_user, JobSpec())

숨기는 것:
- 묶음 나누기: zip 하나 = 묶음 하나, 이미지가 든 폴더 = 묶음 하나(하위 폴더 = 화), 폴더 안의 zip 하나 = 묶음 하나
- 작품 정보 읽기: ComicInfo.xml → 파일 이름(「[작가] 제목 第3巻」 같은 흔한 꼴)
- 형식 추정(페이지 만화 / 웹툰): 폭이 같고 세로로 긴 이미지들이면 웹툰
- 기존 작품 찾기: 정규화한 제목이 같으면 그 작품을 미리 고른다
표지·판권 페이지를 AI로 읽는 단계는 나중에 붙인다 (지금은 위 둘로 충분한지 써 보고 정한다).
"""

from __future__ import annotations

import difflib
import math
import re
import statistics
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path, PurePosixPath

from .i18n import tr
from .importing import ARCHIVE_EXTS, IMAGE_EXTS, Bundle, ImportError_, image_size, read_bundle
from .jobs import enqueue
from .library import DONE, Job, JobSpec, Library

SUPPORTED_FORMATS = {"paged", "webtoon"}
FORMAT_SAMPLE = 8


@dataclass
class Meta:
    title: str = ""
    author: str = ""
    volume: float | None = None
    source_lang: str = ""
    origin: str = ""  # comicinfo | filename


@dataclass
class PlannedBundle:
    source: str  # 절대 경로
    name: str  # 화면에 보일 이름 (파일·폴더 이름)
    kind: str  # folder | zip
    pages: int
    chapters: int  # 이미지가 든 하위 폴더 수 (화 추정). 0이면 나누지 않음
    format: str  # paged | webtoon (추정)
    volume: float | None
    source_lang: str
    origin: str  # 작품 정보를 어디서 읽었나: comicinfo | filename
    existing_bundle_id: int | None = None  # 이미 서재에 있는 묶음
    existing_status: str | None = None  # 그 묶음의 마지막 작업 상태
    include: bool = True


@dataclass
class WorkCandidate:
    id: int
    title: str
    author: str
    kept: bool = False  # 권 없이 설정집만 남은 작품 (가져오면 그 설정집을 이어 쓴다)


@dataclass
class PlannedWork:
    title: str
    author: str
    work_id: int | None  # 넣을 기존 작품 (None이면 새 작품)
    candidates: list[WorkCandidate]
    bundles: list[PlannedBundle]


@dataclass
class Skipped:
    path: str
    reason: str


@dataclass
class ImportPlan:
    works: list[PlannedWork] = field(default_factory=list)
    skipped: list[Skipped] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


# ---------- 묶음 나누기 ----------
def _has_images(folder: Path) -> bool:
    return any(p.suffix.lower() in IMAGE_EXTS and not p.name.startswith(".") for p in folder.rglob("*") if p.is_file())


def discover(paths: list[Path]) -> tuple[list[Path], list[Skipped]]:
    sources: list[Path] = []
    skipped: list[Skipped] = []
    for raw in paths:
        p = Path(raw).expanduser()
        if p.is_file() and p.suffix.lower() in ARCHIVE_EXTS:
            sources.append(p.resolve())
        elif p.is_dir():
            zips = sorted(q for q in p.iterdir() if q.is_file() and q.suffix.lower() in ARCHIVE_EXTS)
            direct = any(q.is_file() and q.suffix.lower() in IMAGE_EXTS and not q.name.startswith(".") for q in p.iterdir())
            if direct or (not zips and _has_images(p)):
                sources.append(p.resolve())  # 이미지가 든 폴더 = 묶음 하나 (하위 폴더는 화)
            elif zips:
                # zip이 든 폴더는 모음: zip 하나, 이미지가 든 하위 폴더 하나가 각각 묶음
                subs = sorted(q for q in p.iterdir() if q.is_dir() and not q.name.startswith(".") and _has_images(q))
                sources += [s.resolve() for s in subs]
            sources += [z.resolve() for z in zips]
            if not zips and not _has_images(p):
                skipped.append(Skipped(str(p), tr("이미지나 zip이 없어요", "No images or zips", "画像も zip もありません")))
        elif p.exists():
            skipped.append(Skipped(str(p), tr("지원하지 않는 형식이에요 (zip, CBZ, 폴더)", "Unsupported (zip, CBZ or folder only)",
                                              "対応していない形式です (zip、CBZ、フォルダー)")))
        else:
            skipped.append(Skipped(str(p), tr("찾을 수 없어요", "Not found", "見つかりません")))
    seen: set[Path] = set()
    unique = [s for s in sources if not (s in seen or seen.add(s))]
    return unique, skipped


def chapter_count(bundle: Bundle) -> int:
    """이미지가 든 첫 단계 하위 폴더 수. 한 폴더에 다 있으면 0 (화를 나누지 않음)."""
    tops = {n.parts[0] for n in bundle.names if len(n.parts) > 1}
    return len(tops) if len(tops) > 1 else 0


# ---------- 작품 정보 ----------
def read_comic_info(bundle: Bundle) -> Meta | None:
    """ComicInfo.xml (CBZ 관례). 묶음 맨 위에 있는 것을 우선 본다."""
    found = [n for n in bundle.other_files() if n.name.lower() == "comicinfo.xml"]
    if not found:
        return None
    name = min(found, key=lambda n: len(n.parts))
    try:
        data = bundle.read(name)
        # 남이 만든 압축 파일 속 XML이다. ComicInfo에는 DTD가 필요 없으니, 엔티티 확장·외부 엔티티 공격의
        # 통로인 DOCTYPE/ENTITY 선언이 있으면 읽지 않는다.
        if len(data) > 1_000_000:
            return None
        doc = data.decode("utf-8-sig")  # ComicInfo는 UTF-8이다. 다른 인코딩이면 위 검사를 피할 수 있어 읽지 않는다
        if "<!DOCTYPE" in doc.upper() or "<!ENTITY" in doc.upper():
            return None
        root = ET.fromstring(doc.encode("utf-8"))
    except (ET.ParseError, OSError, KeyError, UnicodeDecodeError):
        return None

    def text(tag: str) -> str:
        el = root.find(tag)
        return (el.text or "").strip() if el is not None else ""

    volume = None
    for tag in ("Volume", "Number"):
        try:
            v = float(text(tag))
        except ValueError:
            continue
        if math.isfinite(v) and v >= 0:  # -1은 ComicInfo의 "모름". NaN·무한대도 버리고 파일 이름을 따른다
            volume = v
            break
    lang = text("LanguageISO").lower()[:2]
    return Meta(
        title=text("Series") or text("Title"),
        author=text("Writer") or text("Penciller"),
        volume=volume,
        source_lang=lang if lang in ("ja", "ko") else "",
        origin="comicinfo",
    )


_LEAD_TAGS = re.compile(r"^\s*(?:\([^)]*\)\s*)+")  # (一般コミック) (C99)
_AUTHOR = re.compile(r"^\s*[\[【]([^\]】]+)[\]】]\s*")  # [작가] 또는 [서클 (작가)]
_TRAIL_TAGS = re.compile(r"\s*[\[【(](?!\d{1,3}\))[^\]】)]*[\]】)]\s*$")  # [DL版] (オリジナル). 「(7)」 같은 권수는 남김
_KANJI_ORDER = {"上": 1, "中": 2, "下": 3, "前編": 1, "後編": 2}
_VOLUME = [
    re.compile(r"第\s*(\d+(?:\.\d+)?)\s*[巻卷]"),
    re.compile(r"(\d+(?:\.\d+)?)\s*[巻卷]"),
    re.compile(r"제\s*(\d+(?:\.\d+)?)\s*권"),
    re.compile(r"(\d+(?:\.\d+)?)\s*권"),
    re.compile(r"(?i)\bvol(?:ume)?\s*\.?\s*(\d+(?:\.\d+)?)"),
    re.compile(r"(?i)(?<![a-z])v(\d+(?:\.\d+)?)\b"),
    re.compile(r"第\s*(\d+)\s*[話话]"),
    re.compile(r"#(\d+)"),
    re.compile(r"\((\d{1,3})\)\s*$"),
    re.compile(r"(?:(?<=\s)|(?<=-))(\d{1,3}(?:\.\d)?)\s*$"),  # "제목 03" (연도 같은 4자리는 제외)
]
_VOLUME_WORD = re.compile(r"[\s(]*(上|中|下|前編|後編)\)?\s*$")


_LANG_TAGS = {"ko": ("korean", "한국어", "kor", "kr"), "ja": ("japanese", "日本語", "jpn", "jp", "raw")}


def guess_lang(name: str, fmt: str) -> str:
    """원문 언어: 이름의 [Korean]·[日本語] 같은 꼬리표, 없으면 웹툰은 한국어, 페이지 만화는 일본어."""
    tags = {t.strip().casefold() for t in re.findall(r"[\[(]([^\])]+)[\])]", name)}
    for lang, words in _LANG_TAGS.items():
        if tags & set(words):
            return lang
    return "ko" if fmt == "webtoon" else "ja"


def parse_name(name: str) -> Meta:
    """파일·폴더 이름에서 작가, 제목, 권수를 읽는다. 못 읽은 것은 비워 둔다."""
    s = unicodedata.normalize("NFKC", name).replace("_", " ").strip()
    s = _LEAD_TAGS.sub("", s)
    author = ""
    if m := _AUTHOR.match(s):
        inner = m.group(1).strip()
        paren = re.search(r"\(([^()]+)\)\s*$", inner)  # 서클 (작가) → 작가
        author = (paren.group(1) if paren else inner).strip()
        s = s[m.end() :]
    for _ in range(3):  # 꼬리표가 권수 뒤에 붙은 경우: "제목 第3巻 [DL版]"
        s2 = _TRAIL_TAGS.sub("", s)
        if s2 == s or not s2.strip():
            break
        s = s2
    volume = None
    for pat in _VOLUME:
        if m := pat.search(s):
            volume = float(m.group(1))
            s = (s[: m.start()] + " " + s[m.end() :]).strip()
            break
    else:
        if m := _VOLUME_WORD.search(s):
            volume = float(_KANJI_ORDER[m.group(1)])
            s = s[: m.start()]
    title = re.sub(r"\s+", " ", s).strip(" -_~・:")
    return Meta(title or name, author, volume, "", "filename")


def norm_title(s: str) -> str:
    """제목 비교용: 전각·반각, 대소문자, 공백·문장부호 차이를 없앤다."""
    return "".join(ch for ch in unicodedata.normalize("NFKC", s).casefold() if ch.isalnum())


# ---------- 형식 추정 ----------
def _size(bundle: Bundle, rel: PurePosixPath) -> tuple[int, int] | None:
    return image_size(bundle, rel)


def estimate_format(bundle: Bundle) -> str:
    """웹툰: 폭이 거의 같고, 세로로 길거나 높이가 들쭉날쭉한 조각들."""
    names = list(bundle.names)
    step = max(1, len(names) // FORMAT_SAMPLE)
    sizes = [s for s in (_size(bundle, n) for n in names[::step][:FORMAT_SAMPLE]) if s]
    if len(sizes) < 2:
        return "paged"
    widths = [w for w, _ in sizes]
    same_width = sum(w == statistics.mode(widths) for w in widths) / len(widths) >= 0.9
    ratios = [h / w for w, h in sizes]
    heights = [h for _, h in sizes]
    spread = statistics.pstdev(heights) / statistics.mean(heights)
    return "webtoon" if same_width and (statistics.median(ratios) > 2.0 or spread > 0.25) else "paged"


# ---------- 계획 ----------
def plan_import(paths: list[Path], lib: Library) -> ImportPlan:
    sources, skipped = discover(paths)
    plan = ImportPlan(skipped=skipped)
    groups: dict[str, PlannedWork] = {}
    existing_works = lib.works(kept=True)  # 설정집만 남은 작품도 고를 수 있다
    kept_ids = {k.work_id for k in lib.kept_bibles()}
    for src in sources:
        try:
            b = read_bundle(src)
        except ImportError_ as e:
            plan.skipped.append(Skipped(str(src), str(e)))
            continue
        info = read_comic_info(b)
        fn = parse_name(src.name if b.kind == "folder" else src.stem)
        title = (info and info.title) or fn.title
        author = (info and info.author) or fn.author
        volume = info.volume if info and info.volume is not None else fn.volume
        pb = PlannedBundle(
            source=str(src), name=src.name, kind=b.kind, pages=len(b.names), chapters=chapter_count(b),
            format=(fmt := estimate_format(b)), volume=volume,
            source_lang=(info and info.source_lang) or guess_lang(src.name, fmt),
            origin="comicinfo" if info and info.title else "filename",
        )
        work_id = None
        if old := lib.find_bundle(src):
            job = lib.latest_job(old.id)
            pb.existing_bundle_id, pb.existing_status = old.id, job.status if job else None
            pb.include = not (job and job.status == DONE)  # 이미 번역한 것은 기본으로 빼 둔다
            work_id = old.work_id
            w = lib.work(old.work_id)
            title, author = w.title, w.author
        if pb.format not in SUPPORTED_FORMATS:
            pb.include = False
        key = f"#{work_id}" if work_id else norm_title(title)
        if key not in groups:
            groups[key] = PlannedWork(title, author, work_id, [], [])
        g = groups[key]
        g.bundles.append(pb)
        g.author = g.author or author
    for g in groups.values():
        g.bundles.sort(key=lambda x: (x.volume is None, x.volume or 0, x.name))
        g.candidates = _candidates(g, existing_works, kept_ids)
        if g.work_id is None and g.candidates and norm_title(g.candidates[0].title) == norm_title(g.title):
            c = g.candidates[0]
            if not (g.author and c.author and norm_title(g.author) != norm_title(c.author)):
                g.work_id = c.id  # 같은 제목의 기존 작품을 미리 고른다 (사용자는 확인만)
    plan.works = list(groups.values())
    return plan


def _candidates(g: PlannedWork, works, kept_ids: frozenset[int] | set[int] = frozenset()) -> list[WorkCandidate]:
    t = norm_title(g.title)
    scored = []
    for w in works:
        wt = norm_title(w.title)
        score = 1.0 if wt == t else difflib.SequenceMatcher(None, wt, t).ratio()
        if t and wt and (t in wt or wt in t):
            score = max(score, 0.8)
        if score >= 0.6:
            scored.append((score, w))
    scored.sort(key=lambda x: -x[0])
    return [WorkCandidate(w.id, w.title, w.author, w.id in kept_ids) for _, w in scored[:5]]


def commit_import(lib: Library, plan: dict, spec: JobSpec, targets: list[str] | None = None) -> list[Job]:
    """사용자가 고친 계획(ImportPlan.to_dict 모양)대로 작품·묶음을 만들고 번역 작업을 대기열에 넣는다.

    새 작품끼리 제목이 같으면(사용자가 제목을 맞춰 고친 경우) 한 작품으로 묶는다.
    targets: 번역 언어들 (없으면 spec.target 하나). 언어마다 번역 작업이 하나씩 생기고, 작품 분석은 처음 한 번만
    한다(나머지는 번역 방침만 채운다). 원문 언어와 같은 번역 언어는 건너뛴다.
    """
    jobs: list[Job] = []
    new_works: dict[str, int] = {}
    for w in plan.get("works", []):
        bundles = [b for b in w.get("bundles", []) if b.get("include") and b.get("format", "paged") in SUPPORTED_FORMATS]
        if not bundles:
            continue
        work_id = w.get("work_id")
        if work_id is None:
            key = norm_title(w.get("title", "")) or f"untitled-{len(new_works)}"
            if key not in new_works:
                new_works[key] = lib.create_work(w.get("title") or bundles[0]["name"], w.get("author", ""))
            work_id = new_works[key]
        else:
            lib.work(int(work_id))  # 없는 작품이면 KeyError
        for b in bundles:
            vol = b.get("volume")
            src = b.get("source_lang", "ja")
            for t in dict.fromkeys(targets or [spec.target]):
                if t == src:
                    continue
                job, _ = enqueue(lib, Path(b["source"]), replace(spec, target=t), work_id=int(work_id),
                                 volume=float(vol) if vol not in (None, "") else None,
                                 source_lang=src, format=b.get("format", "paged"))
                jobs.append(job)
    return jobs
