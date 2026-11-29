"""앱 안의 실행 부품: 화면 알림(Hub), 계속 도는 작업 실행기(BackgroundRunner)."""

import asyncio
import threading

from kotonoha.ai.provider import AuthRequired
from kotonoha.jobs import BackgroundRunner, Runner, enqueue
from kotonoha.library import PAUSED, JobSpec, Library
from kotonoha.server import Hub

from .fakes import FakeProvider, FakeVision, make_bundle, no_inpaint


def test_hub_delivers_events_published_from_other_threads():
    hub = Hub()

    async def main():
        sub = hub.subscribe()
        assert hub.subscribers == 1
        threading.Thread(target=hub.publish, args=("drop", {"paths": ["/a.zip"]})).start()
        item = await asyncio.wait_for(sub[1].get(), 2)
        hub.unsubscribe(sub)
        return item

    assert asyncio.run(main()) == ("drop", {"paths": ["/a.zip"]})
    assert hub.subscribers == 0


def wait_for(cond, timeout=5.0):
    ev = threading.Event()
    for _ in range(int(timeout / 0.02)):
        if cond():
            return True
        ev.wait(0.02)
    return False


def test_background_runner_waits_while_another_runner_holds_the_library(tmp_path):
    lib = Library(tmp_path / "lib")
    states = []
    bg = BackgroundRunner(Runner(lib, FakeProvider()), on_state=states.append)
    bg.BUSY_RETRY = 0.05
    with lib.runner_lock():  # 명령줄 실행기가 돌고 있다고 치자
        bg.start()
        assert wait_for(lambda: bg.state == "busy")
    assert wait_for(lambda: bg.state == "running")  # 풀리면 다시 잡는다
    bg.stop()
    assert bg.state == "stopped" and states[:2] == ["running", "busy"]
    lib.close()


def test_background_runner_stops_on_login_needed_until_poked(tmp_path):
    lib = Library(tmp_path / "lib")
    root, dets = make_bundle(tmp_path / "vol")
    job, _ = enqueue(lib, root, JobSpec())
    runner = Runner(lib, FakeProvider(AuthRequired("not logged in")), vision=lambda _: FakeVision(dets),
                    inpaint=no_inpaint)
    bg = BackgroundRunner(runner)
    bg.start()
    assert wait_for(lambda: bg.state == "auth")
    assert lib.job(job.id).status == PAUSED
    bg.stop()
    assert bg.state == "stopped"
    lib.close()
