"""Player tracks with court positions and team colours (AP6).

Works on cached detections (eval/detect_cache.py), the pan homographies (camera.py) and the
hall file (calibrate.py); CPU only.

Steps:
1. ByteTrack-style association of the player boxes, frame by frame. Track boxes are carried
   into the next frame with the pan homographies (inv(H_t) @ H_t-1), so camera pans do not
   break the IoU match. High-confidence boxes are matched first, then low-confidence boxes
   keep existing tracks alive. All tracks end at a hard cut.
2. Court position: the feet point (bottom centre of the box) -> reference view (pan H) ->
   court metres (floor of the hall's camera model of the frame's camera setup: camera_refined
   if the hall file has one, see shots.py --save-camera); NaN where the pan failed. --reproject recomputes only this
   column of an existing tracks file (same rows and track ids), e.g. after a camera refit.
3. Team colour: every STEP-th frame is decoded; each tracked box whose torso is not covered by
   another box gives Lab histograms of three crops (torso, shorts, lower legs; the referees'
   long black trousers set them apart from a light team whose shirts are like theirs, game
   1054) and the torso's median Lab colour; k-means on the histograms into 3 clusters.
   Hand labels of 120 tracks per game: players right 1054 62 -> 84 of 90, 1038 84 -> 88 of 95,
   referees 14/15 and 14/16. Known limit (game 1080, 720p): spectators and staff in dark blue
   take the third cluster and the referees (grey shirts, black trousers) join the black team. The brightest
   cluster is team1, the next most frequent team2, the third referee. Each track takes the
   majority label of its samples (unknown without a clear majority).
   White balance: the a, b of each frame are shifted so that the frame's median a, b match the
   video's (median over WB_FRAMES frames). Game 1054's camera changed its white balance at the
   halftime cut (frame median b 144 -> 133), and k-means then split both teams by half instead of
   the teams from each other. Colour samples saved before this (--colours) are not corrected.

Output: tracks NPZ (baba_stats/schemas.py, kind "tracks"), plus colour_lab (cluster centres,
in the order team1, team2, referee).

Usage: python -m baba_stats.tracking CACHE_PREFIX PAN.npz HALL.yaml VIDEO OUT.npz
                                     [--step 6] [--colours COLOURS.npz]
       python -m baba_stats.tracking --reproject TRACKS.npz PAN.npz HALL.yaml OUT.npz
"""
import argparse
import os
import sys
import time

import cv2
import numpy as np
import yaml
from scipy.optimize import linear_sum_assignment

from baba_stats.calibrate import cameras_from_hall, map_rows, pan_setup

PLAYER = 2
DET_SIZE = 960              # detection cache used
LOW_CONF = 0.1              # boxes below this are ignored
HIGH_CONF = 0.5             # first association round
NEW_CONF = 0.6              # an unmatched box starts a track
MATCH_IOU = 0.2             # minimum IoU, first round
LOW_IOU = 0.4               # minimum IoU, second round (low-confidence boxes)
BUFFER_S = 1.0              # seconds a lost track can be found again
MIN_LEN_S = 0.5             # shorter tracks are dropped
VEL_ALPHA = 0.3             # smoothing of the box velocity
STEP = 6                    # every STEP-th frame is decoded for colours
SAMPLE_CONF = 0.5           # colour samples only from confident boxes ...
SAMPLE_MIN_H = 60           # ... at least this many pixels tall
MAX_COVER = 0.15            # ... whose torso is covered by other boxes at most this much
TORSO = (0.3, 0.15, 0.7, 0.45)   # torso crop as shares of the box (x0, y0, x1, y1)
BODY = (TORSO, (0.3, 0.47, 0.7, 0.62), (0.3, 0.7, 0.7, 0.88))   # torso, shorts, lower legs
COVER_CONF = 0.3            # boxes that count as covering a torso
# Lab histogram bin edges (OpenCV 8-bit Lab: a, b centred at 128)
HIST_EDGES = ((50, 100, 150, 200), (130, 138), (118, 126, 134, 142))
N_BINS = int(np.prod([len(e) + 1 for e in HIST_EDGES]))
K = 3                       # two teams and the referees
MIN_SHARE = 0.5             # a track's team needs more than this share of its colour samples
WB_FRAMES = 60              # frames spread over the video for its median a, b (white balance)
WB_SIZE = (480, 270)        # frames are scaled down to this for their median a, b


