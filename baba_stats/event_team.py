"""Team of each shot event (makes and misses) from the side it attacks (AP6 baseline).

The team attacking a hoop is fixed per half; the teams switch sides at half time. Which
colour cluster attacks which hoop comes from where the players stand: in a half-court set
the defenders stand between their opponents and the basket, so the team that is closer to
the hoop on average defends it. Frames with the play in one half (median player x beyond
HALF_COURT_X) vote; per half the hypothesis "team1 attacks left, team2 right" or the reverse
wins.

Cross-check per make: the colour of the NEAREST players closest to the hoop shortly before
the make (when the ball was above the rim), stored as team_near; its agreement with the side
rule is reported. It is weak: the players under the rim are mostly the defenders (game 1086:
30 of 75 makes agree), so the side rule alone gives the team.

--break-frames A B drops the events in frames A..B-1 (the halftime break): the teams warm up
there, and those makes must not count for the score (game 1080: 19 of 48 makes).

Usage: python -m baba_stats.event_team TRACKS.npz EVENTS.jsonl OUT.jsonl --half-frame N [--break-frames A B]
"""
import argparse
import os

import numpy as np

from baba_stats import court
from baba_stats.schemas import read_events, write_events

TEAMS = ("team1", "team2")
SIDES = {"left": -1, "right": 1}
STEP = 6                    # every STEP-th frame votes
HALF_COURT_X = 4.0          # metres: median player x beyond this = play in one half
MIN_PER_TEAM = 3            # players of each team on the court for a vote
COURT_MARGIN = 1.0
ABOVE_S = 0.4               # the ball is above the rim about this long before the make frame
NEAR_WINDOW_S = 0.3         # +- seconds around that moment
NEAREST = 3                 # players nearest the hoop that vote


def on_court(xy):
    return (np.abs(xy[:, 0]) < court.LENGTH / 2 + COURT_MARGIN) & (np.abs(xy[:, 1]) < court.WIDTH / 2 + COURT_MARGIN)


def side_votes(frame, team, xy, half_frame, step=STEP):
    """votes[half][side] = (frames where team1 is farther from that hoop, frames where team2 is)."""
    m = np.isin(team, TEAMS) & np.isfinite(xy).all(1) & (frame % step == 0)
    m[m] = on_court(xy[m])
    frame, team, xy = frame[m], team[m], xy[m]
    votes = {h: {s: [0, 0] for s in SIDES} for h in (0, 1)}
    if len(frame) == 0:
        return votes
    bounds = np.flatnonzero(np.diff(frame)) + 1
    for idx in np.split(np.arange(len(frame)), bounds):
        x = xy[idx, 0]
        mx = np.median(x)
        if abs(mx) < HALF_COURT_X:
            continue
        side = "right" if mx > 0 else "left"
        d = np.hypot(*(xy[idx] - court.hoop(SIDES[side])).T)
        t1, t2 = team[idx] == TEAMS[0], team[idx] == TEAMS[1]
        if t1.sum() < MIN_PER_TEAM or t2.sum() < MIN_PER_TEAM:
            continue
        h = int(frame[idx[0]] >= half_frame)
        votes[h][side][0 if d[t1].mean() > d[t2].mean() else 1] += 1
    return votes


def attackers(votes):
    """Per half {side: team}; also the share of votes behind the decision."""
    out, share = {}, {}
    for h, v in votes.items():
        a = v["left"][0] + v["right"][1]         # team1 attacks left, team2 right
        b = v["left"][1] + v["right"][0]
        out[h] = {"left": TEAMS[0], "right": TEAMS[1]} if a >= b else {"left": TEAMS[1], "right": TEAMS[0]}
        share[h] = max(a, b) / max(a + b, 1)
    return out, share


def near_team(frame, team, xy, e, fps, nearest=NEAREST):
    """Majority colour of the players nearest the make's hoop while the ball was above the rim."""
    side = SIDES.get(e.get("hoop"))
    if side is None:
        return "unknown"
    f0 = e["frame"] - ABOVE_S * fps
    lo, hi = np.searchsorted(frame, [f0 - NEAR_WINDOW_S * fps, f0 + NEAR_WINDOW_S * fps])
    votes = {t: 0 for t in TEAMS}
    for f in np.unique(frame[lo:hi]):
        a, b = np.searchsorted(frame, [f, f + 1])
        ok = np.isin(team[a:b], TEAMS) & np.isfinite(xy[a:b]).all(1)
        if ok.sum() < nearest:
            continue
        d = np.hypot(*(xy[a:b][ok] - court.hoop(side)).T)
        for t in team[a:b][ok][np.argsort(d)[:nearest]]:
            votes[t] += 1
    if votes[TEAMS[0]] == votes[TEAMS[1]]:
        return "unknown"
    return max(votes, key=votes.get)


def drop_break(events, break_frames, log=print):
    """Events outside the frames break_frames[0]..break_frames[1]-1 (None: all)."""
    if break_frames is None:
        return list(events)
    a, b = break_frames
    out = [e for e in events if not a <= e["frame"] < b]
    log(f"halftime break frames {a}-{b}: dropped {len(events) - len(out)} events "
        f"({sum(e['kind'] == 'make' for e in events) - sum(e['kind'] == 'make' for e in out)} makes)")
    return out


def assign(events, tracks, half_frame, log=print):
    frame, team, xy, fps = tracks["frame"], tracks["team"], tracks["court_xy"], float(tracks["fps"])
    order = np.argsort(frame, kind="stable")
    frame, team, xy = frame[order], team[order], xy[order].astype(np.float64)
    votes = side_votes(frame, team, xy, half_frame)
    att, share = attackers(votes)
    for h in (0, 1):
        log(f"half {h + 1}: team1 farther from left/right hoop in {votes[h]['left'][0]}/{votes[h]['right'][0]} "
            f"frames, team2 in {votes[h]['left'][1]}/{votes[h]['right'][1]}; attack {att[h]} ({share[h]:.2f})")
    if att[0] == att[1]:
        log("warning: no side switch at half time")
    agree = total = 0
    out = []
    for e in events:
        e = dict(e)
        h = int(e["frame"] >= half_frame)
        e["team"] = att[h].get(e.get("hoop"), "unknown")
        e["team_near"] = near_team(frame, team, xy, e, fps)
        if e["team"] in TEAMS and e["team_near"] in TEAMS:
            total += 1
            agree += e["team"] == e["team_near"]
        out.append(e)
    log(f"nearest-player cross-check agrees on {agree}/{total} events")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tracks")
    ap.add_argument("events")
    ap.add_argument("out")
    ap.add_argument("--half-frame", type=int, required=True, help="first frame of the second half")
    ap.add_argument("--break-frames", type=int, nargs=2, metavar=("A", "B"),
                    help="halftime break: events in frames A..B-1 are dropped (warm-up)")
    a = ap.parse_args()
    with np.load(a.tracks) as d:
        tracks = {k: d[k] for k in ("frame", "team", "court_xy", "fps")}
    out = assign(drop_break(read_events(a.events), a.break_frames), tracks, a.half_frame)
    tmp = os.path.join(os.path.dirname(os.path.abspath(a.out)), "." + os.path.basename(a.out) + ".tmp")
    write_events(tmp, out)
    os.replace(tmp, a.out)
    print(f"{a.out}: {len(out)} events")


if __name__ == "__main__":
    main()
