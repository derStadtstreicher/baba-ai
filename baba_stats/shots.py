"""Shooter and shot type (2P / 3P / FT) of every shot: made baskets (AP7) and misses (AP5c).

Works on cached data only (CPU): ball and player detections (eval/detect_cache.py), player
tracks (tracking.py), poses (pose.py, optional), pan homographies (camera.py) and the hall
file (calibrate.py). All image points of one shot are mapped into the image of its event
frame (inv(H_make) @ H_t), so camera pans do not bend the ball path. A miss event is the moment
the ball reaches the rim zone (events.py), so the same windows hold for both.

Steps per make:
1. Ball flight: RANSAC fit of x(t), y(t) as quadratics to the ball boxes of the FLIGHT_MAX s
   before the make. A flight must fall with plausible gravity (G_RIM rim widths/s^2, from
   9.81 m/s^2 and a 0.45 m rim at about the hoop's depth) and pass the hoop just before the
   make. Its first inlier is the earliest seen point of the flight; apex is how many rim
   widths its top lies above the hoop.
2. Release and shooter: the player detections around the flight's start are linked into
   chains by IoU (shooters in a jump shot often have no track: low confidence, occluded),
   and from the first inlier back by up to BACK s the fitted path is compared with every
   chain's box (ball in the hand zone, at or above the upper body) and with the wrists of
   the poses matched to it. The chain whose last contact with the ball is latest is the
   shooter, that moment the release. Opponents (track colour) get a penalty, as the
   defender's hands are often close to the ball too; referees are taken only when no player
   is left (a referee's hands are near the ball when he stands behind the shooter in the
   image). shooter_track is the track the chain matches (null if none). The pose confirms the shooter when a pose of the chain has
   raised arms or a wrist at the ball around the release (shooter_pose; null: no pose).
2b. Pose shooters (AP7c, independent of the fitted flight, which often starts at the wrong
   place): the poses of POSE_WIN before the event with a raw ball box (conf >= POSE_BALL_CONF,
   not the fit) at a wrist. Tiers in POSE_TIERS order: raised arms (raised_arms, or both
   wrists above the shoulders) with the ball within 0.25 box heights, then within 0.5, then
   the ball within 0.15 without raised arms (layups, low releases). Within a tier the latest
   pose wins; one per pose chain, up to POSE_CANDS. They are not used for the shot type here:
   numbers.py tries them before the flight's shooter and keeps the first whose jersey
   colour fits the team (pose_release_s: the first pose shooter's release).
3. Standing position: median floor point of the shooter's box bottoms STAND s before the
   release (before the jump; from the track if it has one), in court metres. Positions
   behind an end line are not trusted (nobody shoots from there; occluded feet).
4. Free throw: the players stand still before the shot (median net speed of the players on
   the court below STILL_MAX m/s over STILL_WIN s before the make); in live play somebody
   always moves.
4b. Free-throw shooter (only shots typed FT): the tracked player whose median feet over FT_WIN
   lie nearest the free-throw spot of the shot's hoop (FT_X, 0), within FT_SPOT_R metres. From
   the court geometry alone: the lane players stand at least about 2.5 m from the spot, the
   shooter on it (ft_track, ft_frame: the track's last frame in the window, ft_dist in m).
   numbers.py tries him before the pose shooters, which at free throws can be lane players
   whose hands are near the rebound path.
5. 3P: three_margin of the standing position above THREE_MIN metres, with a ball contact,
   a flight of at least MIN_3P_FLIGHT s and an apex of at least MIN_3P_APEX rim widths
   (wrong paths, e.g. passes, are flat); otherwise 2P.

Camera: the hall camera (calibrate.py, fitted from hoops and player heights) can be metres
off on the floor (game 1086: free-throw shooters 2.8-3.4 m from the free-throw line, the
court about 25 % too narrow at the ends). With --refine its 7 parameters are refitted to
- the game hoops of the hall file (rim+net box centres),
- the hall file's floor_points (court x, y -> reference u, v; marked by hand),
- the free-throw spots, learnt from the game itself: the median feet of the shooters of
  still-play makes at each hoop (FT_X, 0), and
- the players lined up along the lane at those free throws (|y| = LANE_Y, x free).
Only makes are used for the refit. --save-camera stores the result as camera_refined in a hall
file (the fitted camera stays there for traceability); without --refine the hall's
camera_refined is used if it has one, so tracking.py and this module share the same camera.

Output: the events (makes and misses) with shot and shooter_track; for found shooters release_s and
shooter_pose, with a position shooter_xy and three_margin; plus the cues still (m/s),
flight_s and apex; pose_release_s where a pose shooter was found; ft_track, ft_frame and
ft_dist for free throws with a player on the spot.

Usage: python -m baba_stats.shots EVENTS.jsonl CACHE_960.npz TRACKS.npz PAN.npz HALL.yaml OUT.jsonl
                                  [--poses POSES.npz] [--refine [--save-camera HALL.yaml]]
"""
import argparse
import os

import numpy as np
import yaml
from scipy.optimize import least_squares, linear_sum_assignment

from baba_stats import court
from baba_stats.calibrate import HOOP_BOX_Z, Camera, camera_from_hall, hall_setups, pan_setup, save_refined
from baba_stats.pose import L_SHO, L_WRI, R_SHO, R_WRI, assign_tracks, raised_arms
from baba_stats.schemas import read_events, write_events
from baba_stats.tracking import iou

