"""Player poses (AP10): COCO keypoints of everyone in view on the frames that matter for shots.

Model: yolo26n-pose at the native 1920 px. On game 1086 it found 81 % of the players under
140 px height (s model: 58 %; n at 1280 px: 8 %) at 25 fps on a GTX 1060; see the AP10 report.

Frames (select_frames):
- every EVERY-th frame of the game,
- every frame within +-EVENT_WIN s of an event (makes from baba_stats/events.py),
- every frame within HOOP_WIN s of a ball near a game hoop (rim height, a few rim widths
  beside it): shot attempts, including misses and free throws.

Output, the "poses" contract of baba_stats/schemas.py, one row per person:
frame, track_id (-1 until assign_tracks), kpts (17 x [x, y, conf], COCO order, frame
pixels, float16), conf and xyxy of the pose box, det_idx/det_iou (row of the matching
player box in the detection cache, -1 if none; spectators and coaches have none);
plus fps and covered (every processed frame, so "no row" can mean "nobody seen").

Usage: python -m baba_stats.pose run VIDEO OUT.npz --det CACHE_960.npz --events EVENTS.jsonl
                                     --pan PAN.npz --hall HALL.yaml [--weights W]
       python -m baba_stats.pose assign POSES.npz TRACKS.npz [OUT.npz]
"""
import argparse
import json
import os
import queue
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import yaml

from baba_stats.calibrate import hall_setups, pan_setup

ROOT = Path(__file__).resolve().parents[1]
WEIGHTS = ROOT / "weights/yolo26n-pose.pt"
IMGSZ = 1920            # native width; at 1280 most players under 200 px are missed
CONF = 0.25             # pose box confidence
BATCH = 4
EVERY = 4               # background sampling, frames
EVENT_WIN = 2.0         # s around each event
HOOP_WIN = (-2.0, 1.0)  # s around a ball near a game hoop (the release is before the ball reaches it)
BALL_CONF = 0.3
NEAR_DX = 3.0           # ball near a hoop: |dx| < NEAR_DX rim widths and
NEAR_DY = (-4.0, 0.5)   # dy in this range (negative = above the rim)
PLAYER, BALL = 2, 1
DET_CONF = 0.25         # player boxes of the cache that poses are matched to
MATCH_IOU = 0.3
TRACK_IOU = 0.5
# COCO keypoint indices
NOSE, L_SHO, R_SHO, L_ELB, R_ELB, L_WRI, R_WRI, L_ANK, R_ANK = 0, 5, 6, 7, 8, 9, 10, 15, 16


def iou(a, b):
    """IoU matrix of boxes a (N, 4) and b (M, 4), xyxy."""
    a, b = np.asarray(a, np.float64).reshape(-1, 4), np.asarray(b, np.float64).reshape(-1, 4)
    x1 = np.maximum(a[:, None, 0], b[None, :, 0])
    y1 = np.maximum(a[:, None, 1], b[None, :, 1])
    x2 = np.minimum(a[:, None, 2], b[None, :, 2])
    y2 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    area = lambda x: (x[:, 2] - x[:, 0]) * (x[:, 3] - x[:, 1])
    return inter / np.maximum(area(a)[:, None] + area(b)[None] - inter, 1e-9)


def match(a, b, min_iou):
    """Greedy one-to-one matching by IoU; for each box of a the index in b (-1) and the IoU."""
    m = iou(a, b)
    idx, val = np.full(len(a), -1), np.zeros(len(a))
    if m.size:
        for i, j in zip(*np.unravel_index(np.argsort(-m, axis=None), m.shape)):
            if m[i, j] < min_iou:
                break
            if idx[i] < 0 and j not in idx:
                idx[i], val[i] = j, m[i, j]
    return idx, val


def by_frame(frames, n):
    """Order and start offsets: rows of frame f are order[starts[f]:starts[f + 1]]."""
    order = np.argsort(frames, kind="stable")
    return order, np.searchsorted(frames[order], np.arange(n + 1))


