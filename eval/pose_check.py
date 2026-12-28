"""AP10 check: is the shooter seen with raised arms before each precisely timed make?

For every made basket of the timed ground truth whose board bracket is at most
PRECISE_BRACKET s (as in eval/gate.py), the basket happened in [lo - lag, hi - lag]. In the
LOOK_BACK s before that window and in the window itself, a covered frame counts when a
pose (baba_stats/pose.py) has raised arms and a ball box lies within BALL_DIST person
heights of one of its wrists. Reports per make whether such a frame exists.

Usage:  python eval/pose_check.py POSES.npz CACHE_960.npz [--game 1086] [--frames OUT.json]
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from baba_stats.pose import BALL, L_WRI, R_WRI, by_frame, raised_arms  # noqa: E402
from eval.gate import GAMES_FILE, PRECISE_BRACKET, load_truth  # noqa: E402

LOOK_BACK = 3.0     # s before the basket window (release to basket is about 1 s; the bracket adds the rest)
BALL_CONF = 0.2
BALL_DIST = 0.4     # ball centre to wrist, in person box heights
KPT_CONF = 0.3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("poses")
    ap.add_argument("det")
    ap.add_argument("--game", default="1086")
    ap.add_argument("--frames", help="write the best frame per make (for check images)")
    a = ap.parse_args()
    made, _, lag = load_truth(yaml.safe_load(open(GAMES_FILE))["games"][a.game])
    p, d = np.load(a.poses), np.load(a.det)
    fps, n = float(p["fps"]), int(d["frames"])
    covered = np.zeros(n, bool)
    covered[p["covered"]] = True
    up = raised_arms(p["kpts"], KPT_CONF)
    po, ps = by_frame(p["frame"], n)
    bm = (d["cls"] == BALL) & (d["conf"] >= BALL_CONF)
    bf, bx = d["frame"][bm], d["xyxy"][bm]
    bo, bs = by_frame(bf, n)

    out, rows = [], []
    for g in made:
        if g["hi"] - g["lo"] > PRECISE_BRACKET:
            continue
        f0, f1 = int((g["lo"] - lag - LOOK_BACK) * fps), int((g["hi"] - lag) * fps)
        n_cov = int(covered[f0:f1 + 1].sum())
        raised, shooter = [], []
        for f in range(f0, f1 + 1):
            idx = po[ps[f]:ps[f + 1]]
            idx = idx[up[idx]]
            if not len(idx):
                continue
            raised.append(f)
            balls = bx[bo[bs[f]:bs[f + 1]]]
            if not len(balls):
                continue
            c = np.c_[(balls[:, 0] + balls[:, 2]) / 2, (balls[:, 1] + balls[:, 3]) / 2]
            for i in idx:
                k = p["kpts"][i].astype(np.float32)
                h = p["xyxy"][i][3] - p["xyxy"][i][1]
                w = k[[L_WRI, R_WRI]]
                w = w[w[:, 2] >= KPT_CONF, :2]
                if len(w) and np.hypot(*(c[:, None] - w[None]).transpose(2, 0, 1)).min() < BALL_DIST * h:
                    shooter.append((f, int(i)))
                    break
        r = dict(t=round(g["lo"] - lag, 1), q=g["quarter"], team=g["team"], player=g["player"], shot=g["shot"],
                 covered=n_cov, raised=len(raised), shooter=len(shooter),
                 best=shooter[len(shooter) // 2] if shooter else None)
        rows.append(r)
        print(f"{r['t']:8.1f}s Q{r['q']} {r['team']}#{r['player']:>3} {r['shot']:>2}  covered {n_cov:4d}  "
              f"raised-arm frames {len(raised):4d}  with ball at hands {len(shooter):4d}", flush=True)
        out.append(r)
    k = len(rows)
    print(f"{k} precise makes: shooter with raised arms and ball at hands in {sum(r['shooter'] > 0 for r in rows)}, "
          f"raised arms (any pose) in {sum(r['raised'] > 0 for r in rows)}")
    if a.frames:
        json.dump(out, open(a.frames, "w"), indent=1)


if __name__ == "__main__":
    main()
