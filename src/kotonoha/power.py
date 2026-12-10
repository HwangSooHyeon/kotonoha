"""작업 중에는 컴퓨터가 잠자기에 들어가지 않게 한다 (product-decisions "오류와 한도").

- macOS: `caffeinate -i -w <우리 pid>`. 우리 프로세스가 죽으면 caffeinate도 스스로 끝난다.
- Windows: SetThreadExecutionState. 스레드 단위라 hold와 release를 같은 스레드(작업 실행기)에서 부른다.
- Linux: `systemd-inhibit`(logind)으로 잠자기를 막는다. 감싼 셸이 우리 pid가 끝나면 스스로 끝난다.
  systemd가 없거나 막을 권한이 없으면 아무것도 하지 않는다.
- 그 밖: 아무것도 하지 않는다.

화면 꺼짐은 막지 않는다(시스템 잠자기만). 노트북 덮개를 닫으면 운영체제 규칙대로 잔다.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001


def linux_inhibit_args(exe: str) -> list[str]:
    """덮개를 닫으면 자는 것은 막지 않는다 (logind 기본 LidSwitchIgnoreInhibited=yes). 끝에 우리 pid를 붙인다."""
    return [exe, "--what=idle:sleep", "--who=Kotonoha", "--why=Translating", "--mode=block",
            "/bin/sh", "-c", 'while kill -0 "$1" 2>/dev/null; do sleep 5; done', "kotonoha-awake"]


class KeepAwake:
    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._held = False

    @property
    def held(self) -> bool:
        return self._held

    def hold(self) -> None:
        if self._held:
            return
        if sys.platform == "darwin" and (exe := shutil.which("caffeinate")):
            self._proc = subprocess.Popen([exe, "-i", "-w", str(os.getpid())],
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif sys.platform.startswith("linux") and (exe := shutil.which("systemd-inhibit")):
            self._proc = subprocess.Popen([*linux_inhibit_args(exe), str(os.getpid())],
                                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif os.name == "nt":
            import ctypes

            ctypes.windll.kernel32.SetThreadExecutionState(_ES_CONTINUOUS | _ES_SYSTEM_REQUIRED)
        self._held = True

    def release(self) -> None:
        if not self._held:
            return
        if self._proc is not None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
            self._proc = None
        elif os.name == "nt":
            import ctypes

            ctypes.windll.kernel32.SetThreadExecutionState(_ES_CONTINUOUS)
        self._held = False
