"""콘솔 프로그램(claude, PowerShell)을 창 없이 띄운다.

앱은 콘솔 없는 GUI 프로그램이라, Windows에서 콘솔 프로그램을 그냥 띄우면 그때마다 새 콘솔 창이 뜬다.
Windows QA(2026-12-14)에서 상태를 볼 때마다 검은 창이 깜빡였고, 번역 중에는 claude 창이 떴다 꺼지며
포커스를 가져갔다. CREATE_NO_WINDOW는 보이지 않는 콘솔을 주므로, 그 프로그램이 다시 띄우는 하위 프로그램도 창이 없다.
"""

import subprocess
import sys

NO_WINDOW: dict = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)} if sys.platform == "win32" else {}
