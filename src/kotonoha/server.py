"""엔진의 로컬 HTTP 서버.

- 127.0.0.1에서만 연다.
- /api/* 는 실행마다 새로 만든 토큰을 요구한다. `X-Kotonoha-Token` 헤더, 또는 헤더를 못 붙이는 <img>와
  EventSource를 위해 `?token=`.
- 배포본에서는 빌드된 화면(ui/dist)을 / 에서 함께 내준다. 개발 중에는 Vite 개발 서버가 /api 를 이쪽으로 넘긴다.
- 진행 상황은 /api/events (SSE)로 밀어 준다: job(작업 실행기·편집 일꾼 알림), library(서재가 바뀜),
  runner(실행기 상태), drop(앱 창에 파일을 끌어다 놓음), bible(설정집이 바뀜).
- 연결(M7)은 /api/connect… 이다: Claude Code 설치·로그인, API 키, 기본 프리셋, 모델·글꼴 받기. 알림은 connect.
- 결과 고치기(편집 1~3단계)는 /api/jobs/{작업}/pages/{캔버스}/regions… 와 …/brush 이다. 고친 것은 저장소에 쓰고
  편집 일꾼을 깨운다. 응답은 고친 뒤의 페이지 (다시 그린 이미지는 알림 뒤에 version이 바뀐다).
"""

from __future__ import annotations

import asyncio
import json
import platform
import subprocess
import sys
import threading
from collections.abc import Callable
from contextlib import ExitStack, nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import APP_NAME, __version__, backdrop, i18n
from .i18n import tr


def gone() -> HTTPException:
    """찾는 작업·작품·페이지가 그새 지워졌을 때 (화면 언어로)."""
    return HTTPException(404, tr("이미 지웠거나 찾을 수 없습니다. 목록을 다시 확인해 주세요.",
                                 "It was removed or can't be found. Check the list again.",
                                 "削除済みか、見つかりません。一覧を確認してください。"))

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
                    yield "event: ping\ndata: {}\n\n"  # 화면이 연결이 살아 있는지 본다 (주석은 화면에 보이지 않는다)
                    continue
                yield f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
        finally:
            self.unsubscribe(sub)


def explorer_select(path: Path) -> str:
    """탐색기에서 이 파일을 골라 보이는 명령 (Windows는 문자열 명령을 그대로 넘긴다)."""
    return f'explorer /select,"{path}"'


def reveal_in_file_manager(path: Path) -> None:
    if sys.platform == "darwin":
        subprocess.run(["open", "-R", str(path)], check=False)
    elif sys.platform == "win32":
        # 목록으로 넘기면 "/select,경로"가 통째로 따옴표에 싸여 탐색기가 알아듣지 못하고 문서 폴더를 연다
        # (Windows QA 2026-12-14: 이름에 빈칸이 있는 "… [ko].zip"). 경로만 따옴표에 넣어 문자열로 넘긴다.
        subprocess.run(explorer_select(path), check=False)
    else:
        subprocess.run(["xdg-open", str(path.parent)], check=False)


def open_folder(path: Path) -> None:
    """폴더 안을 연다. macOS는 Finder에게 연다 (그냥 open은 .app 같은 꾸러미 폴더를 앱으로 실행한다.
    Finder로 열 때 꾸러미가 어떻게 되는지는 확인하지 않았다: 폴더 고르기 창은 꾸러미를 고를 수 없어 드물다)."""
    if sys.platform == "darwin":
        subprocess.run(["open", "-a", "Finder", str(path)], check=False)
    elif sys.platform == "win32":
        subprocess.run(["explorer", str(path)], check=False)
    else:
        subprocess.run(["xdg-open", str(path)], check=False)


@dataclass
class AppState:
    """서버가 쓰는 엔진 부품. 작업 실행기는 앱(desktop)이 띄워서 넘긴다. 테스트는 None으로."""

    lib: object  # Library
    hub: Hub = field(default_factory=Hub)
    runner: object | None = None  # BackgroundRunner
    pick: Callable[[str], list[str] | None] | None = None  # "files" | "folder" → 고른 경로들 (앱 창이 있을 때)
    reveal: Callable[[Path], None] = reveal_in_file_manager
    open_folder: Callable[[Path], None] = open_folder
    planned: set[str] = field(default_factory=set)  # 표지 미리보기를 허락한 경로 (가져오기 계획에 나온 것만)
    drops_seen: int = 0  # 창에서 받은 drop 이벤트 수 (자체 시험의 진단용)
    editor: object | None = None  # EditWorker: 결과를 고치면 그 작업의 남은 일을 바로
    conn: object | None = None  # connect.Connection: 연결 방식, 설치·로그인, 모델 받기
    compare: object | None = None  # compare.CompareService: 모델 조합 비교
    updater: object | None = None  # updates.Updater: 새 버전 확인과 업데이트
    quit: Callable[[], None] | None = None  # 앱 창을 닫는다 (업데이트 설치 파일을 연 뒤)
    focus: Callable[[], None] | None = None  # 앱 창을 앞으로 (브라우저 로그인이 끝났을 때)
    save_as: Callable[[str], str | None] | None = None  # 저장 대화상자 (기본 파일 이름 → 고른 경로, 취소면 None)
    picked: set[str] = field(default_factory=set)  # 대화상자에서 고른 설정집 파일 (그 경로만 읽는다)

    def poke(self) -> None:
        if self.runner is not None:
            self.runner.poke()

    def edited(self, job_id: int) -> None:
        self.hub.publish("job", {"job_id": job_id, "kind": "edited"})
        if self.editor is not None:
            self.editor.poke(job_id)

    def job_lock(self, job_id: int):
        """작업 실행기·편집 일꾼이 그 작업의 단계를 하는 중이면 끝날 때까지 기다리는 잠금."""
        runner = getattr(self.runner, "runner", None)
        return runner.locks(job_id) if runner is not None else nullcontext()


