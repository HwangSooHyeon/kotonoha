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

from .ai import MissingRegion, ModelChoice, RegionResult
from .ai.provider import Completion
from .importing import read_bundle
from .vision import Box, DetectedRegion, GlyphMask

SCHEMA_VERSION = 1

# 번역 작업 상태
QUEUED = "queued"  # 대기열에서 차례를 기다림
RUNNING = "running"
WAITING = "waiting"  # 사용 한도·일시적 오류로 멈춤. resume_at에 자동 재개
PAUSED = "paused"  # 사람이 다시 시작해야 함 (pause_reason: user | limit | auth)
DONE = "done"
FAILED = "failed"  # 다시 시작할 수 있다
CANCELLED = "cancelled"
UNFINISHED = (QUEUED, RUNNING, WAITING, PAUSED, FAILED)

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


class RunnerBusy(Exception):
    """다른 실행기(앱이나 다른 명령줄)가 이 저장소의 대기열을 처리하고 있다."""


@dataclass(frozen=True)
class JobSpec:
    target: str = "ko"
    display: str = "ko"
    analysis: ModelChoice = field(default_factory=lambda: ModelChoice("opus", "high"))
    translation: ModelChoice = field(default_factory=lambda: ModelChoice("sonnet", "medium"))

    def to_json(self) -> str:
        return json.dumps({
            "target": self.target, "display": self.display,
            "analysis": f"{self.analysis.model}:{self.analysis.effort}",
            "translation": f"{self.translation.model}:{self.translation.effort}",
        })

    @classmethod
    def from_json(cls, s: str) -> JobSpec:
        d = json.loads(s)
        return cls(d["target"], d["display"], ModelChoice.parse(d["analysis"]), ModelChoice.parse(d["translation"]))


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
class CanvasRec:
    id: int
    bundle_id: int
    idx: int
    rel_path: PurePosixPath
    sha256: str | None
    size: tuple[int, int] | None  # (w, h)
    detected: bool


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
            if v == 0:
                with self._tx() as db:  # executescript는 트랜잭션을 먼저 끝내 버려서 한 문장씩
                    for stmt in _SCHEMA.split(";"):
                        if stmt.strip():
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
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f".{key}.{os.getpid()}.{threading.get_ident()}.part")
            tmp.write_bytes(data)
            os.replace(tmp, path)
        return key

    def read_file(self, key: str) -> bytes:
        return (self.files_dir / key[:2] / key).read_bytes()

    def staging_dir(self, job_id: int) -> Path:
        return self.root / "staging" / str(job_id)

    # ---------- 작품과 묶음 ----------
    def add_bundle(self, source: Path, work_title: str | None = None, volume: float | None = None,
                   source_lang: str = "ja", work_id: int | None = None) -> BundleRec:
        """같은 경로의 묶음이 이미 있으면 그것을 돌려준다. work_id를 주면 그 작품에, 아니면 work_title과
        같은 제목의 작품에(없으면 새로) 넣는다."""
        if existing := self.find_bundle(source):
            return existing
        src = Path(source).resolve()
        b = read_bundle(src)
        title = work_title or (src.name if b.kind == "folder" else src.stem)
        now = time.time()
        with self._tx() as db:
            if work_id is None:
                w = db.execute("SELECT id FROM work WHERE title=?", (title,)).fetchone() if work_title else None
                work_id = w["id"] if w else db.execute(
                    "INSERT INTO work(title, created_at) VALUES (?, ?)", (title, now)).lastrowid
            bid = db.execute(
                "INSERT INTO bundle(work_id, source_path, kind, volume, source_lang, created_at) VALUES (?,?,?,?,?,?)",
                (work_id, str(src), b.kind, volume, source_lang, now)).lastrowid
            db.executemany("INSERT INTO canvas(bundle_id, idx, rel_path) VALUES (?,?,?)",
                           [(bid, i, str(n)) for i, n in enumerate(b.names)])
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

    def works(self) -> list[Work]:
        """최근에 손댄 작품부터 (작업이 바뀐 때, 없으면 만든 때)."""
        rows = self._all(
            "SELECT w.*, MAX(COALESCE((SELECT MAX(j.updated_at) FROM job j WHERE j.bundle_id=b.id), b.created_at), "
            "w.created_at) AS touched FROM work w LEFT JOIN bundle b ON b.work_id=w.id GROUP BY w.id "
            "ORDER BY touched DESC, w.id DESC")
        return [Work(r["id"], r["title"], r["author"]) for r in rows]

    def canvas(self, canvas_id: int) -> CanvasRec:
        if (r := self._one("SELECT * FROM canvas WHERE id=?", (canvas_id,))) is None:
            raise KeyError(f"no canvas #{canvas_id}")
        return _canvas(r)

    def canvases(self, bundle_id: int) -> list[CanvasRec]:
        return [_canvas(r) for r in self._all("SELECT * FROM canvas WHERE bundle_id=? ORDER BY idx", (bundle_id,))]

    # ---------- 감지 (묶음 단위: 번역 언어가 달라도 같이 쓴다) ----------
    def save_detection(self, canvas_id: int, sha256: str, size: tuple[int, int], regions: list[DetectedRegion]):
        glyphs = []
        for r in regions:
            if r.glyph is None:
                glyphs.append(None)
                continue
            buf = io.BytesIO()
            Image.fromarray(r.glyph.mask.astype(np.uint8) * 255).convert("1").save(buf, "PNG", optimize=True)
            glyphs.append((self.put_file(buf.getvalue(), ".png"), r.glyph.x, r.glyph.y))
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
        return [
            RegionRec(r["id"], r["canvas_id"], r["tag"], _tuple(r["box"]), r["kind_hint"], r["score"],
                      _tuple(r["bubble_box"]), r["ocr_text"], r["glyph_file"],
                      (r["glyph_x"], r["glyph_y"]) if r["glyph_file"] else None)
            for r in self._all("SELECT * FROM region WHERE canvas_id=? ORDER BY tag", (canvas_id,))
        ]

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
        return self._one("SELECT 1 FROM job WHERE output_path=? AND status!=?", (str(path), CANCELLED)) is not None

    def next_job(self, now: float) -> tuple[str, Job] | None:
        """다음에 할 작업. 한도로 멈춘 작업이 있으면 그것이 먼저다(한도는 계정 전체라 다른 작업도 막힌다).

        반환: ("run", 작업) | ("wait", 작업: resume_at까지 기다림) | None (할 일 없음)
        같은 작품은 권수 순서, 작품끼리는 먼저 넣은 순서 (product-decisions "입력과 가져오기").
        """
        w = self._one(_JOB_SELECT + " WHERE j.status=? ORDER BY j.resume_at LIMIT 1", (WAITING,))
        if w:
            return ("run" if (w["resume_at"] or 0) <= now else "wait"), _job(w)
        q = self._one(
            _JOB_SELECT + " WHERE j.status=? ORDER BY "
            "(SELECT MIN(j2.id) FROM job j2 JOIN bundle b2 ON b2.id=j2.bundle_id "
            " WHERE b2.work_id=b.work_id AND j2.status=?), b.volume IS NULL, b.volume, b.id, j.id LIMIT 1",
            (QUEUED, QUEUED))
        return ("run", _job(q)) if q else None

    def _set(self, job_id: int, frm: tuple[str, ...], **fields) -> bool:
        fields["updated_at"] = time.time()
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

    def cancel(self, job_id: int) -> bool:
        running = self.job(job_id).status == RUNNING
        ok = self._set(job_id, (*UNFINISHED,), status=CANCELLED, resume_at=None)
        if ok and not running:  # 돌고 있으면 실행기가 멈추면서 치운다
            self.clear_staging(job_id)
        return ok

    def requeue(self, job_id: int) -> bool:
        """실행기가 멈출 때 돌던 작업을 대기열로 돌려놓는다."""
        return self._set(job_id, (RUNNING,), status=QUEUED)

    def wait(self, job_id: int, until: float, reason: str) -> bool:
        return self._set(job_id, (RUNNING,), status=WAITING, resume_at=until, pause_reason=reason)

    def fail(self, job_id: int, error: str) -> bool:
        return self._set(job_id, (RUNNING,), status=FAILED, error=error[:2000])

    def finish(self, job_id: int) -> bool:
        ok = self._set(job_id, (RUNNING,), status=DONE)
        if ok:
            self.clear_staging(job_id)
        return ok

    def clear_staging(self, job_id: int) -> None:
        shutil.rmtree(self.staging_dir(job_id), ignore_errors=True)

    def recover_interrupted(self) -> int:
        """실행기가 죽으면 "실행 중"이 남는다. 실행기 잠금을 잡은 쪽만 부른다."""
        with self._tx() as db:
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
            "SELECT c.*, jc.translated_at, jc.rendered_at, jc.staged, jc.patch_file, jc.patch_x, jc.patch_y "
            "FROM job_canvas jc JOIN canvas c ON c.id=jc.canvas_id WHERE jc.job_id=? ORDER BY c.idx", (job_id,))
        return [
            JobCanvas(_canvas(r), r["translated_at"] is not None, r["rendered_at"] is not None,
                      json.loads(r["staged"]), Patch(r["patch_file"], r["patch_x"], r["patch_y"]) if r["patch_file"] else None)
            for r in rows
        ]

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
        r = self._one("SELECT data FROM bible WHERE work_id=? AND target_lang=? AND version=?",
                      (job.work_id, job.spec.target, job.bible_version))
        return json.loads(r["data"]) if r else {}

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
                    "speaker_confidence, addressee, source_text, text, memo, flags, bible_version) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (job_id, rid, int(r.is_text), r.reading_order, r.kind, r.tone, r.speaker, r.speaker_confidence,
                     r.addressee, r.source_text, r.translation, r.memo, json.dumps(r.flags), bible_version))
            for m in missing:
                db.execute("INSERT INTO missing_region(job_id, canvas_id, location_hint, kind, source_text, "
                           "translation) VALUES (?,?,?,?,?,?)",
                           (job_id, canvas_id, m.location_hint, m.kind, m.source_text, m.translation))
            db.execute("UPDATE job_canvas SET translated_at=? WHERE job_id=? AND canvas_id=?",
                       (time.time(), job_id, canvas_id))

    def translations(self, job_id: int, canvas_id: int) -> dict[int, TranslationRec]:
        rows = self._all("SELECT t.*, r.tag FROM translation t JOIN region r ON r.id=t.region_id "
                         "WHERE t.job_id=? AND r.canvas_id=?", (job_id, canvas_id))
        out = {}
        for r in rows:
            res = RegionResult(r["tag"], bool(r["is_text"]), r["reading_order"], r["kind"], r["tone"], r["speaker"],
                               r["speaker_confidence"], r["addressee"], r["source_text"], r["text"], r["memo"],
                               json.loads(r["flags"]))
            out[r["region_id"]] = TranslationRec(r["region_id"], res, r["treatment"], r["clean_method"],
                                                 _tuple(r["ink"]), _tuple(r["stroke"]), r["font_size"],
                                                 _tuple(r["text_bbox"]))
        return out

    def previous_lines(self, job_id: int, before_idx: int) -> list[str]:
        """앞 페이지 가운데 번역문이 있는 마지막 페이지의 대사 (흐름용). 글자 없는 페이지는 건너뛴다."""
        rows = self._all(
            "SELECT c.idx, t.speaker, t.source_text, t.text FROM translation t "
            "JOIN region r ON r.id=t.region_id JOIN canvas c ON c.id=r.canvas_id "
            "WHERE t.job_id=? AND c.idx<? AND t.is_text=1 AND t.text!='' ORDER BY c.idx DESC, t.reading_order",
            (job_id, before_idx))
        if not rows:
            return []
        last = rows[0]["idx"]
        return [f"{r['speaker'] or '?'}: {r['source_text']} → {r['text']}" for r in rows if r["idx"] == last]

    def save_render(self, job_id: int, canvas_id: int, staged: list[str], patch: Patch | None,
                    updates: dict[int, dict]) -> None:
        """updates: 영역 행 id → {treatment, text, flags, clean_method, ink, stroke, font_size, text_bbox}."""
        with self._tx() as db:
            for rid, u in updates.items():
                db.execute(
                    "UPDATE translation SET treatment=?, text=?, flags=?, clean_method=?, ink=?, stroke=?, "
                    "font_size=?, text_bbox=? WHERE job_id=? AND region_id=?",
                    (u["treatment"], u["text"], json.dumps(u["flags"]), u["clean_method"], _j(u["ink"]),
                     _j(u["stroke"]), u["font_size"], _j(u["text_bbox"]), job_id, rid))
            db.execute(
                "UPDATE job_canvas SET rendered_at=?, staged=?, patch_file=?, patch_x=?, patch_y=? "
                "WHERE job_id=? AND canvas_id=?",
                (time.time(), json.dumps(staged), *((patch.file, patch.x, patch.y) if patch else (None, None, None)),
                 job_id, canvas_id))

    def mark_exported(self, job_id: int) -> None:
        self._update("UPDATE job SET exported_at=?, updated_at=? WHERE id=?", (time.time(), time.time(), job_id))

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
        r = self._one(
            "SELECT COUNT(*) total, SUM(c.detected_at IS NOT NULL) detected, SUM(jc.translated_at IS NOT NULL) "
            "translated, SUM(jc.rendered_at IS NOT NULL) rendered FROM job_canvas jc "
            "JOIN canvas c ON c.id=jc.canvas_id WHERE jc.job_id=?", (job_id,))
        return {k: r[k] or 0 for k in ("total", "detected", "translated", "rendered")}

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
            "SELECT location_hint, kind, source_text, translation FROM missing_region WHERE job_id=? AND canvas_id=? "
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


def _qs(items) -> str:
    return ",".join("?" * len(items))


def _bundle(r: sqlite3.Row) -> BundleRec:
    return BundleRec(r["id"], r["work_id"], Path(r["source_path"]), r["kind"], r["format"], r["volume"],
                     r["source_lang"])


def _canvas(r: sqlite3.Row) -> CanvasRec:
    size = (r["width"], r["height"]) if r["width"] is not None else None
    return CanvasRec(r["id"], r["bundle_id"], r["idx"], PurePosixPath(r["rel_path"]), r["sha256"], size,
                     r["detected_at"] is not None)


def _job(r: sqlite3.Row) -> Job:
    return Job(r["id"], r["bundle_id"], r["work_id"], JobSpec.from_json(r["spec"]), r["status"], r["pause_reason"],
               r["resume_at"], r["error"], r["bible_version"], Path(r["output_path"]), r["exported_at"] is not None,
               r["created_at"])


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
