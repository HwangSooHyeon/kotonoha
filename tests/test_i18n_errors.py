"""i18n.describe_error: 흔한 오류는 화면 언어로 할 일을 알리고, 그 밖의 것은 원래 글을 남긴다."""

import errno
import urllib.error

import httpx
import pytest

from kotonoha import i18n


@pytest.fixture(autouse=True)
def ko():
    i18n.set_lang("ko")
    yield
    i18n.set_lang("ko")


@pytest.mark.parametrize(("err", "start"), [
    (OSError(errno.ENOSPC, "full"), "디스크 공간이 부족합니다"),
    (PermissionError(13, "denied", "/p/out.zip"), "파일에 쓸 권한이 없습니다: /p/out.zip"),
    (httpx.ConnectError("x"), "인터넷 연결을 확인한 뒤"),
    (TimeoutError(), "인터넷 연결을 확인한 뒤"),
    (urllib.error.URLError("no route"), "인터넷 연결을 확인한 뒤"),
])
def test_common_errors_tell_what_to_do(err, start):
    assert i18n.describe_error(err).startswith(start)


def test_other_errors_keep_the_original_text_for_bug_reports():
    assert i18n.describe_error(RuntimeError("boom")) == "예상하지 못한 오류가 났습니다: RuntimeError: boom"
    server = i18n.describe_error(urllib.error.HTTPError("u", 500, "x", None, None))
    assert "HTTPError" in server and not server.startswith("인터넷 연결")  # 서버 오류는 네트워크 탓이 아니다
