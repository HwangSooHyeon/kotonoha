"""ClaudeCodeCLI: 사용자의 Claude Code 로그인(구독)으로 `claude -p`를 호출한다 (ADR-0001, 0002).

0단계 검증 2에서 확인한 호출 방식:
- `--input-format stream-json` (이미지 블록 포함) + `--output-format stream-json --verbose`
- `--json-schema` → result 이벤트의 `structured_output`
- `--system-prompt`로 기본 시스템 프롬프트를 바꾸고, 도구·MCP·슬래시 명령·세션 저장을 모두 끈다
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from .provider import AuthRequired, BadOutput, Block, Completion, LimitReached, Refused, Transient

ISOLATION = [
    "--tools",
    "",
    "--safe-mode",
    "--strict-mcp-config",
    "--disable-slash-commands",
    "--no-session-persistence",
]
TRANSIENT_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 529}


def find_claude() -> str | None:
    """PATH에 없을 수도 있다(데스크톱 앱은 셸 PATH를 받지 못한다). 흔한 설치 위치도 본다.
    KOTONOHA_CLAUDE: 개발·시험용으로 실행 파일을 정한다 (없는 경로면 "설치 안 됨")."""
    if env := os.environ.get("KOTONOHA_CLAUDE"):
        return env if Path(env).exists() else None
    if found := shutil.which("claude"):
        return found
    home = Path.home()
    for p in (
        home / ".claude" / "local" / "claude",
        home / ".local" / "bin" / "claude",
        home / ".local" / "bin" / "claude.exe",  # 공식 설치 프로그램 (윈도우)
        Path("/opt/homebrew/bin/claude"),
        Path("/usr/local/bin/claude"),
        home / "AppData" / "Roaming" / "npm" / "claude.cmd",
    ):
        if p.exists():
            return str(p)
    return None


class ClaudeCodeCLI:
    def __init__(self, executable: str | None = None, timeout: float = 900):
        self.executable = executable or find_claude()
        self.timeout = timeout

    def complete(self, system: str, content: list[Block], schema: dict, model: str, effort: str) -> Completion:
        if not self.executable:
            raise AuthRequired("Claude Code is not installed (claude not found)")
        cmd = [
            self.executable,
            "-p",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--verbose",
            "--model",
            model,
            "--effort",
            effort,
            *ISOLATION,
            "--system-prompt",
            system,
            "--json-schema",
            json.dumps(schema),
        ]
        msg = {"type": "user", "message": {"role": "user", "content": content}}
        t = time.monotonic()
        try:
            p = subprocess.run(
                cmd,
                check=False,
                input=json.dumps(msg) + "\n",
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired as e:
            raise Transient(f"claude timed out after {self.timeout}s") from e
        return parse_stream(p.stdout, p.stderr, p.returncode, model, time.monotonic() - t)


def parse_stream(stdout: str, stderr: str, returncode: int, model: str, wall_s: float) -> Completion:
    """stream-json 출력에서 결과를 꺼내고, 실패면 종류별 오류로 바꾼다."""
    result: dict | None = None
    limit: dict | None = None
    refused = False
    for line in stdout.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = ev.get("type")
        if kind == "result":
            result = ev
        elif kind == "rate_limit_event":
            limit = ev.get("rate_limit_info") or {}
        elif kind == "assistant" and (ev.get("message") or {}).get("stop_reason") == "refusal":
            refused = True

    if limit and limit.get("status") == "rejected":
        raise LimitReached("usage limit reached", limit.get("resetsAt"))
    if refused or (result or {}).get("stop_reason") == "refusal":
        raise Refused((result or {}).get("result") or "refused")
    if result is None or result.get("is_error"):
        # 오류 문구는 실패했을 때만 본다 (성공한 번역문에 'login' 같은 단어가 있을 수 있다)
        text = ((result or {}).get("result") or "") + "\n" + stderr
        low = text.lower()
        status = (result or {}).get("api_error_status")
        if "usage limit" in low or "limit reached" in low:
            raise LimitReached(text.strip()[:300])
        if status in (401, 403) or any(s in low for s in ("not logged in", "/login", "invalid api key", "oauth token")):
            raise AuthRequired(text.strip()[:300])
        if result is None:
            raise Transient(f"no result from claude (exit {returncode}): {stderr[-500:]}")
        if status in TRANSIENT_STATUS or status is None:
            raise Transient(f"claude error {status}: {text.strip()[:300]}")
        raise BadOutput(f"claude error {status}: {text.strip()[:300]}")
    out = result.get("structured_output")
    if not isinstance(out, dict):
        raise BadOutput(f"no structured output: {(result.get('result') or '')[:300]}")
    return Completion(out, model, round(wall_s, 1), result.get("total_cost_usd"), result.get("usage") or {})
