"""시각 처리 모델 래퍼 (onnxruntime, CPU 기본 — 0단계 검증 3: CoreML은 감지 모델에서 실패, CPU로 충분히 빠름).

- Detector: comic-text-and-bubble-detector (RT-DETR-v2, Apache-2.0). 클래스 0 bubble / 1 text_bubble / 2 text_free
- Baberu: 일본어 인식 (Apache-2.0). 디코드 루프는 공식 onnx_infer.py를 옮겼다.
- GlyphSegmenter: comic-text-mask (MIT, UNet/ResNet-18). 텍스트 영역 crop → 픽셀별 글자 확률
- KoreanOCR: PaddleOCR PP-OCRv5 (Apache-2.0). 줄 감지(DB) + 한국어 인식(CTC) (0단계 검증 5)
- BubbleSegmenter: SAM 2.1 hiera-small int8 (Apache-2.0). 상자·점으로 가리킨 물체(말풍선)의 모양
"""

from __future__ import annotations

import json
import unicodedata

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image

from .. import assets

Box = tuple[float, float, float, float]


def _session(asset: assets.Asset) -> ort.InferenceSession:
    so = ort.SessionOptions()
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    so.log_severity_level = 3
    return ort.InferenceSession(str(assets.path(asset)), so, providers=["CPUExecutionProvider"])


class Detector:
    BUBBLE, TEXT_BUBBLE, TEXT_FREE = 0, 1, 2

    def __init__(self):
        self.s = _session(assets.DETECTOR)

    def __call__(self, img: np.ndarray, min_score: float = 0.3) -> list[tuple[int, float, Box]]:
        """img: RGB uint8. 반환: (클래스, 점수, 원본 좌표 상자)."""
        h, w = img.shape[:2]
        x = cv2.resize(img, (640, 640), interpolation=cv2.INTER_LINEAR).astype(np.float32) / 255.0
        labels, boxes, scores = self.s.run(
            None, {"images": x.transpose(2, 0, 1)[None], "orig_target_sizes": np.array([[w, h]], np.int64)}
        )
        out = []
        for lab, b, s in zip(labels[0], boxes[0], scores[0], strict=True):
            if s >= min_score:
                x0, y0, x1, y1 = (float(v) for v in b)
                out.append((int(lab), float(s), (max(0.0, x0), max(0.0, y0), min(float(w), x1), min(float(h), y1))))
        return out


_MEAN = np.array([0.485, 0.456, 0.406], np.float32)
_STD = np.array([0.229, 0.224, 0.225], np.float32)
_PAST = [f"past_k{i}" for i in range(6)] + [f"past_v{i}" for i in range(6)]


class Baberu:
    """일본어(+영어, 중국어) 글자 인식. 한국어는 지원하지 않는다 (한국어 원문은 M6에서 PP-OCRv5)."""

    def __init__(self):
        self.vis = _session(assets.BABERU_VISION)
        self.pre = _session(assets.BABERU_PREFILL)
        self.stp = _session(assets.BABERU_STEP)
        charset = json.loads(assets.path(assets.BABERU_VOCAB).read_text(encoding="utf-8"))
        self.id2ch = {i + 4: ch for i, ch in enumerate(charset)}
        self.content = {
            i + 4
            for i, ch in enumerate(charset)
            if len(ch) == 1 and ch not in "ーｰ〜~" and unicodedata.category(ch)[0] in "LN"
        }

    def __call__(self, crop: np.ndarray, max_new: int = 256, rep: float = 1.2, cap_c: int = 12, cap_s: int = 16) -> str:
        x = np.asarray(Image.fromarray(crop).resize((224, 224), Image.BICUBIC), np.float32) / 255.0
        x = (x - _MEAN) / _STD
        vis = self.vis.run(["vision_embeds"], {"pixel_values": x.transpose(2, 0, 1)[None]})[0]
        out = self.pre.run(None, {"vision_embeds": vis, "input_ids": np.array([[1]], np.int64)})
        logits, present = out[0][0, -1].astype(np.float64), out[1:]
        seq, toks, pos = [1], [], vis.shape[1] + 1
        for _ in range(max_new):
            for tid in set(seq):  # 반복 벌점
                s = logits[tid]
                logits[tid] = s * rep if s < 0 else s / rep
            last = toks[-1] if toks else 0
            cap = cap_c if last in self.content else cap_s if last > 3 else 0
            if cap:  # 같은 토큰이 너무 길게 이어지지 않게
                run = 0
                for t in reversed(toks):
                    if t != last:
                        break
                    run += 1
                if run >= cap:
                    logits[last] = -np.inf
            nxt = int(np.argmax(logits))
            if nxt == 2:  # 끝
                break
            toks.append(nxt)
            seq.append(nxt)
            feed = {"input_ids": np.array([[nxt]], np.int64), "position_ids": np.array([[pos]], np.int64)}
            feed.update(dict(zip(_PAST, present, strict=True)))
            out = self.stp.run(None, feed)
            logits, present = out[0][0, -1].astype(np.float64), out[1:]
            pos += 1
        return "".join(self.id2ch.get(t, "") for t in toks)