def create_app(token: str, ui_dir: Path | None = None, state: AppState | None = None) -> FastAPI:
    def require_token(x_kotonoha_token: str = Header(default=""), t: str = Query(default="", alias="token")) -> None:
        if token not in (x_kotonoha_token, t):
            raise HTTPException(status_code=401, detail="invalid token")

    app = FastAPI(title=APP_NAME, version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    auth = [Depends(require_token)]

    @app.middleware("http")
    async def ui_language(request: Request, call_next):
        """화면 언어: 이 요청의 문구와 AI 설명, 그리고 뒤쪽 스레드의 알림을 그 언어로 (i18n)."""
        i18n.set_lang(request.headers.get("x-kotonoha-lang"))
        return await call_next(request)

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
    from . import bible as B
    from . import editing as E
    from .ai import PRESETS, ModelChoice
    from .ai.claude_cli import find_claude
    from .connect import PREFS, valid_combo
    from .export import ExportOptions, output_path
    from .importplan import commit_import, plan_import
    from .jobs import enqueue, unique_output
    from .library import (
        CANCELLED,
        DONE,
        PAUSED,
        PILOT_PAGES,
        PILOT_PENDING,
        RUNNING,
        BibleConflict,
        JobSpec,
        Library,
        NotKept,
        WorkBusy,
    )
    from .pipeline import FLAG_OVERFLOW, RegionStyle, ellipse_box, in_bubble, placement, treatment_of
    from .previews import Previews, brush_png

    lib: Library = st.lib
    previews = Previews(lib)
    TARGETS = ("ko", "en", "ja")  # 번역 언어 (product-decisions "언어")

    def spec_for(preset: str = "", pilot: bool = True, target: str = "ko", models: dict | None = None) -> JobSpec:
        """preset이 비어 있으면 설정의 기본 프리셋(없으면 요금제 추천). models: 직접 고른 조합."""
        if target not in TARGETS:
            raise HTTPException(400, tr("지원하지 않는 번역 언어입니다: {t}", "Unsupported target language: {t}",
                                        "対応していない翻訳言語です: {t}", t=target))
        if models:
            try:
                c = valid_combo(models)
            except ValueError as e:
                raise HTTPException(400, tr("이 버전에서 쓸 수 없는 모델 조합입니다. 설정에서 다시 골라 주세요. ({e})",
                                            "This model combination can't be used in this version. Pick it again in Settings. ({e})",
                                            "このバージョンでは使えないモデル構成です。設定で選び直してください。({e})", e=e)) from e
            analysis, translation = ModelChoice.parse(c["analysis"]), ModelChoice.parse(c["translation"])
        else:
            if not preset:
                preset = st.conn.to_dict()["preset"] if st.conn is not None else "balanced"
            if preset not in PRESETS:
                raise HTTPException(400, tr("이 버전에 없는 모델 조합입니다. 설정에서 다시 골라 주세요. ({p})",
                                            "This version doesn't have that model combination. Pick one again in Settings. ({p})",
                                            "このバージョンにないモデル構成です。設定で選び直してください。({p})", p=preset))
            analysis, translation = PRESETS[preset]
        # 작품 분석 설명·번역 메모는 지금 화면 언어로 (i18n: 화면이 요청마다 알려 준다)
        return JobSpec(target, i18n.lang(), analysis, translation, PILOT_PAGES if pilot else 0)

    def jpeg(data: bytes | None) -> Response:
        if data is None:
            raise HTTPException(404, "not rendered")
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})

    def job_json(j) -> dict:
        p = lib.progress(j.id)
        b = lib.bundle(j.bundle_id)
        total = max(p["total"], 1)
        pilot = j.pilot == PILOT_PENDING
        if p["detected"] < p["total"]:
            stage, frac = "detect", 0.1 * p["detected"] / total
        elif j.bible_version is None:
            stage, frac = "analyze", 0.1
        elif j.status == PAUSED and j.pause_reason == "pilot":
            stage, frac = "pilot", 1.0
        elif j.status != DONE and lib.stale_count(j.id, j.bible_version):
            stage, frac = "revise", 0.9
        elif pilot:
            stage, frac = "translate", 0.15 + 0.85 * p["pilot_rendered"] / max(p["pilot"], 1)
        elif p["rendered"] < p["total"]:
            stage, frac = "translate", 0.15 + 0.8 * (p["translated"] + p["rendered"]) / (2 * total)
        elif not j.exported:
            stage, frac = "export", 0.95
        else:
            stage, frac = "done", 1.0
        return {
            "id": j.id, "bundle_id": j.bundle_id, "work_id": j.work_id, "work_title": lib.work(j.work_id).title,
            "bundle_name": b.source.name, "source_dir": str(b.source.parent), "volume": b.volume, "format": b.format, "source_lang": b.source_lang,
            "status": j.status, "pause_reason": j.pause_reason,
            "resume_at": j.resume_at, "error": j.error, "target": j.spec.target, "output": str(j.output),
            "output_exists": j.output.exists(), "exported": j.exported, "progress": p, "stage": stage,
            "fraction": round(frac if j.status != DONE else 1.0, 3), "pilot": j.pilot,
            "held": lib.held_for_pilot(j.id), "hidden": j.hidden, "finished": j.finished,
            "models": {"analysis": f"{j.spec.analysis.model}:{j.spec.analysis.effort}",
                       "translation": f"{j.spec.translation.model}:{j.spec.translation.effort}"},
            "usage": lib.usage(j.id), "export": j.spec.export.to_dict(),
            "work_export": lib.shown_export(j).to_dict(),  # 시트가 보일 설정: 작품 전체에 같다 (이 작업 것은 export)
        }

    def work_json(w, with_bundles: bool = True) -> dict:
        bundles = lib.bundles(w.id)
        # 원본을 옮기거나 지우면 그 권의 그림을 읽을 수 없다: 표지는 원본이 남은 첫 권에서, 없으면 표지 없음
        # (서재 카드가 깨진 그림 대신 "원본을 찾을 수 없음"을 보인다)
        here = {b.id: b.source.exists() for b in bundles}
        cover = next((cs[0].id for b in bundles if here[b.id] and (cs := lib.canvases(b.id))), None)
        # 다른 언어 제목·지은이 (작품 분석이 정함): 서재 검색이 원문 제목을 못 읽는 사람의 검색어도 찾게
        names = list(dict.fromkeys(s for v in lib.work_names(w.id).values() for s in (v.get("title"), v.get("author"))
                                   if s and s not in (w.title, w.author)))
        out = {"id": w.id, "title": w.title, "author": w.author, "names": names, "cover": cover,
               "bundle_count": len(bundles), "missing_sources": sum(not v for v in here.values()),
               "has_bible": lib.has_bible(w.id)}
        if with_bundles:
            items = []
            for b in bundles:
                jobs = [j for t in TARGETS if (j := lib.latest_job(b.id, t))]  # 번역 언어마다 마지막 작업
                cs = lib.canvases(b.id)
                pages = sum(len(c.files) for c in cs)
                items.append({"id": b.id, "name": b.source.name, "volume": b.volume, "source": str(b.source),
                              "source_exists": here[b.id], "pages": pages,
                              "cover": cs[0].id if cs and here[b.id] else None,
                              "format": b.format, "source_lang": b.source_lang,
                              "job": job_json(jobs[0]) if jobs else None, "jobs": [job_json(j) for j in jobs]})
            out["bundles"] = items
            out["targets"] = [t for t in TARGETS if any(j["target"] == t for i in items for j in i["jobs"])]
        return out

    # ---------- 상태 ----------
    @app.get("/api/status", dependencies=auth)
    def status() -> dict:
        missing = assets.missing(assets.BASE)  # 언어별 묶음은 그 언어의 작업이 받는다
        conn = st.conn
        if conn is not None and not conn.settings.setup_done and (
                (not missing and conn.ready() and conn.settings.notice_seen) or lib.works(kept=True)):
            # 시작하기를 다 마쳤다. 이 버전 전부터 쓰던 사람(서재에 작품이 있다)은 다시 가두지 않는다
            conn.update(setup_done=True)
        claude = conn.claude() if conn is not None else {}
        return {
            "assets_missing": [a.name for a in missing],
            "claude": find_claude() is not None,
            "ready": conn.ready() if conn is not None else find_claude() is not None,
            "connection": conn.settings.connection if conn is not None else "claude_code",
            "uses": conn.uses() if conn is not None else ["claude"],  # 기본 조합이 쓰는 회사
            "need": conn.need() if conn is not None else [],  # 그 가운데 연결되지 않은 회사
            # 어느 회사든 연결돼 있다 (아무것도 없으면 서재 알림이 회사 이름 대신 「AI」를 말한다)
            "ai_ready": (conn.claude_ready() or conn.openai_ready()) if conn is not None else find_claude() is not None,
            # Claude Code 로그인이 곧 끝난다: Kotonoha가 Claude를 쓸 때만 알린다 (끊었거나 기본 조합이 GPT면 알리지 않는다)
            "login_expiring": bool(claude.get("expiring")) and conn.settings.connection == "claude_code"
            and not conn.settings.claude_off and "claude" in conn.uses(),
            "notice_seen": conn.settings.notice_seen if conn is not None else True,
            "setup_done": conn.settings.setup_done if conn is not None else True,
            "ui_lang": conn.settings.ui_lang if conn is not None else "",
            "reduce_transparency": conn.settings.reduce_transparency if conn is not None else False,
            "backdrop": {"mode": conn.settings.backdrop if conn is not None else "cover",
                         "image": backdrop.version()},
            "update": ({"state": st.updater.state, "version": (st.updater.latest or {}).get("version")}
                       if st.updater is not None else None),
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
            raise HTTPException(403, tr("가져오기 목록에 없는 원고입니다. 다시 골라 주세요.",
                                        "This isn't in the import list. Choose it again.",
                                        "取り込みリストにない原稿です。もう一度選んでください。"))
        return jpeg(previews.cover(Path(source), w))

    @app.post("/api/import/commit", dependencies=auth)
    def import_commit(plan: Annotated[dict, Body()], preset: Annotated[str, Body()] = "",
                      pilot: Annotated[bool, Body()] = True,
                      targets: Annotated[list[str] | None, Body()] = None,
                      models: Annotated[dict | None, Body()] = None) -> dict:
        for t in targets or []:
            spec_for(preset, pilot, t, models)  # 모르는 언어면 400
        jobs = commit_import(lib, plan, spec_for(preset, pilot, "ko", models), targets or ["ko"])
        st.hub.publish("library", {})
        st.poke()
        return {"jobs": [j.id for j in jobs], "works": list(dict.fromkeys(j.work_id for j in jobs))}

    @app.post("/api/bundles/{bundle_id}/translate", dependencies=auth)
    def translate_bundle(bundle_id: int, preset: Annotated[str, Body()] = "",
                         target: Annotated[str, Body()] = "ko") -> dict:
        """서재에 있는 묶음을 (다시) 번역한다. 끝나지 않은 작업이 있으면 그것을 이어서 한다."""
        try:
            b = lib.bundle(bundle_id)
        except KeyError as e:
            raise gone() from e
        # 화면이 조합을 고르지 않으면 설정의 기본(직접 고른 조합·시험 번역 여부 포함)을 따른다: 고르지 않은 회사로 돌지 않게
        d = st.conn.to_dict() if st.conn is not None else {}
        custom = d.get("custom") if not preset else None
        spec = spec_for(preset, d.get("pilot", True), target, custom)
        job, _ = enqueue(lib, b.source, spec, source_lang=b.source_lang, format=b.format)
        st.hub.publish("library", {})
        st.poke()
        return job_json(job)

    # ---------- 연결 (M7) ----------
    def _conn():
        if st.conn is None:
            raise HTTPException(501, "no connection manager")
        return st.conn

    @app.get("/api/connect", dependencies=auth)
    def connect_state() -> dict:
        return _conn().to_dict()

    @app.patch("/api/connect", dependencies=auth)
    def connect_update(body: Annotated[dict, Body()]) -> dict:
        conn = _conn()
        try:
            conn.update(**{k: v for k, v in body.items() if k in PREFS})
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        st.hub.publish("connect", {"what": "settings"})
        st.poke()  # 연결이 바뀌면 멈춰 있던 실행기가 다시 해 보게
        return conn.to_dict()

    # ---------- 배경 이미지 ----------
    @app.post("/api/backdrop/pick", dependencies=auth)
    def backdrop_pick() -> dict:
        """이미지를 골라 앱 데이터 폴더에 줄여 복사하고, 배경을 「내 이미지」로 바꾼다. 취소하면 그대로."""
        conn = _conn()
        if st.pick is None:
            raise HTTPException(501, "no window")
        paths = list(st.pick("image") or [])[:1]
        if paths:
            try:
                backdrop.save(Path(paths[0]))
            except ValueError as e:  # 그림이 아님 · 깨짐 · 너무 큼
                raise HTTPException(422, tr("배경으로 쓸 수 없는 파일입니다. 80MB 이하의 그림 파일(JPEG·PNG 등)을 골라 주세요.",
                                            "This file can't be used as a background. Choose an image file (JPEG, PNG…) under 80 MB.",
                                            "背景に使えないファイルです。80MB以下の画像ファイル(JPEG・PNGなど)を選んでください。")) from e
            conn.update(backdrop="image")
            st.hub.publish("connect", {"what": "settings"})
        return conn.to_dict()

    @app.get("/api/backdrop/image", dependencies=auth)
    def backdrop_image() -> Response:
        p = backdrop.image_path()
        if not p.is_file():
            raise HTTPException(404, "no backdrop image")
        # 주소에 판(v)이 붙으므로 오래 두어도 된다
        return Response(p.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    @app.delete("/api/backdrop/image", dependencies=auth)
    def backdrop_remove() -> dict:
        conn = _conn()
        backdrop.remove()
        if conn.settings.backdrop == "image":
            conn.update(backdrop="cover")
        st.hub.publish("connect", {"what": "settings"})
        return conn.to_dict()

    @app.post("/api/connect/install", dependencies=auth)
    def connect_install() -> dict:
        """사용자가 화면에서 동의하고 누를 때만 부른다 (공식 설치 프로그램)."""
        _conn().installer.start()
        return _conn().to_dict()

    @app.post("/api/connect/login", dependencies=auth)
    def connect_login() -> dict:
        conn = _conn()
        conn.login.start(conn.claude(fresh=True).get("path"))
        return conn.to_dict()

    @app.post("/api/connect/login/code", dependencies=auth)
    def connect_login_code(code: Annotated[str, Body(embed=True)]) -> dict:
        if not _conn().login.send(code):
            raise HTTPException(409, tr("로그인이 코드를 기다리고 있지 않습니다. 로그인을 다시 시작해 주세요.",
                                        "The sign-in isn't waiting for a code. Start signing in again.",
                                        "ログインはコードを待っていません。ログインをやり直してください。"))
        return _conn().to_dict()

    @app.delete("/api/connect/login", dependencies=auth)
    def connect_login_cancel() -> dict:
        _conn().login.cancel()
        return _conn().to_dict()

    @app.put("/api/connect/api-key", dependencies=auth)
    def connect_key(key: Annotated[str, Body(embed=True)]) -> dict:
        from .ai.provider import AuthRequired, Transient

        conn = _conn()
        try:
            conn.save_key(key)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        except AuthRequired as e:
            raise HTTPException(400, str(e)) from e
        except Transient as e:
            raise HTTPException(502, str(e)) from e
        st.hub.publish("connect", {"what": "api_key"})
        st.poke()
        return conn.to_dict()

    @app.delete("/api/connect/api-key", dependencies=auth)
    def connect_key_delete() -> dict:
        _conn().delete_key()
        st.hub.publish("connect", {"what": "api_key"})
        return _conn().to_dict()

    # ---------- GPT (ChatGPT 요금제 또는 OpenAI API 키) ----------
    @app.put("/api/connect/openai-key", dependencies=auth)
    def connect_openai_key(key: Annotated[str, Body(embed=True)]) -> dict:
        from .ai.provider import AuthRequired, BadOutput, LimitReached, Transient

        conn = _conn()
        try:
            conn.save_openai_key(key)
        except (ValueError, AuthRequired, BadOutput, LimitReached) as e:
            raise HTTPException(400, str(e)) from e
        except Transient as e:
            raise HTTPException(502, str(e)) from e
        st.hub.publish("connect", {"what": "openai"})
        st.poke()
        return conn.to_dict()

    @app.delete("/api/connect/openai-key", dependencies=auth)
    def connect_openai_key_delete() -> dict:
        _conn().delete_openai_key()
        st.hub.publish("connect", {"what": "openai"})
        return _conn().to_dict()

    @app.post("/api/connect/chatgpt", dependencies=auth)
    def connect_chatgpt() -> dict:
        """브라우저로 ChatGPT 로그인 (루프백 콜백). 끝나면 "chatgpt" 이벤트가 온다."""
        _conn().chatgpt_login.start()
        return _conn().to_dict()

    @app.delete("/api/connect/chatgpt/login", dependencies=auth)
    def connect_chatgpt_cancel() -> dict:
        _conn().chatgpt_login.cancel()
        return _conn().to_dict()

    @app.delete("/api/connect/chatgpt", dependencies=auth)
    def connect_chatgpt_disconnect() -> dict:
        _conn().chatgpt_disconnect()
        st.hub.publish("connect", {"what": "openai"})
        return _conn().to_dict()

    @app.get("/api/connect/openai/models", dependencies=auth)
    def connect_openai_models() -> dict:
        from .ai.provider import AuthRequired, BadOutput, LimitReached, Transient

        try:
            return {"models": _conn().openai_models()}
        except (AuthRequired, BadOutput, LimitReached) as e:
            raise HTTPException(400, str(e)) from e
        except Transient as e:
            raise HTTPException(502, str(e)) from e

    # ---------- 조합 비교 (M7) ----------
    def _compare():
        if st.compare is None:
            raise HTTPException(501, "no comparison service")
        return st.compare

    @app.post("/api/compare", dependencies=auth)
    def compare_start(body: Annotated[dict, Body()]) -> dict:
        svc = _compare()
        source = str(body.get("source", ""))
        known = source in st.planned or lib.find_bundle(Path(source)) is not None
        if not known:  # 가져오기 미리보기에 나왔거나 서재에 있는 원고만
            raise HTTPException(403, tr("가져오기 목록이나 서재에 없는 원고입니다.",
                                        "This isn't in the import list or the library.",
                                        "取り込みリストにもライブラリにもない原稿です。"))
        try:
            combos = [valid_combo(c) for c in body.get("combos") or []]
            target = body.get("target", "ko")
            if target not in TARGETS:
                raise ValueError(tr("지원하지 않는 번역 언어입니다: {t}", "Unsupported target language: {t}",
                                    "対応していない翻訳言語です: {t}", t=target))
            svc.start(Path(source), [(ModelChoice.parse(c["analysis"]), ModelChoice.parse(c["translation"]))
                                     for c in combos], target, body.get("source_lang", "ja"),
                      body.get("format", "paged"))
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from e
        return svc.to_dict()

    @app.get("/api/compare", dependencies=auth)
    def compare_state() -> dict | None:
        return _compare().to_dict()

    @app.delete("/api/compare", dependencies=auth)
    def compare_cancel() -> dict | None:
        _compare().cancel()
        return _compare().to_dict()

    @app.get("/api/compare/image", dependencies=auth)
    def compare_image(page: int, k: int = -1, w: int = 800) -> Response:
        """k: 조합 번호 (-1이면 샘플 원본)."""
        from .previews import scaled_jpeg

        cmp = _compare().current
        f = None if cmp is None else (cmp.sample_file(page) if k < 0 else cmp.output_file(k, page))
        if f is None or not f.exists():
            raise HTTPException(404, "not rendered")
        return Response(scaled_jpeg(f.read_bytes(), w), media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @app.post("/api/assets/fetch", dependencies=auth)
    def assets_fetch(packs: Annotated[list[str] | None, Body(embed=True)] = None) -> dict:
        """packs(기본: 공통)의 빠진 파일을 뒤에서 받는다."""
        try:
            _conn().download.start(packs)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return _conn().to_dict()

    @app.get("/api/notices", dependencies=auth)
    def notices() -> Response:
        """제3자 고지 (정보 화면). 배포본은 빌드할 때 만든 파일, 개발 중에는 그때 만든다."""
        frozen = Path(getattr(sys, "_MEIPASS", "")) / "THIRD_PARTY_NOTICES.txt"
        if frozen.is_file():
            text = frozen.read_text(encoding="utf-8")
        else:
            import importlib.util

            spec = importlib.util.spec_from_file_location(
                "notices", Path(__file__).resolve().parents[2] / "packaging" / "notices.py")
            if spec is None or spec.loader is None:
                raise HTTPException(404, "notices")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            text = mod.notices()
        return Response(text, media_type="text/plain; charset=utf-8")

    # ---------- 업데이트 (M8) ----------
    def _updater():
        if st.updater is None:
            raise HTTPException(501, "no updater")
        return st.updater

    @app.get("/api/update", dependencies=auth)
    def update_state() -> dict:
        return _updater().to_dict()

    @app.post("/api/update/{action}", dependencies=auth)
    def update_action(action: str) -> dict:
        u = _updater()
        if action == "check":
            return u.check()
        if action == "download":
            u.download()
        elif action == "install":  # 번역 작업이 돌고 있으면 끝날 때까지 미룬다
            u.install(lambda: any(j.status == RUNNING for j in lib.jobs()), st.quit)
        elif action == "cancel":
            u.cancel_wait()
        else:
            raise HTTPException(404, action)
        return u.to_dict()

    @app.delete("/api/assets/{pack}", dependencies=auth)
    def assets_remove(pack: str) -> dict:
        """모델 관리: 묶음을 지운다 (그 언어의 작업을 시작하면 다시 받는다)."""
        if pack not in assets.PACKS:
            raise HTTPException(404, pack)
        if _conn().download.state == "running":
            raise HTTPException(409, tr("이미 내려받는 중입니다.", "Already downloading.", "すでにダウンロード中です。"))
        assets.remove(pack)
        st.hub.publish("connect", {"what": "assets"})
        return _conn().to_dict()

    @app.post("/api/assets/{pack}/verify", dependencies=auth)
    def assets_verify(pack: str) -> dict:
        """받아 둔 파일의 체크섬을 다시 확인한다. 틀린 파일은 지운다(다시 받게)."""
        if pack not in assets.PACKS:
            raise HTTPException(404, pack)
        bad = assets.verify(pack)
        if bad:
            st.hub.publish("connect", {"what": "assets"})
        return {"bad": bad, **_conn().to_dict()}

    # ---------- 서재 ----------
    @app.get("/api/works", dependencies=auth)
    def works() -> list[dict]:
        return [work_json(w) for w in lib.works()]

    @app.get("/api/works/{work_id}", dependencies=auth)
    def work(work_id: int) -> dict:
        try:
            return work_json(lib.work(work_id))
        except KeyError as e:
            raise gone() from e

    @app.delete("/api/works/{work_id}", dependencies=auth)
    def delete_work(work_id: int, keep_bible: bool = True) -> dict:
        """작품을 서재에서 지운다. 원본과 내보낸 결과 파일은 남는다. 작업이 돌고 있으면 409.
        keep_bible이면 설정집은 남긴다 (같은 제목을 다시 가져오면 이어 쓴다)."""
        try:
            jobs = [j.id for j in lib.jobs() if j.work_id == work_id]
            with ExitStack() as locks:  # 편집 일꾼이 그 작품의 페이지를 그리는 중이면 끝날 때까지 기다린다
                for jid in jobs:
                    locks.enter_context(st.job_lock(jid))
                kept = lib.delete_work(work_id, keep_bible=keep_bible)
        except KeyError as e:
            raise gone() from e
        except WorkBusy as e:
            raise HTTPException(409, tr("번역 중인 권이 있어 지울 수 없습니다. 먼저 멈추거나 취소해 주세요.",
                                        "A volume is being translated, so this can't be deleted. Pause or cancel it first.",
                                        "翻訳中の巻があるため削除できません。先に一時停止かキャンセルしてください。")) from e
        st.hub.publish("library", {})
        return {"deleted": work_id, "kept_bible": kept}

    # ---------- 설정집 파일 · 보관한 설정집 ----------
    def kept_json(k) -> dict:
        return {"id": k.work_id, "title": k.title, "author": k.author, "targets": k.targets, "updated_at": k.updated_at}

    @app.get("/api/kept-bibles", dependencies=auth)
    def kept_bibles() -> list[dict]:
        """권 없이 설정집만 남은 작품 (지울 때 남긴 것, 파일에서 보관한 것)."""
        return [kept_json(k) for k in lib.kept_bibles()]

    @app.delete("/api/kept-bibles/{work_id}", dependencies=auth)
    def drop_kept_bible(work_id: int) -> dict:
        # 서재에 있는 작품은 여기서 지우지 않는다. 권이 없는지는 지우는 트랜잭션 안에서 다시 본다
        # (그사이 그 만화를 가져왔으면 방금 가져온 권까지 지우게 된다)
        try:
            lib.delete_work(work_id, keep_bible=False, only_kept=True)
        except (KeyError, NotKept) as e:
            raise HTTPException(404, tr("남겨 둔 설정집이 없습니다.", "There is no kept story bible.",
                                        "残しておいた設定集がありません。")) from e
        st.hub.publish("library", {})
        return {"deleted": work_id}

    @app.post("/api/works/{work_id}/bible/export", dependencies=auth)
    def export_bible(work_id: int) -> dict:
        """저장 대화상자를 열어 설정집 파일로 쓴다 (번역 언어마다 가장 새 판). 취소하면 path=None."""
        w = _work(work_id)
        bibles = lib.latest_bibles(work_id)
        if not bibles:
            raise HTTPException(404, tr("아직 설정집이 없습니다.", "There is no story bible yet.", "まだ設定集がありません。"))
        if st.save_as is None:
            raise HTTPException(501, "no window")
        path = st.save_as(B.file_name(w.title))
        if not path:
            return {"path": None}
        data = B.to_file(w.title, w.author, bibles, app=f"{APP_NAME} {__version__}")
        Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return {"path": path, "targets": sorted(bibles)}

    def _bible_file(path: str) -> B.BibleFile:
        if path not in st.picked:
            raise HTTPException(403, tr("파일을 먼저 골라 주세요.", "Choose the file first.", "先にファイルを選んでください。"))
        p = Path(path)
        try:
            if p.stat().st_size > B.FILE_MAX_BYTES:
                raise HTTPException(422, tr("파일이 너무 큽니다.", "The file is too large.", "ファイルが大きすぎます。"))
            return B.read_file(json.loads(p.read_text(encoding="utf-8")))
        except B.NewerFile as e:
            raise HTTPException(422, tr("더 새 버전의 Kotonoha로 만든 설정집 파일입니다. 앱을 업데이트해 주세요.",
                                        "This series bible file was made by a newer Kotonoha. Please update the app.",
                                        "新しいバージョンの Kotonoha で作った設定集ファイルです。アプリを更新してください。")) from e
        except OSError as e:
            raise HTTPException(422, tr("파일을 읽을 수 없습니다.", "Can't read the file.", "ファイルを読めません。")) from e
        except (ValueError, RecursionError) as e:  # JSONDecodeError도 ValueError, 너무 깊은 중첩은 RecursionError
            raise HTTPException(422, tr("Kotonoha 설정집 파일이 아닙니다.", "This isn't a Kotonoha series bible file.",
                                        "Kotonoha の設定集ファイルではありません。")) from e

    @app.post("/api/bible-file/pick", dependencies=auth)
    def pick_bible_file() -> dict:
        if st.pick is None:
            raise HTTPException(501, "no window")
        paths = list(st.pick("bible") or [])[:1]
        st.picked.update(paths)
        if not paths:
            return {"path": None}
        f = _bible_file(paths[0])
        return {"path": paths[0], "title": f.title, "author": f.author, "targets": sorted(f.bibles)}

    @app.post("/api/works/{work_id}/bible/from-file", dependencies=auth)
    def bible_from_file(work_id: int, path: Annotated[str, Body()], target: Annotated[str, Body()] = "ko",
                        mode: Annotated[str, Body()] = "merge") -> dict:
        """파일의 설정집을 지금 설정집과 합친(또는 바꾼) 초안. 저장하지 않는다 — 화면이 미리보기와 적용을 거친다."""
        _work(work_id)
        f = _bible_file(path)
        cur = lib.latest_bible(work_id, target)
        try:
            data = B.combine(cur.data if cur else None, B.for_target(f, target), mode)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return {"data": data, "from_target": target if target in f.bibles else min(f.bibles),
                "title": f.title}

    @app.post("/api/bible-file/import", dependencies=auth)
    def import_bible_file(path: Annotated[str, Body(embed=True)]) -> dict:
        """서재에서 설정집 파일을 가져온다. 같은 제목의 작품이 서재에 있으면 그 설정집 화면에서 합치게 하고
        (action=open), 없으면 보관한다 (action=kept): 그 만화를 가져오면 이 설정집으로 이어 번역한다."""
        from .importplan import norm_title

        f = _bible_file(path)
        title = f.title or Path(path).name.removesuffix(B.FILE_SUFFIX)
        key = norm_title(title)
        shown = {w.id for w in lib.works()}
        match = next((w for w in lib.works(kept=True) if key and norm_title(w.title) == key), None)
        if match is not None and match.id in shown:
            return {"action": "open", "work_id": match.id, "title": match.title}
        work_id = match.id if match is not None else lib.create_work(title, f.author)
        for target, data in f.bibles.items():
            cur = lib.latest_bible(work_id, target)
            merged = B.combine(cur.data if cur else None, data, "merge")
            lib.save_bible_edit(work_id, target, merged, cur.version if cur else None, set(), {})
        st.hub.publish("library", {})
        return {"action": "kept", "work_id": work_id, "title": title}

    @app.get("/api/canvases/{canvas_id}/image", dependencies=auth)
    def canvas_image(canvas_id: int, w: int = 480, crop: str = "", part: int | None = None) -> Response:
        """crop: "x0,y0,x1,y1" (원본 픽셀) — 설정집 화면의 얼굴과 근거 장면."""
        box = None
        if crop:
            try:
                box = tuple(int(float(v)) for v in crop.split(","))
                if len(box) != 4 or box[2] <= box[0] or box[3] <= box[1]:
                    raise ValueError(crop)
            except ValueError as e:
                raise HTTPException(400, tr("자를 영역이 올바르지 않습니다: {c}", "The crop area isn't valid: {c}",
                                        "切り抜く範囲が正しくありません: {c}", c=crop)) from e
        try:
            return jpeg(previews.original(canvas_id, w, box, part))
        except (KeyError, OSError, IndexError) as e:
            raise gone() from e

    # ---------- 설정집 ----------
    def _work(work_id: int):
        try:
            return lib.work(work_id)
        except KeyError as e:
            raise gone() from e

    def scene_json(work_id: int) -> dict[str, list[dict]]:
        """인물 id → 얼굴과 근거 장면. 얼굴 상자는 넉넉히, 대사 장면은 말풍선 둘레를 잘라 보인다."""
        out: dict[str, list[dict]] = {}
        sizes: dict[int, tuple[int, int] | None] = {}
        regions: dict[int, dict[int, object]] = {}
        for sc in lib.scenes(work_id):
            if sc.canvas_id not in sizes:
                sizes[sc.canvas_id] = lib.canvas(sc.canvas_id).size
                regions[sc.canvas_id] = {r.tag: r for r in lib.regions(sc.canvas_id)}
            size = sizes[sc.canvas_id]
            if not size:
                continue
            items = out.setdefault(sc.character, [])
            if sc.face:
                items.append({"kind": "face", "canvas_id": sc.canvas_id, "job_id": sc.job_id,
                              "crop": _grow(sc.face, size, 0.35, square=True)})
            if sc.tag and (r := regions[sc.canvas_id].get(sc.tag)):
                items.append({"kind": "line", "canvas_id": sc.canvas_id, "job_id": sc.job_id, "tag": sc.tag,
                              "crop": _grow(r.bubble_box or r.box, size, 0.9)})
        return out

    def story_pages(work_id: int) -> dict[str, list[dict]]:
        """이야기 id → 묶음마다 그 이야기의 페이지 범위."""
        out: dict[str, list[dict]] = {}
        for j in lib.jobs():
            if j.work_id != work_id or j.status == CANCELLED or j.bible_version is None:
                continue
            b = lib.bundle(j.bundle_id)
            for p in lib.job_canvases(j.id):
                spans = out.setdefault(p.story, [])
                if spans and spans[-1]["job_id"] == j.id and spans[-1]["last"] == p.canvas.idx:
                    spans[-1]["last"] = p.canvas.idx + 1
                    spans[-1]["pilot"] += int(p.pilot)
                else:
                    spans.append({"job_id": j.id, "bundle": b.source.name, "volume": b.volume,
                                  "first": p.canvas.idx + 1, "last": p.canvas.idx + 1, "pilot": int(p.pilot)})
        return out

    @app.get("/api/works/{work_id}/bible", dependencies=auth)
    def get_bible(work_id: int, target: str = "ko") -> dict:
        _work(work_id)
        rec = lib.latest_bible(work_id, target)
        return {
            "target": target, "version": rec.version if rec else None, "origin": rec.origin if rec else "",
            "note": rec.note if rec else "", "data": B.normalize(rec.data) if rec else None,
            "scenes": scene_json(work_id), "story_pages": story_pages(work_id),
        }

    def _plan(work_id: int, body: dict) -> B.EditPlan:
        _work(work_id)
        if not isinstance(body.get("data"), dict):
            raise HTTPException(400, tr("고칠 내용이 비어 있습니다.", "Nothing to change was sent.", "変更する内容が空です。"))
        try:
            return B.plan_edit(lib, work_id, body.get("target", "ko"), body["data"], body.get("base"))
        except BibleConflict as e:
            raise HTTPException(409, str(e)) from e

    @app.post("/api/works/{work_id}/bible/preview", dependencies=auth)
    def preview_bible(work_id: int, body: Annotated[dict, Body()]) -> dict:
        """고친 설정집을 적용하면 무엇이 다시 번역되는가 (적용하지 않는다)."""
        return _plan(work_id, body).summary()

    @app.post("/api/works/{work_id}/bible", dependencies=auth)
    def save_bible(work_id: int, body: Annotated[dict, Body()]) -> dict:
        plan = _plan(work_id, body)
        try:
            v = B.apply_edit(lib, plan)
        except BibleConflict as e:
            raise HTTPException(409, str(e)) from e
        st.hub.publish("bible", {"work_id": work_id, "version": v})
        st.hub.publish("library", {})
        st.poke()
        return {"version": v, **plan.summary()}

    # ---------- 작업 ----------
    def _job(job_id: int):
        try:
            return lib.job(job_id)
        except KeyError as e:
            raise gone() from e

    @app.get("/api/jobs", dependencies=auth)
    def jobs() -> list[dict]:
        return [job_json(j) for j in reversed(lib.jobs())]

    @app.post("/api/jobs/hide-finished", dependencies=auth)
    def hide_finished() -> dict:
        """작업 목록에서 끝난 작업을 모두 지운다 (결과는 작품에 남는다)."""
        n = lib.hide_finished()
        st.hub.publish("library", {})
        return {"hidden": n}

    @app.get("/api/jobs/{job_id}", dependencies=auth)
    def job(job_id: int) -> dict:
        return job_json(_job(job_id))

    @app.post("/api/jobs/{job_id}/open-folder", dependencies=auth)
    def open_export_folder(job_id: int, folder: Annotated[str, Body(embed=True)] = "") -> dict:
        """내보내기 설정의 저장 폴더를 연다 (원본 옆이면 빈 값). 지난 출력이 그 폴더에 있으면 그것을 골라 보인다.
        원본 옆은 원본이 있는 폴더다: 지난 출력의 폴더가 아니다(사용자 지정 폴더로 내보냈다가 되돌렸을 수 있다).
        ~는 풀지 않는다: 저장(PUT …/export)도 절대 경로만 받는다 — 열리는데 저장은 안 되는 경로가 없게."""
        j = _job(job_id)
        d = Path(folder) if folder.strip() else lib.bundle(j.bundle_id).source.parent
        if not d.is_absolute() or not d.is_dir():
            raise HTTPException(404, tr("폴더를 찾을 수 없습니다. 경로를 확인해 주세요.", "Folder not found. Check the path.",
                                        "フォルダーが見つかりません。パスを確認してください。"))
        if j.output.exists() and j.output.parent.resolve() == d.resolve():
            st.reveal(j.output)
        else:
            st.open_folder(d)
        return {"ok": True}

    @app.post("/api/jobs/{job_id}/{action}", dependencies=auth)
    def control(job_id: int, action: str) -> dict:
        j = _job(job_id)
        if action == "reveal":
            if not j.output.exists():
                raise HTTPException(404, tr("번역 결과를 찾을 수 없습니다. 옮기거나 지웠다면 다시 내보내 주세요.",
                                            "The translation can't be found. If it was moved or deleted, export it again.",
                                            "翻訳結果が見つかりません。移動・削除した場合はもう一度書き出してください。"))
            st.reveal(j.output)
            return job_json(j)
        ops = {"pause": lib.pause, "resume": lib.resume, "cancel": lib.cancel, "approve": lib.approve_pilot,
               "hide": lib.hide_job}
        if action not in ops:
            raise HTTPException(404, action)
        if action == "resume" and j.status == PAUSED and j.pause_reason == "auth":
            # 로그인 문제로 멈췄다면 같은 이유로 멈춘 다른 작업도 함께 다시 시도한다
            resumed = [lib.resume(o.id) for o in lib.jobs() if o.status == PAUSED and o.pause_reason == "auth"]
            ok = all(resumed)  # 목록으로 받아 하나도 빠짐없이 재개한다
        else:
            ok = ops[action](job_id)
        done = lib.job(job_id)
        if ok and action == "cancel" and done.status == DONE and not done.exported and st.editor is not None:
            # 고치기를 그만둔 끝난 작업: 저장소에 남은 고친 것까지 마저 내보낸다 (결과를 버리지 않는다).
            # 지금 여기서 할 수 없으면 대기열로 돌리지 않는다 (그만둔 일을 다시 하지 않게): 다음에 켤 때 내보낸다
            st.editor.poke(job_id, requeue=False)
        if not ok:
            raise HTTPException(409, tr("그사이 작업 상태가 바뀌어 할 수 없습니다. 목록을 다시 확인해 주세요.",
                                        "The job's state changed in the meantime, so this can't be done. Check the list again.",
                                        "その間にジョブの状態が変わったため実行できません。一覧を確認してください。"))
        st.hub.publish("job", {"job_id": job_id, "kind": "status", "status": lib.job(job_id).status})
        st.poke()
        return job_json(lib.job(job_id))

    @app.put("/api/jobs/{job_id}/export", dependencies=auth)
    def set_export(job_id: int, options: Annotated[dict, Body(embed=True)]) -> dict:
        """내보내기 설정을 바꾼다 (작품의 설정으로도 기억). 끝난 작업이면 바로 다시 내보낸다."""
        j = _job(job_id)
        if j.status == CANCELLED:
            raise HTTPException(409, tr("취소한 작업입니다.", "This job was cancelled.", "キャンセルしたジョブです。"))
        try:
            opts = ExportOptions.parse(options)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        if opts.folder and not Path(opts.folder).is_dir():
            raise HTTPException(400, tr("저장할 폴더를 찾을 수 없습니다: {p}", "Can't find the folder to save to: {p}",
                                        "保存先のフォルダが見つかりません: {p}", p=opts.folder))
        b = lib.bundle(j.bundle_id)
        out = unique_output(lib, output_path(b, j.spec.target, opts), opts, b.kind, mine=j.output)
        with st.job_lock(job_id):
            lib.set_export(job_id, opts, out)
        if lib.job(job_id).status == DONE:
            st.edited(job_id)
        else:
            st.poke()
        st.hub.publish("job", {"job_id": job_id, "kind": "status", "status": lib.job(job_id).status})
        return job_json(lib.job(job_id))

    @app.get("/api/jobs/{job_id}/pages", dependencies=auth)
    def pages(job_id: int) -> dict:
        j = _job(job_id)
        flags = lib.review_flags(job_id)
        out = []
        for p in lib.job_canvases(job_id):
            c = p.canvas
            out.append({"canvas_id": c.id, "idx": c.idx, "name": str(c.rel_path), "size": c.size, "parts": parts_json(c),
                        "translated": p.translated, "rendered": p.rendered, "changed": bool(p.staged) or p.patch is not None,
                        "flags": flags.get(c.id, []), "story": p.story, "pilot": p.pilot, "version": p.version,
                        "redrawing": p.translated and not p.rendered and p.version > 0})
        return {"job": job_json(j), "pages": out}

    def parts_json(c) -> list[dict] | None:
        """웹툰 스트립의 조각들 (화면이 위에서 아래로 이어 붙여 보인다). 페이지 만화는 None."""
        return [{"name": str(p), "w": w, "h": h} for p, w, h in c.parts] if c.parts else None

    def page_json(job_id: int, canvas_id: int) -> dict:
        job = _job(job_id)
        try:
            c = lib.canvas(canvas_id)
            jc = lib.job_canvas(job_id, canvas_id)
        except KeyError as e:
            raise gone() from e
        trs = lib.translations(job_id, canvas_id)
        need = set(lib.needs_translation(job_id).get(canvas_id, []))
        shape = (c.size[1], c.size[0]) if c.size else None
        regions = []
        for r in lib.regions(canvas_id):
            t = trs.get(r.id)
            res = t.result if t else None
            style = RegionStyle.of(t) if t else RegionStyle()
            treatment = treatment_of(res, job.spec.target, style.treatment, in_bubble(r.box, r.bubble_box)) if res else ""
            ell = placement(treatment, r.box, r.bubble_box, style.box, shape) if res and shape else None
            if treatment == "annotate" and not style.box and t and t.text_bbox:  # 그린 자리 (빈 쪽을 골랐다)
                x0, y0, x1, y1 = t.text_bbox
                ell = ((x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2 + 6, (y1 - y0) / 2 + 6)
            state = ("reading" if r.pending else "translating" if r.id in need
                     else "retranslating" if t and t.redo else "")
            regions.append({
                "id": r.tag, "box": r.box, "bubble_box": r.bubble_box, "ocr_text": r.ocr_text, "origin": r.origin,
                "state": state, "treatment": treatment, "is_text": res.is_text if res else True,
                "kind": res.kind if res else "", "tone": res.tone if res else "",
                "speaker": res.speaker if res else "", "addressee": res.addressee if res else "",
                "source_text": res.source_text if res else "", "translation": res.translation if res else "",
                "memo": res.memo if res else "", "flags": res.flags if res else [],
                "mentions": res.mentions if res else [], "edit": t.edit if t else {},
                "area": ellipse_box(ell) if ell else None, "overflow": bool(res and FLAG_OVERFLOW in res.flags),
                "font_size": t.font_size if t else 0, "text_bbox": t.text_bbox if t else None,
            })
        b = lib.brush(canvas_id)
        brush = None
        if b:
            h, w = lib.brush_mask(b).shape
            brush = {"x": b.x, "y": b.y, "w": w, "h": h, "key": b.file}
        return {"canvas_id": canvas_id, "name": str(c.rel_path), "size": c.size, "parts": parts_json(c), "regions": regions,
                "missing": lib.missing_regions(job_id, canvas_id), "version": jc.version, "rendered": jc.rendered,
                "translated": jc.translated, "brush": brush, "sizes": E.page_sizes(c.size), "roles": list(E.ROLES)}

    @app.get("/api/jobs/{job_id}/pages/{canvas_id}", dependencies=auth)
    def page(job_id: int, canvas_id: int) -> dict:
        return page_json(job_id, canvas_id)

    @app.get("/api/jobs/{job_id}/pages/{canvas_id}/image", dependencies=auth)
    def page_image(job_id: int, canvas_id: int, w: int = 1600, part: int | None = None) -> Response:
        _job(job_id)
        try:
            return jpeg(previews.translated(job_id, canvas_id, w, part))
        except IndexError as e:
            raise gone() from e

    # ---------- 결과 고치기 (편집 1~3단계) ----------
    def edit(job_id: int, canvas_id: int, fn, volume: bool = False) -> dict:
        """volume: 영역·붓처럼 권에 속한 것을 바꿨다 (같은 권의 다른 번역 언어도 다시 그리고 다시 내보낸다)."""
        _job(job_id)
        try:
            out = fn()
        except E.EditError as e:
            raise HTTPException(400, str(e)) from e
        except KeyError as e:
            raise gone() from e
        st.edited(job_id)
        if volume:
            for other in E.sharing_jobs(lib, job_id):
                st.edited(other)
        return {**page_json(job_id, canvas_id), **(out if isinstance(out, dict) else {})}

    @app.patch("/api/jobs/{job_id}/pages/{canvas_id}/regions/{tag}", dependencies=auth)
    def edit_region(job_id: int, canvas_id: int, tag: int, body: Annotated[dict, Body()]) -> dict:
        return edit(job_id, canvas_id, lambda: E.edit_region(lib, job_id, canvas_id, tag, body))

    @app.post("/api/jobs/{job_id}/pages/{canvas_id}/regions", dependencies=auth)
    def add_region(job_id: int, canvas_id: int, box: Annotated[list[float], Body(embed=True)]) -> dict:
        return edit(job_id, canvas_id, lambda: {"tag": E.add_region(lib, job_id, canvas_id, box)}, volume=True)

    @app.delete("/api/jobs/{job_id}/pages/{canvas_id}/regions/{tag}", dependencies=auth)
    def remove_region(job_id: int, canvas_id: int, tag: int) -> dict:
        return edit(job_id, canvas_id, lambda: E.remove_region(lib, job_id, canvas_id, tag), volume=True)

    @app.post("/api/jobs/{job_id}/pages/{canvas_id}/regions/merge", dependencies=auth)
    def merge_regions(job_id: int, canvas_id: int, tags: Annotated[list[int], Body(embed=True)]) -> dict:
        return edit(job_id, canvas_id, lambda: {"tag": E.merge_regions(lib, job_id, canvas_id, tags)}, volume=True)

    @app.post("/api/jobs/{job_id}/pages/{canvas_id}/brush", dependencies=auth)
    def paint(job_id: int, canvas_id: int, strokes: Annotated[list[dict], Body(embed=True)]) -> dict:
        return edit(job_id, canvas_id, lambda: E.paint(lib, job_id, canvas_id, strokes), volume=True)

    @app.delete("/api/jobs/{job_id}/pages/{canvas_id}/brush", dependencies=auth)
    def clear_brush(job_id: int, canvas_id: int) -> dict:
        return edit(job_id, canvas_id, lambda: E.clear_brush(lib, job_id, canvas_id), volume=True)

    @app.delete("/api/jobs/{job_id}/pages/{canvas_id}/missing/{missing_id}", dependencies=auth)
    def dismiss_missing(job_id: int, canvas_id: int, missing_id: int) -> dict:
        return edit(job_id, canvas_id, lambda: E.dismiss_missing(lib, job_id, canvas_id, missing_id))

    @app.get("/api/canvases/{canvas_id}/brush", dependencies=auth)
    def brush_image(canvas_id: int) -> Response:
        """마스크 붓 자국을 화면에 겹쳐 보일 PNG (지울 곳 빨강, 남길 곳 초록). 위치는 페이지 응답의 brush."""
        b = lib.brush(canvas_id)
        if b is None:
            raise HTTPException(404, "no brush")
        return Response(brush_png(lib.brush_mask(b)), media_type="image/png",
                        headers={"Cache-Control": "private, max-age=86400"})


def _grow(box, size: tuple[int, int], k: float, square: bool = False) -> list[int]:
    """상자를 k배만큼 사방으로 넓혀 페이지 안으로 (얼굴은 정사각형에 가깝게)."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    if square:
        w = h = max(w, h)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    hw, hh = w * (1 + 2 * k) / 2, h * (1 + 2 * k) / 2
    W, H = size
    return [max(0, round(cx - hw)), max(0, round(cy - hh)), min(W, round(cx + hw)), min(H, round(cy + hh))]