BALL, PLAYER = 1, 2
BALL_CONF = 0.05
FLIGHT_MAX = 2.5            # s before the make searched for the flight
FLIGHT_END = 0.05           # s after the make still used
G_RIM = (12.0, 34.0)        # plausible gravity in the make image, rim widths / s^2
INLIER = 0.5                # rim widths from the fitted path
HOOP_PASS = (-0.4, 0.1)     # s: the path passes the hoop in this window ...
HOOP_DIST = 1.0             # ... within this many rim widths
ITERS = 2000
BACK = 0.6                  # s before the first inlier searched for the release
FWD = 0.05                  # s after it
HAND_ZONE = (-0.15, 0.45)   # ball in the hand zone: from this share of the box height above its top to below it
CONTACT = 0.12              # box heights: ball in contact with a box (hand zone) or a wrist
WRIST_BONUS = 0.1           # a wrist at the ball is stronger evidence than the box
OPP_PENALTY = 0.15          # box heights added for opponents (0.15 best on half 1 of game 1086; 0 and 0.25 worse)
RAW_CONF = 0.25             # player detections used for the shooter search
CHAIN_IOU = 0.3             # linking them into chains over the window
CHAIN_GAP = 0.1             # s a chain may miss
TRACK_IOU = 0.6             # a chain takes the track id of the track boxes it matches
POSE_IOU = 0.5              # a pose belongs to the player box it matches
MAX_LOOSE = 0.6             # without contact, the nearest chain counts up to this distance
KPT_CONF = 0.3
POSE_CHECK = (-0.3, 0.15)   # s around the release in which a pose of the shooter confirms it
STAND = (-0.8, -0.4)        # s relative to the release: standing before the jump
STILL_WIN = (-4.0, -1.5)    # s relative to the make
STILL_MIN_S = 0.5           # a track must be seen this long in the window
STILL_MAX = 0.5             # m/s: free throw below (half 1 of game 1086: free throws up to 0.47, live play from 0.61)
COURT_MARGIN = 1.0          # metres around the court: players that count for the stillness
OUT_MARGIN = 1.0            # a shooter further behind an end line has a wrong position (the far
                            # sideline is not checked: positions there read up to 1 m too far)
THREE_MIN = -0.1            # metres; set on half 1 of game 1086 (3P from +0.16, 2P up to -0.39)
MIN_3P_FLIGHT = 1.1         # s from release to make
MIN_3P_APEX = 2.3           # rim widths the flight's apex is above the hoop (3P arcs are high; junk paths flat)
FT_X = court.FT_LINE_X + 0.2    # feet of a free-throw shooter, just behind the line
MIN_FT_ANCHORS = 2
LINEUP_WIN = (-2.5, -1.6)   # s relative to a free throw make: players lined up along the lane
LINEUP_X = (9.0, 13.5)      # metres from the centre line (between free-throw line and end line) ...
LINEUP_Y = (1.0, 4.0)       # ... and across: candidates with the first-pass camera
LANE_Y = court.LANE_HALF + 0.35     # feet of a player in a lane space, just outside the lane line
LANE_WEIGHT = 10.0          # reference px per metre of lane residual
MIN_RESIDUALS = 14          # fewer residuals than 2 per camera parameter: the refit is also pulled
PRIOR_PX = 10.0             # ... towards the hall's fitted camera, this many reference px per
PRIOR_SD = (0.1, 2.0, 1.0)  # ... standard deviation of focal length (share), distance from the
                            # centre line and height (m)
MAX_FOCAL_CHANGE = 1.5      # a refit focal length off the fitted one by more than this factor, or a
                            # camera not behind the near sideline, is not used (game 1038: the hoops
                            # and free-throw spots do not fit one pinhole camera, focal 1323 -> 418)
SIDES = {"left": -1, "right": 1}
SHOTS = ("make", "miss")
POSE_WIN = (-2.6, -0.2)     # s relative to the event: release poses searched
POSE_BALL_CONF = 0.1        # raw ball boxes at the wrists (half 1 of game 1086: 0.05 and 0.2 worse)
POSE_TIERS = ((0.25, True), (0.5, True), (0.15, False))     # (wrist-ball distance in box heights, raised arms)
POSE_CANDS = 2              # pose shooters per shot (distinct pose chains)
POSE_GAP = 0.1              # s a pose chain may miss
FT_WIN = (-3.0, -1.2)       # s relative to a free throw: the shooter stands at the spot (before the release)
FT_SPOT_R = 1.5             # m from the spot (court geometry, not tuned: lane players stand >= ~2.5 m away)
FT_MIN_S = 0.3              # s a track must be seen in FT_WIN
OUT_FIELDS = ("shot", "shooter_track", "release_s", "shooter_pose", "shooter_xy", "three_margin", "still",
              "flight_s", "apex", "pose_release_s", "ft_track", "ft_frame", "ft_dist")    # set here; a rerun on its own output replaces them


def warp(M, p):
    q = np.c_[p, np.ones(len(p))] @ M.T
    return q[:, :2] / q[:, 2:]


