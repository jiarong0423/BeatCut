"""Where the person is: face boxes (YuNet) and a body matte (PP-HumanSeg), both run by OpenCV. No GPU, no download."""
from pathlib import Path

import cv2
import numpy as np

import cutout
import machine

MODELS = Path(__file__).resolve().parents[1] / 'models'
FACE = MODELS / 'face_detection_yunet_2023mar.onnx'
BODY = MODELS / 'human_segmentation_pphumanseg_2023mar.onnx'


REACH = 45          # how far (at 240 px) the outline may move from the rough guess


def guided(guide, mask, radius, eps=1e-3):
    """Edge-aware smoothing (guided filter, He et al. 2010): pulls a coarse mask onto the picture's own edges."""
    box = lambda x: cv2.blur(x, (2 * radius + 1, 2 * radius + 1))
    mean_g, mean_m = box(guide), box(mask)
    a = (box(guide * mask) - mean_g * mean_m) / (box(guide * guide) - mean_g * mean_g + eps)
    return box(a) * guide + box(mean_m - a * mean_g)


def carve(picture, mask, faces, side=240):
    """The small body model is rough. GrabCut redraws its outline along the picture's own colours, with the face as a sure hit."""
    h, w = mask.shape
    k = side / min(h, w)
    small = cv2.resize(picture, (round(w * k), round(h * k)), interpolation=cv2.INTER_AREA)
    rough = cv2.resize(mask, (small.shape[1], small.shape[0]))
    label = np.where(rough > 0.5, cv2.GC_PR_FGD, cv2.GC_PR_BGD).astype(np.uint8)
    label[cv2.erode((rough > 0.9).astype(np.uint8), np.ones((15, 15), np.uint8)) > 0] = cv2.GC_FGD
    label[cv2.dilate((rough > 0.1).astype(np.uint8), np.ones((REACH, REACH), np.uint8)) == 0] = cv2.GC_BGD
    for box in faces:
        x0, y0, x1, y1 = (v * k for v in box)
        centre, half = (int((x0 + x1) / 2), int((y0 + y1) / 2)), (max(int((x1 - x0) * 0.42), 1), max(int((y1 - y0) * 0.45), 1))
        cv2.ellipse(label, centre, half, 0, 0, 360, int(cv2.GC_FGD), -1)
    label[:max(int(min(b[1] - (b[3] - b[1]) * 0.55 for b in faces) * k), 0)] = cv2.GC_BGD        # nothing of a person above the hair
    sure = (label == cv2.GC_FGD).any() and ((label == cv2.GC_BGD) | (label == cv2.GC_PR_BGD)).any()
    if not sure:
        return mask
    cv2.setRNGSeed(7)                                                                            # same picture, same outline
    cv2.grabCut(small[..., ::-1].copy(), label, None, np.zeros((1, 65)), np.zeros((1, 65)), 2, cv2.GC_INIT_WITH_MASK)
    solid = ((label == cv2.GC_FGD) | (label == cv2.GC_PR_FGD)).astype(np.uint8)
    count, blobs, stats, _ = cv2.connectedComponentsWithStats(solid, 8)
    if count > 1:                                                                                # drop crumbs, keep every person
        areas = stats[1:, cv2.CC_STAT_AREA]
        solid = np.isin(blobs, 1 + np.flatnonzero(areas >= areas.max() * 0.15)).astype(np.uint8)
    solid = cv2.morphologyEx(solid, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    return cv2.resize(solid.astype(np.float32), (w, h))


def crown(mask, faces):
    """The small model often loses dark hair on a dark background: the head around a found face always counts as person."""
    y, x = np.mgrid[0:mask.shape[0], 0:mask.shape[1]].astype(np.float32)
    for x0, y0, x1, y1 in faces:
        wide, tall = x1 - x0, y1 - y0
        far = ((x - (x0 + x1) / 2) / (wide * 0.62)) ** 2 + ((y - (y0 + y1) / 2 + tall * 0.12) / (tall * 0.72)) ** 2
        mask = np.where(far < 1, np.maximum(mask, 0.95 - 0.4 * far), mask)
    return mask.astype(np.float32)


class Fine:
    """Optional sharper cut-out: any IS-Net style ONNX model (1024 x 1024 in, one map out). Slower; needs onnxruntime."""

    def __init__(self, path, threads=4):
        import onnxruntime
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = threads
        self.net = onnxruntime.InferenceSession(str(path), options, providers=['CPUExecutionProvider'])
        self.name = self.net.get_inputs()[0].name

    def __call__(self, frame, faces):
        height, width = frame.shape[:2]
        x = cv2.resize(frame, (1024, 1024)).astype(np.float32) / 255 - 0.5
        m = self.net.run(None, {self.name: x.transpose(2, 0, 1)[None]})[0][0][0]
        m = cv2.resize((m - m.min()) / max(float(m.max() - m.min()), 1e-6), (width, height))
        count, blobs, stats, _ = cv2.connectedComponentsWithStats((m > 0.5).astype(np.uint8), 8)
        if count > 1:                                               # keep big pieces only; loose crumbs go
            areas = stats[1:, cv2.CC_STAT_AREA]
            keep = np.isin(blobs, 1 + np.flatnonzero(areas >= areas.max() * 0.08)).astype(np.uint8)
            m = m * cv2.dilate(keep, np.ones((9, 9), np.uint8))
        return m


class People:
    EVERY = 2          # run the model on every second frame; optical flow carries the mask over the one between

    def __init__(self, model=None):
        self.fine = Fine(model) if model else None
        self.follow, self.turn = cutout.Follow(), 0
        self.ready = None                                           # exact mask from a plain backdrop, when there is one
        self.detector = machine.face_finder(FACE, (640, 360), 0.8)
        self.body = machine.net(BODY)
        self.points = []

    def faces(self, frame):
        height, width = frame.shape[:2]
        k = 640 / max(width, height)
        size = (round(width * k), round(height * k))
        self.detector.setInputSize(size)
        found = self.detector.detect(cv2.resize(frame[..., ::-1], size))[1]
        sx, sy = width / size[0], height / size[1]
        rows = [] if found is None else found
        self.points = [[(float(f[4 + 2 * j]) * sx, float(f[5 + 2 * j]) * sy) for j in range(5)] for f in rows]
        return [(float(f[0]) * sx, float(f[1]) * sy, float(f[0] + f[2]) * sx, float(f[1] + f[3]) * sy) for f in rows]

    def matte(self, frame):
        """0..1 mask for this frame: model, then OpenCV edges, calmed along the motion."""
        if self.ready is not None:
            return self.ready
        carried = self.follow.carry(frame)
        self.turn += 1
        if carried is not None and self.turn % self.EVERY == 0:
            return self.follow.keep(cutout.refine(frame, carried))
        mask = cutout.refine(frame, self.look(frame))
        if carried is not None:                                     # only soft edge pixels are averaged: real changes pass at once
            near = np.abs(carried - mask) < 0.5
            mask = np.where(near, 0.6 * mask + 0.4 * carried, mask)
        return self.follow.keep(mask)

    def look(self, frame):
        """The model's own answer, 0..1. The long side is read in three overlapping squares."""
        height, width = frame.shape[:2]
        if self.fine:
            return self.fine(frame, None)
        k = 480 / min(height, width)
        small = cv2.resize(frame, (round(width * k), round(height * k)), interpolation=cv2.INTER_AREA)
        h, w = small.shape[:2]
        side, mask = min(h, w), np.zeros((h, w), np.float32)
        ramp = np.clip(np.arange(side, dtype=np.float32) / 60, 0, 1)
        for at in sorted({0, (max(h, w) - side) // 2, max(h, w) - side}):
            region = (slice(at, at + side), slice(0, side)) if h > w else (slice(0, side), slice(at, at + side))
            self.body.setInput(cv2.dnn.blobFromImage(small[region], 1 / 127.5, (192, 192), (127.5,) * 3))
            score = self.body.forward()[0]
            part = score[1] if 0 <= score.min() and score.max() <= 1 else 1 / (1 + np.exp(score[0] - score[1]))
            part = cv2.resize(part.astype(np.float32), (side, side))
            if at > 0:
                part = part * (ramp[:, None] if h > w else ramp)
            if at + side < max(h, w):
                part = part * (ramp[::-1][:, None] if h > w else ramp[::-1])
            mask[region] = np.maximum(mask[region], part)
        keep, faces = self.points, self.faces(small)
        self.points = keep
        if faces:
            mask = crown(carve(small, mask, faces), faces)
        grey = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
        mask = np.clip((guided(grey, mask, 8) - 0.25) / 0.5, 0, 1)
        return cv2.resize(mask, (width, height), interpolation=cv2.INTER_LINEAR)
