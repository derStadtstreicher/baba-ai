"""Event engine: made baskets and missed shots at the hoops.

Works on cached detections (eval/detect_cache.py, hoop_pass.py), with video time as the
clock; the same logic can run live frame by frame.

Steps per frame:
1. Hoops (--mode): "det" follows every hoop box of the full-frame cache from frame to frame
   in image coordinates (no camera model needed; wall hoops included); "pan" maps the game
   hoops of a hall file into the frame with the pan homographies (camera.py); "both" takes
   the hoop boxes near a projected game hoop, so the rim position comes from the detector
   and the name from the hall; "snap" keeps one hoop per game hoop of the hall in every
   frame: its projection, moved onto a detected hoop box (full frame or high-resolution
   crop) within NAME_DIST rim widths when there is one. "auto" (the default with
   --pan/--hall) decides per game hoop: "both" when the detector sees it (a full-frame box
   at the projection in at least AUTO_COVER of the frames it is in view), else "snap".
   "both" ends a hoop track after TRACK_TTL s without a box and reads balls only in frames
   with a box, so it falls apart when the detector misses the hoop (game 1086 with hoop
   boxes kept in random seconds: recall 0.87 -> 0.82 at 95 %, 0.08 at 10 %; "snap" 0.83 at
   all levels); with every box it finds 1-2 more makes than "snap" on game 1086.
2. Ball candidates from the full frame and from the high-resolution hoop crops.
3. StaticMap per hoop: candidates at a place relative to the hoop where a "ball" has been
   seen for a long time are dropped (a sign next to the hoop, the warm-up rack).
4. MakeDetector per hoop, in rim widths relative to the hoop centre: the ball above the
   rim, then below the rim within MAX_DROP seconds, both near the rim axis. This is only a
   candidate.
5. Trajectory check, TRACK_AFTER seconds later: the ball path through the candidate's
   below-the-rim position (one detection per frame, each within reach of the previous one)
   must cross the rim plane downwards inside the rim, stay near the rim axis in the net and
   just below it, and not come back up above the rim. (A ball that falls just in front of or
   behind the rim looks the same in the image; the trajectory cannot tell those apart.)
   Only accepted makes start the refractory time, so a rejected tip-in does not hide the
   make right after it.
6. Shot attempts per hoop (AttemptDetector): episodes with the ball in the rim zone (around
   the rim, from the backboard above it to the top of the net), at least once above the rim
   plane, so the ball came from above: passes and layups held below the rim do not count.
   The camera is at about rim height, so a ball above the rim in the image is high in the
   air. An episode ends after ZONE_GAP s without the ball in the zone (a ball that bounces
   high off the rim is one attempt). An attempt without an accepted make within MAKE_NEAR s
   is a miss: rim-outs rejected by the trajectory check, and balls off the rim or the
   backboard that never drop below it.

All sizes are in rim widths and all durations in seconds, so the same constants hold for
720p/25 fps and 1080p/60 fps videos. Output: events JSONL (baba_stats/schemas.py), kind
"make" or "miss", with the hoop's image position (hoop_xy) and, with --pan/--hall, its name;
a miss is timed when the ball reaches the rim zone and has zone_s, the seconds the ball
stayed there.

Usage: python -m baba_stats.events CACHE_PREFIX OUT.jsonl [--hoop-pass HP.npz]
                                   [--pan PAN.npz --hall HALL.yaml] [--mode det|pan|both|snap|auto]
"""
import argparse
import os
from collections import deque

import numpy as np
import yaml

from baba_stats.calibrate import hall_setups, pan_setup
from baba_stats.camera import to_image
from baba_stats.schemas import write_events

HOOP, BALL = 0, 1
FULL_SIZE = 960             # full-frame cache used for ball candidates
MIN_CONF = 0.05             # ball (0.10 in game 1080; 0.05 found more makes at the same precision in 1086)
HOOP_CONF = 0.3
LINK = 1.0                  # a hoop box continues a hoop track within this many rim widths
TRACK_TTL = 1.0             # seconds a hoop track survives without a box
NAME_DIST = 1.5             # a hoop box is a game hoop within this many rim widths of its projection
AUTO_COVER = 0.95           # mode "auto": share of in-view frames with a hoop box at the projection for "both"
CELL = 0.3                  # static map cell, rim widths
STATIC_TAU = 30.0           # memory of the static map, seconds
STATIC_S = 1.0              # seconds of hits (decayed) in the 3x3 neighbourhood that make a place static
ABOVE = (-2.5, -0.2)        # dy range above the rim, in rim widths
BELOW = (0.0, 2.5)          # dy range below the rim: from inside the net (a swish is often seen only
                            # there, the net hides it further down) to below the net
