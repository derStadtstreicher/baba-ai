"""Second pass around the hoops: high-resolution detection and net motion.

For every frame and every hoop in view, a square crop centred on the hoop is
- run through the detector upscaled (the ball is 2-3x larger in pixels than in the
  full frame), and
- compared with the crop of the previous frame at the hoop's previous position: the mean
  absolute difference per GRID x GRID block is stored, so net motion can be measured in
  any region afterwards.

Where the hoops are, two modes:
- --pan PAN.npz --hall HALL.yaml: the game hoops' reference positions mapped into each
  frame with its pan homography (camera.py); slot k is hoop k of the hall file. Used by
  run_game.py: it needs no hoop detection, so it works where the detector hardly sees the
  game hoops (game 1080: small and side-on at 720p) and never spends crops on wall hoops.
  Crops only for game hoops whose centre is at most a quarter crop outside the frame.
- --det CACHE_960.npz: every hoop box of the full-frame cache (eval/detect_cache.py) with
  conf >= HOOP_CONF, at most MAX_HOOPS per frame; no camera model needed, wall hoops are
  included and are told apart later. Slot k is the k-th hoop of that frame by confidence.
  With five hoops in view a game hoop can lose its crop to the wall hoops (MAX_HOOPS).

Output, one row per box: frame, slot, cls, conf, xyxy (frame pixels); one row per crop:
crop_frame, crop_slot, crop_origin (top-left in the frame), crop_hoop (xyxy of the hoop
box, det mode), motion (GRID x GRID, float16, NaN-free; zero when there was no previous crop).

Usage: python -m baba_stats.hoop_pass VIDEO OUT.npz (--pan PAN.npz --hall HALL.yaml | --det CACHE.npz) [--weights W]
"""
import argparse
import os
import time
from pathlib import Path

import cv2
import numpy as np
import yaml
from ultralytics import YOLO

from baba_stats.calibrate import hall_setups, pan_setup
from baba_stats.camera import to_image

ROOT = Path(__file__).resolve().parents[1]
CROP_REL = 160 / 720    # crop side as a share of the frame height (160 px at 720p, 240 px at 1080p)
IMGSZ = 480         # detector input size for the crop (3x upscale at 720p, 2x at 1080p: same ball size)
GRID = 16           # motion map is GRID x GRID blocks of crop / GRID pixels
MIN_CONF = 0.05
KEEP_CLS = (0, 1)   # hoop, ball (players are not stored)
HOOP, HOOP_CONF, MAX_HOOPS = 0, 0.3, 4      # det mode
LINK = 0.25         # previous crop counts as the same hoop within this share of the crop side


def crop_size(h):
    """Crop side for frame height h, a multiple of GRID."""
    return GRID * max(1, round(CROP_REL * h / GRID))


