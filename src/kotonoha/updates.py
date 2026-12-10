"""새 버전 확인과 업데이트 (product-decisions "자동 업데이트").

    u = Updater(current="1.0.0")
    u.check()                       # GitHub Releases의 최신 릴리스. 더 새것이면 state=available
    u.download()                    # 이 운영체제용 설치 파일을 받아 체크섬을 확인한다 (뒤에서)
    u.install(busy, quit)           # 설치 파일을 열고 앱을 닫는다. 번역 작업이 돌고 있으면 끝날 때까지 미룬다
                                    # (Linux: 지금 쓰는 AppImage 파일을 새것으로 바꿔 끼우고 앱을 다시 켠다)

- 앱을 켤 때 한 번 확인한다(설정에서 끌 수 있다). 보내는 것은 일반 웹 요청뿐이다(계정·작품 정보 없음).
- 설치 파일: macOS `Kotonoha-<버전>-macos-arm64.dmg`, Windows `Kotonoha-<버전>-windows-x64-setup.exe`,
  Linux `Kotonoha-<버전>-linux-x86_64.AppImage`. 릴리스의 `SHA256SUMS.txt`로 확인한다.
  포터블(설치하지 않은) Windows 판, 폴더에 쓸 수 없는 AppImage, 개발 실행은 릴리스 페이지를 연다.
- Linux는 같은 경로의 파일을 바꾼다(이름은 그대로): 바로가기·AppImageLauncher가 가리키는 곳이 바뀌지 않게.
- 받는 곳은 KOTONOHA_UPDATE_URL(릴리스 API 주소)로 바꿀 수 있다 (시험용).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from collections.abc import Callable
from pathlib import Path

from .i18n import describe_error, tr

REPO = "HwangSooHyeon/kotonoha"
RELEASES = f"https://github.com/{REPO}/releases"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
UA = "Kotonoha-updater"


def parse_version(v: str) -> tuple:
    """'v1.2.0-rc.1' → (1, 2, 0, 0, 1): 정식판이 같은 번호의 rc보다 새것이 되게 (0 = 시험판, 1 = 정식판)."""
    m = re.match(r"v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:[-.]?(a|b|rc|alpha|beta)\.?(\d+)?)?", v.strip())
    if not m:
        return (0,)
    major, minor, patch = (int(x or 0) for x in m.group(1, 2, 3))
    pre = m.group(4)
    return (major, minor, patch, 0 if pre else 1, int(m.group(5) or 0))


def newer(latest: str, current: str) -> bool:
    return parse_version(latest) > parse_version(current)


def asset_name(version: str, platform: str = sys.platform) -> str | None:
    v = version.lstrip("v")
    if platform == "darwin":
        return f"Kotonoha-{v}-macos-arm64.dmg"
    if platform == "win32":
        return f"Kotonoha-{v}-windows-x64-setup.exe"
    if platform.startswith("linux"):
        return f"Kotonoha-{v}-linux-x86_64.AppImage"
    return None


def installed() -> bool:
    """설치 파일로 설치한 앱인가 (그래야 설치 파일로 바꿀 수 있다). 개발 실행과 Windows 포터블은 아니다."""
    if not getattr(sys, "frozen", False):
        return False
    if sys.platform == "win32":
        return (Path(sys.executable).parent / "unins000.exe").exists()  # Inno Setup이 남기는 제거 프로그램
    if sys.platform.startswith("linux"):
        return appimage() is not None
    return sys.platform == "darwin"


def appimage() -> Path | None:
    """지금 켜진 AppImage 파일 (AppImage 런타임이 APPIMAGE·APPDIR에 넣는다). 그 폴더에 쓸 수 있어야 바꿔 끼울 수 있다.
    이 앱이 그 AppImage 안(APPDIR)에서 돌 때만: 다른 AppImage 앱(의 터미널)에서 물려받은 APPIMAGE로 남의 파일을 덮지 않게."""
    p, appdir = os.environ.get("APPIMAGE"), os.environ.get("APPDIR")
    if not p or not appdir or not Path(p).is_file() or not os.access(Path(p).parent, os.W_OK):
        return None
    try:
        Path(sys.executable).resolve().relative_to(Path(appdir).resolve())
    except ValueError:
        return None
    return Path(p)


def replace_appimage(new: Path, target: Path, pid: int | None = None) -> None:
    """받은 AppImage로 target을 바꾸고, 이 앱(pid)이 끝나면 새것을 켠다.
    같은 폴더에 먼저 복사한 뒤 이름을 바꾼다(한 번에 바뀐다). 켜진 옛 파일은 이미 열려 있어 그대로 돈다."""
    tmp = target.with_name(f".{target.name}.new")
    try:
        shutil.copyfile(new, tmp)
        os.chmod(tmp, 0o755)
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)  # 디스크가 찼을 때 등: 큰 임시 파일을 남기지 않는다
        raise
    pid = os.getpid() if pid is None else pid
    # 옛 앱이 닫힌 뒤에 켠다 (서재를 두 앱이 같이 열지 않게). 앱을 닫은 뒤에도 남도록 새 세션으로
    subprocess.Popen(["/bin/sh", "-c", 'while kill -0 "$1" 2>/dev/null; do sleep 0.5; done; exec "$2"', "kotonoha-update",
                      str(pid), str(target)], start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _get(url: str, timeout: float = 15) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


class Updater:
    def __init__(self, current: str, folder: Path, on_change: Callable[[], None] = lambda: None,
                 api: str | None = None, platform: str = sys.platform,
                 opener: Callable[[Path], None] | None = None, is_installed: Callable[[], bool] = installed):
        self.current, self.folder, self.on_change = current, Path(folder), on_change
        self.api = api or os.environ.get("KOTONOHA_UPDATE_URL") or API
        self.platform = platform
        self.opener = opener or _open
        self.is_installed = is_installed
        # idle | checking | none(최신) | available | downloading | ready(받음) | waiting(작업이 끝나길) | installing | failed
        self.state = "idle"
        self.error = ""
        self.latest: dict = {}
        self.file: Path | None = None
        self.done_bytes = self.total_bytes = 0
        self.checked_at: float | None = None
        self._lock = threading.Lock()

    def to_dict(self) -> dict:
        return {"state": self.state, "error": self.error, "current": self.current, "checked_at": self.checked_at,
                "latest": {k: self.latest.get(k) for k in ("version", "url", "notes", "published_at")} if self.latest
                else None, "done_bytes": self.done_bytes, "total_bytes": self.total_bytes,
                "can_install": self._asset() is not None and self.is_installed()}

    def _set(self, state: str, error: str = "") -> None:
        self.state, self.error = state, error
        self.on_change()

    def check(self) -> dict:
        """최신 릴리스를 본다 (몇 초). 네트워크가 없으면 failed로 두고 조용히 넘어간다."""
        with self._lock:
            if self.state in ("downloading", "waiting", "installing"):
                return self.to_dict()
            self._set("checking")
            try:
                d = json.loads(_get(self.api))
            except urllib.error.HTTPError as e:
                self.checked_at = time.time()
                if e.code == 404:  # 아직 릴리스가 없다
                    self._set("none")
                else:
                    self._set("failed", tr("새 버전을 확인하지 못했습니다: {e}", "Couldn't check for updates: {e}",
                                           "新しいバージョンを確認できませんでした: {e}", e=e))
                return self.to_dict()
            except Exception as e:  # noqa: BLE001 — 오프라인 등: 다음에 다시
                self.checked_at = time.time()
                self._set("failed", tr("새 버전을 확인하지 못했습니다: {e}", "Couldn't check for updates: {e}",
                                       "新しいバージョンを確認できませんでした: {e}", e=describe_error(e)))
                return self.to_dict()
            self.checked_at = time.time()
            version = str(d.get("tag_name") or "").lstrip("v")
            assets = {a.get("name"): a.get("browser_download_url") for a in d.get("assets") or []}
            self.latest = {"version": version, "url": d.get("html_url") or RELEASES, "notes": (d.get("body") or "")[:4000],
                           "published_at": d.get("published_at"), "assets": assets}
            self._set("available" if version and newer(version, self.current) else "none")
            return self.to_dict()

    def _asset(self) -> str | None:
        name = asset_name(self.latest.get("version", ""), self.platform) if self.latest else None
        return self.latest.get("assets", {}).get(name) if name else None

    def download(self) -> None:
        """설치 파일을 뒤에서 받는다. 설치 파일이 없거나 설치판이 아니면 릴리스 페이지를 연다."""
        if self.state not in ("available", "failed") or not self.latest:
            return
        url = self._asset()
        if url is None or not self.is_installed():
            webbrowser.open(self.latest.get("url") or RELEASES)
            return
        self._set("downloading")
        threading.Thread(target=self._download, args=(url,), name="kotonoha-update", daemon=True).start()

    def _download(self, url: str) -> None:
        name = url.rsplit("/", 1)[-1]
        dest = self.folder / name
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            sums = self.latest.get("assets", {}).get("SHA256SUMS.txt")
            expected = None
            if sums:
                for line in _get(sums).decode("utf-8", "replace").splitlines():
                    parts = line.split()
                    if len(parts) == 2 and parts[1].lstrip("*") == name:
                        expected = parts[0].lower()
            if expected is None:
                raise ValueError(tr("릴리스에 체크섬이 없습니다", "The release has no checksum", "リリースにチェックサムがありません"))
            tmp = dest.with_name(f".{name}.part")
            h = hashlib.sha256()
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r, tmp.open("wb") as out:
                self.total_bytes = int(r.headers.get("Content-Length") or 0)
                self.done_bytes = 0
                last = 0.0
                while chunk := r.read(1 << 20):
                    out.write(chunk)
                    h.update(chunk)
                    self.done_bytes += len(chunk)
                    if time.monotonic() - last > 0.5:
                        last = time.monotonic()
                        self.on_change()
            if h.hexdigest() != expected:
                tmp.unlink(missing_ok=True)
                raise ValueError(tr("받은 파일의 체크섬이 맞지 않습니다", "The download's checksum doesn't match",
                                    "ダウンロードしたファイルのチェックサムが一致しません"))
            os.replace(tmp, dest)
            self.file = dest
            self._set("ready")
        except Exception as e:  # noqa: BLE001
            self._set("failed", tr("업데이트를 받지 못했습니다: {e}", "Couldn't download the update: {e}",
                                   "アップデートをダウンロードできませんでした: {e}", e=e))

    def install(self, busy: Callable[[], bool], quit_app: Callable[[], None] | None) -> None:
        """설치 파일을 열고 앱을 닫는다. 번역 작업이 돌고 있으면 끝날 때까지 기다렸다가 한다."""
        if self.state not in ("ready", "waiting") or self.file is None:
            return
        if busy():
            self._set("waiting")

            def wait() -> None:
                while busy():
                    time.sleep(5)
                    if self.state != "waiting":  # 그새 취소
                        return
                self._install(quit_app)

            threading.Thread(target=wait, name="kotonoha-update-wait", daemon=True).start()
            return
        self._install(quit_app)

    def cancel_wait(self) -> None:
        if self.state == "waiting":
            self._set("ready")

    def _install(self, quit_app: Callable[[], None] | None) -> None:
        self._set("installing")
        try:
            self.opener(self.file)
        except Exception as e:  # noqa: BLE001
            self._set("failed", tr("업데이트를 설치하지 못했습니다: {e}", "Couldn't install the update: {e}",
                                   "アップデートをインストールできませんでした: {e}", e=e))
            return
        if quit_app is not None:  # Windows 설치 프로그램이 파일을 바꾸려면 앱이 닫혀 있어야 한다. macOS는 새 앱을 끌어다 놓는다.
            quit_app()            # Linux는 바꿔 끼운 새 AppImage가 이 앱이 닫히길 기다렸다 켜진다


def _open(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(str(path))  # 우리가 받고 체크섬을 확인한 설치 파일
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    elif (target := appimage()) is not None:
        replace_appimage(path, target)
    else:
        subprocess.Popen(["xdg-open", str(path)])
