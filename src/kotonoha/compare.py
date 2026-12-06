"""조합 비교 (product-decisions "AI 연결"): 샘플 2~3쪽을 최대 4개 모델 조합으로 번역해 나란히 본다.

    cmp = Comparison(root, source, combos, target="ko", source_lang="ja", format="paged")
    cmp.run(runner)            # 조합마다 임시 저장소에서 작품 분석 → 번역 → 지우기·식자 (서재와 설정집에 섞이지 않게)
    cmp.to_dict()              # 조합마다 결과 이미지, 호출 수, 걸린 시간, 사용량, 묶음 전체 예상치

숨기는 것:
- 샘플 고르기: 페이지 만화는 고르게 퍼진 후보 몇 쪽에서 글자가 가장 많은 쪽, 웹툰은 첫 화의 앞 조각들
- 샘플은 앱 데이터 폴더(compare/)에 복사해 쓰고, 다음 비교나 취소 때 지운다. 원본은 건드리지 않는다
- 묶음 전체 예상치: 샘플의 작품 분석 사용량 + 쪽당 번역 사용량 × 쪽 수. 대략이다
  (작품 분석은 이미지 수가 늘어도 거의 그대로였다: 3장 $0.172, 12장 $0.199. 대부분이 출력이라서. M7 결과 참고)
"""

from __future__ import annotations

import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .ai import ModelChoice
from .i18n import lang, tr
from .importing import read_bundle, strips
from .library import DONE, JobSpec, Library

SAMPLE_PAGES = 3
CANDIDATES = 6  # 페이지 만화: 이만큼 후보를 감지해서 글자가 많은 쪽을 고른다
MAX_COMBOS = 4


@dataclass
class ComboResult:
    analysis: ModelChoice
    translation: ModelChoice
    state: str = "waiting"  # waiting | running | done | failed
    error: str = ""
    calls: int = 0
    wall_s: float = 0.0
    cost_usd: float = 0.0
    analysis_cost: float = 0.0
    analysis_wall: float = 0.0
    pages: list[str] = field(default_factory=list)  # 내보낸 샘플 (출력 폴더 안 상대 경로)
    lines: list[dict] = field(default_factory=list)  # 쪽마다 대사 (원문, 번역문, 화자)


