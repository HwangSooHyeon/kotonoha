"""엔진의 로컬 HTTP 서버.

- 127.0.0.1에서만 연다.
- /api/* 는 실행마다 새로 만든 토큰을 요구한다. `X-Kotonoha-Token` 헤더, 또는 헤더를 못 붙이는 <img>와
  EventSource를 위해 `?token=`.
- 배포본에서는 빌드된 화면(ui/dist)을 / 에서 함께 내준다. 개발 중에는 Vite 개발 서버가 /api 를 이쪽으로 넘긴다.
- 진행 상황은 /api/events (SSE)로 밀어 준다: job(작업 실행기 알림), library(서재가 바뀜), runner(실행기 상태),
  drop(앱 창에 파일을 끌어다 놓음).
"""

from __future__ import annotations

import asyncio
import json
import platform
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import APP_NAME, __version__

HEARTBEAT = 15.0


class Hub:
    """화면으로 보낼 알림을 SSE 연결마다 나눠 준다. 어느 스레드에서든 publish할 수 있다."""

    def __init__(self) -> None:
        self._subs: set[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = set()
        self._lock = threading.Lock()

    def publish(self, kind: str, data: dict) -> None:
        with self._lock:
            subs = list(self._subs)
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(q.put_nowait, (kind, data))
            except RuntimeError:  # 연결이 닫히며 루프가 끝남
                pass

    @property
    def subscribers(self) -> int:
        with self._lock:
            return len(self._subs)

    def subscribe(self) -> tuple[asyncio.AbstractEventLoop, asyncio.Queue]:
        sub = (asyncio.get_running_loop(), asyncio.Queue())
        with self._lock:
            self._subs.add(sub)
        return sub

    def unsubscribe(self, sub) -> None:
        with self._lock:
            self._subs.discard(sub)

    async def stream(self, request: Request):
        sub = self.subscribe()
        try:
            yield "retry: 2000\n\n"
            while not await request.is_disconnected():
                try:
                    kind, data = await asyncio.wait_for(sub[1].get(), HEARTBEAT)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
        finally:
            self.unsubscribe(sub)


def reveal_in_file_manager(path: Path) -> None:
    if sys.platform == "darwin":
        subprocess.run(["open", "-R", str(path)], check=False)
    elif sys.platform == "win32":
        subprocess.run(["explorer", f"/select,{path}"], check=False)
    else:
        subprocess.run(["xdg-open", str(path.parent)], check=False)


@dataclass
class AppState:
    """서버가 쓰는 엔진 부품. 작업 실행기는 앱(desktop)이 띄워서 넘긴다. 테스트는 None으로."""

    lib: object  # Library
    hub: Hub = field(default_factory=Hub)
    runner: object | None = None  # BackgroundRunner
    pick: Callable[[str], list[str] | None] | None = None  # "files" | "folder" → 고른 경로들 (앱 창이 있을 때)
    reveal: Callable[[Path], None] = reveal_in_file_manager
    planned: set[str] = field(default_factory=set)  # 표지 미리보기를 허락한 경로 (가져오기 계획에 나온 것만)
    drops_seen: int = 0  # 창에서 받은 drop 이벤트 수 (자체 시험의 진단용)

    def poke(self) -> None:
        if self.runner is not None:
            self.runner.poke()


def create_app(token: str, ui_dir: Path | None = None, state: AppState | None = None) -> FastAPI:
    def require_token(x_kotonoha_token: str = Header(default=""), t: str = Query(default="", alias="token")) -> None:
        if token not in (x_kotonoha_token, t):
            raise HTTPException(status_code=401, detail="invalid token")

    app = FastAPI(title=APP_NAME, version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    auth = [Depends(require_token)]

    @app.get("/api/health", dependencies=auth)
    def health() -> dict:
        return {
            "name": APP_NAME,
            "version": __version__,
            "python": platform.python_version(),
            "platform": sys.platform,
            "frozen": bool(getattr(sys, "frozen", False)),
        }

    if state is not None:
        _library_routes(app, auth, state)

    if ui_dir is not None and (ui_dir / "index.html").exists():
        app.mount("/", StaticFiles(directory=ui_dir, html=True), name="ui")

    return app


def _library_routes(app: FastAPI, auth, st: AppState) -> None:
    from . import assets
    from .ai import PRESETS
    from .ai.claude_cli import find_claude
    from .importplan import commit_import, plan_import
    from .jobs import enqueue
    from .library import DONE, PAUSED, JobSpec, Library
    from .previews import Previews

    lib: Library = st.lib
    previews = Previews(lib)

    def spec_for(preset: str) -> JobSpec:
        if preset not in PRESETS:
            raise HTTPException(400, f"unknown preset {preset}")
        analysis, translation = PRESETS[preset]
        return JobSpec("ko", "ko", analysis, translation)  # 번역 언어 선택은 M6

    def jpeg(data: bytes | None) -> Response:
        if data is None:
            raise HTTPException(404, "not rendered")
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})

    def job_json(j) -> dict:
        p = lib.progress(j.id)
        b = lib.bundle(j.bundle_id)
        total = max(p["total"], 1)
        if p["detected"] < p["total"]:
            stage, frac = "detect", 0.1 * p["detected"] / total
        elif j.bible_version is None:
            stage, frac = "analyze", 0.1
        elif p["rendered"] < p["total"]:
            stage, frac = "translate", 0.15 + 0.8 * (p["translated"] + p["rendered"]) / (2 * total)
        elif not j.exported:
            stage, frac = "export", 0.95
        else:
            stage, frac = "done", 1.0
        return {
            "id": j.id, "bundle_id": j.bundle_id, "work_id": j.work_id, "work_title": lib.work(j.work_id).title,
            "bundle_name": b.source.name, "volume": b.volume, "status": j.status, "pause_reason": j.pause_reason,
            "resume_at": j.resume_at, "error": j.error, "target": j.spec.target, "output": str(j.output),
            "output_exists": j.output.exists(), "exported": j.exported, "progress": p, "stage": stage,
            "fraction": round(frac if j.status != DONE else 1.0, 3),
            "models": {"analysis": f"{j.spec.analysis.model}:{j.spec.analysis.effort}",
                       "translation": f"{j.spec.translation.model}:{j.spec.translation.effort}"},
            "usage": lib.usage(j.id),
        }

    def work_json(w, with_bundles: bool = True) -> dict:
        bundles = lib.bundles(w.id)
        cover = None
        if bundles and (cs := lib.canvases(bundles[0].id)):
            cover = cs[0].id
        out = {"id": w.id, "title": w.title, "author": w.author, "cover": cover, "bundle_count": len(bundles)}
        if with_bundles:
            items = []
            for b in bundles:
                j = lib.latest_job(b.id)
                cs = lib.canvases(b.id)
                items.append({"id": b.id, "name": b.source.name, "volume": b.volume, "source": str(b.source),
                              "source_exists": b.source.exists(), "pages": len(cs), "cover": cs[0].id if cs else None,
                              "job": job_json(j) if j else None})
            out["bundles"] = items
        return out

    # ---------- 상태 ----------
    @app.get("/api/status", dependencies=auth)
    def status() -> dict:
        missing = assets.missing(assets.FOR_JA + assets.FOR_KO_TYPESETTING)
        return {
            "assets_missing": [a.name for a in missing],
            "claude": find_claude() is not None,
            "runner": getattr(st.runner, "state", "none"),
            "library": str(lib.root),
            "can_pick": st.pick is not None,
            "presets": sorted(PRESETS),
        }

    @app.get("/api/events", dependencies=auth)
    async def events(request: Request) -> StreamingResponse:
        return StreamingResponse(st.hub.stream(request), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ---------- 가져오기 ----------
    @app.post("/api/pick", dependencies=auth)
    def pick(kind: Annotated[str, Body(embed=True)] = "files") -> dict:
        if st.pick is None:
            raise HTTPException(501, "no window")
        return {"paths": list(st.pick(kind) or [])}

    @app.post("/api/import/plan", dependencies=auth)
    def import_plan(paths: Annotated[list[str], Body(embed=True)]) -> dict:
        plan = plan_import([Path(p) for p in paths], lib)
        st.planned.update(b.source for w in plan.works for b in w.bundles)
        return plan.to_dict()

    @app.get("/api/import/cover", dependencies=auth)
    def import_cover(source: str, w: int = 320) -> Response:
        if source not in st.planned:
            raise HTTPException(403, "not in an import plan")
        return jpeg(previews.cover(Path(source), w))

    @app.post("/api/import/commit", dependencies=auth)
    def import_commit(plan: Annotated[dict, Body()], preset: Annotated[str, Body()] = "balanced") -> dict:
        jobs = commit_import(lib, plan, spec_for(preset))
        st.hub.publish("library", {})
        st.poke()
        return {"jobs": [j.id for j in jobs], "works": list(dict.fromkeys(j.work_id for j in jobs))}

    @app.post("/api/bundles/{bundle_id}/translate", dependencies=auth)
    def translate_bundle(bundle_id: int, preset: Annotated[str, Body(embed=True)] = "balanced") -> dict:
        """서재에 있는 묶음을 (다시) 번역한다. 끝나지 않은 작업이 있으면 그것을 이어서 한다."""
        try:
            b = lib.bundle(bundle_id)
        except KeyError as e:
            raise HTTPException(404, str(e)) from e
        job, _ = enqueue(lib, b.source, spec_for(preset), source_lang=b.source_lang)
        st.hub.publish("library", {})
        st.poke()
        return job_json(job)

    # ---------- 서재 ----------
    @app.get("/api/works", dependencies=auth)
    def works() -> list[dict]:
        return [work_json(w) for w in lib.works()]

    @app.get("/api/works/{work_id}", dependencies=auth)
    def work(work_id: int) -> dict:
        try:
            return work_json(lib.work(work_id))
        except KeyError as e:
            raise HTTPException(404, str(e)) from e

    @app.get("/api/canvases/{canvas_id}/image", dependencies=auth)
    def canvas_image(canvas_id: int, w: int = 480) -> Response:
        try:
            return jpeg(previews.original(canvas_id, w))
        except (KeyError, OSError) as e:
            raise HTTPException(404, str(e)) from e

    # ---------- 작업 ----------
    def _job(job_id: int):
        try:
            return lib.job(job_id)
        except KeyError as e:
            raise HTTPException(404, str(e)) from e

    @app.get("/api/jobs", dependencies=auth)
    def jobs() -> list[dict]:
        return [job_json(j) for j in reversed(lib.jobs())]

    @app.get("/api/jobs/{job_id}", dependencies=auth)
    def job(job_id: int) -> dict:
        return job_json(_job(job_id))

    @app.post("/api/jobs/{job_id}/{action}", dependencies=auth)
    def control(job_id: int, action: str) -> dict:
        j = _job(job_id)
        if action == "reveal":
            if not j.output.exists():
                raise HTTPException(404, "output not found")
            st.reveal(j.output)
            return job_json(j)
        ops = {"pause": lib.pause, "resume": lib.resume, "cancel": lib.cancel}
        if action not in ops:
            raise HTTPException(404, action)
        if action == "resume" and j.status == PAUSED and j.pause_reason == "auth":
            # 로그인 문제로 멈췄다면 같은 이유로 멈춘 다른 작업도 함께 다시 시도한다
            resumed = [lib.resume(o.id) for o in lib.jobs() if o.status == PAUSED and o.pause_reason == "auth"]
            ok = all(resumed)  # 목록으로 받아 하나도 빠짐없이 재개한다
        else:
            ok = ops[action](job_id)
        if not ok:
            raise HTTPException(409, f"cannot {action} a {j.status} job")
        st.hub.publish("job", {"job_id": job_id, "kind": "status", "status": lib.job(job_id).status})
        st.poke()
        return job_json(lib.job(job_id))

    @app.get("/api/jobs/{job_id}/pages", dependencies=auth)
    def pages(job_id: int) -> dict:
        j = _job(job_id)
        flags = lib.review_flags(job_id)
        out = []
        for p in lib.job_canvases(job_id):
            c = p.canvas
            out.append({"canvas_id": c.id, "idx": c.idx, "name": str(c.rel_path), "size": c.size,
                        "translated": p.translated, "rendered": p.rendered, "changed": bool(p.staged) or p.patch is not None,
                        "flags": flags.get(c.id, [])})
        return {"job": job_json(j), "pages": out}

    @app.get("/api/jobs/{job_id}/pages/{canvas_id}", dependencies=auth)
    def page(job_id: int, canvas_id: int) -> dict:
        _job(job_id)
        trs = lib.translations(job_id, canvas_id)
        regions = []
        for r in lib.regions(canvas_id):
            t = trs.get(r.id)
            res = t.result if t else None
            regions.append({
                "id": r.tag, "box": r.box, "bubble_box": r.bubble_box, "ocr_text": r.ocr_text,
                "treatment": t.treatment if t else "", "kind": res.kind if res else "", "tone": res.tone if res else "",
                "speaker": res.speaker if res else "", "addressee": res.addressee if res else "",
                "source_text": res.source_text if res else "", "translation": res.translation if res else "",
                "memo": res.memo if res else "", "flags": res.flags if res else [],
                "font_size": t.font_size if t else 0, "text_bbox": t.text_bbox if t else None,
            })
        c = lib.canvas(canvas_id)
        return {"canvas_id": canvas_id, "name": str(c.rel_path), "size": c.size, "regions": regions,
                "missing": lib.missing_regions(job_id, canvas_id)}

    @app.get("/api/jobs/{job_id}/pages/{canvas_id}/image", dependencies=auth)
    def page_image(job_id: int, canvas_id: int, w: int = 1600) -> Response:
        _job(job_id)
        return jpeg(previews.translated(job_id, canvas_id, w))
