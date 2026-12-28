"""Replay the scoring logic of the HBP apps on cached detections, with video time as the clock.

Mirrors process_frame / update_tracking / draw_overlay of main_centric_HBP.py,
main_centric1_HBP.py, main_pro_HBP.py and main_pro1_HBP.py (state 2026-12-01):
- the model's default confidence of 0.25 (the apps call YOLO without conf=)
- player / hoop thresholds, ball threshold with hoop zone (hoop_zone.py)
- ball selection (centric: closest to the vertical frame centre, pro: highest confidence)
- ball fallback to the SORT ball track or the last detection for 1 s (centric only;
  in the pro apps detection runs every frame, so the fallback branch is never used and
  a lost ball keeps its last position)
- gaussian_filter over the last 10 ball positions (on both axes, as in the apps)
- hoop choice (highest confidence, or closest to the frame's mid-height in the *1 apps)
- score: ball centre in the 50x50 box above the hoop centre, then in the box below it within 1 s

Verified against the real main_centric_HBP.py run headless on a 4-minute clip: ball position
and hoop are identical in all frames. The pro apps write player labels onto the frame before
running the ball/hoop model, which changes those detections; the replay uses clean frames, so
for pro it matches the app with that drawing-order bug fixed.

The apps never set the shooting team, so every score is 'unknown'. --shooter-rule restores
the rule of the original main.py (ball in the upper third of a player box: the closest
player's team shoots). --fix applies corrections to compare against: min_conf 0.10 (so the
hoop zone works), smoothing along time only, no stale ball in the pro apps.

Usage:  python eval/replay.py CACHE_PREFIX APP OUT.csv [--shooter-rule] [--fix]
        [--team-colours white dark]
"""
import argparse
import csv
import sys
from pathlib import Path

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hoop_zone import ball_conf_threshold  # noqa: E402
from sort.sort import Sort  # noqa: E402

HOOP, BALL, PLAYER = 0, 1, 2
APPS = {
    "centric": dict(sizes={PLAYER: 960, HOOP: 960, BALL: 960}, player_conf=0.35, hoop_conf=0.35, pick="center",
                    rim="conf", sigma=0.5, player_sort=(90, 2, 0.75), ball_sort=(90, 1, 0.6), every_frame=False),
    "pro": dict(sizes={PLAYER: 1280, HOOP: 640, BALL: 640}, player_conf=0.30, hoop_conf=0.35, pick="conf",
                rim="conf", sigma=1.0, player_sort=(90, 2, 0.25), ball_sort=(45, 1, 0.9), every_frame=True),
}
APPS["centric1"] = dict(APPS["centric"], rim="mid")
APPS["pro1"] = dict(APPS["pro"], rim="mid")
BALL_DEFAULT = 0.30
HSV = {  # colour ranges of the apps
    'purple': [(np.array([125, 50, 50]), np.array([155, 255, 255]))],
    'red': [(np.array([0, 40, 40]), np.array([10, 255, 255])), (np.array([160, 40, 40]), np.array([180, 255, 255]))],
    'yellow': [(np.array([20, 100, 100]), np.array([30, 255, 255]))],
    'green': [(np.array([40, 50, 50]), np.array([80, 255, 255]))],
    'blue': [(np.array([90, 50, 50]), np.array([130, 255, 255]))],
    'orange': [(np.array([10, 100, 100]), np.array([20, 255, 255]))],
    'black': [(np.array([0, 0, 0]), np.array([180, 255, 50]))],
    'white': [(np.array([0, 0, 150]), np.array([180, 60, 255]))],
    'dark': [(np.array([0, 0, 0]), np.array([180, 80, 90]))],
}


def is_colour(bgr, ranges):
    hsv = cv2.cvtColor(np.uint8([[bgr]]), cv2.COLOR_BGR2HSV)[0][0]
    return any(cv2.inRange(np.uint8([[hsv]]), lo, hi)[0][0] > 0 for lo, hi in ranges)


def load(prefix, size):
    d = np.load(f"{prefix}_{size}.npz")
    order = np.argsort(d["frame"], kind="stable")
    frame = d["frame"][order]
    starts = np.searchsorted(frame, np.arange(int(d["frames"]) + 1))
    return dict(cls=d["cls"][order], conf=d["conf"][order], xyxy=d["xyxy"][order].astype(int),
                colour=d["colour"][order], starts=starts, fps=float(d["fps"]), frames=int(d["frames"]))


def boxes(c, f, cls, min_conf):
    s, e = c["starts"][f], c["starts"][f + 1]
    m = (c["cls"][s:e] == cls) & (c["conf"][s:e] > min_conf)
    return c["conf"][s:e][m], c["xyxy"][s:e][m], c["colour"][s:e][m]