def quad(c, t):
    """Path points at times t for coefficients c (3 x 2: constant, linear, quadratic)."""
    t = np.atleast_1d(t)
    return np.c_[np.ones(len(t)), t, t ** 2] @ c


def fit_quad(t, p):
    return np.linalg.lstsq(np.c_[np.ones(len(t)), t, t ** 2], p, rcond=None)[0]


def fit_flight(t, p, frame, hoop, rim, seed=0, iters=ITERS):
    """RANSAC flight through the ball points (t in s relative to the make, p in make-image
    pixels, frame for counting one point per frame). Returns dict(c, t_first, n, g) or None."""
    if len(t) < 3:
        return None
    rng = np.random.default_rng(seed)
    tt = np.linspace(*HOOP_PASS, 26)
    best_n, best = 0, None

    def ok(c):
        g = 2 * c[2, 1] / rim
        return G_RIM[0] < g < G_RIM[1] and np.hypot(*(quad(c, tt) - hoop).T).min() < HOOP_DIST * rim

    for _ in range(iters):
        i = rng.choice(len(t), 3, replace=False)
        if len(np.unique(t[i])) < 3:
            continue
        c = fit_quad(t[i], p[i])
        if not ok(c):
            continue
        inl = np.hypot(*(quad(c, t) - p).T) < INLIER * rim
        n = len(np.unique(frame[inl]))
        if n > best_n:
            best_n, best = n, (c, inl)
    if best is None:
        return None
    c, inl = best
    for _ in range(2):          # refit on the inliers while the path stays plausible
        c2 = fit_quad(t[inl], p[inl])
        if not ok(c2):
            break
        c, inl = c2, np.hypot(*(quad(c2, t) - p).T) < INLIER * rim
    apex = quad(c, -c[1, 1] / (2 * c[2, 1]))[0, 1]
    return dict(c=c, t_first=float(t[inl].min()), n=int(len(np.unique(frame[inl]))), g=float(2 * c[2, 1] / rim),
                apex=float((hoop[1] - apex) / rim))


def hand_distance(ball, boxes):
    """Distance of the ball to the hand zone of each box (xyxy), in box heights."""
    h = np.maximum(boxes[:, 3] - boxes[:, 1], 1)
    dx = np.maximum(np.abs(ball[0] - (boxes[:, 0] + boxes[:, 2]) / 2) - (boxes[:, 2] - boxes[:, 0]) / 2, 0)
    y0, y1 = boxes[:, 1] + HAND_ZONE[0] * h, boxes[:, 1] + HAND_ZONE[1] * h
    dy = np.maximum(np.maximum(y0 - ball[1], ball[1] - y1), 0)
    return np.hypot(dx, dy) / h


def pick_shooter(samples, last=(), contact=CONTACT, max_loose=MAX_LOOSE):
    """samples: {track: [(t, d), ...]} distances ball -> hand (box heights) over time.
    The track with the latest contact (d < contact) wins; without any contact the nearest
    track within max_loose. Tracks in last (referees) only when no other one qualifies.
    Returns (track, release t, contact found) or None."""
    best = None
    for tid, s in samples.items():
        s = np.asarray(s, float).reshape(-1, 2)
        hit = s[s[:, 1] < contact]
        if not len(hit) and s[:, 1].min() > max_loose:
            continue
        key = (tid not in last,) + ((1, hit[:, 0].max(), -hit[:, 1].min()) if len(hit) else (0, -s[:, 1].min(), 0))
        if best is None or key > best[0]:
            t = hit[:, 0].max() if len(hit) else s[s[:, 1].argmin(), 0]
            best = (key, tid, float(t))
    if best is None:
        return None
    return best[1], best[2], bool(best[0][1])


def net_speed(track, frame, xy, fps, min_s=STILL_MIN_S):
    """Median over tracks of |end - start| / duration (m/s); jitter does not add up. NaN without tracks."""
    sp = []
    for tid in np.unique(track):
        k = track == tid
        f = frame[k]
        if f.max() - f.min() < min_s * fps:
            continue
        o = np.argsort(f)
        p = xy[k][o]
        sp.append(np.hypot(*(p[-1] - p[0])) / ((f.max() - f.min()) / fps))
    return float(np.median(sp)) if sp else float("nan")


def classify(still, margin=None, flight_s=None, apex=None, contact=False):
    """Shot type from the cues (NaN / None where unknown)."""
    if still == still and still < STILL_MAX:
        return "FT"
    if (contact and margin is not None and margin > THREE_MIN and flight_s is not None and flight_s >= MIN_3P_FLIGHT
            and apex is not None and apex >= MIN_3P_APEX):
        return "3P"
    return "2P"


