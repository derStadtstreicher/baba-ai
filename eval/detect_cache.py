"""Run the detector once over a whole video and store every box, for fast offline replays.

For each image size, saves an .npz with one row per box (confidence >= MIN_CONF):
    frame, cls, conf, x1, y1, x2, y2, and for every box the mean BGR colour of the
    20x20 patch at its centre (what the apps use to assign a team).
Video metadata (fps, frame count, size) is stored alongside.

Usage:  python eval/detect_cache.py VIDEO OUT_PREFIX [--weights W] [--imgsz 640 960 1280]
Output: OUT_PREFIX_<imgsz>.npz (written to a temp name first and renamed, so pollers never see a partial file)
"""
import argparse
import os
import time
from pathlib import Path

import cv2
import numpy as np
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parents[1]
MIN_CONF = 0.05
BATCH = 1   # the apps infer one frame at a time; batched inference gives slightly different boxes


def centre_colour(frame, box):
    x1, y1, x2, y2 = box
    cx, cy = int(x1 + x2) // 2, int(y1 + y2) // 2
    h, w = frame.shape[:2]
    patch = frame[max(0, cy - 10):min(h, cy + 10), max(0, cx - 10):min(w, cx + 10)]
    return patch.reshape(-1, 3).mean(0) if patch.size else np.zeros(3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("out_prefix")
    ap.add_argument("--weights", default=str(ROOT / "weights/HBP_active.pt"))
    ap.add_argument("--imgsz", type=int, nargs="+", default=[640, 960, 1280])
    args = ap.parse_args()

    model = YOLO(args.weights)
    cap = cv2.VideoCapture(args.video)
    fps, n = cap.get(cv2.CAP_PROP_FPS), int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    rows = {s: [] for s in args.imgsz}
    idx, frames, t0 = 0, [], time.time()

    def flush():
        for s in args.imgsz:
            for k, res in enumerate(model.predict(frames, imgsz=s, conf=MIN_CONF, verbose=False)):
                b = res.boxes
                if not len(b):
                    continue
                xy = b.xyxy.cpu().numpy()
                rows[s].append(np.column_stack([
                    np.full(len(b), idx - len(frames) + k), b.cls.cpu().numpy(), b.conf.cpu().numpy(), xy,
                    np.array([centre_colour(frames[k], box) for box in xy])]).astype(np.float32))

    while True:
        ok, f = cap.read()
        if ok:
            frames.append(f)
            idx += 1
        if frames and (len(frames) == BATCH or not ok):
            flush()
            frames = []
        if not ok:
            break
        if idx % 3000 == 0:
            rate = idx / (time.time() - t0)
            print(f"{idx}/{n} frames  {rate:.1f} fps  eta {(n - idx) / rate / 3600:.2f} h", flush=True)

    for s, r in rows.items():
        a = np.concatenate(r) if r else np.zeros((0, 10), np.float32)
        out, tmp = f"{args.out_prefix}_{s}.npz", f"{args.out_prefix}_{s}.partial.npz"
        np.savez_compressed(tmp, frame=a[:, 0].astype(np.int32), cls=a[:, 1].astype(np.int8),
                            conf=a[:, 2], xyxy=a[:, 3:7], colour=a[:, 7:10].astype(np.uint8),
                            fps=fps, frames=idx, names=np.array(list(model.names.values())))
        os.replace(tmp, out)
        print(f"imgsz {s}: {len(a)} boxes", flush=True)


if __name__ == "__main__":
    main()
