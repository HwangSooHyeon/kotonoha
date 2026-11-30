"""엔진이 화면에 보내는 문구의 언어 (M8 화면 언어: 한국어·영어·일본어).

    tr("설치하지 못했습니다", "Couldn't install", "インストールできませんでした")
    tr("{n}쪽", "{n} pages", "{n}ページ", n=3)

화면은 요청마다 `X-Kotonoha-Lang` 머리글로 지금 화면 언어를 보낸다(server의 미들웨어가 받는다). 그 요청 안의 문구는
그 언어로, 작업 실행기 같은 뒤쪽 스레드의 문구(알림, 오류)는 마지막으로 받은 화면 언어로 쓴다. 새 번역 작업의
AI 설명(설정집, 번역 메모)도 이 언어로 쓴다 (JobSpec.display). 명령줄은 개발용이라 한국어 그대로다.
"""

from __future__ import annotations

from contextvars import ContextVar

LANGS = ("ko", "en", "ja")
_last = "ko"  # 마지막으로 받은 화면 언어 (뒤쪽 스레드용)
_request: ContextVar[str | None] = ContextVar("kotonoha_lang", default=None)


def set_lang(lang: str | None) -> None:
    """화면 언어를 받았다 (요청마다). 이 요청과, 이후 뒤쪽 스레드의 문구가 이 언어가 된다."""
    global _last
    if lang in LANGS:
        _request.set(lang)
        _last = lang


def lang() -> str:
    return _request.get() or _last


def tr(ko: str, en: str, ja: str, **kw) -> str:
    s = {"ko": ko, "en": en, "ja": ja}[lang()]
    return s.format(**kw) if kw else s
