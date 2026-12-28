"""Camera model: per-frame homography from the video frame to a fixed reference view.

The Staige camera pans (and zooms slightly) but does not move, so every frame relates to
one reference frame by a homography. It is estimated with ORB features and MAGSAC.

To avoid drift, each frame is matched against stored keyframes whose homography to the
reference is known; frame-to-frame chaining is only used to reach a new keyframe when the
camera turns to a part of the hall it has not seen before. After a hard cut (breaks cut
out of the video) the frame is relocalised against all keyframes, never chained.

Camera setups: when the camera itself is moved (game 1118: after a stop at 1994 s no frame
matches any frame before), no keyframe matches again. If the camera stays lost for
NEW_SETUP_S while a fresh tracker started at the first lost frame follows the new view, a new
setup begins there, with its own keyframes and reference. Homographies map each frame to the
reference of its setup (`setup` per frame in the output); a lost camera tries the other setups
too, so a camera moved back finds its old setup. The longest lost stretch in the other games
is 29 s (camera on the stands at halftime, game 1054).

Reference coordinates are pixels of the first frame (full resolution), extended beyond
its borders as the camera pans. A camera that pans from one end wall to the other sees the
far end almost edge-on from frame 0; --ref auto then re-references all homographies to a
frame in the middle of the pan range (`ref_frame` in the output, also `size` and `cuts`).

Features are computed on an image WORK_WIDTH pixels wide, so 720p and 1080p videos behave
alike. High frame rates are processed every `step`-th
frame (about TARGET_FPS) and interpolated in between; cuts are always processed.

Output: H (frame -> reference of its setup), ok, fps, size, cuts ([frame, relocalised]),
setup (per frame), setup_ref (reference frame per setup) and ref_frame (= setup_ref[0]).

Usage: python -m baba_stats.camera VIDEO OUT.npz [--hall HALL.yaml] [--step N] [--ref N|auto]
"""
import argparse
import os

import cv2
import numpy as np

WORK_WIDTH = 640            # features are computed on an image this wide (720p: half size)
MIN_INLIERS = 60
RANSAC_PX = 1.0             # MAGSAC threshold in work-image pixels (much more accurate than RANSAC at 2 px)
KEY_DIST = 0.20             # new keyframe when no keyframe centre is within this share of the frame width ...
KEY_ZOOM = 1.3              # ... or none of them has a zoom within this factor
TARGET_FPS = 30             # frames per second actually matched; the rest are interpolated
THUMB = (64, 36)            # thumbnail for cut detection
CUT_DIFF = 15.0             # mean abs grey difference of thumbnails (0..255) that marks a hard cut
CUT_RATIO = 5.0             # ... and this many times the recent median difference (steady pans are not cuts;
                            # the first frame of a whip pan may be, which only costs a full keyframe search)
MAX_ZOOM = 4.0              # plausible area ratio of a frame in the keyframe it is matched to
NEW_SETUP_S = 60.0          # lost this long while a fresh tracker follows the view: the camera was moved ...
SETUP_TRACKED = 0.8         # ... and the fresh tracker had the view in at least this share of the frames
# broadcaster logo of the 1080 video (bottom left); x0, y0, x1, y1 as shares of the frame
DEFAULT_MASK = [[0.0, 0.85, 0.25, 1.0]]


def default_mask(h, w, boxes=None):
    """Mask for features: everything except the overlay boxes (shares of the frame)."""
    m = np.full((h, w), 255, np.uint8)
    for x0, y0, x1, y1 in DEFAULT_MASK if boxes is None else boxes:
        m[int(h * y0):int(np.ceil(h * y1)), int(w * x0):int(np.ceil(w * x1))] = 0
    return m


def cross2(a, b):
    a, b = np.asarray(a), np.asarray(b)
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def zoom(H, x, y):
    """Linear scale of H at image point (x, y): reference pixels per image pixel."""
    p = np.array([[x, y], [x + 1, y], [x, y + 1]], np.float64)
    q = to_ref(H, p)
    return float(np.sqrt(abs(cross2(q[1] - q[0], q[2] - q[0]))))