def iou(a, b):
    """IoU matrix of boxes a (N, 4) and b (M, 4)."""
    x0 = np.maximum(a[:, None, 0], b[None, :, 0])
    y0 = np.maximum(a[:, None, 1], b[None, :, 1])
    x1 = np.minimum(a[:, None, 2], b[None, :, 2])
    y1 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(x1 - x0, 0, None) * np.clip(y1 - y0, 0, None)
    area = lambda x: (x[:, 2] - x[:, 0]) * (x[:, 3] - x[:, 1])
    return inter / (area(a)[:, None] + area(b)[None, :] - inter + 1e-9)


def warp_boxes(M, boxes):
    """Move boxes by the homography M (corner points; fine for small inter-frame motion)."""
    if len(boxes) == 0:
        return boxes
    p = np.concatenate([boxes[:, :2], boxes[:, 2:]])
    q = np.column_stack([p, np.ones(len(p))]) @ M.T
    q = q[:, :2] / q[:, 2:]
    return np.column_stack([q[:len(boxes)], q[len(boxes):]])


def assign(tracks, dets, min_iou):
    """Pairs (track row, det row) maximising IoU, each pair at least min_iou."""
    if len(tracks) == 0 or len(dets) == 0:
        return []
    m = iou(tracks, dets)
    r, c = linear_sum_assignment(-m)
    return [(i, j) for i, j in zip(r, c) if m[i, j] >= min_iou]


class ByteTracker:
    """Minimal ByteTrack on boxes in image pixels; ids start at 0."""

    def __init__(self, fps):
        self.buffer = int(round(BUFFER_S * fps))
        self.reset()
        self.next_id = 0

    def reset(self):
        self.box = np.zeros((0, 4))
        self.vel = np.zeros((0, 4))
        self.ids = np.zeros(0, int)
        self.last = np.zeros(0, int)

    def update(self, f, boxes, conf, M=None):
        """Boxes of frame f; M moves image points of frame f-1 to frame f. Returns track id per box (-1: none)."""
        if M is not None:
            self.box = warp_boxes(M, self.box)
        pred = self.box + self.vel
        out = np.full(len(boxes), -1)
        hi, lo = np.flatnonzero(conf >= HIGH_CONF), np.flatnonzero(conf < HIGH_CONF)
        matched_t = set()
        for i, j in assign(pred, boxes[hi], MATCH_IOU):
            out[hi[j]] = i
            matched_t.add(i)
        active = np.array([i for i in range(len(pred)) if i not in matched_t and self.last[i] == f - 1], int)
        for i, j in assign(pred[active], boxes[lo], LOW_IOU):
            out[lo[j]] = active[i]
            matched_t.add(active[i])
        for j, i in enumerate(out):
            if i >= 0:
                v = boxes[j] - self.box[i]
                self.vel[i] = VEL_ALPHA * v + (1 - VEL_ALPHA) * self.vel[i] if self.last[i] == f - 1 else 0
                self.box[i], self.last[i] = boxes[j], f
        unmatched = np.flatnonzero(np.array([i not in matched_t for i in range(len(pred))], bool))
        self.box[unmatched] = pred[unmatched]           # lost tracks coast on their velocity
        self.vel[unmatched] *= 0.9
        new = [j for j in range(len(boxes)) if out[j] < 0 and conf[j] >= NEW_CONF]
        if new:
            self.box = np.vstack([self.box, boxes[new]])
            self.vel = np.vstack([self.vel, np.zeros((len(new), 4))])
            self.ids = np.r_[self.ids, np.arange(self.next_id, self.next_id + len(new))]
            self.last = np.r_[self.last, np.full(len(new), f)]
            out[new] = np.arange(len(self.ids) - len(new), len(self.ids))
            self.next_id += len(new)
        res = np.full(len(boxes), -1)
        res[out >= 0] = self.ids[out[out >= 0]]
        keep = f - self.last <= self.buffer
        self.box, self.vel, self.ids, self.last = self.box[keep], self.vel[keep], self.ids[keep], self.last[keep]
        return res


