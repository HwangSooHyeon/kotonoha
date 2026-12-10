"""작품 저장소 (v1-plan 2.7): SQLite 파일 하나와 파일 폴더.

    lib = Library.open()                        # 기본 위치: <앱 데이터>/library
    b = lib.add_bundle(Path("원고.zip"))         # 작품·묶음·캔버스 행. 같은 경로면 기존 묶음을 돌려준다
    job = lib.create_job(b.id, JobSpec(), out)

숨기는 것:
- 스키마와 버전 올리기, 트랜잭션, 스레드 사이의 연결 공유
- 작업 상태 바꾸기: 조건부 갱신이라 다른 프로세스(명령줄, 앱)가 동시에 바꿔도 덮어쓰지 않는다
- 작업 실행기 잠금: 한 저장소에서 실행기는 하나만 돈다. 잠금을 잡을 때 죽은 실행기가 남긴 "실행 중"을 되돌린다
- 내용 주소 파일 저장: 글자 마스크 조각, 지운 자리 조각

원본 이미지 사본은 보관하지 않고 위치만 기억한다 (product-decisions "데이터와 저장").
체크포인트는 단계별 결과 행 자체다. 한 단계의 결과와 "끝남" 표시는 한 트랜잭션에 쓴다.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import numpy as np
from PIL import Image

from .ai import (
    FLAG_REDO,
    FLAG_REFUSED,
    FLAG_STALE,
    FLAG_UNTRANSLATED,
    MissingRegion,
    ModelChoice,
    RegionResult,
    is_gpt,
)
from .ai.provider import Completion
from .export import ExportOptions
from .importing import read_bundle, strips
from .vision import Box, DetectedRegion, GlyphMask

SCHEMA_VERSION = 10
FAILED_FLAGS = {FLAG_UNTRANSLATED, FLAG_STALE, FLAG_REDO}  # 번역에 실패한 대사 (작업 끝에 한 번 다시 보낸다)

# 번역 작업 상태
QUEUED = "queued"  # 대기열에서 차례를 기다림
RUNNING = "running"
WAITING = "waiting"  # 사용 한도·일시적 오류로 멈춤. resume_at에 자동 재개
PAUSED = "paused"  # 사람이 다시 시작해야 함 (pause_reason: user | limit | auth)
DONE = "done"
FAILED = "failed"  # 다시 시작할 수 있다
CANCELLED = "cancelled"
UNFINISHED = (QUEUED, RUNNING, WAITING, PAUSED, FAILED)

# 시험 번역 (ADR-0006): 새 이야기마다 앞부분만 먼저 번역하고 멈춘다 (pause_reason = pilot)
PILOT_PENDING = "pending"  # 시험분을 번역하는 중이거나 확인을 기다림
PILOT_APPROVED = "approved"

_SCHEMA = """
CREATE TABLE work (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE TABLE bundle (
    id INTEGER PRIMARY KEY,
    work_id INTEGER NOT NULL REFERENCES work(id),
    source_path TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,                       -- folder | zip
    format TEXT NOT NULL DEFAULT 'paged',     -- paged | webtoon
    volume REAL,                              -- 권수 (같은 작품은 이 순서로 번역)
    source_lang TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE canvas (
    id INTEGER PRIMARY KEY,
    bundle_id INTEGER NOT NULL REFERENCES bundle(id),
    idx INTEGER NOT NULL,
    rel_path TEXT NOT NULL,
    sha256 TEXT,                              -- 감지할 때 읽은 원본. 바뀌면 작업을 멈춘다
    width INTEGER,
    height INTEGER,
    detected_at REAL,
    UNIQUE (bundle_id, idx)
);
CREATE TABLE region (
    id INTEGER PRIMARY KEY,
    canvas_id INTEGER NOT NULL REFERENCES canvas(id),
    tag INTEGER NOT NULL,                     -- 페이지 안 번호 (AI에게 보이는 꼬리표)
    box TEXT NOT NULL,
    kind_hint TEXT NOT NULL,
    score REAL NOT NULL,
    bubble_box TEXT,
    ocr_text TEXT NOT NULL,
    glyph_file TEXT,
    glyph_x INTEGER,
    glyph_y INTEGER,
    UNIQUE (canvas_id, tag)
);
CREATE TABLE bible (
    work_id INTEGER NOT NULL REFERENCES work(id),
    target_lang TEXT NOT NULL,
    version INTEGER NOT NULL,
    data TEXT NOT NULL,
    job_id INTEGER,
    note TEXT NOT NULL DEFAULT '',            -- refused | bad_output: 설정집 없이 진행
    created_at REAL NOT NULL,
    PRIMARY KEY (work_id, target_lang, version)
);
CREATE TABLE job (
    id INTEGER PRIMARY KEY,
    bundle_id INTEGER NOT NULL REFERENCES bundle(id),
    target_lang TEXT NOT NULL,
    spec TEXT NOT NULL,
    status TEXT NOT NULL,
    pause_reason TEXT NOT NULL DEFAULT '',
    resume_at REAL,
    error TEXT NOT NULL DEFAULT '',
    bible_version INTEGER,                    -- 작품 분석이 끝나면 채워진다
    output_path TEXT NOT NULL,
    exported_at REAL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE job_canvas (
    job_id INTEGER NOT NULL REFERENCES job(id),
    canvas_id INTEGER NOT NULL REFERENCES canvas(id),
    translated_at REAL,
    rendered_at REAL,
    staged TEXT NOT NULL DEFAULT '[]',        -- 다 그린 페이지 파일 (staging/<job>/ 아래, 내보내면 지운다)
    patch_file TEXT,                          -- 지운 자리 조각 (RGBA, 알파 = 바꾼 픽셀)
    patch_x INTEGER,
    patch_y INTEGER,
    PRIMARY KEY (job_id, canvas_id)
);
CREATE TABLE translation (
    job_id INTEGER NOT NULL REFERENCES job(id),
    region_id INTEGER NOT NULL REFERENCES region(id),
    is_text INTEGER NOT NULL,
    reading_order INTEGER NOT NULL,
    kind TEXT NOT NULL,
    tone TEXT NOT NULL,
    speaker TEXT NOT NULL,
    speaker_confidence TEXT NOT NULL,
    addressee TEXT NOT NULL,
    source_text TEXT NOT NULL,
    text TEXT NOT NULL,
    memo TEXT NOT NULL,
    flags TEXT NOT NULL DEFAULT '[]',
    bible_version INTEGER,
    treatment TEXT NOT NULL DEFAULT '',
    clean_method TEXT NOT NULL DEFAULT '',
    ink TEXT,
    stroke TEXT,
    font_size INTEGER NOT NULL DEFAULT 0,
    text_bbox TEXT,
    PRIMARY KEY (job_id, region_id)
);
CREATE TABLE missing_region (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES job(id),
    canvas_id INTEGER NOT NULL REFERENCES canvas(id),
    location_hint TEXT NOT NULL,
    kind TEXT NOT NULL,
    source_text TEXT NOT NULL,
    translation TEXT NOT NULL
);
CREATE TABLE call (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES job(id),
    stage TEXT NOT NULL,
    canvas_id INTEGER,
    model TEXT NOT NULL,
    wall_s REAL NOT NULL,
    cost_usd REAL,
    created_at REAL NOT NULL
);
CREATE INDEX job_status ON job(status);
CREATE INDEX region_canvas ON region(canvas_id);
"""

# 버전 올리기: 키의 버전에서 다음 버전으로. 새 저장소도 v1을 만든 뒤 차례로 올린다.
_MIGRATIONS = {
    1: """
ALTER TABLE translation ADD COLUMN refs TEXT NOT NULL DEFAULT '{}';      -- {"mentions": [인물 id], "terms": [용어 원문]}
ALTER TABLE job ADD COLUMN pilot TEXT NOT NULL DEFAULT '';               -- '' | pending | approved
ALTER TABLE job_canvas ADD COLUMN story TEXT NOT NULL DEFAULT '';        -- 작품 분석이 정한 이야기 id
ALTER TABLE job_canvas ADD COLUMN pilot INTEGER NOT NULL DEFAULT 0;      -- 시험 번역할 페이지
ALTER TABLE bible ADD COLUMN origin TEXT NOT NULL DEFAULT 'analysis';    -- analysis | edit (사람이 고침)
CREATE TABLE scene (                                                     -- 설정집 화면의 얼굴과 근거 장면
    id INTEGER PRIMARY KEY,
    work_id INTEGER NOT NULL REFERENCES work(id),
    character TEXT NOT NULL,
    canvas_id INTEGER NOT NULL REFERENCES canvas(id),
    tag INTEGER,                                                         -- 그 인물이 하는 대사 (영역 꼬리표)
    face TEXT,                                                           -- 얼굴 상자 (원본 픽셀, AI가 짚은 대략의 위치)
    job_id INTEGER,
    created_at REAL NOT NULL
);
CREATE INDEX scene_work ON scene(work_id);
CREATE INDEX job_canvas_canvas ON job_canvas(canvas_id);
""",
    2: """
ALTER TABLE region ADD COLUMN origin TEXT NOT NULL DEFAULT 'detect';     -- detect | user (사람이 그려 넣음·합침)
ALTER TABLE region ADD COLUMN pending INTEGER NOT NULL DEFAULT 0;        -- 사람이 그린 영역: 아직 글자를 읽지 않음
ALTER TABLE region ADD COLUMN removed INTEGER NOT NULL DEFAULT 0;        -- 사람이 지움 (꼬리표 번호는 다시 쓰지 않는다)
ALTER TABLE canvas ADD COLUMN brush_file TEXT;                           -- 마스크 붓 (L: 255 지울 곳, 128 남길 곳)
ALTER TABLE canvas ADD COLUMN brush_x INTEGER;
ALTER TABLE canvas ADD COLUMN brush_y INTEGER;
ALTER TABLE translation ADD COLUMN edit TEXT NOT NULL DEFAULT '{}';      -- 사람이 고친 처리 방식·배치 (editing.py)
ALTER TABLE translation ADD COLUMN redo TEXT NOT NULL DEFAULT '';        -- 다시 번역할 까닭: '' | {"kind": speaker|translate}
ALTER TABLE job_canvas ADD COLUMN clean_key TEXT;                        -- 지운 자리 조각을 만든 입력 (같으면 다시 지우지 않는다)
ALTER TABLE job_canvas ADD COLUMN rendered_v INTEGER NOT NULL DEFAULT 0; -- 그릴 때마다 1씩 (화면의 이미지 새로 고침)
UPDATE job_canvas SET rendered_v=1 WHERE rendered_at IS NOT NULL;
""",
    3: """
ALTER TABLE canvas ADD COLUMN parts TEXT;                                -- 웹툰 스트립: [[경로, 폭, 높이], ...] (위에서 아래로)
""",
    4: """
ALTER TABLE work ADD COLUMN export TEXT NOT NULL DEFAULT '{}';           -- 내보내기 설정 (작품마다 기억, export.ExportOptions)
ALTER TABLE job ADD COLUMN prev_output TEXT;                             -- 설정을 바꾸기 전 출력: 다 그린 페이지를 여기서 다시 꺼낸다
""",
    5: """
ALTER TABLE translation ADD COLUMN retried INTEGER NOT NULL DEFAULT 0;   -- 번역 실패를 작업 끝에 한 번 다시 보냈다 (다시 실패해도 또 보내지 않는다)
""",
    6: """
ALTER TABLE job ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0;            -- 작업 목록에서 지움 (결과는 작품에 그대로)
""",
    7: """
ALTER TABLE work ADD COLUMN names TEXT NOT NULL DEFAULT '{}';            -- 다른 언어 제목·지은이 {"ko": {"title", "author"}} (작품 분석, 서재 검색용)
""",
    8: """
ALTER TABLE job ADD COLUMN finished INTEGER NOT NULL DEFAULT 0;          -- 한 번이라도 끝났다 (고치러 대기열에 돌아와도 취소하면 완료로 돌린다)
UPDATE job SET finished=1 WHERE status='done';
""",
    9: """
ALTER TABLE job_canvas ADD COLUMN edit_v INTEGER NOT NULL DEFAULT 0;     -- 다시 그리게 할 때마다 1씩: 그리는 사이에 고쳤으면 그린 결과를 버린다
""",
}


class RunnerBusy(Exception):
    """다른 실행기(앱이나 다른 명령줄)가 이 저장소의 대기열을 처리하고 있다."""


class WorkBusy(Exception):
    """작품의 작업이 돌고 있어 지금은 지울 수 없다 (멈추거나 끝난 뒤에)."""


class NotKept(Exception):
    """보관한 설정집만 지우려 했는데 그 작품에 권이 있다 (그사이 그 만화를 가져왔다)."""


# 조각 파일은 내용 주소라 여러 작품이 한 파일을 같이 쓴다. 쓰는 쪽은 파일을 먼저 두고(put_file) 그 키를 가리키는
# 행을 나중에 적으므로, 그 사이에는 어느 행도 그 파일을 가리키지 않는다. 그래서 지우는 쪽은 최근에 쓰이거나
# 다시 쓰인(put_file이 시각을 새로 찍는다) 파일은 남겨 두고, 앱을 켤 때 sweep_files가 오래된 것만 치운다.
FILE_GRACE = 600.0  # 초


class BibleConflict(Exception):
    """고치는 동안 설정집이 바뀌었다 (다른 묶음의 작품 분석이 끝남 등). 다시 읽고 고쳐야 한다."""


PILOT_PAGES = 10  # 시험 번역 분량: 이야기마다 앞 10페이지 (ADR-0006)


@dataclass(frozen=True)
class JobSpec:
    target: str = "ko"
    display: str = "ko"
    analysis: ModelChoice = field(default_factory=lambda: ModelChoice("opus", "high"))
    translation: ModelChoice = field(default_factory=lambda: ModelChoice("sonnet", "medium"))
    pilot: int = PILOT_PAGES  # 새 이야기의 시험 번역 페이지 수. 0이면 시험 번역 없이 끝까지
    export: ExportOptions = field(default_factory=ExportOptions)  # 내보내기 설정 (만들 때 작품의 설정을 받는다)

    def to_json(self) -> str:
        return json.dumps({
            "target": self.target, "display": self.display,
            "analysis": f"{self.analysis.model}:{self.analysis.effort}",
            "translation": f"{self.translation.model}:{self.translation.effort}",
            "pilot": self.pilot, "export": self.export.to_dict(),
        })

    @classmethod
    def from_json(cls, s: str) -> JobSpec:
        d = json.loads(s)
        return cls(d["target"], d["display"], ModelChoice.parse(d["analysis"]), ModelChoice.parse(d["translation"]),
                   int(d.get("pilot", 0)),  # M3까지 만든 작업에는 시험 번역이 없었다
                   _export_options(d.get("export")))


def _companies(job: Job) -> set[str]:
    """작업이 부르는 회사 (작품 분석과 번역)."""
    return {"openai" if is_gpt(m.model) else "anthropic" for m in (job.spec.analysis, job.spec.translation)}


def _export_options(d) -> ExportOptions:
    try:
        return ExportOptions.parse(d)
    except ValueError:
        return ExportOptions()


@dataclass(frozen=True)
class Work:
    id: int
    title: str
    author: str


@dataclass(frozen=True)
class BundleRec:
    id: int
    work_id: int
    source: Path
    kind: str
    format: str
    volume: float | None
    source_lang: str


@dataclass(frozen=True)
class KeptBible:
    """권 없이 설정집만 남은 작품."""

    work_id: int
    title: str
    author: str
    targets: list[str]
    updated_at: float


@dataclass(frozen=True)
class CanvasRec:
    id: int
    bundle_id: int
    idx: int
    rel_path: PurePosixPath  # 웹툰 스트립이면 첫 조각
    sha256: str | None
    size: tuple[int, int] | None  # (w, h)
    detected: bool
    parts: tuple[tuple[PurePosixPath, int, int], ...] | None = None  # 웹툰 스트립의 조각 (경로, 폭, 높이)

    @property
    def files(self) -> list[PurePosixPath]:
        """이 캔버스를 이루는 원본 이미지들."""
        return [p for p, _, _ in self.parts] if self.parts else [self.rel_path]


@dataclass(frozen=True)
class RegionRec:
    id: int
    canvas_id: int
    tag: int
    box: Box
    kind_hint: str
    score: float
    bubble_box: Box | None
    ocr_text: str
    glyph_file: str | None
    glyph_xy: tuple[int, int] | None
    origin: str = "detect"  # detect | user
    pending: bool = False  # 사람이 그렸고 아직 읽지 않음


@dataclass(frozen=True)
class Brush:
    """마스크 붓 자국 (캔버스 하나, crop과 위치). 값: 255 지울 곳, 128 남길 곳, 0 칠하지 않음."""

    file: str
    x: int
    y: int


@dataclass(frozen=True)
class Patch:
    file: str
    x: int
    y: int


@dataclass(frozen=True)
class JobCanvas:
    canvas: CanvasRec
    translated: bool
    rendered: bool
    staged: list[str]
    patch: Patch | None
    story: str = ""
    pilot: bool = False
    clean_key: str | None = None
    version: int = 0  # 그린 횟수 (0: 아직 한 번도 그리지 않음)


@dataclass(frozen=True)
class Job:
    id: int
    bundle_id: int
    work_id: int
    spec: JobSpec
    status: str
    pause_reason: str
    resume_at: float | None
    error: str
    bible_version: int | None
    output: Path
    exported: bool
    created_at: float
    pilot: str = ""  # '' | pending | approved
    prev_output: Path | None = None  # 내보내기 설정을 바꾸기 전의 출력 (다 그린 페이지를 다시 꺼낼 곳)
    hidden: bool = False  # 작업 목록에서 지웠다 (결과는 작품에 남는다)
    finished: bool = False  # 한 번이라도 끝났다: 지금 대기열에 있으면 결과를 고치는 중이다


@dataclass(frozen=True)
class BibleRec:
    work_id: int
    target: str
    version: int
    data: dict
    origin: str  # analysis | edit
    note: str
    created_at: float


@dataclass(frozen=True)
class SceneRec:
    character: str
    canvas_id: int
    tag: int | None
    face: Box | None
    job_id: int | None = None  # 그 장면을 찾은 작품 분석 (결과 보기로 그 페이지를 열 때)


@dataclass(frozen=True)
class StaleLine:
    """번역한 뒤 설정집이 바뀐 대사 (다시 번역할지 따져 볼 것)."""

    region_id: int
    canvas_id: int
    page: int  # 묶음 안 페이지 번호 (1부터)
    bible_version: int | None
    story: str
    result: RegionResult


@dataclass
class TranslationRec:
    region_id: int
    result: RegionResult
    treatment: str
    clean_method: str
    ink: tuple | None
    stroke: tuple | None
    font_size: int
    text_bbox: tuple | None
    edit: dict = field(default_factory=dict)  # 사람이 고친 것 (editing.py)
    redo: dict = field(default_factory=dict)  # 다시 번역할 까닭 {"kind": speaker|translate, ...}


def _j(v) -> str | None:
    return None if v is None else json.dumps(list(v) if isinstance(v, tuple) else v)


def _tuple(s: str | None) -> tuple | None:
    return None if s is None else tuple(json.loads(s))


class Library:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.files_dir = self.root / "files"
        self._lock = threading.RLock()
        self._files_lock = threading.Lock()  # 같은 프로세스 안에서 "있나 보고 시각 찍기"와 "오래됐나 보고 지우기"를 나눈다
        self._db = sqlite3.connect(self.root / "library.sqlite3", timeout=30, check_same_thread=False,
                                   isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.execute("PRAGMA busy_timeout=30000")
        self._migrate()

    @classmethod
    def open(cls, root: Path | None = None) -> Library:
        if root is None:
            from .assets import data_dir

            root = data_dir() / "library"
        return cls(root)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ---------- 내부 ----------
    def _migrate(self) -> None:
        with self._lock:
            v = self._db.execute("PRAGMA user_version").fetchone()[0]
            if v > SCHEMA_VERSION:
                raise RuntimeError(f"library was made by a newer Kotonoha (schema {v} > {SCHEMA_VERSION})")
            with self._tx() as db:  # executescript는 트랜잭션을 먼저 끝내 버려서 한 문장씩
                script = (_SCHEMA if v == 0 else "") + "".join(_MIGRATIONS[n] for n in range(max(v, 1), SCHEMA_VERSION))
                if not script:
                    return
                for stmt in _statements(script):
                    db.execute(stmt)
                db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            else:
                self._db.execute("COMMIT")

    def _all(self, sql: str, args=()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def _one(self, sql: str, args=()) -> sqlite3.Row | None:
        with self._lock:
            return self._db.execute(sql, args).fetchone()

    def _update(self, sql: str, args=()) -> bool:
        with self._tx() as db:
            return db.execute(sql, args).rowcount > 0

    # ---------- 파일 ----------
    def put_file(self, data: bytes, ext: str) -> str:
        """내용 주소로 저장한다. 같은 내용은 한 번만 쓰인다. 반환: 파일 키."""
        key = hashlib.sha256(data).hexdigest() + ext
        path = self.files_dir / key[:2] / key
        with self._files_lock:
            try:
                os.utime(path)  # 이미 있으면 시각만 새로: 지우는 쪽이 "방금 쓰였다"고 보고 남긴다
                return key
            except FileNotFoundError:
                pass
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{key}.{os.getpid()}.{threading.get_ident()}.part")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        return key

    def _used_files(self, db) -> set[str]:
        return {r[0] for r in db.execute(
            "SELECT glyph_file FROM region UNION SELECT brush_file FROM canvas UNION SELECT patch_file FROM job_canvas")}

    def _unlink_old(self, keys, before: float) -> int:
        """before보다 오래된 조각 파일만 지운다 (그 뒤에 쓰인 것은 누가 막 쓰려는 것일 수 있다). 반환: 지운 수."""
        n = 0
        with self._files_lock:
            for key in keys:
                path = self.files_dir / key[:2] / key
                try:
                    if path.stat().st_mtime < before:
                        path.unlink()
                        n += 1
                except FileNotFoundError:
                    pass
        return n

    def sweep_files(self) -> int:
        """어느 행도 가리키지 않는 오래된 조각 파일을 치운다 (앱을 켤 때 뒤에서). 반환: 지운 수."""
        if not self.files_dir.is_dir():
            return 0
        before = time.time() - FILE_GRACE
        on_disk = [p.name for p in self.files_dir.glob("*/*") if p.is_file() and not p.name.startswith(".")]
        with self._lock:
            used = self._used_files(self._db)
        return self._unlink_old([k for k in on_disk if k not in used], before)

    def read_file(self, key: str) -> bytes:
        return (self.files_dir / key[:2] / key).read_bytes()

    def staging_dir(self, job_id: int) -> Path:
        return self.root / "staging" / str(job_id)

    # ---------- 작품과 묶음 ----------
    def add_bundle(self, source: Path, work_title: str | None = None, volume: float | None = None,
                   source_lang: str = "ja", work_id: int | None = None, format: str = "paged") -> BundleRec:
        """같은 경로의 묶음이 이미 있으면 그것을 돌려준다. work_id를 주면 그 작품에, 아니면 work_title과
        같은 제목의 작품에(없으면 새로) 넣는다. format=webtoon이면 조각들을 화마다 스트립 캔버스로 묶는다."""
        if existing := self.find_bundle(source):
            return existing
        src = Path(source).resolve()
        b = read_bundle(src)
        groups = strips(b) if format == "webtoon" else None
        title = work_title or (src.name if b.kind == "folder" else src.stem)
        now = time.time()
        with self._tx() as db:
            if work_id is None:
                w = db.execute("SELECT id FROM work WHERE title=?", (title,)).fetchone() if work_title else None
                work_id = w["id"] if w else db.execute(
                    "INSERT INTO work(title, created_at) VALUES (?, ?)", (title, now)).lastrowid
            bid = db.execute(
                "INSERT INTO bundle(work_id, source_path, kind, format, volume, source_lang, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (work_id, str(src), b.kind, format, volume, source_lang, now)).lastrowid
            if groups is None:
                db.executemany("INSERT INTO canvas(bundle_id, idx, rel_path) VALUES (?,?,?)",
                               [(bid, i, str(n)) for i, n in enumerate(b.names)])
            else:
                db.executemany("INSERT INTO canvas(bundle_id, idx, rel_path, parts) VALUES (?,?,?,?)",
                               [(bid, i, str(g[0][0]), json.dumps([[str(n), w, h] for n, w, h in g]))
                                for i, g in enumerate(groups)])
        return self.bundle(bid)

    def find_bundle(self, source: Path) -> BundleRec | None:
        row = self._one("SELECT * FROM bundle WHERE source_path=?", (str(Path(source).resolve()),))
        return _bundle(row) if row else None

    def bundle(self, bundle_id: int) -> BundleRec:
        if (r := self._one("SELECT * FROM bundle WHERE id=?", (bundle_id,))) is None:
            raise KeyError(f"no bundle #{bundle_id}")
        return _bundle(r)

    def bundles(self, work_id: int) -> list[BundleRec]:
        """권수 순서 (권수를 모르면 넣은 순서로 뒤에)."""
        return [_bundle(r) for r in self._all(
            "SELECT * FROM bundle WHERE work_id=? ORDER BY volume IS NULL, volume, id", (work_id,))]

    def create_work(self, title: str, author: str = "") -> int:
        with self._tx() as db:
            return db.execute("INSERT INTO work(title, author, created_at) VALUES (?,?,?)",
                              (title, author, time.time())).lastrowid

    def work(self, work_id: int) -> Work:
        if (r := self._one("SELECT * FROM work WHERE id=?", (work_id,))) is None:
            raise KeyError(f"no work #{work_id}")
        return Work(r["id"], r["title"], r["author"])

    def work_names(self, work_id: int) -> dict[str, dict[str, str]]:
        """작품의 다른 언어 제목·지은이 (작품 분석이 정함, 서재 검색용). {언어: {"title", "author"}}"""
        r = self._one("SELECT names FROM work WHERE id=?", (work_id,))
        return json.loads(r["names"]) if r else {}

    def set_work_names(self, work_id: int, names: dict[str, dict[str, str]]) -> None:
        """언어마다 새로 받은 값으로 바꾼다. 빈 값은 있던 값을 지우지 않는다 (다음 권의 분석이 모른다고 해도 남긴다)."""
        with self._tx() as db:
            r = db.execute("SELECT names FROM work WHERE id=?", (work_id,)).fetchone()
            if r is None:
                return
            cur = json.loads(r[0])
            for lang, v in names.items():
                got = {k: s.strip() for k in ("title", "author") if isinstance(s := v.get(k), str) and s.strip()}
                if got:
                    cur[lang] = cur.get(lang, {}) | got
            db.execute("UPDATE work SET names=? WHERE id=?", (json.dumps(cur, ensure_ascii=False), work_id))

    def works(self, kept: bool = False) -> list[Work]:
        """서재의 작품: 최근에 손댄 것부터 (작업이 바뀐 때, 없으면 만든 때). 권이 하나도 없는 작품은 서재에 없다.
        kept=True면 그런 작품도 넣는다 (지울 때 남긴 설정집, 파일에서 보관한 설정집 — 같은 제목을 가져오면 이어 쓴다)."""
        rows = self._all(
            "SELECT w.*, MAX(COALESCE((SELECT MAX(j.updated_at) FROM job j WHERE j.bundle_id=b.id), b.created_at), "
            "w.created_at) AS touched FROM work w LEFT JOIN bundle b ON b.work_id=w.id GROUP BY w.id "
            + ("" if kept else "HAVING COUNT(b.id) > 0 ") + "ORDER BY touched DESC, w.id DESC")
        return [Work(r["id"], r["title"], r["author"]) for r in rows]

    def kept_bibles(self) -> list[KeptBible]:
        """권 없이 설정집만 남은 작품 (보관한 설정집). 최근에 고친 것부터."""
        rows = self._all(
            "SELECT w.id, w.title, w.author, GROUP_CONCAT(DISTINCT bi.target_lang) langs, MAX(bi.created_at) at "
            "FROM work w JOIN bible bi ON bi.work_id=w.id WHERE NOT EXISTS (SELECT 1 FROM bundle b WHERE b.work_id=w.id) "
            "GROUP BY w.id ORDER BY at DESC, w.id DESC")
        return [KeptBible(r["id"], r["title"], r["author"], sorted(r["langs"].split(",")), r["at"]) for r in rows]

    def has_bible(self, work_id: int) -> bool:
        return self._one("SELECT 1 FROM bible WHERE work_id=? LIMIT 1", (work_id,)) is not None

    def latest_bibles(self, work_id: int) -> dict[str, dict]:
        """번역 언어 → 가장 새 설정집 (설정집 파일로 내보낼 때)."""
        rows = self._all("SELECT target_lang, data FROM bible b WHERE work_id=? AND version="
                         "(SELECT MAX(version) FROM bible WHERE work_id=b.work_id AND target_lang=b.target_lang) "
                         "ORDER BY target_lang", (work_id,))
        return {r["target_lang"]: json.loads(r["data"]) for r in rows}

    def canvas(self, canvas_id: int) -> CanvasRec:
        if (r := self._one("SELECT * FROM canvas WHERE id=?", (canvas_id,))) is None:
            raise KeyError(f"no canvas #{canvas_id}")
        return _canvas(r)

    def canvases(self, bundle_id: int) -> list[CanvasRec]:
        return [_canvas(r) for r in self._all("SELECT * FROM canvas WHERE bundle_id=? ORDER BY idx", (bundle_id,))]

    # ---------- 감지 (묶음 단위: 번역 언어가 달라도 같이 쓴다) ----------
    def save_detection(self, canvas_id: int, sha256: str, size: tuple[int, int], regions: list[DetectedRegion]):
        glyphs = [self._glyph_file(r.glyph) for r in regions]
        with self._tx() as db:
            db.execute("DELETE FROM region WHERE canvas_id=?", (canvas_id,))
            for tag, (r, g) in enumerate(zip(regions, glyphs, strict=True), 1):
                db.execute(
                    "INSERT INTO region(canvas_id, tag, box, kind_hint, score, bubble_box, ocr_text, glyph_file, "
                    "glyph_x, glyph_y) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (canvas_id, tag, _j(r.box), r.kind_hint, r.score, _j(r.bubble_box), r.ocr_text,
                     *(g if g else (None, None, None))))
            db.execute("UPDATE canvas SET sha256=?, width=?, height=?, detected_at=? WHERE id=?",
                       (sha256, size[0], size[1], time.time(), canvas_id))

    def regions(self, canvas_id: int) -> list[RegionRec]:
        """페이지의 텍스트 영역 (사람이 지운 것은 빼고). 사람이 그렸고 아직 읽지 않은 영역은 pending."""
        return [_region(r) for r in self._all("SELECT * FROM region WHERE canvas_id=? AND removed=0 ORDER BY tag",
                                              (canvas_id,))]

    def region(self, region_id: int) -> RegionRec:
        if (r := self._one("SELECT * FROM region WHERE id=?", (region_id,))) is None:
            raise KeyError(f"no region #{region_id}")
        return _region(r)

    # ---------- 영역 고치기 (편집 3단계, 묶음 단위: 번역 언어가 달라도 같이 쓴다) ----------
    def add_region(self, canvas_id: int, area: Box) -> RegionRec:
        """사람이 그린 영역. 글자를 읽기 전(pending)이라 상자는 그린 상자 그대로다."""
        with self._tx() as db:
            tag = db.execute("SELECT COALESCE(MAX(tag), 0) + 1 FROM region WHERE canvas_id=?", (canvas_id,)).fetchone()[0]
            rid = db.execute(
                "INSERT INTO region(canvas_id, tag, box, kind_hint, score, bubble_box, ocr_text, origin, pending) "
                "VALUES (?,?,?,?,?,?,?,?,1)",
                (canvas_id, tag, _j(area), "bubble_text", 1.0, _j(area), "", "user")).lastrowid
        return self.region(rid)

    def insert_region(self, canvas_id: int, r: DetectedRegion) -> RegionRec:
        """사람이 만든 다 읽은 영역 (합치기)."""
        glyph = self._glyph_file(r.glyph)
        with self._tx() as db:
            tag = db.execute("SELECT COALESCE(MAX(tag), 0) + 1 FROM region WHERE canvas_id=?", (canvas_id,)).fetchone()[0]
            rid = db.execute(
                "INSERT INTO region(canvas_id, tag, box, kind_hint, score, bubble_box, ocr_text, glyph_file, glyph_x, "
                "glyph_y, origin) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (canvas_id, tag, _j(r.box), r.kind_hint, r.score, _j(r.bubble_box), r.ocr_text,
                 *(glyph or (None, None, None)), "user")).lastrowid
        return self.region(rid)

    def pending_regions(self, bundle_id: int) -> list[RegionRec]:
        return [_region(r) for r in self._all(
            "SELECT r.* FROM region r JOIN canvas c ON c.id=r.canvas_id WHERE c.bundle_id=? AND r.pending=1 "
            "AND r.removed=0 ORDER BY c.idx, r.tag", (bundle_id,))]

    def save_recognized(self, region_id: int, r: DetectedRegion) -> None:
        """사람이 그린 영역을 읽은 결과: 글자 상자, 말풍선(그린 상자), 원문, 글자 마스크."""
        glyph = self._glyph_file(r.glyph)
        with self._tx() as db:
            db.execute("UPDATE region SET box=?, kind_hint=?, bubble_box=?, ocr_text=?, glyph_file=?, glyph_x=?, "
                       "glyph_y=?, pending=0 WHERE id=?",
                       (_j(r.box), r.kind_hint, _j(r.bubble_box), r.ocr_text, *(glyph or (None, None, None)),
                        region_id))

    def remove_regions(self, region_ids: list[int]) -> None:
        """지운 영역은 모든 번역 작업에서 빠진다(번역 기록도 지운다). 꼬리표 번호는 남겨 다시 쓰지 않는다."""
        with self._tx() as db:
            db.executemany("UPDATE region SET removed=1 WHERE id=?", [(i,) for i in region_ids])
            db.executemany("DELETE FROM translation WHERE region_id=?", [(i,) for i in region_ids])

    def brush(self, canvas_id: int) -> Brush | None:
        r = self._one("SELECT brush_file, brush_x, brush_y FROM canvas WHERE id=?", (canvas_id,))
        return Brush(r["brush_file"], r["brush_x"], r["brush_y"]) if r and r["brush_file"] else None

    def set_brush(self, canvas_id: int, x: int, y: int, mask: np.ndarray | None) -> Brush | None:
        """mask: uint8 crop (255 지울 곳, 128 남길 곳) 또는 None(붓 자국 모두 지움)."""
        key = None
        if mask is not None:
            buf = io.BytesIO()
            Image.fromarray(mask.astype(np.uint8), "L").save(buf, "PNG", optimize=True)
            key = self.put_file(buf.getvalue(), ".png")
        self._update("UPDATE canvas SET brush_file=?, brush_x=?, brush_y=? WHERE id=?",
                     (key, x if key else None, y if key else None, canvas_id))
        return self.brush(canvas_id)

    def brush_mask(self, b: Brush) -> np.ndarray:
        return np.array(Image.open(io.BytesIO(self.read_file(b.file))).convert("L"))

    def _glyph_file(self, g: GlyphMask | None) -> tuple[str, int, int] | None:
        if g is None:
            return None
        buf = io.BytesIO()
        Image.fromarray(g.mask.astype(np.uint8) * 255).convert("1").save(buf, "PNG", optimize=True)
        return self.put_file(buf.getvalue(), ".png"), g.x, g.y

    def detected(self, r: RegionRec) -> DetectedRegion:
        """저장한 영역을 지우기·식자가 쓰는 모양으로 (글자 마스크 포함)."""
        glyph = None
        if r.glyph_file:
            mask = np.array(Image.open(io.BytesIO(self.read_file(r.glyph_file))).convert("L")) > 127
            glyph = GlyphMask(r.glyph_xy[0], r.glyph_xy[1], mask)
        return DetectedRegion(r.box, r.kind_hint, r.score, r.bubble_box, r.ocr_text, glyph)

    # ---------- 번역 작업: 만들기와 상태 ----------
    def create_job(self, bundle_id: int, spec: JobSpec, output: Path) -> Job:
        now = time.time()
        with self._tx() as db:
            jid = db.execute(
                "INSERT INTO job(bundle_id, target_lang, spec, status, output_path, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (bundle_id, spec.target, spec.to_json(), QUEUED, str(output), now, now)).lastrowid
            db.execute("INSERT INTO job_canvas(job_id, canvas_id) SELECT ?, id FROM canvas WHERE bundle_id=?",
                       (jid, bundle_id))
        return self.job(jid)

    def job(self, job_id: int) -> Job:
        if (r := self._one(_JOB_SELECT + " WHERE j.id=?", (job_id,))) is None:
            raise KeyError(f"no job #{job_id}")
        return _job(r)

    def jobs(self) -> list[Job]:
        return [_job(r) for r in self._all(_JOB_SELECT + " ORDER BY j.id")]

    def latest_job(self, bundle_id: int, target: str | None = None) -> Job | None:
        sql = _JOB_SELECT + " WHERE j.bundle_id=?" + (" AND j.target_lang=?" if target else "") + " ORDER BY j.id DESC"
        r = self._one(sql, (bundle_id, target) if target else (bundle_id,))
        return _job(r) if r else None

    def unfinished_job(self, bundle_id: int, target: str) -> Job | None:
        r = self._one(_JOB_SELECT + f" WHERE j.bundle_id=? AND j.target_lang=? AND j.status IN ({_qs(UNFINISHED)}) "
                      "ORDER BY j.id DESC", (bundle_id, target, *UNFINISHED))
        return _job(r) if r else None

    def output_taken(self, path: Path) -> bool:
        """다른 작업이 이 출력 자리를 쓰는가. macOS·윈도우 파일 시스템은 대소문자를 가리지 않아서 가리지 않고 견준다
        (`Vol 1 [ko].cbz`와 `vol 1 [ko].cbz`는 같은 파일이다)."""
        return self._one("SELECT 1 FROM job WHERE lower(output_path)=lower(?) AND status!=?",
                         (str(path), CANCELLED)) is not None

    def next_job(self, now: float) -> tuple[str, Job] | None:
        """다음에 할 작업. 기다리던 작업이 시각이 되면 그것이 먼저다.

        한도는 회사 계정마다라, 기다리는 작업은 같은 회사를 쓰는 작업만 막는다. 다른 회사 모델만 쓰는 작업은 그동안 한다
        (GPT 한도에 걸린 작업 때문에 Claude 작업이 멈춰 있지 않게). 다만 같은 작품의 작업은 회사와 상관없이 기다린다.
        반환: ("run", 작업) | ("wait", 작업: resume_at까지 기다림) | None (할 일 없음)
        같은 작품은 권수 순서, 작품끼리는 먼저 넣은 순서 (product-decisions "입력과 가져오기").
        """
        waiting = [_job(r) for r in self._all(_JOB_SELECT + " WHERE j.status=? ORDER BY j.resume_at", (WAITING,))]
        if waiting and (waiting[0].resume_at or 0) <= now:
            return "run", waiting[0]
        blocked = set().union(*(_companies(j) for j in waiting))
        held_works = {j.work_id for j in waiting}  # 같은 작품은 권수 순서: 앞 권이 기다리면 뒤 권도 기다린다 (설정집이 이어진다)
        # 같은 작품의 시험 번역이 확인을 기다리면, 아직 분석하지 않은 다음 권은 기다린다 (승인된 설정집으로 이어 쓰게).
        # 목록에서 지운(숨긴) 시험 번역은 붙잡지 않는다: 보이지 않는 작업 때문에 까닭 없이 멈춰 있지 않게
        q = self._all(
            _JOB_SELECT + " WHERE j.status=? AND NOT (j.bible_version IS NULL AND EXISTS ("
            " SELECT 1 FROM job j3 JOIN bundle b3 ON b3.id=j3.bundle_id WHERE b3.work_id=b.work_id AND j3.id!=j.id"
            " AND j3.target_lang=j.target_lang AND j3.pilot=? AND j3.status!=? AND j3.hidden=0)) ORDER BY "
            "(SELECT MIN(j2.id) FROM job j2 JOIN bundle b2 ON b2.id=j2.bundle_id "
            " WHERE b2.work_id=b.work_id AND j2.status=?), b.volume IS NULL, b.volume, b.id, j.id",
            (QUEUED, PILOT_PENDING, CANCELLED, QUEUED))
        for j in map(_job, q):
            if not (_companies(j) & blocked) and j.work_id not in held_works:
                return "run", j
        return ("wait", waiting[0]) if waiting else None

    def held_for_pilot(self, job_id: int) -> bool:
        """같은 작품의 시험 번역 확인을 기다리느라 대기열에서 쉬는 중인가 (화면 표시용)."""
        j = self.job(job_id)
        if j.status != QUEUED or j.bible_version is not None:
            return False
        return self._one(
            "SELECT 1 FROM job j3 JOIN bundle b3 ON b3.id=j3.bundle_id WHERE b3.work_id=? AND j3.id!=? "
            "AND j3.target_lang=? AND j3.pilot=? AND j3.status!=? AND j3.hidden=0",
            (j.work_id, j.id, j.spec.target, PILOT_PENDING, CANCELLED)) is not None

    def _set(self, job_id: int, frm: tuple[str, ...], **fields) -> bool:
        fields["updated_at"] = time.time()
        if fields.get("status") in (QUEUED, RUNNING):
            fields["hidden"] = 0  # 다시 도는 작업은 목록에 보여야 한다
        cols = ", ".join(f"{k}=?" for k in fields)
        return self._update(f"UPDATE job SET {cols} WHERE id=? AND status IN ({_qs(frm)})",
                            (*fields.values(), job_id, *frm))

    def claim(self, job_id: int) -> bool:
        return self._set(job_id, (QUEUED, WAITING), status=RUNNING, resume_at=None, pause_reason="", error="")

    def pause(self, job_id: int, reason: str = "user") -> bool:
        return self._set(job_id, (QUEUED, RUNNING, WAITING), status=PAUSED, pause_reason=reason, resume_at=None)

    def resume(self, job_id: int) -> bool:
        """멈춘 작업을 대기열로. 한도로 기다리는 작업이면 "지금 다시 해 보기"."""
        return self._set(job_id, (PAUSED, FAILED, WAITING), status=QUEUED, pause_reason="", resume_at=None, error="")

    def approve_pilot(self, job_id: int) -> bool:
        """시험 번역을 승인: 나머지 페이지를 번역하러 대기열로."""
        with self._tx() as db:
            ok = db.execute("UPDATE job SET pilot=?, updated_at=? WHERE id=? AND pilot=? AND status!=?",
                            (PILOT_APPROVED, time.time(), job_id, PILOT_PENDING, CANCELLED)).rowcount > 0
            if ok:
                db.execute("UPDATE job SET status=?, pause_reason='', hidden=0, updated_at=? WHERE id=? AND status=? "
                           "AND pause_reason='pilot'", (QUEUED, time.time(), job_id, PAUSED))
        return ok

    def cancel(self, job_id: int) -> bool:
        """작업을 취소한다. 한 번 끝났던 작업(고치러 대기열에 돌아온 것)은 결과를 버리지 않고 고치기만 그만둔다:
        돌고 있으면 멈추고, 아니면 완료로 돌린다 (사람이 고친 번역과 내보낸 결과가 그대로 남는다)."""
        j = self.job(job_id)
        running = j.status == RUNNING
        if j.finished:
            self.drop_revision(job_id)  # 설정집 수정에 따른 다시 번역은 그만둔다: 지금 번역을 새 설정집 것으로 친다
            if running and self._set(job_id, (RUNNING,), status=PAUSED, pause_reason="stop", resume_at=None):
                return True  # 실행기가 멈추면 settle_stopped가 완료로 돌린다
            return self._set(job_id, (QUEUED, WAITING, PAUSED, FAILED, RUNNING), status=DONE, resume_at=None,
                             pause_reason="", error="")
        ok = self._set(job_id, (*UNFINISHED,), status=CANCELLED, resume_at=None)
        if ok and not running:  # 돌고 있으면 실행기가 멈추면서 치운다
            self.clear_staging(job_id)
        return ok

    def drop_revision(self, job_id: int) -> None:
        """고치기를 그만둔 끝난 작업: 옛 설정집으로 번역한 대사를 지금 설정집 것으로 친다 (다시 대기열에 들어도 다시 번역하지 않게)."""
        j = self.job(job_id)
        if j.bible_version is not None:
            with self._tx() as db:
                db.execute("UPDATE translation SET bible_version=? WHERE job_id=? AND (bible_version IS NULL OR "
                           "bible_version<?)", (j.bible_version, job_id, j.bible_version))

    def unexported_done(self) -> list[int]:
        """끝났는데 고친 것을 아직 내보내지 않은 작업."""
        return [r["id"] for r in self._all("SELECT id FROM job WHERE status=? AND exported_at IS NULL", (DONE,))]

    def settle_stopped(self, job_id: int) -> bool:
        """고치기를 그만두라고 멈춘(cancel이 "stop"으로 멈춘) 끝난 작업을 실행기가 멈춘 뒤 완료로 돌린다."""
        return self._update("UPDATE job SET status=?, pause_reason='', updated_at=? WHERE id=? AND status=? "
                            "AND pause_reason='stop' AND finished=1", (DONE, time.time(), job_id, PAUSED))

    def hide_job(self, job_id: int) -> bool:
        """작업 목록에서 지운다. 끝난(완료·실패·취소) 작업만. 결과와 작품은 그대로 남는다."""
        return self._update("UPDATE job SET hidden=1 WHERE id=? AND hidden=0 AND status IN (?,?,?)",
                            (job_id, DONE, FAILED, CANCELLED))

    def hide_finished(self) -> int:
        """끝난 작업을 모두 목록에서 지운다. 반환: 지운 수."""
        with self._tx() as db:
            return db.execute("UPDATE job SET hidden=1 WHERE hidden=0 AND status IN (?,?,?)",
                              (DONE, FAILED, CANCELLED)).rowcount

    def delete_work(self, work_id: int, keep_bible: bool = True, only_kept: bool = False) -> bool:
        """작품을 서재에서 지운다: 권·페이지·영역·작업·번역과 앱 저장소의 조각 파일까지.
        원본 파일과 내보낸 결과는 사용자의 파일이라 건드리지 않는다. 작업이 돌고 있으면 WorkBusy.

        keep_bible이고 설정집이 있으면 작품 기록(제목·지은이)과 설정집은 남긴다 — 권이 없으니 서재에는 보이지
        않고, 같은 제목의 만화를 다시 가져오면 그 작품에 붙어 설정집을 이어 쓴다. 반환: 설정집을 남겼는가.
        (얼굴과 근거 장면은 지운 페이지를 가리키므로 함께 지운다. 다시 분석하면 다시 생긴다.)
        only_kept: 보관한 설정집만 지운다 — 그사이 권이 생겼으면 아무것도 지우지 않고 NotKept."""
        self.work(work_id)  # 없으면 KeyError
        keep = keep_bible and self.has_bible(work_id)
        with self._tx() as db:
            if only_kept and db.execute("SELECT 1 FROM bundle WHERE work_id=?", (work_id,)).fetchone():
                raise NotKept(work_id)
            if db.execute("SELECT 1 FROM job j JOIN bundle b ON b.id=j.bundle_id WHERE b.work_id=? AND j.status=?",
                          (work_id, RUNNING)).fetchone():
                raise WorkBusy(work_id)
            bundles = "SELECT id FROM bundle WHERE work_id=?"
            canvases = f"SELECT id FROM canvas WHERE bundle_id IN ({bundles})"
            jobs = f"SELECT id FROM job WHERE bundle_id IN ({bundles})"
            job_ids = [r[0] for r in db.execute(jobs, (work_id,))]
            files = {r[0] for r in db.execute(
                f"SELECT glyph_file FROM region WHERE canvas_id IN ({canvases}) AND glyph_file IS NOT NULL "
                f"UNION SELECT brush_file FROM canvas WHERE bundle_id IN ({bundles}) AND brush_file IS NOT NULL "
                f"UNION SELECT patch_file FROM job_canvas WHERE job_id IN ({jobs}) AND patch_file IS NOT NULL",
                (work_id, work_id, work_id))}
            db.execute("DELETE FROM scene WHERE work_id=?", (work_id,))
            if keep:
                db.execute("UPDATE bible SET job_id=NULL WHERE work_id=?", (work_id,))  # 그 작업은 지운다
            else:
                db.execute("DELETE FROM bible WHERE work_id=?", (work_id,))
            for table in ("call", "missing_region", "translation", "job_canvas"):
                db.execute(f"DELETE FROM {table} WHERE job_id IN ({jobs})", (work_id,))  # 표 이름은 위 목록에서만
            db.execute(f"DELETE FROM job WHERE id IN ({jobs})", (work_id,))
            db.execute(f"DELETE FROM region WHERE canvas_id IN ({canvases})", (work_id,))
            db.execute(f"DELETE FROM canvas WHERE bundle_id IN ({bundles})", (work_id,))
            db.execute("DELETE FROM bundle WHERE work_id=?", (work_id,))
            if not keep:
                db.execute("DELETE FROM work WHERE id=?", (work_id,))
            # 같은 내용의 조각을 다른 작품이 같이 쓰고 있으면 남긴다 (내용 주소 저장)
            still = self._used_files(db)
        # 막 쓰인 것은 다른 작품이 행을 적기 직전일 수 있어 남긴다 (FILE_GRACE, 나중에 sweep_files가 치운다)
        self._unlink_old(files - still, time.time() - FILE_GRACE)
        for jid in job_ids:
            shutil.rmtree(self.staging_dir(jid), ignore_errors=True)
        return keep

    def requeue(self, job_id: int) -> bool:
        """실행기가 멈출 때 돌던 작업을 대기열로 돌려놓는다."""
        return self._set(job_id, (RUNNING,), status=QUEUED)

    def wait(self, job_id: int, until: float, reason: str) -> bool:
        return self._set(job_id, (RUNNING,), status=WAITING, resume_at=until, pause_reason=reason)

    def fail(self, job_id: int, error: str) -> bool:
        return self._set(job_id, (RUNNING,), status=FAILED, error=error[:2000])

    def finish(self, job_id: int) -> bool:
        ok = self._set(job_id, (RUNNING,), status=DONE, finished=1)
        if ok:
            self.release_staging(job_id)
        return ok

    def clear_staging(self, job_id: int) -> None:
        shutil.rmtree(self.staging_dir(job_id), ignore_errors=True)

    def release_staging(self, job_id: int) -> None:
        """내보낸 뒤: 다 그린 페이지는 출력에 있으니 지운다. PDF는 페이지를 다시 꺼낼 수 없어서 남겨 둔다."""
        if self.job(job_id).spec.export.form != "pdf":
            self.clear_staging(job_id)

    def recover_interrupted(self) -> int:
        """실행기가 죽으면 "실행 중"이 남는다. 실행기 잠금을 잡은 쪽만 부른다."""
        with self._tx() as db:
            # 고치기를 그만두라고 멈춘 채 꺼졌으면 완료로 (settle_stopped)
            db.execute("UPDATE job SET status=?, pause_reason='', updated_at=? WHERE status=? AND pause_reason='stop' "
                       "AND finished=1", (DONE, time.time(), PAUSED))
            return db.execute("UPDATE job SET status=?, updated_at=? WHERE status=?",
                              (QUEUED, time.time(), RUNNING)).rowcount

    @contextmanager
    def runner_lock(self) -> Iterator[None]:
        """이 저장소의 작업 실행기 잠금. 프로세스가 죽으면 운영체제가 풀어 준다."""
        f = open(self.root / "runner.lock", "a+b")  # noqa: SIM115 — 잠금 동안 열어 둔다
        try:
            _lock(f)
        except OSError as e:
            f.close()
            raise RunnerBusy(str(self.root)) from e
        try:
            self.recover_interrupted()
            yield
        finally:
            with suppress(OSError):
                _unlock(f)
            f.close()

    def try_recover(self) -> None:
        """실행기가 돌고 있지 않으면 죽은 실행기가 남긴 상태를 정리한다 (목록을 보여 주기 전에)."""
        with suppress(RunnerBusy), self.runner_lock():
            pass

    # ---------- 번역 작업: 단계별 결과 (체크포인트) ----------
    def job_canvases(self, job_id: int) -> list[JobCanvas]:
        rows = self._all(
            "SELECT c.*, jc.translated_at, jc.rendered_at, jc.staged, jc.patch_file, jc.patch_x, jc.patch_y, "
            "jc.story, jc.pilot, jc.clean_key, jc.rendered_v FROM job_canvas jc JOIN canvas c ON c.id=jc.canvas_id "
            "WHERE jc.job_id=? ORDER BY c.idx",
            (job_id,))
        return [
            JobCanvas(_canvas(r), r["translated_at"] is not None, r["rendered_at"] is not None,
                      json.loads(r["staged"]), Patch(r["patch_file"], r["patch_x"], r["patch_y"]) if r["patch_file"] else None,
                      r["story"], bool(r["pilot"]), r["clean_key"], r["rendered_v"])
            for r in rows
        ]

    def job_canvas(self, job_id: int, canvas_id: int) -> JobCanvas:
        jc = next((p for p in self.job_canvases(job_id) if p.canvas.id == canvas_id), None)
        if jc is None:
            raise KeyError(f"no canvas #{canvas_id} in job #{job_id}")
        return jc

    def save_bible(self, job_id: int, data: dict, note: str = "") -> int:
        job = self.job(job_id)
        with self._tx() as db:
            v = db.execute("SELECT COALESCE(MAX(version), 0) + 1 FROM bible WHERE work_id=? AND target_lang=?",
                           (job.work_id, job.spec.target)).fetchone()[0]
            db.execute("INSERT INTO bible(work_id, target_lang, version, data, job_id, note, created_at) "
                       "VALUES (?,?,?,?,?,?,?)",
                       (job.work_id, job.spec.target, v, json.dumps(data, ensure_ascii=False), job_id, note, time.time()))
            db.execute("UPDATE job SET bible_version=?, updated_at=? WHERE id=?", (v, time.time(), job_id))
        return v

    def bible(self, job: Job) -> dict:
        if job.bible_version is None:
            return {}
        return self.bible_at(job.work_id, job.spec.target, job.bible_version)

    def bible_at(self, work_id: int, target: str, version: int | None) -> dict:
        if version is None:
            return {}
        r = self._one("SELECT data FROM bible WHERE work_id=? AND target_lang=? AND version=?",
                      (work_id, target, version))
        return json.loads(r["data"]) if r else {}

    def latest_bible(self, work_id: int, target: str) -> BibleRec | None:
        r = self._one("SELECT * FROM bible WHERE work_id=? AND target_lang=? ORDER BY version DESC LIMIT 1",
                      (work_id, target))
        return BibleRec(r["work_id"], r["target_lang"], r["version"], json.loads(r["data"]), r["origin"], r["note"],
                        r["created_at"]) if r else None

    def save_analysis(self, job_id: int, data: dict, note: str, stories: dict[int, str], pilot: set[int],
                      scenes: list[SceneRec]) -> int:
        """작품 분석 결과를 한 트랜잭션에: 설정집 새 버전, 페이지마다 이야기, 시험 번역할 페이지, 얼굴과 근거 장면.
        stories·pilot은 캔버스 id 기준."""
        job = self.job(job_id)
        now = time.time()
        with self._tx() as db:
            v = db.execute("SELECT COALESCE(MAX(version), 0) + 1 FROM bible WHERE work_id=? AND target_lang=?",
                           (job.work_id, job.spec.target)).fetchone()[0]
            db.execute("INSERT INTO bible(work_id, target_lang, version, data, job_id, note, created_at) "
                       "VALUES (?,?,?,?,?,?,?)",
                       (job.work_id, job.spec.target, v, json.dumps(data, ensure_ascii=False), job_id, note, now))
            db.executemany("UPDATE job_canvas SET story=?, pilot=? WHERE job_id=? AND canvas_id=?",
                           [(story, int(cid in pilot), job_id, cid) for cid, story in stories.items()])
            db.execute("DELETE FROM scene WHERE job_id=?", (job_id,))
            db.executemany("INSERT INTO scene(work_id, character, canvas_id, tag, face, job_id, created_at) "
                           "VALUES (?,?,?,?,?,?,?)",
                           [(job.work_id, x.character, x.canvas_id, x.tag, _j(x.face), job_id, now) for x in scenes])
            db.execute("UPDATE job SET bible_version=?, pilot=?, updated_at=? WHERE id=?",
                       (v, PILOT_PENDING if pilot else "", now, job_id))
        return v

    def sibling_analysis(self, job_id: int) -> int | None:
        """같은 묶음을 다른 번역 언어로 분석한 작업 (취소하지 않은 것 가운데 먼저 만든 것)."""
        j = self.job(job_id)
        r = self._one("SELECT id FROM job WHERE bundle_id=? AND target_lang!=? AND bible_version IS NOT NULL "
                      "AND status!=? ORDER BY id LIMIT 1", (j.bundle_id, j.spec.target, CANCELLED))
        return r["id"] if r else None

    def scenes(self, work_id: int) -> list[SceneRec]:
        """작품의 얼굴과 근거 장면 (먼저 분석한 묶음부터)."""
        return [SceneRec(r["character"], r["canvas_id"], r["tag"], _tuple(r["face"]), r["job_id"])
                for r in self._all("SELECT * FROM scene WHERE work_id=? ORDER BY id", (work_id,))]

    def save_bible_edit(self, work_id: int, target: str, data: dict, base: int | None,
                        revise: set[int], unaffected: dict[int, list[int]]) -> int:
        """사람이 고친 설정집을 새 버전으로. base: 고치기 시작한 버전 (그새 바뀌었으면 BibleConflict).

        분석을 마친 작업(같은 작품·번역 언어)은 모두 새 버전을 쓴다. revise: 다시 번역할 대사가 있는 작업 —
        끝난 작업과 시험 번역 확인을 기다리던 작업은 대기열로 돌린다. unaffected: 작업 → 영향 없는 대사(영역 id),
        새 버전으로 번역한 것으로 친다."""
        now = time.time()
        with self._tx() as db:
            cur = db.execute("SELECT MAX(version) FROM bible WHERE work_id=? AND target_lang=?",
                             (work_id, target)).fetchone()[0]
            if cur != base:
                raise BibleConflict(f"bible is at version {cur}, edit started from {base}")
            v = (cur or 0) + 1
            db.execute("INSERT INTO bible(work_id, target_lang, version, data, job_id, note, origin, created_at) "
                       "VALUES (?,?,?,?,NULL,'','edit',?)",
                       (work_id, target, v, json.dumps(data, ensure_ascii=False), now))
            jobs = db.execute("SELECT j.id, j.status, j.pause_reason FROM job j JOIN bundle b ON b.id=j.bundle_id "
                              "WHERE b.work_id=? AND j.target_lang=? AND j.bible_version IS NOT NULL AND j.status!=?",
                              (work_id, target, CANCELLED)).fetchall()
            for j in jobs:
                db.execute("UPDATE job SET bible_version=?, updated_at=? WHERE id=?", (v, now, j["id"]))
                if j["id"] in revise and (j["status"] == DONE or (j["status"] == PAUSED and j["pause_reason"] == "pilot")):
                    db.execute("UPDATE job SET status=?, pause_reason='', hidden=0, updated_at=? WHERE id=?",
                               (QUEUED, now, j["id"]))
                if rids := unaffected.get(j["id"]):
                    db.executemany("UPDATE translation SET bible_version=? WHERE job_id=? AND region_id=?",
                                   [(v, j["id"], rid) for rid in rids])
        return v

    def stale_lines(self, job_id: int, version: int) -> list[StaleLine]:
        """version보다 옛 설정집으로 번역한 대사 (번역문이 있는 글자만). 원문 유지·무시한 영역은 뺀다."""
        rows = self._all(
            "SELECT t.*, r.tag, r.canvas_id, c.idx, jc.story FROM translation t JOIN region r ON r.id=t.region_id "
            "JOIN canvas c ON c.id=r.canvas_id JOIN job_canvas jc ON jc.job_id=t.job_id AND jc.canvas_id=c.id "
            "WHERE t.job_id=? AND (t.bible_version IS NULL OR t.bible_version<?) ORDER BY c.idx, r.tag",
            (job_id, version))
        return [StaleLine(r["region_id"], r["canvas_id"], r["idx"] + 1, r["bible_version"], r["story"], _result(r))
                for r in rows]

    def stale_count(self, job_id: int, version: int | None) -> int:
        if version is None:
            return 0
        return self._one("SELECT COUNT(*) n FROM translation WHERE job_id=? AND (bible_version IS NULL OR "
                         "bible_version<?)", (job_id, version))["n"]

    def bump_lines(self, job_id: int, region_ids: list[int], version: int) -> None:
        """설정집이 바뀌었지만 영향이 없는 대사: 새 버전으로 번역한 것으로 친다."""
        with self._tx() as db:
            db.executemany("UPDATE translation SET bible_version=? WHERE job_id=? AND region_id=?",
                           [(version, job_id, rid) for rid in region_ids])

    def line_state(self, job_id: int, region_ids) -> dict[int, tuple]:
        """AI에 보내기 전 대사의 상태 (번역문, 다시 번역할 까닭, 사람이 고친 것). 답이 오는 사이 사람이 고쳤는지 본다."""
        ids = list(region_ids)
        if not ids:
            return {}
        rows = self._all(f"SELECT region_id, text, redo, edit FROM translation WHERE job_id=? AND region_id IN "
                         f"({','.join('?' * len(ids))})", (job_id, *ids))
        return {r["region_id"]: (r["text"], r["redo"], r["edit"]) for r in rows}

    @staticmethod
    def _touched(db, job_id: int, rid: int, before: dict[int, tuple] | None) -> bool:
        """AI에 보낸 뒤 사람이 그 대사를 고쳤나 (고쳤으면 AI 답으로 덮지 않는다)."""
        if before is None:
            return False
        r = db.execute("SELECT text, redo, edit FROM translation WHERE job_id=? AND region_id=?", (job_id, rid)).fetchone()
        return (tuple(r) if r else None) != before.get(rid)

    def save_revision(self, job_id: int, updates: dict[int, tuple[str, str, list[str]]], version: int,
                      clear_redo: bool = False, before: dict[int, tuple] | None = None) -> int:
        """다시 번역한 대사: 영역 id → (번역문, 메모, 검토 필요 표시). 번역문이 바뀐 페이지는 다시 그리고,
        다시 내보낸다. clear_redo: 사람이 고친 것(화자) 때문에 다시 번역한 대사. 반환: 번역문이 바뀐 대사 수.
        before: 보내기 전 line_state. 그사이 사람이 고친 대사는 건너뛴다 (사람이 고친 것을 덮지 않는다)."""
        changed = 0
        with self._tx() as db:
            pages = set()
            for rid, (text, memo, flags) in updates.items():
                if self._touched(db, job_id, rid, before):
                    continue
                r = db.execute("SELECT t.text, r.canvas_id FROM translation t JOIN region r ON r.id=t.region_id "
                               "WHERE t.job_id=? AND t.region_id=?", (job_id, rid)).fetchone()
                if r is None:
                    continue
                fresh = r["text"] != text
                if fresh:
                    changed += 1
                    pages.add(r["canvas_id"])
                # font_size=0: 새로 배치할 글 (다시 그릴 때 넘치면 더 짧은 번역을 받아도 되는 것은 이것뿐)
                db.execute("UPDATE translation SET text=?, memo=?, flags=?, bible_version=?, "
                           "font_size=CASE WHEN ? THEN 0 ELSE font_size END, redo=CASE WHEN ? THEN '' ELSE redo END, "
                           "retried=CASE WHEN ? THEN retried ELSE 0 END WHERE job_id=? AND region_id=?",
                           (text, memo, json.dumps(flags), version, fresh, clear_redo, bool(FAILED_FLAGS & set(flags)),
                            job_id, rid))
            db.executemany("UPDATE job_canvas SET rendered_at=NULL, edit_v=edit_v+1 WHERE job_id=? AND canvas_id=?",
                           [(job_id, cid) for cid in pages])
            if pages:
                db.execute("UPDATE job SET exported_at=NULL, updated_at=? WHERE id=?", (time.time(), job_id))
        return changed

    def unrender(self, job_id: int, canvas_id: int) -> None:
        """다 그린 페이지 파일을 잃었을 때: 그 페이지를 다시 그리게 한다."""
        self._update("UPDATE job_canvas SET rendered_at=NULL, edit_v=edit_v+1 WHERE job_id=? AND canvas_id=?", (job_id, canvas_id))

    def dirty(self, job_id: int, canvas_id: int) -> None:
        """결과를 고쳤다: 그 페이지를 다시 그리고 다시 내보낸다."""
        with self._tx() as db:
            db.execute("UPDATE job_canvas SET rendered_at=NULL, edit_v=edit_v+1 WHERE job_id=? AND canvas_id=?", (job_id, canvas_id))
            db.execute("UPDATE job SET exported_at=NULL, updated_at=? WHERE id=?", (time.time(), job_id))

    def reopen(self, job_id: int) -> bool:
        """끝난 작업을 고쳤는데 지금 여기서 다시 할 수 없을 때(한도, 다른 실행기): 대기열로 돌린다."""
        return self._set(job_id, (DONE,), status=QUEUED)

    # ---------- 결과 고치기 (편집 1·2단계) ----------
    def translation(self, job_id: int, region_id: int) -> TranslationRec | None:
        r = self._one("SELECT t.*, r.tag FROM translation t JOIN region r ON r.id=t.region_id "
                      "WHERE t.job_id=? AND t.region_id=?", (job_id, region_id))
        return _translation(r) if r else None

    def update_line(self, job_id: int, region_id: int, **cols) -> None:
        """사람이 고친 대사: text, speaker, addressee, flags, edit, redo, font_size, treatment 가운데."""
        allowed = {"text", "speaker", "addressee", "flags", "edit", "redo", "font_size", "treatment"}
        if not cols or set(cols) - allowed:
            raise ValueError(f"bad columns {sorted(cols)}")
        vals = [json.dumps(v, ensure_ascii=False) if k in ("flags", "edit") else
                (json.dumps(v, ensure_ascii=False) if v else "") if k == "redo" else v for k, v in cols.items()]
        with self._tx() as db:
            db.execute(f"UPDATE translation SET {', '.join(f'{k}=?' for k in cols)} WHERE job_id=? AND region_id=?",
                       (*vals, job_id, region_id))
            # 그리는 중이면 그 결과(옛 번역·표시)로 덮지 않게 (save_render가 버린다)
            db.execute("UPDATE job_canvas SET edit_v=edit_v+1 WHERE job_id=? AND canvas_id="
                       "(SELECT canvas_id FROM region WHERE id=?)", (job_id, region_id))

    def needs_translation(self, job_id: int) -> dict[int, list[int]]:
        """번역한 페이지 가운데 번역이 없는 영역(사람이 그려 넣거나 합친 것)이나 다시 번역하기로 한 영역.
        반환: 캔버스 id → 영역 id들."""
        out: dict[int, list[int]] = {}
        for r in self._all(
            "SELECT r.id, r.canvas_id FROM region r JOIN job_canvas jc ON jc.canvas_id=r.canvas_id AND jc.job_id=? "
            "LEFT JOIN translation t ON t.region_id=r.id AND t.job_id=jc.job_id "
            "WHERE jc.translated_at IS NOT NULL AND r.removed=0 AND r.pending=0 "
            "AND (t.region_id IS NULL OR t.redo LIKE '%\"translate\"%') ORDER BY r.canvas_id, r.tag", (job_id,)):
            out.setdefault(r["canvas_id"], []).append(r["id"])
        return out

    def has_retry(self, job_id: int) -> bool:
        """한 번 더 보낼 실패한 대사가 있는가 (retry_failed)."""
        rows = self._all("SELECT t.flags FROM translation t JOIN region r ON r.id=t.region_id WHERE t.job_id=? "
                         "AND t.retried=0 AND t.redo='' AND r.removed=0 AND r.pending=0 AND t.flags!='[]'", (job_id,))
        return any(FAILED_FLAGS & (f := set(json.loads(r["flags"]))) and FLAG_REFUSED not in f for r in rows)

    def retry_failed(self, job_id: int) -> int:
        """번역에 실패한 대사(번역되지 않음, 설정집 반영 안 됨, 다시 번역 안 됨)를 한 번 더 번역하게 한다. 응답이
        빠지거나 형식이 깨진 것만: 내용 때문에 거절된 것은 다시 보내지 않는다 (제품 결정 "오류와 한도"). 실패마다
        한 번만: 다시 실패하면 표시를 두고 끝낸다. 번역문이 없는 대사는 이미지와 함께 새로 번역하고, 번역문이 있는
        대사는 그 번역문을 고쳐 받는다(redo_lines, 실패하면 그대로 둔다). 반환: 다시 보낼 대사 수."""
        with self._tx() as db:
            rows = db.execute(
                "SELECT t.region_id, t.flags FROM translation t JOIN region r ON r.id=t.region_id "
                "WHERE t.job_id=? AND t.retried=0 AND t.redo='' AND r.removed=0 AND r.pending=0", (job_id,)).fetchall()
            n = 0
            for r in rows:
                flags = set(json.loads(r["flags"]))
                if not FAILED_FLAGS & flags or FLAG_REFUSED in flags:  # 내용 때문에 거절된 것은 다시 보내지 않는다
                    continue
                if FLAG_UNTRANSLATED in flags:  # 번역문이 없다: 이미지와 함께 새로
                    redo = {"kind": "translate"}
                elif FLAG_REDO in flags:
                    redo = {"kind": "speaker", "was": ""}
                else:  # 옛 설정집으로 번역한 것: 실패하면 옛 번역문을 둔다
                    redo = {"kind": "bible"}
                db.execute("UPDATE translation SET redo=?, retried=1 WHERE job_id=? AND region_id=?",
                           (json.dumps(redo), job_id, r["region_id"]))
                n += 1
        return n

    def redo_lines(self, job_id: int) -> list[tuple[StaleLine, dict]]:
        """화자를 고쳐서, 또는 설정집 반영에 실패해서 다시 번역할 대사 (이미지 없이). 반환: (대사, 까닭)."""
        rows = self._all(
            "SELECT t.*, r.tag, r.canvas_id, c.idx, jc.story FROM translation t JOIN region r ON r.id=t.region_id "
            "JOIN canvas c ON c.id=r.canvas_id JOIN job_canvas jc ON jc.job_id=t.job_id AND jc.canvas_id=c.id "
            "WHERE t.job_id=? AND (t.redo LIKE '%\"speaker\"%' OR t.redo LIKE '%\"bible\"%') ORDER BY c.idx, r.tag",
            (job_id,))
        return [(StaleLine(r["region_id"], r["canvas_id"], r["idx"] + 1, r["bible_version"], r["story"], _result(r)),
                 json.loads(r["redo"])) for r in rows]

    def save_region_results(self, job_id: int, canvas_id: int, results: dict[int, RegionResult],
                            bible_version: int | None, before: dict[int, tuple] | None = None) -> None:
        """영역 몇 개만 번역한 결과 (사람이 그려 넣은 영역, 다시 번역). 사람이 고친 처리 방식·배치는 두고,
        사람이 정한 화자도 둔다. 그 페이지를 다시 그리게 한다."""
        with self._tx() as db:
            for rid, r in results.items():
                if self._touched(db, job_id, rid, before):  # 답을 기다리는 사이 사람이 고쳤다
                    continue
                old = db.execute("SELECT speaker, addressee, edit, retried FROM translation WHERE job_id=? AND region_id=?",
                                 (job_id, rid)).fetchone()
                edit = json.loads(old["edit"]) if old else {}
                speaker, addressee = ((old["speaker"], old["addressee"]) if old and edit.get("speaker")
                                      else (r.speaker, r.addressee))
                db.execute("DELETE FROM translation WHERE job_id=? AND region_id=?", (job_id, rid))
                db.execute(
                    "INSERT INTO translation(job_id, region_id, is_text, reading_order, kind, tone, speaker, "
                    "speaker_confidence, addressee, source_text, text, memo, flags, bible_version, refs, edit, retried) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (job_id, rid, int(r.is_text), r.reading_order, r.kind, r.tone, speaker, r.speaker_confidence,
                     addressee, r.source_text, r.translation, r.memo, json.dumps(r.flags), bible_version,
                     _refs(r), json.dumps({k: v for k, v in edit.items() if k != "text"}, ensure_ascii=False),
                     int(bool(old and old["retried"]) and bool(FAILED_FLAGS & set(r.flags)))))
            db.execute("UPDATE job_canvas SET rendered_at=NULL, edit_v=edit_v+1 WHERE job_id=? AND canvas_id=?", (job_id, canvas_id))
            db.execute("UPDATE job SET exported_at=NULL, updated_at=? WHERE id=?", (time.time(), job_id))

    def resolve_missing(self, job_id: int, canvas_id: int, texts: list[str]) -> int:
        """감지가 놓친 글자 안내 가운데, 사람이 그려 넣은 영역과 같은 글을 지운다. 반환: 지운 수."""
        from difflib import SequenceMatcher

        def norm(t: str) -> str:
            return "".join(t.split())

        gone = []
        for m in self._all("SELECT id, source_text FROM missing_region WHERE job_id=? AND canvas_id=?",
                           (job_id, canvas_id)):
            a = norm(m["source_text"])
            if a and any((b := norm(t)) and (a in b or b in a or SequenceMatcher(None, a, b).ratio() >= 0.6)
                         for t in texts):
                gone.append(m["id"])
        self.dismiss_missing(job_id, gone)
        return len(gone)

    def dismiss_missing(self, job_id: int, ids: list[int]) -> None:
        with self._tx() as db:
            db.executemany("DELETE FROM missing_region WHERE job_id=? AND id=?", [(job_id, i) for i in ids])

    def save_translation(self, job_id: int, canvas_id: int, results: dict[int, RegionResult],
                         missing: list[MissingRegion], bible_version: int | None) -> None:
        """results: 영역 행 id → 결과."""
        with self._tx() as db:
            db.execute("DELETE FROM translation WHERE job_id=? AND region_id IN "
                       "(SELECT id FROM region WHERE canvas_id=?)", (job_id, canvas_id))
            db.execute("DELETE FROM missing_region WHERE job_id=? AND canvas_id=?", (job_id, canvas_id))
            for rid, r in results.items():
                db.execute(
                    "INSERT INTO translation(job_id, region_id, is_text, reading_order, kind, tone, speaker, "
                    "speaker_confidence, addressee, source_text, text, memo, flags, bible_version, refs) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (job_id, rid, int(r.is_text), r.reading_order, r.kind, r.tone, r.speaker, r.speaker_confidence,
                     r.addressee, r.source_text, r.translation, r.memo, json.dumps(r.flags), bible_version,
                     _refs(r)))
            for m in missing:
                db.execute("INSERT INTO missing_region(job_id, canvas_id, location_hint, kind, source_text, "
                           "translation) VALUES (?,?,?,?,?,?)",
                           (job_id, canvas_id, m.location_hint, m.kind, m.source_text, m.translation))
            db.execute("UPDATE job_canvas SET translated_at=? WHERE job_id=? AND canvas_id=?",
                       (time.time(), job_id, canvas_id))

    def save_unit(self, job_id: int, canvas_id: int, results: dict[int, RegionResult], missing: list[MissingRegion],
                  bible_version: int | None, done: bool) -> None:
        """웹툰 스트립의 창 하나를 번역한 결과. done이면 스트립 전체를 번역한 것으로 친다."""
        with self._tx() as db:
            for rid, r in results.items():
                db.execute("DELETE FROM translation WHERE job_id=? AND region_id=?", (job_id, rid))
                db.execute(
                    "INSERT INTO translation(job_id, region_id, is_text, reading_order, kind, tone, speaker, "
                    "speaker_confidence, addressee, source_text, text, memo, flags, bible_version, refs) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (job_id, rid, int(r.is_text), r.reading_order, r.kind, r.tone, r.speaker, r.speaker_confidence,
                     r.addressee, r.source_text, r.translation, r.memo, json.dumps(r.flags), bible_version, _refs(r)))
            for m in missing:
                db.execute("INSERT INTO missing_region(job_id, canvas_id, location_hint, kind, source_text, "
                           "translation) VALUES (?,?,?,?,?,?)",
                           (job_id, canvas_id, m.location_hint, m.kind, m.source_text, m.translation))
            if done:
                db.execute("UPDATE job_canvas SET translated_at=? WHERE job_id=? AND canvas_id=?",
                           (time.time(), job_id, canvas_id))

    def lines_above(self, job_id: int, canvas_id: int, y: float, n: int = 8) -> list[str]:
        """웹툰 스트립에서 이 높이보다 위에 있는 마지막 대사 n개 (흐름용)."""
        rows = self._all("SELECT r.box, t.speaker, t.source_text, t.text, t.reading_order FROM translation t "
                         "JOIN region r ON r.id=t.region_id WHERE t.job_id=? AND r.canvas_id=? AND t.is_text=1 "
                         "AND t.text!=''", (job_id, canvas_id))
        above = sorted((json.loads(r["box"])[1], r["reading_order"], r) for r in rows
                       if (json.loads(r["box"])[1] + json.loads(r["box"])[3]) / 2 < y)
        return [f"{r['speaker'] or '?'}: {r['source_text']} → {r['text']}" for _, _, r in above[-n:]]

    def translations(self, job_id: int, canvas_id: int) -> dict[int, TranslationRec]:
        rows = self._all("SELECT t.*, r.tag FROM translation t JOIN region r ON r.id=t.region_id "
                         "WHERE t.job_id=? AND r.canvas_id=?", (job_id, canvas_id))
        return {r["region_id"]: _translation(r) for r in rows}

    def previous_lines(self, job_id: int, before_idx: int, story: str | None = None) -> list[str]:
        """앞 페이지 가운데 번역문이 있는 마지막 페이지의 대사 (흐름용). 글자 없는 페이지는 건너뛴다.
        story를 주면 같은 이야기 안에서만 (옴니버스에서 앞 편의 대사가 흐름으로 들어가지 않게)."""
        rows = self._all(
            "SELECT c.idx, t.speaker, t.source_text, t.text FROM translation t "
            "JOIN region r ON r.id=t.region_id JOIN canvas c ON c.id=r.canvas_id "
            "JOIN job_canvas jc ON jc.job_id=t.job_id AND jc.canvas_id=c.id "
            "WHERE t.job_id=? AND c.idx<? AND t.is_text=1 AND t.text!='' AND (? IS NULL OR jc.story=?) "
            "ORDER BY c.idx DESC, t.reading_order",
            (job_id, before_idx, story, story))
        if not rows:
            return []
        last = rows[0]["idx"]
        return [f"{r['speaker'] or '?'}: {r['source_text']} → {r['text']}" for r in rows if r["idx"] == last]

    def edit_version(self, job_id: int, canvas_id: int) -> int:
        """그 페이지를 다시 그리게 한 횟수. 그리기 전에 읽어 save_render에 넘긴다."""
        return self._one("SELECT edit_v FROM job_canvas WHERE job_id=? AND canvas_id=?", (job_id, canvas_id))["edit_v"]

    def save_render(self, job_id: int, canvas_id: int, staged: list[str], patch: Patch | None,
                    updates: dict[int, dict], clean_key: str | None = None, edit_v: int | None = None) -> bool:
        """updates: 영역 행 id → {treatment, text, flags, clean_method, ink, stroke, font_size, text_bbox}.
        clean_key: 지운 자리 조각을 만든 입력 (다음에 같으면 지우기를 다시 하지 않는다).
        edit_v: 그리기 전에 읽은 edit_version. 그사이 사람이 고쳤으면 아무것도 쓰지 않고 False (옛 번역으로 덮지 않게:
        그 페이지는 그리지 않은 채로 남아 다음 단계에서 다시 그린다)."""
        with self._tx() as db:
            if edit_v is not None and db.execute("SELECT edit_v FROM job_canvas WHERE job_id=? AND canvas_id=?",
                                                 (job_id, canvas_id)).fetchone()["edit_v"] != edit_v:
                return False
            for rid, u in updates.items():
                db.execute(
                    "UPDATE translation SET treatment=?, text=?, flags=?, clean_method=?, ink=?, stroke=?, "
                    "font_size=?, text_bbox=? WHERE job_id=? AND region_id=?",
                    (u["treatment"], u["text"], json.dumps(u["flags"]), u["clean_method"], _j(u["ink"]),
                     _j(u["stroke"]), u["font_size"], _j(u["text_bbox"]), job_id, rid))
            db.execute(
                "UPDATE job_canvas SET rendered_at=?, staged=?, patch_file=?, patch_x=?, patch_y=?, clean_key=?, "
                "rendered_v=rendered_v+1 WHERE job_id=? AND canvas_id=?",
                (time.time(), json.dumps(staged), *((patch.file, patch.x, patch.y) if patch else (None, None, None)),
                 clean_key, job_id, canvas_id))
        return True

    def edits(self, job_id: int) -> int:
        """이 작업의 페이지를 고친 횟수의 합 (edit_v). 내보내기 전에 읽어 mark_exported에 넘긴다."""
        return self._one("SELECT COALESCE(SUM(edit_v), 0) n FROM job_canvas WHERE job_id=?", (job_id,))["n"]

    def mark_exported(self, job_id: int, edits: int | None = None) -> bool:
        """edits: 내보내기 전에 읽은 edits(). 내보내는 사이 사람이 고쳤으면 '내보냄'으로 두지 않는다 (False):
        고친 것은 다시 그린 뒤 또 내보낸다."""
        return self._update(
            "UPDATE job SET exported_at=?, prev_output=NULL, updated_at=? WHERE id=? AND (? IS NULL OR "
            "(SELECT COALESCE(SUM(edit_v), 0) FROM job_canvas WHERE job_id=?)=?)",
            (time.time(), time.time(), job_id, edits, job_id, edits))

    # ---------- 내보내기 설정 (작품마다 기억) ----------
    def work_export(self, work_id: int) -> ExportOptions:
        r = self._one("SELECT export FROM work WHERE id=?", (work_id,))
        return _export_options(json.loads(r["export"]) if r else None)

    def shown_export(self, job: Job) -> ExportOptions:
        """내보내기 시트가 보일 설정: 작품의 설정 (작품 전체에 같게 쓴다, 12-11 결정).
        작품에 아직 저장한 설정이 없으면('{}': 시트에서 한 번도 저장하지 않은 작품) 그 작업이 쓰던 것. 읽을 수 없어도 그렇다."""
        r = self._one("SELECT export FROM work WHERE id=?", (job.work_id,))
        try:
            return ExportOptions.parse(json.loads(r["export"])) if r and json.loads(r["export"]) else job.spec.export
        except ValueError:
            return job.spec.export

    def set_export(self, job_id: int, opts: ExportOptions, output: Path) -> None:
        """작업의 내보내기 설정과 출력 위치를 바꾸고 작품의 설정으로도 기억한다. 다시 내보낸다.
        인코딩(포맷·품질)이 바뀌면 다 그린 페이지를 다시 그린다. 아니면 지난 출력에서 꺼내 쓴다."""
        job = self.job(job_id)
        spec = JobSpec(**{**job.spec.__dict__, "export": opts})
        old = job.spec.export
        with self._tx() as db:
            db.execute("UPDATE work SET export=? WHERE id=?", (json.dumps(opts.to_dict()), job.work_id))
            if old == opts and Path(output) == job.output and job.output.exists():
                return  # 바뀐 것이 없다. 결과를 지웠으면 같은 설정이어도 다시 내보낸다 (「이 설정으로 내보내기」가 헛돌지 않게)
            prev = job.prev_output or (job.output if job.output.exists() else None)
            if old.encoding != opts.encoding or (prev is not None and prev.suffix.lower() == ".pdf"):
                db.execute("UPDATE job_canvas SET rendered_at=NULL, edit_v=edit_v+1 WHERE job_id=?", (job_id,))
                prev = None
            db.execute("UPDATE job SET spec=?, output_path=?, prev_output=?, exported_at=NULL, updated_at=? "
                       "WHERE id=?", (spec.to_json(), str(output), str(prev) if prev else None, time.time(), job_id))

    def record_calls(self, job_id: int, stage: str, canvas_id: int | None, calls: list[Completion]) -> None:
        if not calls:
            return
        with self._tx() as db:
            db.executemany(
                "INSERT INTO call(job_id, stage, canvas_id, model, wall_s, cost_usd, created_at) VALUES (?,?,?,?,?,?,?)",
                [(job_id, stage, canvas_id, c.model, c.wall_s, c.cost_usd, time.time()) for c in calls])

    # ---------- 보기 ----------
    def usage(self, job_id: int) -> dict:
        r = self._one("SELECT COUNT(*) n, COALESCE(SUM(wall_s), 0) s, COALESCE(SUM(cost_usd), 0) c "
                      "FROM call WHERE job_id=?", (job_id,))
        return {"calls": r["n"], "wall_s": round(r["s"], 1), "cost_usd_equivalent": round(r["c"], 4)}

    def progress(self, job_id: int) -> dict:
        """페이지 수. pilot_*: 시험 번역할 페이지 가운데."""
        r = self._one(
            "SELECT COUNT(*) total, SUM(c.detected_at IS NOT NULL) detected, SUM(jc.translated_at IS NOT NULL) "
            "translated, SUM(jc.rendered_at IS NOT NULL) rendered, SUM(jc.pilot) pilot, "
            "SUM(jc.pilot AND jc.rendered_at IS NOT NULL) pilot_rendered FROM job_canvas jc "
            "JOIN canvas c ON c.id=jc.canvas_id WHERE jc.job_id=?", (job_id,))
        return {k: r[k] or 0 for k in ("total", "detected", "translated", "rendered", "pilot", "pilot_rendered")}

    def review_flags(self, job_id: int) -> dict[int, list[str]]:
        """캔버스 id → 그 페이지의 검토 필요 표시들 (위치 확인 필요 포함). 결과 화면의 페이지 목록용."""
        out: dict[int, list[str]] = {}
        for r in self._all("SELECT g.canvas_id, t.flags FROM translation t JOIN region g ON g.id=t.region_id "
                           "WHERE t.job_id=?", (job_id,)):
            out.setdefault(r["canvas_id"], []).extend(json.loads(r["flags"]))
        for r in self._all("SELECT canvas_id FROM missing_region WHERE job_id=?", (job_id,)):
            out.setdefault(r["canvas_id"], []).append("locate")
        return out

    def missing_regions(self, job_id: int, canvas_id: int) -> list[dict]:
        return [dict(r) for r in self._all(
            "SELECT id, location_hint, kind, source_text, translation FROM missing_region WHERE job_id=? AND canvas_id=? "
            "ORDER BY id", (job_id, canvas_id))]

    def report(self, job_id: int) -> dict:
        """번역 기록 요약 (검토용 JSON). 화면이 생기기 전까지 명령줄이 출력 옆에 쓴다."""
        job = self.job(job_id)
        regions = []
        for r in self._all(
            "SELECT c.rel_path page, g.tag, g.box, g.ocr_text, t.* FROM translation t "
            "JOIN region g ON g.id=t.region_id JOIN canvas c ON c.id=g.canvas_id "
            "WHERE t.job_id=? ORDER BY c.idx, g.tag", (job_id,)):
            regions.append({
                "page": r["page"], "id": r["tag"], "box": json.loads(r["box"]), "ocr_text": r["ocr_text"],
                "treatment": r["treatment"], "source_text": r["source_text"], "translation": r["text"],
                "kind": r["kind"], "tone": r["tone"], "speaker": r["speaker"], "addressee": r["addressee"],
                "memo": r["memo"], "clean_method": r["clean_method"], "font_size": r["font_size"],
                "flags": json.loads(r["flags"]),
            })
        missing = [
            {"page": r["page"], "location_hint": r["location_hint"], "kind": r["kind"], "source_text": r["source_text"],
             "translation": r["translation"], "flags": ["locate"]}
            for r in self._all("SELECT c.rel_path page, m.* FROM missing_region m JOIN canvas c ON c.id=m.canvas_id "
                               "WHERE m.job_id=? ORDER BY c.idx, m.id", (job_id,))
        ]
        return {"output": str(job.output), "status": job.status, "bible": self.bible(job), "regions": regions,
                "missing_regions": missing, "usage": self.usage(job_id)}


_JOB_SELECT = "SELECT j.*, b.work_id FROM job j JOIN bundle b ON b.id=j.bundle_id"


def _statements(script: str) -> list[str]:
    """주석(--)을 떼고 ;로 나눈다."""
    body = "\n".join(line.split("--", 1)[0] for line in script.splitlines())
    return [x.strip() for x in body.split(";") if x.strip()]


def _qs(items) -> str:
    return ",".join("?" * len(items))


def _bundle(r: sqlite3.Row) -> BundleRec:
    return BundleRec(r["id"], r["work_id"], Path(r["source_path"]), r["kind"], r["format"], r["volume"],
                     r["source_lang"])


def _refs(r: RegionResult) -> str:
    """대사가 기댄 설정집 항목(인물, 용어)과 일본어 문절."""
    refs = {"mentions": r.mentions, "terms": r.terms}
    if r.segments:
        refs["segments"] = r.segments
    return json.dumps(refs, ensure_ascii=False)


def _result(r: sqlite3.Row) -> RegionResult:
    refs = json.loads(r["refs"] or "{}")
    return RegionResult(r["tag"], bool(r["is_text"]), r["reading_order"], r["kind"], r["tone"], r["speaker"],
                        r["speaker_confidence"], r["addressee"], r["source_text"], r["text"], r["memo"],
                        json.loads(r["flags"]), refs.get("mentions", []), refs.get("terms", []),
                        refs.get("segments", []))


def _translation(r: sqlite3.Row) -> TranslationRec:
    return TranslationRec(r["region_id"], _result(r), r["treatment"], r["clean_method"], _tuple(r["ink"]),
                          _tuple(r["stroke"]), r["font_size"], _tuple(r["text_bbox"]), json.loads(r["edit"] or "{}"),
                          json.loads(r["redo"]) if r["redo"] else {})


def _region(r: sqlite3.Row) -> RegionRec:
    return RegionRec(r["id"], r["canvas_id"], r["tag"], _tuple(r["box"]), r["kind_hint"], r["score"],
                     _tuple(r["bubble_box"]), r["ocr_text"], r["glyph_file"],
                     (r["glyph_x"], r["glyph_y"]) if r["glyph_file"] else None, r["origin"], bool(r["pending"]))


def _canvas(r: sqlite3.Row) -> CanvasRec:
    size = (r["width"], r["height"]) if r["width"] is not None else None
    parts = tuple((PurePosixPath(p), w, h) for p, w, h in json.loads(r["parts"])) if r["parts"] else None
    return CanvasRec(r["id"], r["bundle_id"], r["idx"], PurePosixPath(r["rel_path"]), r["sha256"], size,
                     r["detected_at"] is not None, parts)


def _job(r: sqlite3.Row) -> Job:
    return Job(r["id"], r["bundle_id"], r["work_id"], JobSpec.from_json(r["spec"]), r["status"], r["pause_reason"],
               r["resume_at"], r["error"], r["bible_version"], Path(r["output_path"]), r["exported_at"] is not None,
               r["created_at"], r["pilot"], Path(r["prev_output"]) if r["prev_output"] else None, bool(r["hidden"]),
               bool(r["finished"]))


if os.name == "nt":
    import msvcrt

    def _lock(f) -> None:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)

    def _unlock(f) -> None:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _lock(f) -> None:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(f) -> None:
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)