def refine_camera(cam, points, pp, lanes=(), prior=None):
    """Refit the 7 camera parameters from cam to (court xyz, reference uv) points and to lane
    line-ups: (reference uv, y) floor points known only across the court (y in metres).
    With fewer than MIN_RESIDUALS residuals the focal length, distance and height are also held
    near the prior camera parameters (default cam's): the 2 hoops and 2 free-throw spots alone
    (games 1054, 1038) let the fit slide to a camera on the centre line with a focal length near 0.
    Returns the camera, the point residuals (reference px) and the lane residuals (m)."""
    P = np.array([p for p, _ in points], float)
    uv = np.array([q for _, q in points], float)
    L = np.array([q for q, _ in lanes], float).reshape(-1, 2)
    ly = np.array([y for _, y in lanes], float)
    q0 = cam.p if prior is None else np.asarray(prior, float)
    sd = np.array([PRIOR_SD[0] * q0[0], PRIOR_SD[1], PRIOR_SD[2]])
    use_prior = 2 * len(P) + len(L) < MIN_RESIDUALS

    def res(q):
        c = Camera(q, pp)
        r = (c.project(P) - uv).ravel()
        if len(L):
            r = np.r_[r, LANE_WEIGHT * (c.floor(L)[:, 1] - ly)]
        if use_prior:
            r = np.r_[r, PRIOR_PX * (q[[0, 2, 3]] - q0[[0, 2, 3]]) / sd]
        return r
    r = least_squares(res, cam.p, x_scale=np.array([50, 0.5, 0.5, 0.3, 0.02, 0.02, 0.02]))
    n = 2 * len(P)
    return Camera(r.x, pp), np.hypot(*r.fun[:n].reshape(-1, 2).T), r.fun[n:n + len(L)] / LANE_WEIGHT


def plausible(cam, fitted):
    """A refit camera that is still a camera of this hall: focal length within MAX_FOCAL_CHANGE of
    the fitted one, above the floor and behind the near sideline."""
    f, _, cy, cz = cam.p[:4]
    return 1 / MAX_FOCAL_CHANGE < f / fitted[0] < MAX_FOCAL_CHANGE and cy < -court.WIDTH / 2 and cz > 0


class Game:
    """Per-frame access to the cached data of one game."""

    def __init__(self, det, tracks, pan, poses=None):
        self.fps = float(det["fps"])
        m = det["cls"] == BALL
        self.ball = self._sorted(det["frame"][m], conf=det["conf"][m], xyxy=det["xyxy"][m])
        m = det["cls"] == PLAYER
        self.ply = self._sorted(det["frame"][m], conf=det["conf"][m], xyxy=det["xyxy"][m])
        self.trk = self._sorted(tracks["frame"], track_id=tracks["track_id"], xyxy=tracks["xyxy"], team=tracks["team"])
        self.H, self.ok, self.setup = pan["H"].astype(np.float64), pan["ok"], pan_setup(pan)
        self.pose = None
        if poses is not None:
            self.pose = self._sorted(poses["frame"], kpts=poses["kpts"], xyxy=poses["xyxy"])

    @staticmethod
    def _sorted(frame, **cols):
        o = np.argsort(frame, kind="stable")
        d = {k: np.asarray(v)[o] for k, v in cols.items()}
        d["frame"] = np.asarray(frame)[o]
        return d

    @staticmethod
    def rows(d, f0, f1):
        a, b = np.searchsorted(d["frame"], [f0, f1 + 1])
        return slice(a, b)

    def to_make(self, f_make, frames, pts):
        """Image points of the given frames -> image of frame f_make."""
        Hi = np.linalg.inv(self.H[f_make])
        out = np.empty((len(pts), 2))
        for f in np.unique(frames):
            k = frames == f
            out[k] = warp(Hi @ self.H[f], pts[k])
        return out

    def to_ref(self, frames, pts):
        q = np.einsum("nij,nj->ni", self.H[frames], np.c_[pts, np.ones(len(pts))])
        return q[:, :2] / q[:, 2:]


def box_feet(b):
    return np.c_[(b[:, 0] + b[:, 2]) / 2, b[:, 3]]


def analyse(g, e):
    """Flight, shooter and stillness cues of one make (camera independent). Returns a dict."""
    f, fps = e["frame"], g.fps
    rim, hoop = float(e["rim_px"]), np.asarray(e["hoop_xy"], float)
    out = dict(flight=None, shooter=None)
    s = g.rows(g.ball, f - int(FLIGHT_MAX * fps), f + int(FLIGHT_END * fps))
    fr, b, conf = g.ball["frame"][s], g.ball["xyxy"][s].astype(float), g.ball["conf"][s]
    k = (conf >= BALL_CONF) & g.ok[fr]
    fr, b = fr[k], b[k]
    if g.ok[f] and len(fr) >= 3:
        p = g.to_make(f, fr, np.c_[(b[:, 0] + b[:, 2]) / 2, (b[:, 1] + b[:, 3]) / 2])
        out["flight"] = fit_flight((fr - f) / fps, p, fr, hoop, rim, seed=f)
    fl = out["flight"]
    if fl is not None:
        out["shooter"] = find_shooter(g, e, fl)
    out["pose_shooters"] = pose_shooters(g, e) if g.pose is not None else []
    # stillness: tracks of both teams on the court in STILL_WIN
    s = g.rows(g.trk, f + int(STILL_WIN[0] * fps), f + int(STILL_WIN[1] * fps))
    out["still_rows"] = s
    return out