def assign_tracks(pose_frame, pose_xyxy, trk_frame, trk_xyxy, trk_id, min_iou=TRACK_IOU):
    """Track id per pose row: the track box of the same frame with the best IoU (one-to-one), else -1."""
    pose_frame, trk_frame = np.asarray(pose_frame), np.asarray(trk_frame)
    n = int(max(pose_frame.max(initial=-1), trk_frame.max(initial=-1))) + 1
    out = np.full(len(pose_frame), -1, np.int32)
    po, ps = by_frame(pose_frame, n)
    to, ts = by_frame(trk_frame, n)
    for f in np.unique(pose_frame):
        p, t = po[ps[f]:ps[f + 1]], to[ts[f]:ts[f + 1]]
        if len(t):
            j, _ = match(pose_xyxy[p], trk_xyxy[t], min_iou)
            out[p[j >= 0]] = np.asarray(trk_id)[t[j[j >= 0]]]
    return out


def raised_arms(kpts, min_conf=0.3):
    """Per pose (N, 17, 3): a wrist above the nose and its elbow above the shoulder, all four
    points with conf >= min_conf (the shooting or layup arm)."""
    k = np.asarray(kpts, np.float32).reshape(-1, 17, 3)
    out = np.zeros(len(k), bool)
    for wri, elb, sho in ((L_WRI, L_ELB, L_SHO), (R_WRI, R_ELB, R_SHO)):
        ok = (k[:, [wri, elb, sho, NOSE], 2] >= min_conf).all(1)
        out |= ok & (k[:, wri, 1] < k[:, NOSE, 1]) & (k[:, elb, 1] < k[:, sho, 1])
    return out


def ball_near_hoop(det, pan, hall, n):
    """Frames with a ball box near a game hoop of the hall file (mapped into the frame by pan)."""
    m = (det["cls"] == BALL) & (det["conf"] >= BALL_CONF)
    f = det["frame"][m]
    b = det["xyxy"][m]
    keep = f < len(pan["H"])
    f, b = f[keep], b[keep]
    c = np.c_[(b[:, 0] + b[:, 2]) / 2, (b[:, 1] + b[:, 3]) / 2]
    Hi = np.linalg.inv(pan["H"][f].astype(np.float64))
    setup = pan_setup(pan)[f]
    near = np.zeros(len(f), bool)
    for h, s in ((h, s) for s, hs in enumerate(hall_setups(hall)) for h in hs["hoops"]):
        r = np.asarray(h["ref"], np.float64)
        pts = np.array([[*r, 1], [r[0] + 10, r[1], 1], [r[0], r[1] + 10, 1]])  # rim, +x, +y in reference px
        q = Hi @ pts.T
        q = (q[:, :2] / q[:, 2:]).transpose(0, 2, 1)                        # (rows, 3, 2) image px
        ax, ay = (q[:, 1] - q[:, 0]).T
        bx, by = (q[:, 2] - q[:, 0]).T
        rw = h["rim_width"] * np.sqrt(np.abs(ax * by - ay * bx)) / 10       # rim width in image px
        dx, dy = (c[:, 0] - q[:, 0, 0]) / rw, (c[:, 1] - q[:, 0, 1]) / rw
        near |= (setup == s) & (np.abs(dx) < NEAR_DX) & (dy > NEAR_DY[0]) & (dy < NEAR_DY[1])
    near &= pan["ok"][f]
    return np.unique(f[near])


def windows(n, centres, before, after):
    """Bool mask of n frames covering [c - before, c + after] for each centre (frames)."""
    d = np.zeros(n + 1, np.int64)
    c = np.asarray(centres, np.int64)
    np.add.at(d, np.clip(c - before, 0, n), 1)
    np.add.at(d, np.clip(c + after + 1, 0, n), -1)
    return np.cumsum(d)[:n] > 0


def select_frames(n, fps, event_frames=(), hoop_frames=(), every=EVERY):
    sel = np.zeros(n, bool)
    sel[::every] = True
    w = int(round(EVENT_WIN * fps))
    sel |= windows(n, event_frames, w, w)
    sel |= windows(n, hoop_frames, int(round(-HOOP_WIN[0] * fps)), int(round(HOOP_WIN[1] * fps)))
    return sel


def read_selected(cap, sel, queue_size=32):
    """(frame number, image) for the selected frames, decoded in a background thread."""
    q = queue.Queue(queue_size)

    def reader():
        for f in range(len(sel)):
            if not cap.grab():
                break
            if sel[f]:
                good, img = cap.retrieve()
                if good:
                    q.put((f, img))
        q.put(None)
    threading.Thread(target=reader, daemon=True).start()
    while (item := q.get()) is not None:
        yield item