class GlyphSegmenter:
    SIZE = 384

    def __init__(self):
        self.s = _session(assets.TEXT_MASK)

    def __call__(self, crop: np.ndarray) -> np.ndarray:
        """crop: RGB uint8 → 같은 크기의 bool 마스크 (글자 픽셀)."""
        ch, cw = crop.shape[:2]
        sc = self.SIZE / max(ch, cw)
        rw, rh = max(1, round(cw * sc)), max(1, round(ch * sc))
        canvas = np.zeros((self.SIZE, self.SIZE, 3), np.uint8)  # 좌상단 정렬, 남는 곳은 0
        canvas[:rh, :rw] = cv2.resize(crop, (rw, rh), interpolation=cv2.INTER_AREA)
        prob = self.s.run(None, {"image": canvas.transpose(2, 0, 1)[None]})[0][0, 0]
        m = (prob[:rh, :rw] > 0.5).astype(np.uint8)
        return cv2.resize(m, (cw, ch), interpolation=cv2.INTER_NEAREST).astype(bool)


class BubbleSegmenter:
    """SAM 2.1 (onnx-community 변환). 이미지를 한 번 읽고(인코더), 상자마다 그 안의 물체 모양을 낸다(디코더)."""

    SIZE = 1024
    MEAN = np.array([0.485, 0.456, 0.406], np.float32)
    STD = np.array([0.229, 0.224, 0.225], np.float32)

    def __init__(self):
        self.enc = _session(assets.SAM_ENCODER)  # .onnx_data는 같은 폴더에서 onnxruntime이 읽는다
        self.dec = _session(assets.SAM_DECODER)

    @classmethod
    def pixels(cls, crop: np.ndarray) -> np.ndarray:
        """인코더 입력: RGB crop을 비율을 지키지 않고 1024×1024로 줄여 ImageNet 평균·표준편차로 맞춘 1×3×H×W."""
        x = cv2.resize(crop, (cls.SIZE, cls.SIZE)).astype(np.float32) / 255
        return ((x - cls.MEAN) / cls.STD).transpose(2, 0, 1)[None].astype(np.float32)

    @classmethod
    def prompt(cls, shape: tuple[int, ...], box: Box, point: tuple[float, float]) -> dict[str, np.ndarray]:
        """디코더 입력의 상자·점: crop 좌표(x, y)를 1024 좌표로. 점은 물체 안(라벨 1)."""
        h, w = shape[:2]
        sx, sy = cls.SIZE / w, cls.SIZE / h
        return {
            "input_points": np.array([[[[point[0] * sx, point[1] * sy]]]], np.float32),
            "input_labels": np.array([[[1]]], np.int64),
            "input_boxes": np.array([[[box[0] * sx, box[1] * sy, box[2] * sx, box[3] * sy]]], np.float32),
        }

    def __call__(self, crop: np.ndarray, boxes: list[Box], point: tuple[float, float]) -> list[np.ndarray]:
        """crop: RGB uint8. boxes·point: crop 좌표 (point는 물체 안의 한 점). 반환: 상자마다 crop 크기의 bool 마스크."""
        h, w = crop.shape[:2]
        emb = self.enc.run(None, {"pixel_values": self.pixels(crop)})
        out = []
        for b in boxes:
            iou, masks, _ = self.dec.run(None, self.prompt(crop.shape, b, point) | {
                "image_embeddings.0": emb[0], "image_embeddings.1": emb[1], "image_embeddings.2": emb[2],
            })
            best = masks[0, 0, int(iou[0, 0].argmax())]  # 후보 셋 가운데 점수가 가장 높은 것
            out.append(cv2.resize(best, (w, h)) > 0)
        return out


