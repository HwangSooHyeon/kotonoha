import pytest

from kotonoha import assets


def pytest_configure(config):
    config.addinivalue_line("markers", "models: needs downloaded model files (kotonoha-cli assets fetch)")
    config.addinivalue_line("markers", "fonts: needs downloaded fonts (kotonoha-cli assets fetch --fonts-only)")
    config.addinivalue_line("markers", "sam: needs the bubble-shape model (SAM 2.1, kotonoha-cli assets fetch)")


def pytest_collection_modifyitems(config, items):
    fonts = [f for fs in assets.TYPESETTING.values() for f in fs]
    # SAM은 따로 본다: SAM이 없거나 옛 판이어도 다른 모델 시험은 돈다
    need = {"models": [a for a in assets.FOR_JA if a not in assets.SAM], "fonts": fonts, "sam": assets.SAM}
    for marker, files in need.items():
        if assets.missing(files):
            skip = pytest.mark.skip(reason=f"{marker} not downloaded (kotonoha-cli assets fetch)")
            for item in items:
                if marker in item.keywords:
                    item.add_marker(skip)


@pytest.fixture(autouse=True)
def _ui_language_ko():
    """화면 언어는 모듈 전역에 남는다(i18n._last). 앞 시험이 바꾼 언어가 뒤 시험의 문구를 바꾸지 않게 한국어로 시작한다."""
    from kotonoha import i18n

    i18n._last = "ko"
    token = i18n._request.set(None)
    yield
    i18n._request.reset(token)
    i18n._last = "ko"


class MemoryKeyring:
    """시험은 실제 키체인을 읽거나 쓰지 않는다 (Claude·OpenAI 키, ChatGPT refresh 토큰)."""

    priority = 99

    def __init__(self):
        self.items: dict[tuple[str, str], str] = {}

    def get_password(self, service, user):
        return self.items.get((service, user))

    def set_password(self, service, user, value):
        self.items[(service, user)] = value

    def delete_password(self, service, user):
        self.items.pop((service, user), None)


@pytest.fixture(autouse=True)
def memory_keyring(monkeypatch):
    import keyring

    kr = MemoryKeyring()
    for name in ("get_password", "set_password", "delete_password"):
        monkeypatch.setattr(keyring, name, getattr(kr, name))
    return kr
