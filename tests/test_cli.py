"""명령줄: 작업 목록과 상태 바꾸기 (AI를 부르지 않는 명령만)."""

import os
import subprocess
import sys

from kotonoha.cli import main
from kotonoha.library import PAUSED, JobSpec, Library

from .fakes import make_bundle


def test_jobs_pause_resume_cancel(tmp_path, capsys):
    lib_dir = tmp_path / "lib"
    assert main(["--library", str(lib_dir), "jobs"]) == 0
    assert "작업이 없습니다" in capsys.readouterr().out

    root, _ = make_bundle(tmp_path / "vol")
    lib = Library(lib_dir)
    job = lib.create_job(lib.add_bundle(root).id, JobSpec(), tmp_path / "vol [ko]")
    assert main(["--library", str(lib_dir), "pause", str(job.id)]) == 0
    assert lib.job(job.id).status == PAUSED
    main(["--library", str(lib_dir), "jobs"])
    out = capsys.readouterr().out
    assert f"#{job.id}" in out and "일시정지" in out and "번역 0/3" in out
    assert main(["--library", str(lib_dir), "resume", str(job.id)]) == 0
    assert main(["--library", str(lib_dir), "cancel", str(job.id)]) == 0
    assert main(["--library", str(lib_dir), "resume", str(job.id)]) == 1  # 취소한 작업은 다시 시작하지 않는다
    assert main(["--library", str(lib_dir), "pause", "999"]) == 1
    lib.close()


def test_korean_output_survives_a_non_utf8_redirect(tmp_path):
    """윈도우에서 출력을 파일로 돌리면 cp1252로 써서 한국어에서 죽었다 (M2 윈도우 CI에서 발견)."""
    env = os.environ | {"PYTHONIOENCODING": "cp1252"}
    p = subprocess.run([sys.executable, "-m", "kotonoha.cli", "--library", str(tmp_path / "lib"), "jobs"],
                       check=False, capture_output=True, env=env)
    assert p.returncode == 0, p.stderr
    assert "작업이 없습니다" in p.stdout.decode("utf-8")
