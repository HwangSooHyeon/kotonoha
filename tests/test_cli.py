"""명령줄: 작업 목록과 상태 바꾸기 (AI를 부르지 않는 명령만)."""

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