class CutDetector:
    """Hard cut: the thumbnail changes much more than in the frames before."""

    def __init__(self, history=30):
        self.prev, self.diffs, self.history = None, [], history

    def __call__(self, frame):
        g = cv2.cvtColor(cv2.resize(frame, THUMB, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.float32)
        d = 0.0 if self.prev is None else float(np.abs(g - self.prev).mean())
        self.prev = g
        base = np.median(self.diffs) if self.diffs else 0.0
        self.diffs = (self.diffs + [d])[-self.history:]
        return d > CUT_DIFF and d > CUT_RATIO * base


class PanTracker:
    def __init__(self, frame_shape, nfeatures=1500, mask=None):
        self.h, self.w = frame_shape[:2]
        self.scale = min(1.0, WORK_WIDTH / self.w)
        self.orb = cv2.ORB_create(nfeatures, fastThreshold=12)
        self.bf = cv2.BFMatcher(cv2.NORM_HAMMING)
        sh, sw = int(round(self.h * self.scale)), int(round(self.w * self.scale))
        self.mask = cv2.resize(default_mask(self.h, self.w, mask), (sw, sh), interpolation=cv2.INTER_NEAREST)
        s = np.diag([self.scale, self.scale, 1.0])
        self.s, self.s_inv = s, np.linalg.inv(s)
        self.keys = []              # (keypoints xy, descriptors, H key->ref, centre in ref, zoom)
        self.prev = None            # (keypoints xy, descriptors, H prev->ref)
        self.last_key = 0           # keyframe of the last match
        self.H = np.eye(3)
        self.ok = True
        self.cuts = []              # (frame number, relocalised) for every hard cut
        self.n = 0                  # frames seen (frame number + 1 of the last one)

    def _features(self, frame):
        g = cv2.cvtColor(cv2.resize(frame, self.mask.shape[::-1], interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        kp, des = self.orb.detectAndCompute(g, self.mask)
        xy = np.float32([k.pt for k in kp]) if kp else np.zeros((0, 2), np.float32)
        return xy, des

    def _match(self, a, b):
        """Homography (full resolution) mapping image a to image b, and inlier count."""
        (xa, da), (xb, db) = a, b
        if da is None or db is None or len(da) < 10 or len(db) < 10:
            return None, 0
        pairs = self.bf.knnMatch(da, db, k=2)
        good = [m for m, *n in pairs if n and m.distance < 0.75 * n[0].distance]
        if len(good) < 10:
            return None, 0
        pa = xa[[m.queryIdx for m in good]]
        pb = xb[[m.trainIdx for m in good]]
        H, inl = cv2.findHomography(pa, pb, cv2.USAC_MAGSAC, RANSAC_PX)
        if H is None:
            return None, 0
        return self.s_inv @ H @ self.s, int(inl.sum())

    def centre(self, H):
        c = H @ np.array([self.w / 2, self.h / 2, 1.0])
        return c[:2] / c[2]

    def plausible(self, H):
        """H (frame -> keyframe or previous frame) maps the frame to a convex quadrilateral of sensible size."""
        if H is None:
            return False
        q = to_ref(H, [[0, 0], [self.w, 0], [self.w, self.h], [0, self.h]])
        if not np.all(np.isfinite(q)):
            return False
        e = np.roll(q, -1, 0) - q
        cross = cross2(e, np.roll(e, -1, 0))
        area = 0.5 * abs(cross2(q, np.roll(q, -1, 0)).sum())
        return bool(np.all(cross > 0) and 1 / MAX_ZOOM < area / (self.w * self.h) < MAX_ZOOM)

    def update(self, frame, cut=False, frame_no=None):
        """Homography frame -> reference for this frame. cut=True: hard cut before this frame."""
        self.n = self.n + 1 if frame_no is None else frame_no + 1
        feat = self._features(frame)
        if not self.keys:
            self.keys.append((*feat, np.eye(3), self.centre(np.eye(3)), 1.0))
            self.prev = (*feat, np.eye(3))
            self.H = np.eye(3)
            return self.H
        # nearest keyframes to where the camera looked in the previous frame, and the last one matched
        c = self.centre(self.H)
        order = sorted(range(len(self.keys)), key=lambda i: np.linalg.norm(self.keys[i][3] - c))
        H, best, chained = None, 0, False
        # after a failure (camera on the stands) or a cut the camera may be anywhere: try all keyframes
        for i in (list(dict.fromkeys(order[:2] + [self.last_key])) if self.ok and not cut else order):
            Hk, n = self._match(feat, self.keys[i][:2])
            if n >= MIN_INLIERS and n > best and self.plausible(Hk):
                H, best, self.last_key = self.keys[i][2] @ Hk, n, i
        if H is None and self.ok and not cut:
            Hp, n = self._match(feat, self.prev[:2])
            if n >= MIN_INLIERS and self.plausible(Hp):
                H, chained = self.prev[2] @ Hp, True
        if cut:
            self.cuts.append([self.n - 1, H is not None])
        self.ok = H is not None
        if H is not None:
            self.H = H / H[2, 2]
            c, z = self.centre(self.H), zoom(self.H, self.w / 2, self.h / 2)
            # new keyframe where none is near (distances in pixels of this frame; the reference is
            # stretched far from its centre) or where the near ones no longer match (the hall looks
            # different after a break): chaining on would drift
            if chained or not any(np.linalg.norm(k[3] - c) <= KEY_DIST * self.w * z
                                  and abs(np.log(z / k[4])) <= np.log(KEY_ZOOM) for k in self.keys):
                self.keys.append((*feat, self.H, c, z))
                self.last_key = len(self.keys) - 1
            self.prev = (*feat, self.H)
        return self.H


def interpolate(H0, H1, t, size):
    """Homography between H0 (t=0) and H1 (t=1): the frame corners move linearly in frame 0."""
    w, h = size
    sq = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    q = (1 - t) * sq + t * to_ref(np.linalg.solve(H0, H1), sq)
    return H0 @ cv2.getPerspectiveTransform(sq, q.astype(np.float32))


def central_frame(Hs, ok, size):
    """A frame looking at the middle of the pan range at the usual zoom (median over the game)."""
    idx = np.flatnonzero(ok)[::10]
    c = np.array([to_ref(H, [[size[0] / 2, size[1] / 2]])[0] for H in Hs[idx]])
    near = idx[np.abs(c[:, 0] - np.median(c[:, 0])) <= 0.02 * np.ptp(c[:, 0])]
    z = np.array([zoom(Hs[k], size[0] / 2, size[1] / 2) for k in near])
    return int(near[np.argmin(np.abs(z - np.median(z)))])


def rereference(Hs, ref, frames=None):
    """Homographies to the view of frame `ref` instead of the current reference (only the given
    frames, e.g. those of one camera setup, if any)."""
    if frames is None:
        frames = np.arange(len(Hs))
    out = Hs.copy()
    sub = np.linalg.solve(Hs[ref], Hs[frames])
    out[frames] = sub / sub[:, 2:, 2:]
    return out


def track(frames, n, fps, mask=None, step=None, new_setup_s=NEW_SETUP_S):
    """Homographies of a frame iterator. Returns (H (n,3,3), ok (n,), cuts [[frame, relocalised]], size,
    setup (n,)); H maps a frame to the reference of its camera setup (the setup's first frame)."""
    step = step or max(1, int(round(fps / TARGET_FPS)))
    Hs, ok, setup = np.zeros((n, 3, 3), np.float64), np.zeros(n, bool), np.zeros(n, np.int16)
    trackers, cur, detect, f = [], 0, CutDetector(), 0
    done, cuts = [], []                 # processed frames (frame, cut), hard cuts
    cand, cand_log = None, []           # fresh tracker while the camera is lost, its (frame, H, ok)
    for f, frame in enumerate(frames):
        if f >= n:
            break
        if f and f % 12000 == 0:
            print(f"{f}/{n} frames, {sum(not ok[g] for g, _ in done)} of {len(done)} matched frames failed, {sum(len(t.keys) for t in trackers)} keyframes, "
                  f"{len(cuts)} cuts, {len(trackers)} setups", flush=True)
        if not trackers:
            trackers.append(PanTracker(frame.shape, mask=mask))
            size = (trackers[0].w, trackers[0].h)
        cut = detect(frame) and f > 0
        if not (cut or f % step == 0 or f == n - 1):
            continue
        H = trackers[cur].update(frame, cut, f)
        good = trackers[cur].ok
        if not good:                    # lost: the camera may be back in another setup
            for j, t in enumerate(trackers):
                if j != cur:
                    H = t.update(frame, True, f)
                    if t.ok:
                        cur, good = j, True
                        break
        if cut:
            cuts.append([f, good])
        Hs[f], ok[f], setup[f] = H, good, cur
        done.append((f, cut))
        if good:
            cand, cand_log = None, []
            continue
        if cand is None:
            cand = PanTracker(frame.shape, mask=mask)
        Hc = cand.update(frame, cut and bool(cand.keys), f)
        cand_log.append((f, Hc.copy(), cand.ok))
        if f - cand_log[0][0] >= new_setup_s * fps:
            if np.mean([c[2] for c in cand_log]) >= SETUP_TRACKED:
                trackers.append(cand)
                cur = len(trackers) - 1
                for g, Hg, okg in cand_log:
                    Hs[g], ok[g], setup[g] = Hg, okg, cur
            cand, cand_log = None, []   # committed, or not followed well enough: start afresh
    if not trackers:
        return Hs[:0], ok[:0], [], (0, 0), setup[:0]
    m = min(f + 1, n)                   # frames read (the video may end before its frame count)
    for (a, _), (b, cut) in zip(done, done[1:]):
        for g in range(a + 1, b):
            if cut:                     # the frames before the cut still show the old view
                Hs[g], ok[g], setup[g] = Hs[a], ok[a], setup[a]
            elif ok[a] and ok[b] and setup[a] == setup[b]:
                Hs[g], ok[g], setup[g] = interpolate(Hs[a], Hs[b], (g - a) / (b - a), size), True, setup[a]
            else:
                k = a if g - a <= b - g else b
                Hs[g], setup[g] = Hs[k], setup[k]
    last = done[-1][0]
    Hs[last + 1:m], ok[last + 1:m], setup[last + 1:m] = Hs[last], ok[last], setup[last]
    return Hs[:m], ok[:m], cuts, size, setup[:m]


def read_frames(cap, queue_size=16):
    """Frames of a cv2.VideoCapture, decoded in a background thread."""
    import queue
    import threading
    q = queue.Queue(queue_size)

    def reader():
        while True:
            good, frame = cap.read()
            q.put(frame if good else None)
            if not good:
                return
    threading.Thread(target=reader, daemon=True).start()
    while (frame := q.get()) is not None:
        yield frame


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("out")
    ap.add_argument("--hall", help="hall file; its camera_mask (overlay boxes) replaces the default mask")
    ap.add_argument("--step", type=int, help="match every n-th frame (default: about TARGET_FPS per second)")
    ap.add_argument("--ref", default="0", help="reference frame, or 'auto': a frame in the middle of the pan "
                    "range (needed when the camera pans so far that frame 0 sees the other end edge-on)")
    a = ap.parse_args()
    mask = None
    if a.hall:
        import yaml
        mask = yaml.safe_load(open(a.hall)).get("camera_mask")
    cap = cv2.VideoCapture(a.video)
    n, fps = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)), cap.get(cv2.CAP_PROP_FPS)
    Hs, ok, cuts, size, setup = track(read_frames(cap), n, fps, mask, a.step)
    refs = []
    for s in range(int(setup.max()) + 1 if len(setup) else 0):
        sel = np.flatnonzero(setup == s)
        if a.ref == "auto":
            ref = int(sel[central_frame(Hs[sel], ok[sel], size)])
        else:                           # --ref N for the first setup; the others keep their first frame
            ref = int(a.ref) if s == 0 else int(sel[0])
        Hs = rereference(Hs, ref, sel)
        refs.append(ref)
    tmp = a.out + ".tmp.npz"
    np.savez_compressed(tmp, H=Hs.astype(np.float32), ok=ok, fps=fps, size=np.array(size), ref_frame=refs[0],
                        cuts=np.array(cuts, np.int64).reshape(-1, 2), setup=setup.astype(np.int16),
                        setup_ref=np.array(refs, np.int64))
    os.replace(tmp, a.out)
    starts = [int(np.flatnonzero(setup == s)[0]) for s in range(len(refs))]
    print(f"done: {len(Hs)} frames, {(~ok).sum()} failed, {len(refs)} camera setups from frames {starts} "
          f"(reference frames {refs}), {len(cuts)} cuts ({sum(c[1] for c in cuts)} relocalised at once)", flush=True)


def to_ref(H, pts):
    """Map image points (N, 2) to reference coordinates."""
    pts = np.asarray(pts, np.float64).reshape(-1, 1, 2)
    return cv2.perspectiveTransform(pts, np.asarray(H, np.float64)).reshape(-1, 2)


def to_image(H, pts):
    """Map reference points (N, 2) into the image of the frame with homography H."""
    return to_ref(np.linalg.inv(H), pts)


if __name__ == "__main__":
    main()