MAX_DX = 0.6                # |dx| above the rim for a candidate, in rim widths (0.8 in game 1080)
MAX_DX_BELOW = 0.6          # |dx| below the rim for a candidate
MAX_DROP = 1.2              # seconds from above to below
CAND_GAP = 0.5              # seconds between two candidates at the same hoop (one drop, one candidate)
REFRACTORY = 3.0            # seconds between two accepted makes at the same hoop
# trajectory check (rim widths, seconds); the hoop box is about 0.9 rim widths high, rim on top
RIM_Y = -0.4                # rim plane, relative to the hoop box centre
NET_Y = 0.6                 # a ball centre below this has left the net
TRACK_BEFORE = 1.2          # seconds of ball history used before the candidate
TRACK_AFTER = 0.5           # seconds after the candidate (the decision waits for them)
TRACK_GATE = 0.3            # next detection within TRACK_GATE + TRACK_VMAX * dt of the previous one
TRACK_VMAX = 12.0
TRACK_GAP = 0.35            # the path ends at a gap longer than this (seconds)
# the three limits were chosen on the hand labels of the first half of game 1086 (before 2230 s)
XC_MAX = 0.4                # |dx| where the path crosses the rim plane
XN_MAX = 0.5                # max |dx| in the net (rim plane to NET_Y)
XB_MAX = 0.6                # median |dx| just below the net
EXIT_H = 1.0                # "just below the net": this many rim widths below NET_Y (further down the
                            # ball bounces off players and the floor)
RERISE = 0.2                # back above the rim plane by this much after crossing it: in and out
# shot attempts (misses): the ball in the rim zone, coming from above the rim
ZONE_DX = 1.0               # |dx| of the rim zone, rim widths (the rim itself is +-0.5)
ZONE_Y = (-1.8, 0.0)        # dy range of the rim zone: from a ball on the backboard above the rim to the
                            # top of the net
ZONE_ABOVE = RIM_Y          # one ball centre above the rim plane: the ball comes from above (passes and
                            # layups held below the rim do not)
ZONE_GAP = 1.0              # seconds without the ball in the zone that end an attempt (a ball that bounces
                            # high off the rim comes back within it: one attempt)
ZONE_MIN = 3                # frames with the ball in the zone, at least one of them above the rim
# the zone limits were chosen on the hand labels of the first half of game 1086 (before 2230 s)
MAKE_NEAR = (-1.0, 1.0)     # seconds: a make candidate accepted this close to the attempt makes it a make
HIST = TRACK_BEFORE + TRACK_AFTER + MAX_DROP
SOURCE = "events.v4"