class Comparison:
    def __init__(self, root: Path, source: Path, combos: list[tuple[ModelChoice, ModelChoice]], target: str = "ko",
                 source_lang: str = "ja", format: str = "paged", display: str = "ko"):
        if not 1 <= len(combos) <= MAX_COMBOS:
            raise ValueError(tr("1~{n}개 조합을 고르세요", "Choose 1 to {n} profiles", "組み合わせを1〜{n}個選んでください", n=MAX_COMBOS))
        self.root, self.source = Path(root), Path(source)
        self.target, self.source_lang, self.format, self.display = target, source_lang, format, display
        self.results = [ComboResult(a, t) for a, t in combos]
        self.state = "preparing"  # preparing | running | done | failed | cancelled
        self.error = ""
        self.sample: list[PurePosixPath] = []
        self.total_pages = 0
        self.started = time.time()
        self._cancel = threading.Event()

    @property
    def sample_dir(self) -> Path:
        return self.root / "sample"

    def cancel(self) -> None:
        self._cancel.set()
        if self.state in ("preparing", "running"):
            self.state = "cancelled"

    # ---------- 샘플 ----------
    def prepare(self, vision) -> None:
        """샘플 쪽을 골라 sample/에 복사한다. 웹툰은 한 폴더에 넣어 스트립 하나가 되게."""
        b = read_bundle(self.source)
        if self.format == "webtoon":
            groups = strips(b)
            self.total_pages = len(b.names)
            chosen = [p for p, _, _ in groups[0][:SAMPLE_PAGES]] if groups else []
        else:
            self.total_pages = len(b.names)
            n = len(b.names)
            cands = sorted({round(i * (n - 1) / max(1, CANDIDATES - 1)) for i in range(min(n, CANDIDATES))})
            if n <= SAMPLE_PAGES:
                chosen = list(b.names)
            else:
                import io

                import numpy as np
                from PIL import Image

                counts = []
                for i in cands:
                    if self._cancel.is_set():
                        return
                    img = np.array(Image.open(io.BytesIO(b.read(b.names[i]))).convert("RGB"))
                    counts.append((len(vision.find_text(img)), i))
                best = sorted(i for _, i in sorted(counts, key=lambda x: (-x[0], x[1]))[:SAMPLE_PAGES])
                chosen = [b.names[i] for i in best]
        if not chosen:
            raise ValueError(tr("샘플로 쓸 이미지가 없습니다", "No images to use as samples", "サンプルにする画像がありません"))
        shutil.rmtree(self.sample_dir, ignore_errors=True)
        for rel in chosen:
            name = f"{len(self.sample) + 1:02d}_{rel.name}"  # 순서를 지키고, 다른 화의 같은 이름이 겹치지 않게
            dest = self.sample_dir / ("ep" if self.format == "webtoon" else "") / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b.read(rel))
            self.sample.append(PurePosixPath(dest.relative_to(self.sample_dir).as_posix()))

    # ---------- 실행 ----------
    def run(self, runner_factory) -> None:
        """runner_factory(lib) → 이 임시 저장소를 처리할 작업 실행기 (모델·제공자는 앱의 것을 같이 쓴다)."""
        from .jobs import enqueue

        self.state = "running"
        for k, res in enumerate(self.results):
            if self._cancel.is_set():
                return
            res.state = "running"
            lib = Library(self.root / f"c{k}" / "lib")
            try:
                spec = JobSpec(self.target, self.display, res.analysis, res.translation, 0)
                job, _ = enqueue(lib, self.sample_dir, spec, out=self.root / f"c{k}" / "out",
                                 source_lang=self.source_lang, format=self.format)
                outcome = runner_factory(lib).run(until_idle=True, wait_for_limit=False)
                j = lib.job(job.id)
                self._collect(lib, j, res)
                if j.status != DONE:
                    res.state, res.error = "failed", j.error or j.pause_reason or outcome
                else:
                    res.state = "done"
            except Exception as e:  # noqa: BLE001 — 한 조합의 실패가 다른 조합을 막지 않게
                res.state, res.error = "failed", f"{type(e).__name__}: {e}"
            finally:
                lib.close()
        if not self._cancel.is_set():
            self.state = "done" if any(r.state == "done" for r in self.results) else "failed"

    def _collect(self, lib: Library, job, res: ComboResult) -> None:
        rows = lib._all("SELECT stage, wall_s, cost_usd FROM call WHERE job_id=?", (job.id,))
        res.calls = len(rows)
        res.wall_s = round(sum(r["wall_s"] for r in rows), 1)
        res.cost_usd = round(sum(r["cost_usd"] or 0 for r in rows), 4)
        res.analysis_cost = round(sum(r["cost_usd"] or 0 for r in rows if r["stage"] == "analyze"), 4)
        res.analysis_wall = round(sum(r["wall_s"] for r in rows if r["stage"] == "analyze"), 1)
        res.pages = [str(p) for p in self.sample]
        rep = lib.report(job.id)
        res.lines = [{"page": r["page"], "source": r["source_text"], "translation": r["translation"],
                      "speaker": r["speaker"], "flags": r["flags"]}
                     for r in rep["regions"] if r["treatment"] not in ("ignore", "")]

    # ---------- 보기 ----------
    def estimate(self, res: ComboResult) -> dict | None:
        """묶음 전체 예상치 (대략): 작품 분석 한 번 + 쪽당 번역 사용량 × 쪽 수.
        작품 분석은 이미지 수에 비례해 늘리지 않는다 (실측에서 거의 그대로였다)."""
        n = max(1, len(self.sample))
        if res.state != "done":
            return None
        per_cost = (res.cost_usd - res.analysis_cost) / n
        per_wall = (res.wall_s - res.analysis_wall) / n
        return {"cost_usd": round(res.analysis_cost + per_cost * self.total_pages, 2),
                "wall_s": round(res.analysis_wall + per_wall * self.total_pages),
                "calls": round(1 + (res.calls - 1) / n * self.total_pages) if res.calls else 0}

    def to_dict(self) -> dict:
        done = [r for r in self.results if r.state == "done" and r.cost_usd > 0]
        cheapest = min((r.cost_usd for r in done), default=0)
        return {
            "state": self.state, "error": self.error, "source": str(self.source), "format": self.format,
            "target": self.target, "total_pages": self.total_pages, "sample": [str(p) for p in self.sample],
            "combos": [{
                "analysis": f"{r.analysis.model}:{r.analysis.effort}",
                "translation": f"{r.translation.model}:{r.translation.effort}",
                "state": r.state, "error": r.error, "calls": r.calls, "wall_s": r.wall_s, "cost_usd": r.cost_usd,
                "relative": round(r.cost_usd / cheapest, 1) if cheapest and r in done else None,
                "estimate": self.estimate(r), "pages": r.pages, "lines": r.lines,
            } for r in self.results],
        }

    def output_file(self, k: int, page: int) -> Path | None:
        """조합 k가 그린 샘플 page (내보낸 출력에서). 바뀌지 않은 쪽은 샘플 원본."""
        if not (0 <= k < len(self.results) and 0 <= page < len(self.sample)):
            return None
        rel = self.sample[page]
        out = self.root / f"c{k}" / "out" / Path(*rel.parts)
        return out if out.exists() else None

    def sample_file(self, page: int) -> Path | None:
        if not 0 <= page < len(self.sample):
            return None
        return self.sample_dir / Path(*self.sample[page].parts)

    def cleanup(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)


