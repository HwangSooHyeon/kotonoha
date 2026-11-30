"""test_jobs의 "프로세스를 죽였다가 다시 켜기"용 자식 프로세스.

    python -m tests.child_job <저장소> <묶음>

작품 분석과 1쪽 번역까지 하고, 3쪽 번역 호출 도중에 os._exit로 죽는다 (정리 코드 없이, kill과 같게).
"""

import os
import sys
from pathlib import Path

from kotonoha.jobs import Runner, enqueue
from kotonoha.library import JobSpec, Library
from kotonoha.typesetting import FontBook

from .fakes import BIBLE, PAGE1, FakeProvider, FakeVision, make_bundle, no_inpaint

KILLED = 9


def main() -> None:
    lib_dir, bundle = Path(sys.argv[1]), Path(sys.argv[2])
    _, dets = make_bundle(bundle)
    lib = Library(lib_dir)
    enqueue(lib, bundle, JobSpec())
    provider = FakeProvider(BIBLE, PAGE1, lambda: os._exit(KILLED))
    Runner(lib, provider, vision=lambda _: FakeVision(dets), fonts=FontBook.for_target, inpaint=no_inpaint).run()
    sys.exit("should have been killed")


if __name__ == "__main__":
    main()