def track(frame, xyxy, conf, n, fps, Hs=None, ok=None, cuts=()):
    """Track ids for detection rows sorted by frame (-1: not in a track)."""
    starts = np.searchsorted(frame, np.arange(n + 1))
    cuts = set(int(c) for c in cuts)
    tr = ByteTracker(fps)
    tid = np.full(len(frame), -1)
    for f in range(n):
        if f in cuts:
            tr.reset()
        M = None
        if Hs is not None and f > 0 and ok[f] and ok[f - 1]:
            M = np.linalg.solve(Hs[f], Hs[f - 1])
        s, e = starts[f], starts[f + 1]
        tid[s:e] = tr.update(f, xyxy[s:e].astype(np.float64), conf[s:e], M)
    # drop short tracks
    ids, counts = np.unique(tid[tid >= 0], return_counts=True)
    short = ids[counts < MIN_LEN_S * fps]
    tid[np.isin(tid, short)] = -1
    return tid


def court_positions(frame, xyxy, Hs, ok, cam, setup=None):
    """Feet points -> court metres; NaN where the pan homography failed. cam: a Camera, or a list
    of one per camera setup with setup (per video frame, camera.py) saying which."""
    cams = cam if isinstance(cam, (list, tuple)) else [cam]
    feet = np.column_stack([(xyxy[:, 0] + xyxy[:, 2]) / 2, xyxy[:, 3]]).astype(np.float64)
    out = np.full((len(frame), 2), np.nan)
    good = np.flatnonzero(ok[frame])
    if len(good):
        ref = map_rows(Hs, frame[good], feet[good])
        s = setup[frame[good]] if setup is not None else np.zeros(len(good), int)
        for k, c in enumerate(cams):
            out[good[s == k]] = c.floor(ref[s == k])[:, :2]
    return out


def torso_rect(b, part=TORSO):
    x0, y0, x1, y1 = b
    w, h = x1 - x0, y1 - y0
    return np.array([x0 + part[0] * w, y0 + part[1] * h, x0 + part[2] * w, y0 + part[3] * h])


def covered(rect, others):
    """Share of rect covered by the other boxes (summed, so overlaps among them count twice)."""
    if len(others) == 0:
        return 0.0
    ix = np.clip(np.minimum(rect[2], others[:, 2]) - np.maximum(rect[0], others[:, 0]), 0, None)
    iy = np.clip(np.minimum(rect[3], others[:, 3]) - np.maximum(rect[1], others[:, 1]), 0, None)
    return float((ix * iy).sum() / max((rect[2] - rect[0]) * (rect[3] - rect[1]), 1e-9))


def frame_ab(img):
    """Median a, b of the frame (OpenCV 8-bit Lab)."""
    lab = cv2.cvtColor(cv2.resize(img, WB_SIZE, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2Lab)
    return np.median(lab.reshape(-1, 3)[:, 1:], axis=0)


def video_ab(video, n=WB_FRAMES):
    """Median over n frames spread over the video of their median a, b: the white balance target."""
    cap = cv2.VideoCapture(video)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    abs_ = []
    for f in np.linspace(0, total - 1, n + 2)[1:-1].astype(int):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(f))
        ok, img = cap.read()
        if ok:
            abs_.append(frame_ab(img))
    return np.median(abs_, axis=0) if abs_ else np.array([128.0, 128.0])


def torso_colour(img, rect, shift=(0, 0)):
    """Median Lab and Lab histogram (HIST_EDGES, shares) of the crop, or None if it is empty.
    shift is added to a, b first (white balance)."""
    x0, y0, x1, y1 = np.round(rect).astype(int)
    h, w = img.shape[:2]
    x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, w), min(y1, h)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    lab = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2Lab).reshape(-1, 3).astype(np.int16)
    lab[:, 1:] = np.clip(lab[:, 1:] + np.round(shift).astype(np.int16), 0, 255)
    idx = 0
    for c, edges in enumerate(HIST_EDGES):
        idx = idx * (len(edges) + 1) + np.searchsorted(edges, lab[:, c], side="right")
    hist = np.bincount(idx, minlength=N_BINS) / len(lab)
    return np.median(lab, axis=0), hist


def body_colour(img, box, shift=(0, 0)):
    """Median Lab of the torso and the histograms of the BODY crops, concatenated
    (len(BODY) * N_BINS), or None if a crop is empty."""
    parts = [torso_colour(img, torso_rect(box, part), shift) for part in BODY]
    if any(p is None for p in parts):
        return None
    return parts[0][0], np.concatenate([p[1] for p in parts])