def link_boxes(frame, boxes, gap):
    """Chain id per box (rows sorted by frame): each box continues the chain whose last box,
    at most gap frames back, overlaps it most (IoU >= CHAIN_IOU, one-to-one per frame)."""
    cid = np.full(len(frame), -1)
    last_box, last_f = [], []
    for f in np.unique(frame):
        idx = np.flatnonzero(frame == f)
        alive = [c for c in range(len(last_box)) if f - last_f[c] <= gap]
        if alive:
            m = iou(np.array([last_box[c] for c in alive]), boxes[idx])
            for i, j in zip(*linear_sum_assignment(-m)):
                if m[i, j] >= CHAIN_IOU:
                    cid[idx[j]] = alive[i]
        for j in idx:
            if cid[j] < 0:
                cid[j] = len(last_box)
                last_box.append(None)
                last_f.append(None)
            last_box[cid[j]], last_f[cid[j]] = boxes[j], f
    return cid


def find_shooter(g, e, fl):
    """Shooter near the start of the flight fl: the player box chain (raw detections linked over
    the window, so players without a track count too) whose hand zone or wrists last touch the
    ball path. Returns dict(track (or None), t (release, s rel. to the make), contact, ref
    (standing feet, reference view, or None)) or None."""
    f, fps = e["frame"], g.fps
    opp = {"team1": "team2", "team2": "team1"}.get(e.get("team"))
    t0, t1 = fl["t_first"] - BACK, fl["t_first"] + FWD
    f0, f1 = f + int(np.floor((t0 + STAND[0]) * fps)), f + int(np.ceil(t1 * fps))
    s = g.rows(g.ply, f0, f1)
    keep = (g.ply["conf"][s] >= RAW_CONF) & g.ok[g.ply["frame"][s]]
    fr, img = g.ply["frame"][s][keep], g.ply["xyxy"][s][keep].astype(float)
    if not len(fr):
        return None
    q = g.to_make(f, np.r_[fr, fr], np.r_[img[:, :2], img[:, 2:]])
    b = np.c_[q[:len(fr)], q[len(fr):]]
    cid = link_boxes(fr, b, max(1, int(round(CHAIN_GAP * fps))))
    st = g.rows(g.trk, f0, f1)
    tid = assign_tracks(fr, img, g.trk["frame"][st], g.trk["xyxy"][st], g.trk["track_id"][st], TRACK_IOU)
    team_of = dict(zip(g.trk["track_id"][st].tolist(), g.trk["team"][st].tolist()))
    chain_track = {}
    for c in np.unique(cid):
        v = tid[(cid == c) & (tid >= 0)]
        if len(v):
            u, n = np.unique(v, return_counts=True)
            chain_track[int(c)] = int(u[n.argmax()])
    pen = {c: OPP_PENALTY if team_of.get(t) == opp else 0.0 for c, t in chain_track.items()}
    refs = {c for c, t in chain_track.items() if team_of.get(t) == "referee"}
    t = (fr - f) / fps
    ball = quad(fl["c"], t)
    samples = {}
    for i in np.flatnonzero((t >= t0) & (t <= t1)):
        d = hand_distance(ball[i], b[i:i + 1])[0] + pen.get(int(cid[i]), 0.0)
        samples.setdefault(int(cid[i]), []).append((t[i], d))
    poses = []          # (chain, t, keypoints, wrist distance to the ball in box heights)
    if g.pose is not None:
        sp = g.rows(g.pose, f + int(np.floor(t0 * fps)), f1)
        pf, pb = g.pose["frame"][sp], g.pose["xyxy"][sp].astype(float)
        row = assign_tracks(pf, pb, fr, img, np.arange(len(fr)), POSE_IOU)
        kp = g.pose["kpts"][sp]
        for k in np.flatnonzero(row >= 0):
            i = row[k]
            w = kp[k, [L_WRI, R_WRI]].astype(float)
            w = w[w[:, 2] >= KPT_CONF, :2]
            d = np.inf
            if len(w):
                w = g.to_make(f, np.full(len(w), pf[k]), w)
                d = np.hypot(*(w - ball[i]).T).min() / max(b[i, 3] - b[i, 1], 1)
                samples.setdefault(int(cid[i]), []).append((t[i], d - WRIST_BONUS + pen.get(int(cid[i]), 0.0)))
            poses.append((int(cid[i]), t[i], kp[k], d))
    r = pick_shooter(samples, refs)
    if r is None:
        return None
    c, t_rel, contact = r
    # pose check: a pose of the shooter around the release with raised arms or a wrist at the ball
    near = [(k, d) for cc, tp, k, d in poses if cc == c and POSE_CHECK[0] <= tp - t_rel <= POSE_CHECK[1]]
    pose_ok = None
    if near:
        pose_ok = bool(raised_arms(np.array([k for k, _ in near]), KPT_CONF).any() or min(d for _, d in near) < CONTACT)
    ref, track = None, chain_track.get(c)
    tt = (g.trk["frame"][st] - f) / fps
    for w in (STAND, (-0.3, 0.05)):
        k = (cid == c) & (t >= t_rel + w[0]) & (t <= t_rel + w[1])
        if track is not None:       # the track's history is more reliable than the chain
            kt = (g.trk["track_id"][st] == track) & (tt >= t_rel + w[0]) & (tt <= t_rel + w[1])
            if kt.any():
                ref = np.median(g.to_ref(g.trk["frame"][st][kt], box_feet(g.trk["xyxy"][st][kt].astype(float))), 0)
                break
        if k.any():
            ref = np.median(g.to_ref(fr[k], box_feet(img[k])), 0)
            break
    k = np.flatnonzero(cid == c)
    k = k[np.abs(t[k] - t_rel).argmin()]
    return dict(track=track, t=t_rel, contact=contact, ref=ref, pose=pose_ok, frame=int(fr[k]), box=img[k].tolist())


