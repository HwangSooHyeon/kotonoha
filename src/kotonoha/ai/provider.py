"""AI 제공자 이음매 (v1-plan 2.4). 어댑터: ClaudeCodeCLI(구독 로그인), 나중에 ClaudeAPI(API 키) 등."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

Block = dict[str, Any]  # {"type": "text", "text": ...} | {"type": "image", "source": {...}}


@dataclass
class Completion:
    output: dict[str, Any]  # JSON 스키마대로의 구조화 출력
    model: str
    wall_s: float = 0.0
    cost_usd: float | None = None  # API 환산 (구독에서는 한도에서 차감되는 사용량의 지표)
    usage: dict[str, Any] = field(default_factory=dict)


class ProviderError(Exception):
    pass


class LimitReached(ProviderError):
    """사용 한도. reset_at은 풀리는 시각(epoch 초)이고 모를 수 있다."""

    def __init__(self, message: str, reset_at: float | None = None):
        super().__init__(message)
        self.reset_at = reset_at


class Refused(ProviderError):
    """내용 때문에 거절. 우회 재시도는 하지 않는다 (product-decisions "오류와 한도")."""


class Transient(ProviderError):
    """네트워크, 서버 과부하 등. 자동 재시도."""


class BadOutput(ProviderError):
    """응답 형식이 깨짐."""


class AuthRequired(ProviderError):
    """로그인이 필요하거나 만료됨."""


class Provider(Protocol):
    def complete(self, system: str, content: list[Block], schema: dict, model: str, effort: str) -> Completion: ...