class CompareService:
    """앱에서 한 번에 비교 하나. 앱의 작업 실행기가 쥔 제공자와 모델(감지·글꼴·LaMa)을 같이 쓴다."""

    def __init__(self, root: Path, runner, on_change=lambda data: None):
        self.root, self.runner, self.on_change = Path(root), runner, on_change
        self.current: Comparison | None = None
        self.progress: dict = {}
        self._inner = None  # 지금 조합을 처리하는 작업 실행기 (취소할 때 멈춘다)

    def start(self, source: Path, combos: list[tuple[ModelChoice, ModelChoice]], target: str, source_lang: str,
              format: str) -> Comparison:
        if self.current and self.current.state in ("preparing", "running"):
            raise RuntimeError(tr("비교가 이미 진행 중입니다", "A comparison is already running", "比較はすでに実行中です"))
        if self.current:
            self.current.cleanup()
        cmp = Comparison(self.root / str(int(time.time())), source, combos, target, source_lang, format, lang())
        self.current, self.progress = cmp, {}

        def factory(lib: Library):
            from .jobs import Runner

            r = Runner(lib, self.runner.provider, vision=self.runner._vision, fonts=self.runner._fonts_book,
                       inpaint=self.runner.inpaint,
                       segment=self.runner.segment)
            r.events.subscribe(self._event)
            self._inner = r
            return r

        def run() -> None:
            try:
                cmp.prepare(self.runner._vision(source_lang))
                self.on_change({"state": cmp.state})
                if cmp.state != "cancelled":
                    cmp.run(factory)
            except Exception as e:  # noqa: BLE001 — 화면에 보이고 다시 시도하게
                cmp.state, cmp.error = "failed", f"{type(e).__name__}: {e}"
            self.on_change({"state": cmp.state})

        threading.Thread(target=run, name="kotonoha-compare", daemon=True).start()
        return cmp

    def _event(self, ev) -> None:
        if ev.kind == "progress":
            self.progress = {"stage": ev.stage, "index": ev.index, "total": ev.total}
            self.on_change({"stage": ev.stage})
        elif ev.kind == "status":
            self.on_change({"status": ev.status})

    def cancel(self) -> None:
        if self.current:
            self.current.cancel()
            if self._inner is not None:
                self._inner.stop()
            self.on_change({"state": "cancelled"})

    def to_dict(self) -> dict | None:
        if self.current is None:
            return None
        return {**self.current.to_dict(), "progress": self.progress}
