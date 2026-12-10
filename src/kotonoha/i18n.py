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


def no_keyring(e: BaseException) -> ValueError:
    """운영체제 키체인에 넣지 못했을 때. Linux에서 Secret Service(GNOME 키링 등)가 없거나, 잠금 해제를 취소했을 때 흔하다.
    keyring의 오류(KeyringError)만이 아니라 그 아래 D-Bus 오류(secretstorage·jeepney)도 이리로 온다."""
    from keyring.errors import KeyringLocked

    if isinstance(e, KeyringLocked) or type(e).__name__ in ("LockedException", "PromptDismissedException"):
        return ValueError(tr("키체인이 잠겨 있어 로그인 정보를 저장하지 못했습니다. 잠금 해제 창에서 암호를 넣은 뒤 다시 시도해 주세요.",
                             "The keychain is locked, so the sign-in couldn't be saved. Unlock it when asked, then try again.",
                             "キーチェーンがロックされているため、サインイン情報を保存できませんでした。ロック解除の画面でパスワードを"
                             "入力してから、もう一度お試しください。"))
    return ValueError(tr("로그인 정보를 안전하게 저장할 곳(운영체제 키체인)을 쓸 수 없습니다. Linux라면 Secret Service를 지원하는 "
                         "키체인(GNOME 키링 등)이 설치되어 켜져 있는지 확인해 주세요. ({e})",
                         "Can't use the system keychain to store the sign-in safely. On Linux, make sure a keychain that "
                         "supports Secret Service (such as GNOME Keyring) is installed and running. ({e})",
                         "サインイン情報を安全に保存する場所(OSのキーチェーン)を使えません。Linux では Secret Service に対応した"
                         "キーチェーン (GNOME キーリングなど) がインストールされ、動いているか確認してください。({e})",
                         e=type(e).__name__))


def describe_error(e: BaseException) -> str:
    """화면에 보일 오류 글 (화면 언어). 흔한 것(디스크 가득 참, 권한, 네트워크)은 할 일을 알려 주고,
    그 밖의 것은 원래 글을 덧붙인다. 원래 글 전체는 오류 기록(PC에만)에 남긴다."""
    import errno

    if isinstance(e, OSError) and e.errno == errno.ENOSPC:
        return tr("디스크 공간이 부족합니다. 공간을 비운 뒤 다시 시도해 주세요.",
                  "The disk is full. Free up some space and try again.",
                  "ディスクの空き容量が足りません。空きを作ってからもう一度試してください。")
    if isinstance(e, PermissionError):
        return tr("파일에 쓸 권한이 없습니다: {p}", "No permission to write the file: {p}",
                  "ファイルに書き込む権限がありません: {p}", p=e.filename or e)
    import socket
    import urllib.error

    if type(e).__module__.startswith("httpx") or isinstance(
            e, (ConnectionError, TimeoutError, socket.gaierror, urllib.error.URLError)) and not isinstance(
            e, urllib.error.HTTPError):
        return tr("인터넷 연결을 확인한 뒤 다시 시도해 주세요. ({e})", "Check your internet connection and try again. ({e})",
                  "インターネット接続を確認してから、もう一度試してください。({e})", e=type(e).__name__)
    return tr("예상하지 못한 오류가 났습니다: {e}", "Something unexpected went wrong: {e}", "予期しないエラーが発生しました: {e}",
              e=f"{type(e).__name__}: {e}")
