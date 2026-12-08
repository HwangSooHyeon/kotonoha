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