def replay(prefix, app, shooter_rule=False, fix=False, team_colours=("white", "dark"), frame_h=720):
    cfg = APPS[app]
    caches = {s: load(prefix, s) for s in set(cfg["sizes"].values())}
    any_c = next(iter(caches.values()))
    fps, n = any_c["fps"], any_c["frames"]
    min_conf = 0.10 if fix else 0.25
    ball_tracker = Sort(*cfg["ball_sort"])
    player_tracker = Sort(*cfg["player_sort"]) if shooter_rule else None
    t1, t2 = (HSV[t] for t in team_colours)
    team_of, centroids, last_seen = {}, {}, {}

    ball_position = None
    last_ball = None            # (position, time)
    ball_track = None           # (position, time)
    positions = []
    top_time = None
    last_team = None
    events = []

    for f in range(n):
        now = f / fps
        # --- process_frame ---
        hc, hb, _ = boxes(caches[cfg["sizes"][HOOP]], f, HOOP, min_conf)
        rims = [list(b) + [c] for c, b in zip(hc, hb) if c > cfg["hoop_conf"]]
        bc, bb, _ = boxes(caches[cfg["sizes"][BALL]], f, BALL, min_conf)
        cands = [(c, list(b)) for c, b in zip(bc, bb) if c > ball_conf_threshold(b, rims, default=BALL_DEFAULT)]
        if not cfg["every_frame"] or fix:
            ball_position = None
        ball_dets = []
        if cands:
            if cfg["pick"] == "center":
                c, b = min(cands, key=lambda x: abs((x[1][1] + x[1][3]) // 2 - frame_h // 2))
            else:
                c, b = max(cands, key=lambda x: x[0])
            ball_position = ((b[0] + b[2]) // 2, (b[1] + b[3]) // 2)
            last_ball = (ball_position, now)
            ball_dets.append(b + [c])
        elif not cfg["every_frame"]:
            if ball_track and now - ball_track[1] < 1.0:
                ball_position = ball_track[0]
            elif last_ball and now - last_ball[1] < 1.0:
                ball_position = last_ball[0]

        # --- update_tracking ---
        person_boxes = []
        if player_tracker is not None:
            pc, pb, pcol = boxes(caches[cfg["sizes"][PLAYER]], f, PLAYER, min_conf)
            keep = pc > cfg["player_conf"]
            dets = np.column_stack([pb[keep], pc[keep]]) if keep.any() else []
            tracks = player_tracker.update(np.array(dets)) if len(dets) else []
            cols = pcol[keep]
            for tr in tracks:
                x1, y1, x2, y2, oid = map(int, tr)
                # colour of the detection whose box matches this track best
                j = int(np.argmin(np.abs(pb[keep] - np.array([x1, y1, x2, y2])).sum(1)))
                avg = cols[j]
                if is_colour(avg, t1):
                    team_of[oid] = "team1"
                elif is_colour(avg, t2):
                    team_of[oid] = "team2"
                else:
                    team_of[oid] = "team1" if oid % 2 == 0 else "team2"
                centroids[oid] = ((x1 + x2) // 2, (y1 + y2) // 2)
                last_seen[oid] = now
                person_boxes.append((x1, y1, x2, y2))
            for oid in [o for o, t in last_seen.items() if now - t > 4]:   # remove_unused_ids
                centroids.pop(oid, None)
                last_seen.pop(oid)
        if ball_dets:
            for tr in ball_tracker.update(np.array(ball_dets)):
                bx1, by1, bx2, by2 = map(int, tr[:4])
                ball_track = (((bx1 + bx2) // 2, (by1 + by2) // 2), now)

        if shooter_rule and ball_position:
            for x1, y1, x2, y2 in person_boxes:
                if x1 < ball_position[0] < x2 and y1 < ball_position[1] < y1 + (y2 - y1) // 3:
                    oid = min(centroids, key=lambda o: np.hypot(centroids[o][0] - ball_position[0],
                                                                centroids[o][1] - ball_position[1]))
                    last_team = team_of.get(oid)
                    break

        # --- draw_overlay ---
        bp = ball_position
        if bp:
            positions.append(bp)
            positions = positions[-10:]
            arr = np.array(positions, float)
            sm = gaussian_filter(arr, sigma=(cfg["sigma"], 0) if fix else cfg["sigma"])
            bp = tuple(sm[-1].astype(int))
        if rims:
            if cfg["rim"] == "conf":
                r = max(rims, key=lambda r: r[4])
            else:
                r = min(rims, key=lambda r: abs((r[1] + r[3]) // 2 - frame_h // 2))
            rx, ry = (r[0] + r[2]) // 2, (r[1] + r[3]) // 2
            top = (rx - 25, ry - 50, rx + 25, ry)
            bot = (rx - 25, ry, rx + 25, ry + 50)
            if bp and top[0] < bp[0] < top[2] and top[1] < bp[1] < top[3]:
                top_time = now
            elif top_time is not None and now - top_time > 1.0:
                top_time = None
            elif (top_time is not None and now - top_time <= 1.0 and bp
                  and bot[0] < bp[0] < bot[2] and bot[1] < bp[1] < bot[3]):
                events.append(dict(time_s=round(now, 2), frame=f, team=last_team or "unknown",
                                   rim_x=rx, rim_y=ry))
                top_time = None
    return events


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cache_prefix")
    ap.add_argument("app", choices=list(APPS))
    ap.add_argument("out")
    ap.add_argument("--shooter-rule", action="store_true")
    ap.add_argument("--fix", action="store_true")
    ap.add_argument("--team-colours", nargs=2, default=["white", "dark"])
    a = ap.parse_args()
    ev = replay(a.cache_prefix, a.app, a.shooter_rule, a.fix, tuple(a.team_colours))
    with open(a.out, "w", newline="") as fh:
        w = csv.DictWriter(fh, ["time_s", "frame", "team", "rim_x", "rim_y"])
        w.writeheader()
        w.writerows(ev)
    print(f"{a.app}: {len(ev)} scores")


if __name__ == "__main__":
    main()