def shooting_arms(kpts, min_conf=KPT_CONF):
    """Per pose (N, 17, 3): raised_arms, or both wrists above their shoulders (set shots)."""
    k = np.asarray(kpts, np.float32).reshape(-1, 17, 3)
    both = ((k[:, [L_WRI, R_WRI, L_SHO, R_SHO], 2] >= min_conf).all(1)
            & (k[:, L_WRI, 1] < k[:, L_SHO, 1]) & (k[:, R_WRI, 1] < k[:, R_SHO, 1]))
    return raised_arms(k, min_conf) | both


def rank_pose_shooters(t, dist, arms, chain, tiers=POSE_TIERS, n=POSE_CANDS):
    """Rows of the pose shooters: per tier (max wrist-ball distance, raised arms needed) the
    latest rows first, one per chain, at most n. t (s), dist (box heights, inf without ball)."""
    t, dist, arms, chain = map(np.asarray, (t, dist, arms, chain))
    out, seen = [], set()
    for dmax, need in tiers:
        hit = np.flatnonzero((dist < dmax) & (arms if need else True))
        for i in hit[np.argsort(-t[hit], kind="stable")]:
            if int(chain[i]) not in seen and len(out) < n:
                seen.add(int(chain[i]))
                out.append(int(i))
    return out


def pose_shooters(g, e):
    """Pose shooters of one shot (step 2b): list of dict(frame, box (image of that frame),
    t (release, s rel. to the event), track (or None), dist, arms), best first."""
    f, fps = e["frame"], g.fps
    s = g.rows(g.pose, f + int(np.floor(POSE_WIN[0] * fps)), f + int(np.ceil(POSE_WIN[1] * fps)))
    pf = g.pose["frame"][s]
    k = g.ok[pf]
    pf, pb, kp = pf[k], g.pose["xyxy"][s][k].astype(float), g.pose["kpts"][s][k].astype(np.float32)
    sb = g.rows(g.ball, pf.min(initial=f), pf.max(initial=f))
    bf, bb = g.ball["frame"][sb], g.ball["xyxy"][sb].astype(float)
    kb = (g.ball["conf"][sb] >= POSE_BALL_CONF) & g.ok[bf]
    if not len(pf) or not kb.any():
        return []
    bf = bf[kb]
    ball = g.to_make(f, bf, np.c_[(bb[kb, 0] + bb[kb, 2]) / 2, (bb[kb, 1] + bb[kb, 3]) / 2])
    q = g.to_make(f, np.r_[pf, pf], np.r_[pb[:, :2], pb[:, 2:]])
    box = np.c_[q[:len(pf)], q[len(pf):]]
    h = np.maximum(box[:, 3] - box[:, 1], 1)
    wri = kp[:, [L_WRI, R_WRI]]
    wm = g.to_make(f, np.repeat(pf, 2), wri[:, :, :2].reshape(-1, 2).astype(float)).reshape(-1, 2, 2)
    dist = np.full(len(pf), np.inf)
    for i in range(len(pf)):
        b = ball[bf == pf[i]]
        w = wm[i][wri[i, :, 2] >= KPT_CONF]
        if len(b) and len(w):
            dist[i] = np.hypot(*(b[:, None] - w[None]).transpose(2, 0, 1)).min() / h[i]
    arms = shooting_arms(kp)
    chain = link_boxes(pf, box, max(1, int(round(POSE_GAP * fps))))
    rows = rank_pose_shooters((pf - f) / fps, dist, arms, chain)
    st = g.rows(g.trk, pf.min(), pf.max())
    tid = assign_tracks(pf[rows], pb[rows], g.trk["frame"][st], g.trk["xyxy"][st], g.trk["track_id"][st], POSE_IOU)
    return [dict(frame=int(pf[i]), box=pb[i].tolist(), t=float((pf[i] - f) / fps), track=int(c) if c >= 0 else None,
                 dist=float(dist[i]), arms=bool(arms[i])) for i, c in zip(rows, tid)]


def still_speed(g, rows, cam):
    fr, tid, team = g.trk["frame"][rows], g.trk["track_id"][rows], g.trk["team"][rows]
    k = np.isin(team, ("team1", "team2")) & g.ok[fr]
    if not k.any():
        return float("nan")
    fr, tid = fr[k], tid[k]
    xy = cam.floor(g.to_ref(fr, box_feet(g.trk["xyxy"][rows][k].astype(float))))[:, :2]
    on = (np.abs(xy[:, 0]) < court.LENGTH / 2 + COURT_MARGIN) & (np.abs(xy[:, 1]) < court.WIDTH / 2 + COURT_MARGIN)
    if not on.any():
        return float("nan")
    return net_speed(tid[on], fr[on], xy[on], g.fps)


