"""작업 중 잠자기 방지."""

import sys

import pytest

from kotonoha.power import KeepAwake


def test_hold_and_release_are_idempotent():
    k = KeepAwake()
    k.hold()
    k.hold()
    assert k.held
    k.release()
    k.release()
    assert not k.held


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS caffeinate")
def test_macos_runs_caffeinate_tied_to_our_process():
    k = KeepAwake()
    k.hold()
    proc = k._proc
    assert proc is not None and proc.poll() is None  # 돌고 있다
    assert proc.args[1:3] == ["-i", "-w"]  # 우리 프로세스가 죽으면 caffeinate도 끝난다
    k.release()
    assert proc.poll() is not None
