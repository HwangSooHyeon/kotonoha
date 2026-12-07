"""말풍선 안 효과음: 작업 실행기에서 말풍선 모양 모델까지 이어지는가, 지운 결과를 언제 다시 쓰는가."""

from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from kotonoha import assets
from kotonoha.jobs import Runner, enqueue
from kotonoha.library import DONE, JobSpec, Library
from kotonoha.pipeline import clean_key
from kotonoha.typesetting import FontBook

from .fakes import BIBLE, PAGE3, FakeProvider, FakeVision, make_bundle, no_inpaint, region

SFX = {"regions": [region(1, kind="sfx", tone="shout", translation="으아아아아아아아")], "missing_regions": []}


@pytest.mark.fonts
def test_runner_cleans_an_sfx_in_a_bubble_with_the_bubble_model(tmp_path):
    root, dets = make_bundle(tmp_path / "vol")  # 1쪽: 말풍선 (100, 150, 500, 650) 안의 글자
    lib = Library(tmp_path / "lib")
    job, _ = enqueue(lib, root, JobSpec(pilot=0))
    calls = []

    def segment(crop, boxes, point):
        calls.append(point)
        m = np.zeros(crop.shape[:2], np.uint8)  # 넓혀 자른 곳의 원점은 (0, 0)
        cv2.ellipse(m, (300, 400), (201, 251), 0, 0, 360, 1, -1)
        return [m > 0, m > 0]

    Runner(lib, FakeProvider(BIBLE, SFX, PAGE3), vision=lambda _: FakeVision(dets), fonts=FontBook.for_target,
           inpaint=no_inpaint, segment=segment, sleep=lambda s: None).run()
    assert lib.job(job.id).status == DONE
    assert len(calls) == 1  # 1쪽의 효과음 하나 (3쪽은 오검출)
    canvas = lib.job_canvases(job.id)[0].canvas
    (r,) = lib.regions(canvas.id)
    t = lib.translation(job.id, r.id)
    assert t.treatment == "replace" and t.clean_method == "fill"
    x0, y0, x1, y1 = t.text_bbox  # 원문 글자 상자보다 긴 번역도 말풍선 안에 (원문 크기에서 줄여서)
    assert 100 < x0 and x1 < 500 and 150 < y0 and y1 < 650
    # 다음에 다시 그릴 때 지운 결과를 다시 써도 되는지 가리는 키에 말풍선이 들어간다
    assert lib.job_canvas(job.id, canvas.id).clean_key == clean_key([r], None, {r.tag: r.bubble_box})
    lib.close()


def test_clean_key_changes_when_the_bubble_erase_changes(monkeypatch):
    regs = [SimpleNamespace(tag=1, glyph_file="g1", box=(10, 10, 50, 50)),
            SimpleNamespace(tag=2, glyph_file="g2", box=(60, 60, 90, 90))]
    plain = clean_key(regs, None)
    assert clean_key(regs, None, {}) == plain
    from kotonoha import pipeline
    monkeypatch.setattr(pipeline, "GLYPH_ERASE_V", 3)
    assert clean_key(regs, None) != plain  # 글자 마스크로 지우는 방식이 바뀌었다: 다시 지운다
    monkeypatch.setattr(pipeline, "GLYPH_ERASE_V", 2)
    have = [False]
    monkeypatch.setattr(assets, "missing", lambda files: [] if have[0] else list(files))
    # 바꾸지 않는 영역(지우기가 지키는 글자)이 바뀌어도 다시 지운다
    other = SimpleNamespace(tag=3, glyph_file="g3", box=(5, 5, 9, 9))
    assert clean_key(regs, None, None, [other]) != plain
    assert clean_key(regs, None, None, [SimpleNamespace(tag=3, glyph_file="g3", box=(5, 5, 9, 12))]) \
        != clean_key(regs, None, None, [other])
    without = clean_key(regs, None, {2: (55, 55, 95, 95)})
    assert without != plain  # 효과음이 되어 말풍선을 통째로 지운다
    assert clean_key(regs, None, {2: (50, 50, 99, 99)}) != without  # 말풍선 상자가 바뀌었다
    have[0] = True
    assert clean_key(regs, None, {2: (55, 55, 95, 95)}) != without  # 말풍선 모델을 나중에 받았다