def sample_colours(video, frame, xyxy, conf, step=STEP, log=print):
    """Torso colours of confident, uncovered boxes on every step-th frame, white-balanced to the
    video's median a, b. Returns (row index, median Lab (N, 3), histograms (N, len(BODY) * N_BINS))."""
    starts = np.searchsorted(frame, np.arange(int(frame.max()) + 2))
    target = video_ab(video)
    log(f"  white balance target a, b {np.round(target).astype(int).tolist()}")
    cap = cv2.VideoCapture(video)
    rows, meds, hists, t0 = [], [], [], time.time()
    f = 0
    while True:
        if f % step:
            if not cap.grab():
                break
            f += 1
            continue
        ok, img = cap.read()
        if not ok or f + 1 >= len(starts):
            break
        s, e = starts[f], starts[f + 1]
        boxes = xyxy[s:e].astype(np.float64)
        shift = target - frame_ab(img) if e > s else (0, 0)
        for k in range(e - s):
            if conf[s + k] < SAMPLE_CONF or boxes[k, 3] - boxes[k, 1] < SAMPLE_MIN_H:
                continue
            rect = torso_rect(boxes[k])
            others = boxes[[j for j in range(e - s) if j != k and conf[s + j] >= COVER_CONF]]
            if covered(rect, others) > MAX_COVER:
                continue
            c = body_colour(img, boxes[k], shift)
            if c is not None:
                rows.append(s + k)
                meds.append(c[0])
                hists.append(c[1])
        if f % (step * 5000) == 0:
            log(f"  frame {f}: {len(rows)} colour samples, {time.time() - t0:.0f} s")
        f += 1
    return (np.array(rows, int), np.array(meds, np.float32).reshape(-1, 3),
            np.array(hists, np.float32).reshape(-1, len(BODY) * N_BINS))


def cluster_colours(hists, lab, k=K, seed=0):
    """k-means on the square roots of the histograms (Hellinger distance).
    Returns (labels 0=team1, 1=team2, 2.. others; mean median Lab per cluster in that order).
    The two biggest clusters are the teams, the brighter one team1."""
    cv2.setRNGSeed(seed)
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 100, 1e-4)
    _, lab_k, _ = cv2.kmeans(np.sqrt(hists).astype(np.float32), k, None, crit, 5, cv2.KMEANS_PP_CENTERS)
    lab_k = lab_k.ravel()
    sizes = np.bincount(lab_k, minlength=k)
    centres = np.array([lab[lab_k == c].mean(0) if sizes[c] else np.zeros(3) for c in range(k)])
    order = np.argsort(-sizes)
    teams = sorted(order[:2], key=lambda c: -centres[c, 0])
    order = np.r_[teams, order[2:]]
    remap = np.empty(k, int)
    remap[order] = np.arange(k)
    return remap[lab_k], centres[order]


def track_teams(tid, sample_rows, sample_labels, names=("team1", "team2", "referee")):
    """Majority label per track, spread to all its rows; 'unknown' without a clear majority."""
    team = np.full(len(tid), "unknown", dtype="<U7")
    ids, inv = np.unique(tid[sample_rows], return_inverse=True)
    votes = np.zeros((len(ids), len(names)), int)
    np.add.at(votes, (inv, sample_labels), 1)
    best = votes.argmax(1)
    clear = votes.max(1) > MIN_SHARE * votes.sum(1)
    if len(ids) == 0:
        return team
    pos = np.searchsorted(ids, tid).clip(0, len(ids) - 1)
    hit = (ids[pos] == tid) & clear[pos]
    team[hit] = np.array(names)[best[pos[hit]]]
    return team


def save_npz(path, **arrays):
    """Atomic write: temp file in the same directory, then rename."""
    tmp = os.path.join(os.path.dirname(os.path.abspath(path)), "." + os.path.basename(path) + ".tmp.npz")
    np.savez_compressed(tmp, **arrays)
    os.replace(tmp, path)


def reproject(tracks, Hs, ok, cam, setup=None):
    """Copy of a tracks dict with court_xy from cam (court_positions); every other column unchanged."""
    out = dict(tracks)
    out["court_xy"] = court_positions(tracks["frame"], tracks["xyxy"], Hs, ok, cam, setup).astype(np.float32)
    return out