class KoreanOCR:
    """한국어 글자 인식. 텍스트 영역 crop을 줄로 나눠(PP-OCRv5 감지) 줄마다 읽고(CTC) 이어 붙인다."""

    LINE_H = 48

    def __init__(self):
        self.det = _session(assets.PPOCR_DET)
        self.rec = _session(assets.PPOCR_KO_REC)
        words = assets.path(assets.PPOCR_KO_DICT).read_text(encoding="utf-8").splitlines()
        self.chars = ["", *words, " "]  # 0 = CTC 빈칸

    def lines(self, crop: np.ndarray) -> list[tuple[int, int, int, int]]:
        """줄 상자 (y0, x0, y1, x1). 위에서 아래로."""
        h, w = crop.shape[:2]
        sc = min(1.0, 960 / max(h, w))
        nh, nw = max(32, round(h * sc / 32) * 32), max(32, round(w * sc / 32) * 32)
        x = cv2.resize(crop, (nw, nh)).astype(np.float32) / 255
        x = (x - _MEAN) / _STD
        prob = self.det.run(None, {"x": x.transpose(2, 0, 1)[None].astype(np.float32)})[0][0, 0]
        cnts, _ = cv2.findContours((prob > 0.3).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        out = []
        for c in cnts:
            bx, by, bw, bh = cv2.boundingRect(c)
            if bw * bh < 30 or prob[by : by + bh, bx : bx + bw].mean() < 0.5:
                continue
            pad = int(bh * 0.6)  # DB의 unclip을 대신해 넉넉히
            out.append((max(0, int((by - pad) * h / nh)), max(0, int((bx - pad) * w / nw)),
                        min(h, int((by + bh + pad) * h / nh)), min(w, int((bx + bw + pad) * w / nw))))
        return sorted(out)

    def read_line(self, img: np.ndarray) -> str:
        h, w = img.shape[:2]
        if h < 2 or w < 2:
            return ""
        nw = max(8, int(np.ceil(self.LINE_H * w / h)))
        x = cv2.resize(img, (nw, self.LINE_H)).astype(np.float32) / 255
        x = (x - 0.5) / 0.5
        p = self.rec.run(None, {"x": x.transpose(2, 0, 1)[None].astype(np.float32)})[0][0]
        return ctc_decode(p.argmax(axis=1), self.chars)

    def __call__(self, crop: np.ndarray) -> str:
        texts = [self.read_line(crop[y0:y1, x0:x1]) for y0, x0, y1, x1 in self.lines(crop)]
        return " ".join(t.strip() for t in texts if t.strip())


def ctc_decode(idx, chars: list[str]) -> str:
    """CTC: 같은 글자가 이어지면 하나로, 빈칸(0)은 버린다."""
    out, prev = [], -1
    for i in idx:
        i = int(i)
        if i != prev and i != 0 and i < len(chars):
            out.append(chars[i])
        prev = i
    return "".join(out)