def crop(frame, cx, cy, size):
    """Square crop centred on (cx, cy), zero-padded where it leaves the frame."""
    h, w = frame.shape[:2]
    x0, y0 = int(round(cx)) - size // 2, int(round(cy)) - size // 2
    out = np.zeros((size, size) + frame.shape[2:], frame.dtype)
    sx0, sy0, sx1, sy1 = max(0, x0), max(0, y0), min(w, x0 + size), min(h, y0 + size)
    if sx1 > sx0 and sy1 > sy0:
        out[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = frame[sy0:sy1, sx0:sx1]
    return out, (x0, y0)


def centres_from_pan(pan, hall):
    """Generator per frame: list of (slot, cx, cy, hoop box or None)."""
    hoops = [np.array([h["ref"] for h in hs["hoops"]], float) for hs in hall_setups(yaml.safe_load(open(hall)))]
    p = np.load(pan)
    for H, ok, s in zip(p["H"], p["ok"], pan_setup(p)):     # the hoops of the frame's camera setup
        yield [(k, x, y, None) for k, (x, y) in enumerate(to_image(H, hoops[s]))] if ok else []


def centres_from_det(cache, n):
    d = np.load(cache)
    m = (d["cls"] == HOOP) & (d["conf"] >= HOOP_CONF)
    fr, conf, xy = d["frame"][m], d["conf"][m], d["xyxy"][m]
    order = np.argsort(fr, kind="stable")
    fr, conf, xy = fr[order], conf[order], xy[order]
    starts = np.searchsorted(fr, np.arange(n + 1))
    for f in range(n):
        s, e = starts[f], starts[f + 1]
        best = np.argsort(-conf[s:e])[:MAX_HOOPS]
        yield [(k, (xy[s + i, 0] + xy[s + i, 2]) / 2, (xy[s + i, 1] + xy[s + i, 3]) / 2, xy[s + i])
               for k, i in enumerate(best)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("out")
    ap.add_argument("--pan")
    ap.add_argument("--hall")
    ap.add_argument("--det")
    ap.add_argument("--weights", default=str(ROOT / "weights/HBP_active.pt"))
    ap.add_argument("--frames", type=int, help="only the first N frames (for tests)")
    a = ap.parse_args()
    if not (a.det or (a.pan and a.hall)):
        ap.error("need --det, or --pan and --hall")

    model = YOLO(a.weights)
    cap = cv2.VideoCapture(a.video)
    n, fps = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)), cap.get(cv2.CAP_PROP_FPS)
    n = min(n, a.frames or n)
    size = crop_size(int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
    centres = centres_from_det(a.det, n) if a.det else centres_from_pan(a.pan, a.hall)
    rows, crops_meta, motion = [], [], []
    prev, prev_gray = [], None      # previous frame: [(cx, cy)], gray image
    t0 = time.time()
    for f, cur in enumerate(centres):
        if f >= n:
            break
        good, frame = cap.read()
        if not good:
            break
        h, w = frame.shape[:2]
        cur = [c for c in cur if -size / 4 < c[1] < w + size / 4 and -size / 4 < c[2] < h + size / 4]
        if not cur:
            prev, prev_gray = [], None
            continue
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        imgs = []
        for k, cx, cy, box in cur:
            c, o = crop(frame, cx, cy, size)
            mo = np.zeros((GRID, GRID), np.float16)
            near = [p for p in prev if abs(p[0] - cx) + abs(p[1] - cy) < LINK * size]
            if near and prev_gray is not None:
                px, py = min(near, key=lambda p: abs(p[0] - cx) + abs(p[1] - cy))
                d = cv2.absdiff(crop(gray, cx, cy, size)[0], crop(prev_gray, px, py, size)[0]).astype(np.float32)
                mo = d.reshape(GRID, size // GRID, GRID, size // GRID).mean((1, 3)).astype(np.float16)
            crops_meta.append([f, k, *o, *(box if box is not None else (np.nan,) * 4)])
            motion.append(mo)
            imgs.append(c)
        for (k, *_), o, res in zip(cur, [m[2:4] for m in crops_meta[-len(cur):]],
                                   model.predict(imgs, imgsz=IMGSZ, conf=MIN_CONF, verbose=False)):
            b = res.boxes
            b = b[np.isin(b.cls.cpu().numpy(), KEEP_CLS)]
            if len(b):
                xy = b.xyxy.cpu().numpy() + np.tile(o, 2)     # frame coordinates
                rows.append(np.column_stack([np.full(len(b), f), np.full(len(b), k),
                                             b.cls.cpu().numpy(), b.conf.cpu().numpy(), xy]).astype(np.float32))
        prev, prev_gray = [(c[1], c[2]) for c in cur], gray
        if (f + 1) % 6000 == 0:
            rate = (f + 1) / (time.time() - t0)
            print(f"{f + 1}/{n} frames  {rate:.1f} fps  eta {(n - f - 1) / rate / 3600:.2f} h", flush=True)
    r = np.concatenate(rows) if rows else np.zeros((0, 8), np.float32)
    cm = np.array(crops_meta, np.float32).reshape(-1, 8)
    tmp = a.out[:-4] + ".partial.npz" if a.out.endswith(".npz") else a.out + ".partial.npz"
    np.savez_compressed(tmp, frame=r[:, 0].astype(np.int32), slot=r[:, 1].astype(np.int8),
                        cls=r[:, 2].astype(np.int8), conf=r[:, 3], xyxy=r[:, 4:8],
                        crop_frame=cm[:, 0].astype(np.int32), crop_slot=cm[:, 1].astype(np.int8),
                        crop_origin=cm[:, 2:4].astype(np.int32), crop_hoop=cm[:, 4:8],
                        motion=np.array(motion, np.float16).reshape(-1, GRID, GRID),
                        crop=size, grid=GRID, imgsz=IMGSZ, fps=fps)
    os.replace(tmp, a.out)
    print(f"done: {len(r)} boxes, {len(cm)} crops", flush=True)


if __name__ == "__main__":
    main()