def ft_anchors(makes, cues, refs, cam):
    """Free-throw spots (court xyz, reference uv) from the shooters of still-play makes."""
    pts = []
    for side in (-1, 1):
        r = [refs[i] for i, e in enumerate(makes)
             if refs[i] is not None and cues[i]["still"] < STILL_MAX and SIDES.get(e.get("hoop")) == side
             and cues[i]["shooter"]["contact"]]
        if len(r) >= MIN_FT_ANCHORS:
            pts.append((np.array([side * FT_X, 0, 0]), np.median(np.array(r), 0)))
    return pts


def lane_anchors(g, makes, cues, cam):
    """Players lined up along the lane at free throws: (reference uv, y = +-LANE_Y) per player
    of a still-play make, from the median feet over LINEUP_WIN."""
    out = []
    for e, c in zip(makes, cues):
        side = SIDES.get(e.get("hoop"))
        if side is None or not c["still"] < STILL_MAX:
            continue
        f, fps = e["frame"], g.fps
        s = g.rows(g.trk, f + int(LINEUP_WIN[0] * fps), f + int(LINEUP_WIN[1] * fps))
        fr, tid = g.trk["frame"][s], g.trk["track_id"][s]
        k = g.ok[fr]
        if not k.any():
            continue
        ref = g.to_ref(fr[k], box_feet(g.trk["xyxy"][s][k].astype(float)))
        for t in np.unique(tid[k]):
            q = np.median(ref[tid[k] == t], 0)
            x, y = cam.floor(q[None])[0, :2]
            if LINEUP_X[0] < side * x < LINEUP_X[1] and LINEUP_Y[0] < abs(y) < LINEUP_Y[1]:
                out.append((q, np.sign(y) * LANE_Y))
    return out


def ft_shooter(g, e, cam, side):
    """Step 4b: (track, last frame in FT_WIN, distance in m) of the player on the free-throw
    spot of hoop `side`, or None."""
    f, fps = e["frame"], g.fps
    s = g.rows(g.trk, f + int(FT_WIN[0] * fps), f + int(FT_WIN[1] * fps))
    fr, tid, team = g.trk["frame"][s], g.trk["track_id"][s], g.trk["team"][s]
    k = g.ok[fr] & (team != "referee")
    if not k.any():
        return None
    fr, tid = fr[k], tid[k]
    xy = cam.floor(g.to_ref(fr, box_feet(g.trk["xyxy"][s][k].astype(float))))[:, :2]
    spot = np.array([side * FT_X, 0.0])
    best = None
    for t in np.unique(tid):
        m = tid == t
        if m.sum() < FT_MIN_S * fps:      # tracks have a box in every frame
            continue
        d = float(np.hypot(*(np.median(xy[m], 0) - spot)))
        if d < FT_SPOT_R and (best is None or d < best[2]):
            best = (int(t), int(fr[m].max()), d)
    return best


def refine_setup(g, hall, mk, mc, mr, cam, log=print):
    """The refit camera of one camera setup from its hall (hoops, floor_points) and its makes
    (cues mc, shooter reference points mr); the fitted camera if the refit is not plausible."""
    pp = hall["camera"]["principal_point"]
    pts = [(np.array([h["side"] * court.HOOP_X, 0, HOOP_BOX_Z]), np.array(h["ref"], float)) for h in hall["hoops"]]
    pts += [(np.array([x, y, 0.0]), np.array(uv, float)) for x, y, *uv in hall.get("floor_points", [])]
    ft = ft_anchors(mk, mc, mr, cam)
    fitted = cam.p
    cam, err, _ = refine_camera(cam, pts + ft, pp)     # first pass: the lane players are found with it
    lanes = lane_anchors(g, mk, mc, cam)
    log(f"refining the camera on {len(pts)} hall points, {len(ft)} free-throw spots, {len(lanes)} lane players")
    cam, err, lerr = refine_camera(cam, pts + ft, pp, lanes, prior=fitted)
    log("  residuals (reference px): " + " ".join(f"{v:.1f}" for v in err) +
        f"; lane players: median |dy| {np.median(np.abs(lerr)) if len(lerr) else float('nan'):.2f} m")
    log(f"  camera params: {np.round(cam.p, 5).tolist()}")
    if not plausible(cam, fitted):
        log("  not plausible (focal length or camera position): the hall's fitted camera is used")
        cam = Camera(fitted, pp)
    return cam


