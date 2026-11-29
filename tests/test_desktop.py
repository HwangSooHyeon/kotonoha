import threading

from kotonoha.desktop import probe_ui


class FakeWindow:
    """pywebview 창 대역: 페이지 로드 이벤트와 evaluate_js 응답만 흉내 낸다."""

    def __init__(self, loaded: bool, states: list[str]):
        self.events = type("Events", (), {"loaded": threading.Event()})()
        if loaded:
            self.events.loaded.set()
        self._states = iter(states)

    def evaluate_js(self, _script: str) -> dict:
        return {"state": next(self._states), "text": "엔진 연결"}


def test_probe_waits_until_ui_shows_engine_status():
    result = probe_ui(FakeWindow(loaded=True, states=["pending", "pending", "ok"]), timeout=5)
    assert result["ui"] == "ok" and result["ui_text"] == "엔진 연결"


def test_probe_reports_engine_error_shown_on_screen():
    assert probe_ui(FakeWindow(loaded=True, states=["error"]), timeout=5)["ui"] == "error"


def test_probe_reports_page_that_never_loads():
    assert probe_ui(FakeWindow(loaded=False, states=[]), timeout=0.1)["ui"] == "not-loaded"