def main_reproject(argv):
    ap = argparse.ArgumentParser(prog="python -m baba_stats.tracking --reproject")
    ap.add_argument("tracks")
    ap.add_argument("pan")
    ap.add_argument("hall")
    ap.add_argument("out")
    a = ap.parse_args(argv)
    if os.path.abspath(a.tracks) == os.path.abspath(a.out):
        ap.error("write the reprojected tracks to a new file")
    with np.load(a.tracks) as d:
        tracks = {k: d[k] for k in d.files}
    pan = np.load(a.pan)
    out = reproject(tracks, pan["H"].astype(np.float64), pan["ok"], cameras_from_hall(yaml.safe_load(open(a.hall))),
                    pan_setup(pan))
    save_npz(a.out, **out)
    d = np.hypot(*(out["court_xy"] - tracks["court_xy"]).T)
    print(f"{a.out}: {len(d)} rows, court_xy moved by median {np.nanmedian(d):.2f} m (90 %: {np.nanpercentile(d, 90):.2f} m)")


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--reproject":
        return main_reproject(sys.argv[2:])
    ap = argparse.ArgumentParser()
    ap.add_argument("cache_prefix")
    ap.add_argument("pan")
    ap.add_argument("hall")
    ap.add_argument("video")
    ap.add_argument("out")
    ap.add_argument("--step", type=int, default=STEP)
    ap.add_argument("--colours", help="colour samples: reused if the file exists, else written")
    a = ap.parse_args()
    t0 = time.time()
    d = np.load(f"{a.cache_prefix}_{DET_SIZE}.npz")
    fps, n = float(d["fps"]), int(d["frames"])
    m = (d["cls"] == PLAYER) & (d["conf"] >= LOW_CONF)
    order = np.argsort(d["frame"][m], kind="stable")
    frame, conf, xyxy = (d[k][m][order] for k in ("frame", "conf", "xyxy"))
    pan = np.load(a.pan)
    Hs, ok = pan["H"].astype(np.float64), pan["ok"]
    setup = pan_setup(pan)
    cuts = list(pan["cuts"][:, 0]) if "cuts" in pan.files else []
    cuts += list(np.flatnonzero(np.diff(setup)) + 1)        # a new camera setup ends every track
    print(f"{len(frame)} player boxes in {n} frames; tracking")
    tid = track(frame, xyxy, conf, n, fps, Hs, ok, cuts)
    print(f"  {len(np.unique(tid[tid >= 0]))} tracks, {(tid >= 0).mean():.2f} of the boxes, {time.time() - t0:.0f} s")
    if a.colours and os.path.exists(a.colours):
        c = np.load(a.colours)          # keyed by row of the player boxes: valid for the same detections
        rows, meds, hists = c["row"], c["lab"], c["hist"].astype(np.float32)
        if len(rows) and (rows.max() >= len(frame) or not np.array_equal(frame[rows], c["frame"])):
            raise SystemExit(f"{a.colours} does not belong to these detections")
        if hists.shape[1] != len(BODY) * N_BINS:
            raise SystemExit(f"{a.colours}: torso-only colour samples (before the shorts and legs crops); "
                             "delete it to sample again")
        print(f"  {len(rows)} colour samples from {a.colours}")
    else:
        print(f"decoding every {a.step}th frame for colours")
        rows, meds, hists = sample_colours(a.video, frame, xyxy, conf, a.step)
        if a.colours:
            save_npz(a.colours, row=rows, frame=frame[rows], lab=meds, hist=hists.astype(np.float16))
    labels, centres = cluster_colours(hists, meds)
    sizes = np.bincount(labels, minlength=K)
    print(f"  {len(rows)} colour samples; clusters {sizes.tolist()} (team1, team2, others), "
          f"median Lab {np.round(centres).astype(int).tolist()}")
    team = track_teams(tid, rows[tid[rows] >= 0], labels[tid[rows] >= 0])
    keep = tid >= 0
    frame, conf, xyxy, tid, team = frame[keep], conf[keep], xyxy[keep], tid[keep], team[keep]
    cams = cameras_from_hall(yaml.safe_load(open(a.hall)))
    court_xy = court_positions(frame, xyxy, Hs, ok, cams, setup)
    save_npz(a.out, frame=frame.astype(np.int32), track_id=tid.astype(np.int32),
             cls=np.full(len(frame), PLAYER, np.int8), conf=conf.astype(np.float32), xyxy=xyxy.astype(np.float32),
             court_xy=court_xy.astype(np.float32), team=team, fps=fps, colour_lab=centres.astype(np.float32))
    u, c = np.unique(team, return_counts=True)
    print(f"{a.out}: {len(frame)} rows, teams {dict(zip(u.tolist(), c.tolist()))}, {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