class StaticMap:
    def __init__(self, fps):
        self.decay = 1.0 / (STATIC_TAU * fps)
        self.hits = STATIC_S * fps
        self.cells = {}         # (cx, cy) -> (value, frame)

    def _value(self, key, f):
        v, f0 = self.cells.get(key, (0.0, f))
        return v * np.exp(-(f - f0) * self.decay)

    def is_static(self, p, f):
        cx, cy = int(p[0] // CELL), int(p[1] // CELL)
        return sum(self._value((cx + i, cy + j), f) for i in (-1, 0, 1) for j in (-1, 0, 1)) > self.hits

    def add(self, p, f):
        """One hit per cell and frame (the full frame and the hoop crop often see the same ball)."""
        key = (int(p[0] // CELL), int(p[1] // CELL))
        if self.cells.get(key, (0.0, -1))[1] != f:
            self.cells[key] = (self._value(key, f) + 1.0, f)


class MakeDetector:
    """Candidates: the ball above the rim, then below it within MAX_DROP seconds."""

    def __init__(self):
        self.last_above = None      # (time, conf)
        self.last_cand = -1e9

    def update(self, t, rel):
        """rel: list of (dx, dy, conf) ball positions in rim widths.
        Returns (conf, (dx, dy)) of a candidate (conf: mean ball conf above and below), else None."""
        cand = None
        for dx, dy, c in rel:
            if ABOVE[0] < dy < ABOVE[1] and abs(dx) <= MAX_DX:
                self.last_above = (t, c)
            elif (BELOW[0] < dy < BELOW[1] and abs(dx) <= MAX_DX_BELOW and self.last_above is not None
                  and t - self.last_above[0] <= MAX_DROP and t - self.last_cand > CAND_GAP):
                cand = ((self.last_above[1] + c) / 2, (dx, dy))
                self.last_cand, self.last_above = t, None
        return cand


class AttemptDetector:
    """Shot attempts: episodes with the ball in the rim zone (ZONE_DX x ZONE_Y), at least
    ZONE_MIN frames and one of them above the rim; an episode ends after ZONE_GAP s without
    the ball in the zone."""

    def __init__(self):
        self.ep = None

    def update(self, t, f, rel):
        """rel: list of (dx, dy, conf). Returns the episode that ended (dict) or None."""
        done = self.flush(t)
        hits = [(dx, dy, c) for dx, dy, c in rel if abs(dx) <= ZONE_DX and ZONE_Y[0] < dy < ZONE_Y[1]]
        if hits:
            if self.ep is None:
                self.ep = dict(t=t, frame=f, end=t, frames=0, above=0, conf=0.0)
            ep = self.ep
            ep["end"], ep["frames"] = t, ep["frames"] + 1
            ep["above"] += any(dy < ZONE_ABOVE for _, dy, _ in hits)
            ep["conf"] = max(ep["conf"], max(c for _, _, c in hits))
        return done

    def flush(self, t=None):
        """Ends the episode if the ball has been out of the zone for ZONE_GAP s (always with t=None).
        Returns it if it is an attempt, else None."""
        ep = self.ep
        if ep is None or (t is not None and t - ep["end"] <= ZONE_GAP):
            return None
        self.ep = None
        return ep if ep["frames"] >= ZONE_MIN and ep["above"] else None


def ball_track(hist, anchor):
    """Ball path through anchor (t, dx, dy): from the anchor backwards and forwards, per frame
    the detection nearest the previous point if it is within reach. Returns an (n, 3) array
    t, dx, dy in time order."""
    frames = {}
    for p in hist:
        if anchor[0] - TRACK_BEFORE <= p[0] <= anchor[0] + TRACK_AFTER:
            frames.setdefault(p[0], []).append(p)
    path = [tuple(anchor)]
    for sign in (-1, 1):
        last = anchor
        for t in sorted((t for t in frames if sign * (t - anchor[0]) > 0), key=lambda t: sign * t):
            dt = abs(t - last[0])
            if dt > TRACK_GAP:
                break
            p = min(frames[t], key=lambda p: np.hypot(p[1] - last[1], p[2] - last[2]))
            if np.hypot(p[1] - last[1], p[2] - last[2]) <= TRACK_GATE + TRACK_VMAX * dt:
                path.append(p)
                last = p
    return np.array(sorted(path), float).reshape(-1, 3)


def trajectory(path, t_anchor):
    """Features of a ball path around a candidate, or None without a downward crossing of
    the rim plane before the anchor (the last crossing counts: a ball may bounce on the rim first):
    xc     |dx| where the path crosses the rim plane
    xn     max |dx| in the net after the crossing (NaN: not seen there)
    xb     median |dx| just below the net (EXIT_H rim widths) after the crossing (NaN: not seen
           there, e.g. hidden by the net)
    rerise 1 if the ball comes back above the rim after the crossing"""
    t, dx, dy = path.T
    above = np.flatnonzero((dy < RIM_Y) & (t < t_anchor))
    if not len(above) or above[-1] + 1 >= len(t):
        return None
    i, j = above[-1], above[-1] + 1
    a = (RIM_Y - dy[i]) / (dy[j] - dy[i])
    tc, xc = t[i] + a * (t[j] - t[i]), dx[i] + a * (dx[j] - dx[i])
    after = t > tc
    net = after & (dy < NET_Y)
    exit_ = after & (dy >= NET_Y) & (dy < NET_Y + EXIT_H)
    return dict(xc=float(abs(xc)), xn=float(np.abs(dx[net]).max()) if net.any() else np.nan,
                xb=float(np.median(np.abs(dx[exit_]))) if exit_.any() else np.nan,
                rerise=int((after & (dy < RIM_Y - RERISE)).any()))


def is_make(tr):
    """Accept a candidate by its trajectory features (a NaN feature does not count against it)."""
    return (tr is not None and tr["xc"] <= XC_MAX and not tr["rerise"]
            and not tr["xn"] > XN_MAX and not tr["xb"] > XB_MAX)


class Hoop:
    """One hoop followed over time: position and width in image pixels, static map, make
    detector, recent ball positions and the candidates waiting for their trajectory check."""

    def __init__(self, fps, name=None):
        self.name, self.pos, self.width, self.last = name, None, None, -1e9
        self.static, self.det, self.att = StaticMap(fps), MakeDetector(), AttemptDetector()
        self.hist, self.pending, self.last_make = deque(), [], -1e9
        self.makes, self.attempts = [], []      # accepted make times; attempts waiting for them

    def see(self, pos, width, t):
        self.width = width if self.width is None else 0.8 * self.width + 0.2 * width
        self.pos, self.last = np.asarray(pos, float), t

    def update(self, t, f, balls):
        """Returns the candidates decided at time t (see decide)."""
        rel = []
        for x, y, c in balls:
            p = ((x - self.pos[0]) / self.width, (y - self.pos[1]) / self.width)
            if not self.static.is_static(p, f):
                rel.append((*p, c))
                self.hist.append((t, *p))
            self.static.add(p, f)
        while self.hist and self.hist[0][0] < t - HIST:
            self.hist.popleft()
        cand = self.det.update(t, rel)
        if cand is not None:
            self.pending.append(dict(t=t, frame=f, conf=cand[0], anchor=(t, *cand[1]), **self._where()))
        self._attempt(self.att.update(t, f, rel))
        if self.att.ep is not None and "hoop_xy" not in self.att.ep:
            self.att.ep.update(self._where())      # the hoop where the ball reaches the rim zone
        return self.decide(t)

    def _where(self):
        return dict(hoop=self.name, hoop_xy=[int(self.pos[0]), int(self.pos[1])], rim_px=float(self.width))

    def _attempt(self, ep):
        if ep is not None:
            self.attempts.append(dict(ep, kind="attempt"))

    def decide(self, t=None):
        """Checks the candidates that are TRACK_AFTER seconds old (all with t=None). Returns
        them as dicts with the trajectory features (traj) and the decision (make), and the
        attempts whose make window has passed, with miss = no accepted make near them."""
        done = []
        self._attempt(self.att.flush(t))
        while self.pending and (t is None or self.pending[0]["t"] + TRACK_AFTER <= t):
            c = self.pending.pop(0)
            c["traj"] = trajectory(ball_track(self.hist, c["anchor"]), c["t"])
            c["make"] = is_make(c["traj"]) and c["t"] - self.last_make > REFRACTORY
            if c["make"]:
                self.last_make = c["t"]
                self.makes.append(c["t"])
            done.append(c)
        wait = TRACK_AFTER + MAKE_NEAR[1]
        while self.attempts and (t is None or self.attempts[0]["end"] + wait <= t):
            a = self.attempts.pop(0)
            a["miss"] = not any(a["t"] + MAKE_NEAR[0] <= m <= a["end"] + MAKE_NEAR[1] for m in self.makes)
            done.append(a)
        return done


class HoopTracker:
    """Hoop tracks from per-frame hoop boxes (image coordinates)."""

    def __init__(self, fps):
        self.fps, self.tracks, self.ended = fps, [], []

    def update(self, t, boxes):
        """Returns the hoops seen in this frame; tracks that end are moved to self.ended."""
        self.ended += [h for h in self.tracks if t - h.last > TRACK_TTL]
        self.tracks = [h for h in self.tracks if t - h.last <= TRACK_TTL]
        seen = []
        for b in boxes:
            pos, w = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2), b[2] - b[0]
            free = [h for h in self.tracks if h.last < t]
            h = min(free, key=lambda h: np.hypot(*(h.pos - pos)), default=None)
            if h is None or np.hypot(*(h.pos - pos)) > LINK * w:
                h = Hoop(self.fps)
                self.tracks.append(h)
            h.see(pos, w, t)
            seen.append(h)
        return seen


def rows_by_frame(d, n):
    order = np.argsort(d["frame"], kind="stable")
    starts = np.searchsorted(d["frame"][order], np.arange(n + 1))
    return order, starts


def local_scale(H, p):
    """Image pixels per reference pixel at reference point p (frame with homography H)."""
    q = to_image(H, [p, (p[0] + 10, p[1]), (p[0], p[1] + 10)])
    (ax, ay), (bx, by) = q[1] - q[0], q[2] - q[0]
    return np.sqrt(abs(ax * by - ay * bx)) / 10


def select(d, cls, conf):
    m = (d["cls"] == cls) & (d["conf"] >= conf)
    return {k: d[k][m] for k in ("frame", "conf", "xyxy")}


def in_view(p, size):
    return size is None or (0 <= p[0] < size[0] and 0 <= p[1] < size[1])


def project(H, spec):
    """Image position and rim width of a hall hoop in a frame with homography H."""
    return to_image(H, [spec["ref"]])[0], spec["rim_width"] * local_scale(H, spec["ref"])


def nearest_box(boxes, pos, width):
    """Centre and width of the box nearest pos within NAME_DIST rim widths, else None."""
    if not len(boxes):
        return None
    c = np.column_stack([(boxes[:, 0] + boxes[:, 2]) / 2, (boxes[:, 1] + boxes[:, 3]) / 2])
    d = np.hypot(*(c - pos).T)
    i = int(np.argmin(d))
    return (c[i], float(boxes[i, 2] - boxes[i, 0])) if d[i] < NAME_DIST * width else None


def run(cache_prefix, hoop_file=None, pan_file=None, hall_file=None, mode=None, candidates=False, stats=None):
    """mode: "det" (tracked hoop boxes), "pan" (hall hoops projected), "both" (hoop boxes
    named by the nearest projected game hoop, the others dropped), "snap" (projected game
    hoops moved onto a detected box near them) or "auto" ("both" or "snap" per game hoop by
    how often the detector sees it); default auto with a pan file.
    Returns the make and miss events; with candidates=True every make candidate dict (traj, make)
    and every attempt dict (kind "attempt", miss) instead. stats (dict): per game hoop
    in_view (frames), seen (share of them with a full-frame hoop box at the projection),
    snapped (share with any box, crops included) and mode."""
    mode = mode or ("auto" if pan_file else "det")
    full = np.load(f"{cache_prefix}_{FULL_SIZE}.npz")
    fps, n = float(full["fps"]), int(full["frames"])
    srcs = [select(full, BALL, MIN_CONF)]
    boxes = [select(full, HOOP, HOOP_CONF)]          # hoop boxes: full frame, then the crops
    if hoop_file:
        hp = np.load(hoop_file)
        srcs.append(select(hp, BALL, MIN_CONF))
        boxes.append(select(hp, HOOP, HOOP_CONF))
    srcs = [(s, *rows_by_frame(s, n)) for s in srcs]
    boxes = [(b, *rows_by_frame(b, n)) for b in boxes]

    def boxes_at(f, crops=True):
        return np.concatenate([b["xyxy"][o[s[f]:s[f + 1]]] for b, o, s in boxes[:None if crops else 1]])

    hoop_mode = {}
    if pan_file:
        setups = hall_setups(yaml.safe_load(open(hall_file)))
        specs = [{h["name"]: h for h in hs["hoops"]} for hs in setups]     # game hoops per camera setup
        hall = setups[0]["hoops"]
        pan = np.load(pan_file)
        Hs, ok, setup = pan["H"].astype(np.float64), pan["ok"], pan_setup(pan)
        size = tuple(pan["size"]) if "size" in pan.files else None
        fixed = [Hoop(fps, h["name"]) for h in hall]
        st = {h["name"]: dict(in_view=0, seen=0, snapped=0) for h in hall}
        for f in range(min(n, len(Hs))):            # how often the detector sees each game hoop
            if not ok[f]:
                continue
            for spec in specs[setup[f]].values():
                pos, w = project(Hs[f], spec)
                if in_view(pos, size):
                    s = st[spec["name"]]
                    s["in_view"] += 1
                    s["seen"] += nearest_box(boxes_at(f, False), pos, w) is not None
                    s["snapped"] += nearest_box(boxes_at(f), pos, w) is not None
        for name, s in st.items():
            s["seen"], s["snapped"] = (round(s[k] / max(s["in_view"], 1), 3) for k in ("seen", "snapped"))
            s["mode"] = hoop_mode[name] = (mode if mode != "auto" else
                                           "both" if s["seen"] >= AUTO_COVER else "snap")
        if stats is not None:
            stats.update(st)
    snapped = [h for h in fixed if hoop_mode[h.name] == "snap"] if pan_file else []
    if mode in ("det", "both", "auto"):
        hboxes = select(full, HOOP, HOOP_CONF)
        horder, hstarts = rows_by_frame(hboxes, n)
        tracker = HoopTracker(fps)

    decided = []
    for f in range(n):
        t = f / fps
        if mode != "det":
            if f >= len(Hs) or not ok[f]:
                continue
            for h in fixed:
                pos, w = project(Hs[f], specs[setup[f]][h.name])
                if hoop_mode[h.name] == "snap":
                    near = nearest_box(boxes_at(f), pos, w)
                    pos, w = near if near is not None else (pos, w)
                h.see(pos, w, t)
        hoops = list(fixed) if mode == "pan" else list(snapped)
        if mode in ("det", "both", "auto"):
            seen = tracker.update(t, hboxes["xyxy"][horder[hstarts[f]:hstarts[f + 1]]])
            decided += [c for h in tracker.ended for c in h.decide()]
            tracker.ended = []
            if mode == "det":
                hoops = seen
            else:
                for h in seen:
                    g = min(fixed, key=lambda g: np.hypot(*(g.pos - h.pos)))
                    h.name = g.name if np.hypot(*(g.pos - h.pos)) < NAME_DIST * g.width else None
                hoops += [h for h in seen if h.name and hoop_mode[h.name] == "both"]
        balls = []
        for sub, order, starts in srcs:
            idx = order[starts[f]:starts[f + 1]]
            balls += [((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, float(c)) for b, c in zip(sub["xyxy"][idx], sub["conf"][idx])]
        for h in hoops:
            decided += h.update(t, f, balls) if balls else h.decide(t)
    ends = fixed if mode == "pan" else snapped
    if mode in ("det", "both", "auto"):
        ends = ends + tracker.tracks + tracker.ended
    for h in ends:
        decided += h.decide()
    decided.sort(key=lambda c: c["t"])
    if candidates:
        return decided
    events = []
    for c in decided:
        if c.get("make") or c.get("miss"):
            e = dict(time_s=round(c["t"], 2), frame=c["frame"], kind="miss" if c.get("miss") else "make",
                     team="unknown", conf=round(c["conf"], 3), source=SOURCE, hoop_xy=c["hoop_xy"],
                     rim_px=round(c["rim_px"], 1))
            if c["hoop"]:
                e["hoop"] = c["hoop"]
            if c.get("miss"):
                e["zone_s"] = round(c["end"] - c["t"], 2)
            events.append(e)
    return events


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cache_prefix")
    ap.add_argument("out")
    ap.add_argument("--hoop-pass")
    ap.add_argument("--pan")
    ap.add_argument("--hall")
    ap.add_argument("--mode", choices=("det", "pan", "both", "snap", "auto"))
    a = ap.parse_args()
    if bool(a.pan) != bool(a.hall):
        ap.error("--pan and --hall go together")
    stats = {}
    ev = run(a.cache_prefix, a.hoop_pass, a.pan, a.hall, a.mode, stats=stats)
    for name, st in stats.items():
        print(f"hoop {name}: in view {st['in_view']} frames, a hoop box at the projection in {st['seen']:.2f} "
              f"(full frame), {st['snapped']:.2f} (with the crops): mode {st['mode']}")
    tmp = os.path.join(os.path.dirname(os.path.abspath(a.out)), "." + os.path.basename(a.out) + ".tmp")
    write_events(tmp, ev)
    os.replace(tmp, a.out)
    print(f"{sum(e['kind'] == 'make' for e in ev)} makes, {sum(e['kind'] == 'miss' for e in ev)} misses")


if __name__ == "__main__":
    main()