def save_npz(path, **arrays):
    """Write atomically: temp name in the same directory, then rename."""
    tmp = str(path) + ".tmp.npz"
    np.savez_compressed(tmp, **arrays)
    os.replace(tmp, path)


def run(video, out, det_path, events_path, pan_path, hall_path, weights=WEIGHTS, log=print):
    from ultralytics import YOLO
    if not Path(weights).is_file():     # YOLO() would download a missing file into the working directory
        raise FileNotFoundError(weights)
    det = np.load(det_path)
    det = {k: det[k] for k in ("frame", "cls", "conf", "xyxy", "fps", "frames")}
    fps, n = float(det["fps"]), int(det["frames"])
    events = [json.loads(line) for line in open(events_path) if line.strip()]
    hoop_frames = ball_near_hoop(det, np.load(pan_path), yaml.safe_load(open(hall_path)), n)
    sel = select_frames(n, fps, [e["frame"] for e in events], hoop_frames)
    log(f"{sel.sum()} of {n} frames selected ({len(events)} events, {len(hoop_frames)} ball-near-hoop frames)")

    pm = (det["cls"] == PLAYER) & (det["conf"] >= DET_CONF)
    p_rows = np.flatnonzero(pm)
    p_order, p_starts = by_frame(det["frame"][pm], n)
    model = YOLO(str(weights))
    cols = {k: [] for k in ("frame", "kpts", "conf", "xyxy", "det_idx", "det_iou")}
    covered = []
    t0, total = time.time(), int(sel.sum())

    def flush(batch):
        res = model.predict([img for _, img in batch], imgsz=IMGSZ, conf=CONF, verbose=False)
        for (f, _), r in zip(batch, res):
            covered.append(f)
            if not len(r.boxes):
                continue
            box = r.boxes.xyxy.cpu().numpy()
            rows = p_rows[p_order[p_starts[f]:p_starts[f + 1]]]
            j, v = match(box, det["xyxy"][rows], MATCH_IOU)
            cols["frame"].append(np.full(len(box), f, np.int32))
            cols["kpts"].append(r.keypoints.data.cpu().numpy().astype(np.float16))
            cols["conf"].append(r.boxes.conf.cpu().numpy().astype(np.float32))
            cols["xyxy"].append(box.astype(np.float32))
            idx = np.full(len(box), -1, np.int32)
            idx[j >= 0] = rows[j[j >= 0]]
            cols["det_idx"].append(idx)
            cols["det_iou"].append(v.astype(np.float16))

    batch = []
    cap = cv2.VideoCapture(str(video))
    for f, img in read_selected(cap, sel):
        batch.append((f, img))
        if len(batch) == BATCH:
            flush(batch)
            batch = []
            if len(covered) % 4000 == 0:
                el = time.time() - t0
                log(f"{len(covered)}/{total} frames (at {f})  {len(covered) / el:.1f} fps  "
                    f"eta {(total - len(covered)) / len(covered) * el / 3600:.2f} h")
    if batch:
        flush(batch)
    arrays = {k: np.concatenate(v) if v else np.zeros((0,), np.float32) for k, v in cols.items()}
    arrays["track_id"] = np.full(len(arrays["frame"]), -1, np.int32)
    save_npz(out, **arrays, fps=fps, covered=np.array(covered, np.int32))
    log(f"done: {len(covered)} frames, {len(arrays['frame'])} poses in {(time.time() - t0) / 3600:.2f} h")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("video")
    r.add_argument("out")
    for k in ("--det", "--events", "--pan", "--hall"):
        r.add_argument(k, required=True)
    r.add_argument("--weights", default=str(WEIGHTS))
    a = sub.add_parser("assign")
    a.add_argument("poses")
    a.add_argument("tracks")
    a.add_argument("out", nargs="?")
    args = ap.parse_args()
    if args.cmd == "run":
        run(args.video, args.out, args.det, args.events, args.pan, args.hall, args.weights,
            log=lambda s: print(s, flush=True))
    else:
        p = dict(np.load(args.poses))
        t = np.load(args.tracks)
        p["track_id"] = assign_tracks(p["frame"], p["xyxy"], t["frame"], t["xyxy"], t["track_id"])
        save_npz(args.out or args.poses, **p)
        print(f"{(p['track_id'] >= 0).sum()} of {len(p['frame'])} poses got a track id", flush=True)


if __name__ == "__main__":
    main()
