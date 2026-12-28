"""Automatic court calibration from detections: no hand-placed hall file needed.

Uses only what any basketball video has, mapped to the pan reference view (camera.py):
- hoop detections: fixed places in the hall; some are wall hoops, at most 2 are game hoops;
- player boxes: people stand on the floor and are about PLAYER_H tall, so every box is a
  small vertical ruler.

A pinhole camera (position, yaw/pitch/roll, focal length) is fitted for every pair of hoop
candidates, assuming they are the game hoops at (+-HOOP_X, 0, RIM_Z). The pair whose court
rectangle (28 x 15 m) contains the most player feet wins: wall hoops put the court into a
wall, and players stand outside it.

The result maps court metres to reference pixels, so court lines, the 3-point line and the
court area can be drawn or tested in every frame (reference -> frame via the pan homography).

--game-hoops U V U V: the game hoops marked by hand (approximate reference pixels, from the
_hall_check.jpg of a first run); the nearest candidates are taken instead of the best pair.
For a hall where the pair choice fails (game 1044: Pixellot virtual camera, players' camera
height off, so two wall hoops at 22.8 m beat the glass game hoops at 18.9 m).

Camera setups (camera.py: the camera was moved during the video): each setup is calibrated on
its own frames. The first setup is the top level of the hall file, setup k >= 1 is entry k - 1
of its `setups` list (ref_frame, camera, hoops, wall_hoops, later camera_refined); hall_setups()
gives one hall dict per setup and pan_setup() the setup of every frame (0 for old files).
--game-hoops applies to the first setup.

Usage: python -m baba_stats.calibrate CACHE_PREFIX PAN.npz OUT.yaml [--imgsz 960] [--game-hoops U V U V]
"""
import argparse
import itertools
import os

import numpy as np
import yaml
from scipy.optimize import least_squares

from baba_stats import court

HOOP, BALL, PLAYER = 0, 1, 2
RIM_Z = 3.05
HOOP_BOX_Z = 2.90           # centre of a rim+net box, a little below the rim
PLAYER_H = 1.85             # box height of a player in metres (the ruler)
CELL = 20                   # hoop clustering grid, reference pixels at 1280 px frame width
MIN_HOOP_SHARE = 0.005      # a hoop candidate needs this share of all hoop detections
N_PLAYERS = 5000            # player boxes sampled for the fit
COURT_MARGIN = 1.0          # metres around the court that still count as "inside"
MAX_SCREEN_ERR = 0.25       # screened game-hoop distance off by more than this share: fit every pair


def rot(yaw, pitch, roll):
    """World (x along court, y away from camera, z up) -> camera (x right, y down, z forward)."""
    base = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float)
    cy, sy, cp, sp, cr, sr = np.cos(yaw), np.sin(yaw), np.cos(pitch), np.sin(pitch), np.cos(roll), np.sin(roll)
    Rz = np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]])           # yaw about world z
    Rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])           # pitch about camera x
    Rr = np.array([[cr, -sr, 0], [sr, cr, 0], [0, 0, 1]])           # roll about camera z
    return Rr @ Rx @ base @ Rz


class Camera:
    """Pinhole camera in court metres; image = reference pixels."""

    def __init__(self, p, pp):
        self.p = np.asarray(p, float)
        f, cx, cy, cz, yaw, pitch, roll = self.p[:7]
        self.C = np.array([cx, cy, cz])
        self.R = rot(yaw, pitch, roll)
        self.K = np.array([[f, 0, pp[0]], [0, f, pp[1]], [0, 0, 1]])

    def project(self, P):
        q = (np.atleast_2d(P) - self.C) @ self.R.T @ self.K.T
        return q[:, :2] / q[:, 2:]

    def floor(self, uv, z=0.0):
        """Back-project image points onto the plane at height z (metres)."""
        uv = np.atleast_2d(uv)
        d = np.column_stack([uv, np.ones(len(uv))]) @ np.linalg.inv(self.K).T @ self.R
        t = (z - self.C[2]) / d[:, 2]
        return self.C + t[:, None] * d

    def floor_homography(self):
        """3x3 homography court metres (x, y) on the floor -> reference pixels."""
        P = self.K @ self.R @ np.column_stack([np.eye(3), -self.C])
        return P[:, [0, 1, 3]]


def map_rows(Hs, frame, pts):
    """Image points of the given frames -> reference coordinates (vectorised)."""
    q = np.einsum("nij,nj->ni", Hs[frame], np.column_stack([pts, np.ones(len(pts))]))
    return q[:, :2] / q[:, 2:]


