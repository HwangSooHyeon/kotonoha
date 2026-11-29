import pytest

from kotonoha import assets


def pytest_configure(config):
    config.addinivalue_line("markers", "models: needs downloaded model files (kotonoha-cli models fetch)")


def pytest_collection_modifyitems(config, items):
    if not assets.missing(assets.ALL):
        return
    skip = pytest.mark.skip(reason="model files not downloaded (kotonoha-cli models fetch)")
    for item in items:
        if "models" in item.keywords:
            item.add_marker(skip)
