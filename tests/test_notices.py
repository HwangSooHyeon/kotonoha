"""제3자 고지(packaging/notices.py): 배포본에 실제로 들어가는 것을 빠뜨리지 않는다."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load():
    spec = importlib.util.spec_from_file_location("notices", ROOT / "packaging" / "notices.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_windows_keyring_dependency_is_not_treated_as_dev_only():
    """keyring이 윈도우에서 쓰는 pywin32-ctypes(BSD-3)는 배포본에 들어가므로 고지에 있어야 한다."""
    assert "pywin32-ctypes" not in load().DEV_ONLY


def test_notices_open_with_the_lgpl_ffmpeg_section(monkeypatch):
    n = load()
    monkeypatch.setattr(n, "python_section", list)
    monkeypatch.setattr(n, "ui_section", list)
    monkeypatch.setattr(n, "assets_section", list)
    text = n.notices()
    assert "##### LGPL libraries" in text and "FFmpeg" in text and "https://ffmpeg.org/download.html" in text
    assert text.index("##### LGPL libraries") < text.index("##### Python packages")