def ref_width(Hs, frame, xyxy):
    """Box widths in reference pixels: the image width times the local scale image -> reference
    (square root of the area ratio of the box mapped to the reference view)."""
    x0, y0, x1, y1 = xyxy.T
    corners = [map_rows(Hs, frame, np.column_stack([x, y])) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    xs, ys = np.stack([c[:, 0] for c in corners]), np.stack([c[:, 1] for c in corners])
    area = 0.5 * np.abs((xs * np.roll(ys, -1, 0) - np.roll(xs, -1, 0) * ys).sum(0))
    return (x1 - x0) * np.sqrt(area / np.maximum((x1 - x0) * (y1 - y0), 1e-6))


def hoop_candidates(ref, conf, width, cell=CELL):
    """Fixed hoop places: grid cells with many detections, merged with their neighbours."""
    g = np.floor(ref / cell).astype(int)
    keys, inv, cnt = np.unique(g, axis=0, return_inverse=True, return_counts=True)
    inv = inv.ravel()
    cands, used = [], np.zeros(len(keys), bool)
    for k in np.argsort(-cnt):
        if used[k] or cnt[k] < MIN_HOOP_SHARE * len(ref):
            continue
        near = np.all(np.abs(keys - keys[k]) <= 2, axis=1) & ~used
        used |= near
        m = near[inv]
        cands.append(dict(ref=np.median(ref[m], 0), n=int(m.sum()), conf=float(np.median(conf[m])),
                          width=float(np.median(width[m]))))
    return cands


def estimate_focal(Hs, pp, step=500, min_pan=150):
    """Focal length (pixels of the reference frame) from the pan homographies.

    A camera that only rotates (and zooms) maps a frame to the reference by
    K_ref R K_frame^-1; that is a rotation only for the right focal length. Frames that
    pan far from the reference carry the information.
    """
    def K(f):
        return np.array([[f, 0, pp[0]], [0, f, pp[1]], [0, 0, 1]])

    def frame_error(H, f):
        best = np.inf
        for z in np.linspace(0.6, 1.6, 41):                 # zoom of this frame
            A = np.linalg.inv(K(f)) @ H @ K(f * z)
            A /= np.cbrt(np.linalg.det(A))
            best = min(best, np.sum((A.T @ A - np.eye(3)) ** 2))
        return best

    Hs = Hs[::step]
    c = np.einsum("nij,j->ni", Hs, [pp[0], pp[1], 1.0])
    Hs = Hs[np.abs(c[:, 0] / c[:, 2] - pp[0]) > min_pan]
    if len(Hs) < 5:
        return None
    from scipy.optimize import minimize_scalar
    r = minimize_scalar(lambda f: np.mean([frame_error(H, f) for H in Hs]),
                        bounds=(300, 5000), method="bounded", options=dict(xatol=5))
    return float(r.x)


def fit_pair(h1, h2, head, foot, pp, focal):
    """Fit a camera for hoops h1 (left, x<0) and h2 (right). Returns (Camera, cost per player)."""
    world = np.array([[-court.HOOP_X, 0, HOOP_BOX_Z], [court.HOOP_X, 0, HOOP_BOX_Z]])
    obs = np.array([h1, h2])
    scale = np.linalg.norm(obs[1] - obs[0])
    ruler = np.maximum(foot[:, 1] - head[:, 1], 5)

    def residuals(q):
        cam = Camera(np.r_[focal, q], pp)
        r_h = (cam.project(world) - obs).ravel() / scale * 50          # hoops: strong
        P = cam.floor(foot)
        top = cam.project(P + [0, 0, PLAYER_H])
        bad = np.where(np.isfinite(P[:, 2]) & ((P - cam.C) @ cam.R[2] > 0), 0, 10)
        return np.concatenate([r_h, (top[:, 1] - head[:, 1]) / ruler + bad,
                               (top[:, 0] - head[:, 0]) / ruler])         # roll: players are upright

    best = None
    mid = (obs[0] + obs[1]) / 2
    for dist in (10, 18, 30):
        for height in (4, 8, 14):
            q0 = [0, -dist, height, np.arctan2(mid[0] - pp[0], focal), np.arctan2(height, dist), 0]
            try:
                r = least_squares(residuals, q0, loss="soft_l1", f_scale=0.3, max_nfev=200)
            except ValueError:
                continue
            if r.x[2] > 0 and (best is None or r.cost < best.cost):
                best = r
    if best is None:
        return None, np.inf
    return Camera(np.r_[focal, best.x], pp), best.cost / len(foot)


def fit_players(head, foot, pp, focal):
    """Camera height, pitch and roll from player boxes alone (camera above the origin).

    Players are vertical rulers of PLAYER_H metres standing on the floor; that fixes the
    camera height and tilt. Yaw and position along the floor stay free (set by the hoops).
    """
    ruler = np.maximum(foot[:, 1] - head[:, 1], 5)

    def residuals(q):
        cam = Camera([focal, 0, 0, q[0], 0, q[1], q[2]], pp)
        P = cam.floor(foot)
        top = cam.project(P + [0, 0, PLAYER_H])
        bad = np.where(np.isfinite(P[:, 2]) & ((P - cam.C) @ cam.R[2] > 0), 0, 10)
        return np.concatenate([(top[:, 1] - head[:, 1]) / ruler + bad, (top[:, 0] - head[:, 0]) / ruler])

    best = None
    for height in (4, 8, 14):
        for pitch in (0.1, 0.3, 0.6):
            r = least_squares(residuals, [height, pitch, 0], loss="soft_l1", f_scale=0.3, max_nfev=200)
            if r.x[0] > 0 and (best is None or r.cost < best.cost):
                best = r
    return Camera([focal, 0, 0, best.x[0], 0, best.x[1], best.x[2]], pp)


def court_frame(a, b):
    """Floor transform for hoops at floor points a (left) and b: returns xy -> court xy."""
    mid, u = (a + b) / 2, (b - a) / np.linalg.norm(b - a)
    v = np.array([-u[1], u[0]])
    return lambda P: np.column_stack([(P - mid) @ u, (P - mid) @ v])


def inside(P, margin=COURT_MARGIN):
    return (np.abs(P[:, 0]) < court.LENGTH / 2 + margin) & (np.abs(P[:, 1]) < court.WIDTH / 2 + margin)


def nearest_candidates(cands, points):
    """Indices of the candidates nearest to the given reference points (left one first)."""
    refs = np.array([c["ref"] for c in cands])
    idx = [int(np.argmin(np.linalg.norm(refs - np.asarray(q, float), axis=1))) for q in points]
    if len(set(idx)) < len(idx):
        raise ValueError(f"game hoops {points} share the candidate {idx}")
    return sorted(idx, key=lambda k: cands[k]["ref"][0])


def calibrate(hoop_ref, hoop_conf, hoop_width, head, foot, pp, focal, log=print, cell=CELL, game_hoops=None):
    """Pick the game hoops among the candidates and fit the camera. Returns a dict.

    Constraints: at most two game hoops, 2 * HOOP_X = 24.85 m apart at rim height, with the
    players' feet inside the 28 x 15 m court between them. game_hoops (two reference points
    marked by hand) skips the choice: the nearest candidates are the game hoops.
    """
    cands = hoop_candidates(hoop_ref, hoop_conf, hoop_width, cell)
    log(f"{len(cands)} hoop candidates: " + ", ".join(f"({c['ref'][0]:.0f},{c['ref'][1]:.0f}) n={c['n']}" for c in cands))
    cam0 = fit_players(head, foot, pp, focal)
    log(f"camera from players: height {cam0.C[2]:.1f} m, pitch {np.degrees(cam0.p[5]):.1f} deg, "
        f"roll {np.degrees(cam0.p[6]):.1f} deg")
    hoop_xy = cam0.floor(np.array([c["ref"] for c in cands]), z=HOOP_BOX_Z)[:, :2]
    feet = cam0.floor(foot)[:, :2]
    if game_hoops is not None:
        i, j = nearest_candidates(cands, game_hoops)
        log(f"game hoops given: candidates {i}-{j}")
        return fit_and_describe(cands, i, j, head, foot, pp, focal, log)
    results = []
    for a, b in itertools.combinations(range(len(cands)), 2):
        i, j = sorted((a, b), key=lambda k: cands[k]["ref"][0])
        dist = float(np.linalg.norm(hoop_xy[j] - hoop_xy[i]))
        share = float(inside(court_frame(hoop_xy[i], hoop_xy[j])(feet)).mean())
        score = share - abs(dist / (2 * court.HOOP_X) - 1)
        results.append((score, i, j, dist))
        log(f"  pair {i}-{j}: {dist:.1f} m apart (game hoops: {2 * court.HOOP_X:.2f}), players inside {share:.2f}")
    score, i, j, dist = max(results)
    if abs(dist / (2 * court.HOOP_X) - 1) > MAX_SCREEN_ERR:
        # the camera is about as high as the rims, so the hoops' rays barely meet the rim plane and the
        # screening from players alone is useless: fit a camera for every pair, keep the one whose
        # court holds the most players
        log("screening failed; full fit for every pair")
        fits = []
        for a, b in itertools.combinations(range(len(cands)), 2):
            i, j = sorted((a, b), key=lambda k: cands[k]["ref"][0])
            cam, cost = fit_pair(cands[i]["ref"], cands[j]["ref"], head, foot, pp, focal)
            share = float(inside(cam.floor(foot)[:, :2]).mean()) if cam else 0.0
            fits.append((share - cost, i, j))
            log(f"  pair {i}-{j}: players inside {share:.2f}, cost {cost:.4f}")
        score, i, j = max(fits)
    return fit_and_describe(cands, i, j, head, foot, pp, focal, log)


def fit_and_describe(cands, i, j, head, foot, pp, focal, log=print):
    """Camera fitted for game hoops i (left) and j; the hall dict of calibrate."""
    cam, cost = fit_pair(cands[i]["ref"], cands[j]["ref"], head, foot, pp, focal)
    share = float(inside(cam.floor(foot)[:, :2]).mean())
    log(f"game hoops {i}-{j}: camera at ({cam.C[0]:.1f}, {cam.C[1]:.1f}, {cam.C[2]:.1f}) m, "
        f"players inside {share:.2f}, cost {cost:.4f}")
    hoops = []
    for name, side, k in (("left", -1, i), ("right", 1, j)):
        rim = cam.project([[side * court.HOOP_X, 0, RIM_Z]])[0]
        # ref and rim_width as the detector sees the hoop, both in reference pixels: in a frame the
        # rim is rim_width times the local scale of the pan homography wide (events.local_scale)
        hoops.append(dict(name=name, side=side, ref=[round(float(v), 1) for v in cands[k]["ref"]],
                          rim_width=round(cands[k]["width"], 1), model=[round(float(v), 1) for v in rim]))
    others = [[round(float(v), 1) for v in c["ref"]] for k, c in enumerate(cands) if k not in (i, j)]
    return dict(camera=dict(params=[round(float(v), 5) for v in cam.p], principal_point=[float(v) for v in pp],
                            players_inside=round(share, 3)),
                hoops=hoops, wall_hoops=others)


SETUP_KEYS = ("camera", "camera_refined", "hoops", "wall_hoops", "floor_points", "ref_frame")


def hall_setups(hall):
    """One hall dict per camera setup: the top level, then each entry of `setups` on top of the
    hall-level keys (camera_mask, ...)."""
    base = {k: v for k, v in hall.items() if k not in SETUP_KEYS + ("setups",)}
    return [hall] + [{**base, **s} for s in hall.get("setups") or []]


def pan_setup(pan):
    """Camera setup of every frame of a pan file (camera.py); zeros for files without setups."""
    return pan["setup"].astype(int) if "setup" in getattr(pan, "files", pan) else np.zeros(len(pan["ok"]), int)


def cameras_from_hall(hall, refined=True):
    """camera_from_hall of every camera setup."""
    return [camera_from_hall(h, refined) for h in hall_setups(hall)]


def camera_from_hall(hall, refined=True):
    """The hall's camera: camera_refined (shots.py --refine --save-camera) if there is one and
    refined is true, else the camera fitted by calibrate."""
    c = hall.get("camera_refined") if refined else None
    c = c or hall["camera"]
    return Camera(c["params"], c["principal_point"])


def replace_block(path, key, lines):
    """Replace the top-level block `key:` of a YAML file (text edit; the other keys and their
    comments stay) by the given lines, appended at the end. Written atomically."""
    out, skip = [], False
    for ln in open(path).read().splitlines():
        if ln.startswith(f"{key}:"):
            skip = True
        elif skip and not ln.startswith((" ", "- ")) and ln.strip():     # list items may start at column 0
            skip = False
        if not skip:
            out.append(ln)
    while out and not out[-1].strip():
        out.pop()
    tmp = os.path.join(os.path.dirname(os.path.abspath(path)), "." + os.path.basename(path) + ".tmp")
    with open(tmp, "w") as fh:
        fh.write("\n".join(out + list(lines)) + "\n")
    os.replace(tmp, path)


def refined_dict(cam):
    return dict(params=[round(float(v), 5) for v in cam.p], principal_point=[float(cam.K[0, 2]), float(cam.K[1, 2])])


def save_refined(path, cam, comment=(), setup=0):
    """Store cam as camera_refined of camera setup `setup` in the hall file at path. Setup 0: the
    top-level block, with the comment lines inside it; the other keys and their comments stay.
    Other setups: their entry of the `setups` block (rewritten without comments)."""
    if setup == 0:
        lines = ["camera_refined:"] + [f"  # {c}" for c in comment]
        lines += [f"  params: [{', '.join(f'{v:.5f}' for v in cam.p)}]",
                  f"  principal_point: [{cam.K[0, 2]:.1f}, {cam.K[1, 2]:.1f}]"]
        replace_block(path, "camera_refined", lines)
        return
    setups = yaml.safe_load(open(path))["setups"]
    setups[setup - 1]["camera_refined"] = refined_dict(cam)
    replace_block(path, "setups", yaml.safe_dump(dict(setups=setups), sort_keys=False,
                                                 default_flow_style=None).splitlines())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cache_prefix")
    ap.add_argument("pan")
    ap.add_argument("out")
    ap.add_argument("--imgsz", type=int, default=960)
    ap.add_argument("--game-hoops", type=float, nargs=4, metavar=("U1", "V1", "U2", "V2"),
                    help="game hoops marked by hand, reference pixels")
    a = ap.parse_args()
    d = np.load(f"{a.cache_prefix}_{a.imgsz}.npz")
    pan = np.load(a.pan)
    Hs, ok, setup = pan["H"].astype(np.float64), pan["ok"], pan_setup(pan)
    size = d["size"] if "size" in d.files else pan["size"] if "size" in pan.files else (1280, 720)
    refs = pan["setup_ref"].tolist() if "setup_ref" in pan.files else [int(pan["ref_frame"]) if "ref_frame" in pan.files else 0]
    halls = []
    for s, ref in enumerate(refs):
        if len(refs) > 1:
            print(f"camera setup {s} (frames {np.flatnonzero(setup == s)[[0, -1]].tolist()}, reference frame {ref})")
        given = np.reshape(a.game_hoops, (2, 2)) if a.game_hoops and s == 0 else None
        halls.append(calibrate_setup(d, Hs, ok & (setup == s), size, float(pan["fps"]), given))
    hall = dict(halls[0])
    if len(halls) > 1:
        hall["setups"] = [dict(ref_frame=int(r), **h) for r, h in zip(refs[1:], halls[1:])]
    tmp = a.out + ".tmp"
    with open(tmp, "w") as fh:
        fh.write("# Generated by baba_stats/calibrate.py from detections; reference = pan reference view "
                 f"(frame {refs[0]} of the video)" + ("; setups: the other camera setups.\n" if len(halls) > 1 else ".\n"))
        yaml.safe_dump(hall, fh, sort_keys=False, default_flow_style=None)
    os.replace(tmp, a.out)
    print(yaml.safe_dump(hall, sort_keys=False, default_flow_style=None))


def calibrate_setup(d, Hs, ok, size, fps, given=None):
    """calibrate() on the detections of the frames where ok (one camera setup)."""
    cls, conf, fr, b = d["cls"], d["conf"], d["frame"], d["xyxy"]
    valid = fr < len(Hs)
    valid[valid] &= ok[fr[valid]]

    m = valid & (cls == HOOP) & (conf > 0.3)
    hoop_ref = map_rows(Hs, fr[m], np.column_stack([(b[m, 0] + b[m, 2]) / 2, (b[m, 1] + b[m, 3]) / 2]))

    idx = np.flatnonzero(valid & (cls == PLAYER) & (conf > 0.6))
    idx = np.random.default_rng(0).choice(idx, min(N_PLAYERS, len(idx)), replace=False)
    cx = (b[idx, 0] + b[idx, 2]) / 2
    head = map_rows(Hs, fr[idx], np.column_stack([cx, b[idx, 1]]))
    foot = map_rows(Hs, fr[idx], np.column_stack([cx, b[idx, 3]]))
    w, h = (int(v) for v in size)
    pp = (w / 2, h / 2)
    focal = estimate_focal(Hs[ok], pp, step=max(1, int(round(500 * fps / 25))))
    print(f"focal length from the pan: {focal:.0f} px")
    return calibrate(hoop_ref, conf[m], ref_width(Hs, fr[m], b[m]), head, foot, pp, focal, cell=CELL * w / 1280,
                     game_hoops=given)

if __name__ == "__main__":
    main()
