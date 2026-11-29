import pytest

from kotonoha import assets


def pytest_configure(config):
    config.addinivalue_line("markers", "models: needs downloaded model files (kotonoha-cli assets fetch)")
    config.addinivalue_line("markers", "fonts: needs downloaded fonts (kotonoha-cli assets fetch --fonts-only)")


def pytest_collection_modifyitems(config, items):
    need = {"models": assets.FOR_JA, "fonts": assets.FOR_KO_TYPESETTING}
    for marker, files in need.items():
        if assets.missing(files):
            skip = pytest.mark.skip(reason=f"{marker} not downloaded (kotonoha-cli assets fetch)")
            for item in items:
                if marker in item.keywords:
                    item.add_marker(skip)