def run(events, g, hall, refine=False, log=print):
    """Shot cues and type of every make and miss. refine: refit the camera, starting from the
    hall's fitted camera (not from an earlier refit), per camera setup (calibrate.hall_setups) on
    the makes of its frames. Returns (events, one camera per setup)."""
    halls = hall_setups(hall)
    cams = [camera_from_hall(h, refined=not refine) for h in halls]
    makes = [e for e in events if e["kind"] in SHOTS]
    setup = [int(g.setup[min(e["frame"], len(g.setup) - 1)]) for e in makes]
    cues, refs = [], []
    for e in makes:
        c = analyse(g, e)
        cues.append(c)
        refs.append(c["shooter"]["ref"] if c["shooter"] else None)
    for c, s in zip(cues, setup):
        c["still"] = still_speed(g, c["still_rows"], cams[s])
    if refine:
        for s, h in enumerate(halls):
            made = [i for i, e in enumerate(makes) if e["kind"] == "make" and setup[i] == s]
            if len(halls) > 1:
                log(f"camera setup {s}: {len(made)} makes")
            cams[s] = refine_setup(g, h, [makes[i] for i in made], [cues[i] for i in made],
                                   [refs[i] for i in made], cams[s], log)
        for c, s in zip(cues, setup):   # stillness again in the refined metres
            c["still"] = still_speed(g, c["still_rows"], cams[s])
    out = []
    for e, c, ref, s in zip(makes, cues, refs, setup):
        cam = cams[s]
        e = {k: v for k, v in e.items() if k not in OUT_FIELDS}
        side = SIDES.get(e.get("hoop"))
        fl, sh = c["flight"], c["shooter"]
        margin = xy = None
        if sh is not None and ref is not None and side is not None:
            xy = cam.floor(ref[None])[0, :2]
            if abs(xy[0]) > court.LENGTH / 2 + OUT_MARGIN:
                xy = None
            else:
                margin = court.three_margin(xy, side)
        flight_s = -sh["t"] if sh is not None else None
        e["shot"] = classify(c["still"], margin, flight_s, fl["apex"] if fl else None, sh is not None and sh["contact"])
        e["shooter_track"] = sh["track"] if sh is not None else None
        if sh is not None:
            e["release_s"] = round(e["time_s"] + sh["t"], 2)
            e["shooter_pose"] = sh["pose"]
            if xy is not None:
                e["shooter_xy"] = [round(float(v), 2) for v in xy]
                e["three_margin"] = round(float(margin), 2)
        if c["pose_shooters"]:
            e["pose_release_s"] = round(e["time_s"] + c["pose_shooters"][0]["t"], 2)
        if e["shot"] == "FT" and side is not None:
            ft = ft_shooter(g, e, cam, side)
            if ft is not None:
                e["ft_track"], e["ft_frame"], e["ft_dist"] = ft[0], ft[1], round(ft[2], 2)
        e["still"] = round(c["still"], 2) if c["still"] == c["still"] else None
        e["flight_s"] = round(flight_s, 2) if flight_s is not None else None
        e["apex"] = round(fl["apex"], 1) if fl else None
        out.append(e)
    others = [e for e in events if e["kind"] not in SHOTS]
    return sorted(out + others, key=lambda e: e["time_s"]), cams


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("events")
    ap.add_argument("det")
    ap.add_argument("tracks")
    ap.add_argument("pan")
    ap.add_argument("hall")
    ap.add_argument("out")
    ap.add_argument("--poses")
    ap.add_argument("--refine", action="store_true", help="refit the camera (hall floor_points, free-throw spots)")
    ap.add_argument("--save-camera", metavar="HALL", help="with --refine: store the camera as camera_refined in this hall file")
    a = ap.parse_args()
    if a.save_camera and not a.refine:
        ap.error("--save-camera needs --refine")
    events = read_events(a.events)
    det = np.load(a.det)
    fps = float(det["fps"])
    tr = np.load(a.tracks)
    tracks = {k: tr[k] for k in ("frame", "track_id", "xyxy", "team")}
    poses = None
    if a.poses:
        p = np.load(a.poses)
        f = np.array([e["frame"] for e in events if e["kind"] in SHOTS])
        lo, hi = f - int(max(FLIGHT_MAX + BACK + 0.2, -POSE_WIN[0]) * fps), f + int(FLIGHT_END * fps) + 1
        keep = np.zeros(len(p["frame"]), bool)
        pf = p["frame"]
        for a0, a1 in zip(lo, hi):
            keep |= (pf >= a0) & (pf < a1)
        poses = {k: p[k][keep] for k in ("frame", "kpts", "xyxy")}
        print(f"{keep.sum()} poses near the makes")
    g = Game({k: det[k] for k in ("frame", "cls", "conf", "xyxy", "fps")}, tracks, np.load(a.pan), poses)
    out, cams = run(events, g, yaml.safe_load(open(a.hall)), refine=a.refine)
    for kind in SHOTS:
        makes = [e for e in out if e["kind"] == kind]
        n = {s: sum(e["shot"] == s for e in makes) for s in ("2P", "3P", "FT")}
        found = sum("release_s" in e for e in makes)
        n_trk = sum(e["shooter_track"] is not None for e in makes)
        n_pose = sum(e.get("shooter_pose") is not None for e in makes)
        print(f"{len(makes)} {kind} events: {n}; shooter found for {found} ({n_trk} with a track id, "
              f"{sum('shooter_xy' in e for e in makes)} with a position); the pose confirms "
              f"{sum(e.get('shooter_pose') is True for e in makes)} of {n_pose} with a pose; "
              f"{sum('pose_release_s' in e for e in makes)} with a pose shooter")
    if a.save_camera:
        for s, cam in enumerate(cams):
            save_refined(a.save_camera, cam, [f"shots.py --refine on {os.path.basename(a.events)}: hall hoops, floor_points,",
                                              "free-throw spots and lane line-ups of the game; used by tracking.py and shots.py"],
                         setup=s)
        print(f"camera_refined written to {a.save_camera}")
    tmp = os.path.join(os.path.dirname(os.path.abspath(a.out)), "." + os.path.basename(a.out) + ".tmp")
    write_events(tmp, out)
    os.replace(tmp, a.out)
    print(f"{a.out}: {len(out)} events")


if __name__ == "__main__":
    main()
