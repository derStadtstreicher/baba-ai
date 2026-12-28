"""Missed shots (events kind "miss") against the ground truth of a game; the gate scores makes only.

Field-goal misses: miss events whose shot is not FT against the hand labels
(eval/games/<game>_make_labels.csv: make, miss, not-a-shot at a hoop). A detection matches a
label at the same hoop from MATCH_S seconds before the event to MATCH_S seconds after the
ball left the rim zone (zone_s), one to one, nearest first. The labels do not
tell field goals from free throws: a labelled miss taken by an FT-miss detection that matches
a missed free throw of the sheet (below) is a free throw and left out of the field goals.
- recall: labelled field-goal misses with a detection / labelled field-goal misses
- precision: detections on a labelled miss / detections on any label. A detection next to a
  label that another detection already took counts as a duplicate (false); detections with
  no label nearby are listed as unlabelled and left out of the precision.

Missed free throws: miss events with shot FT against the scoresheet rows with made=0 and
shot FT. These rows have no board time of their own (the board does not change), so each is
bracketed by the made baskets around it:
- the miss comes after the made basket before it in the sheet and before the made basket
  after it, so it lies in [lo(previous made) - lag - BASKET_TOL, hi(next made) - lag + BASKET_TOL],
  with lo/hi the board brackets and lag the median board lag, as in the gate (without a lag
  file the gate's board window BOARD_WINDOW instead);
- free throws come in trips: if a neighbouring sheet row of the same trip (same team and
  player, the rows in between free throws too) is a made free throw, the miss lies within
  TRIP_S seconds of that free throw's gate window, which narrows the bracket a lot.
Misses are matched one to one, narrowest window first, to the free FT-miss detection nearest
the window centre (the gate's rule). recall = matched / timed missed free throws; precision =
matched / FT-miss detections after ignore_before_s.

Players (numbers.py makes, field player on misses): how many misses have a player, and on
the matched missed free throws, how many named players are right (team via the game's
team_map, number as on the sheet). Field-goal misses have no player in the ground truth.

A game without hand labels (eval/games/<game>_make_labels.csv) gets the free-throw part only.

Usage:  python eval/miss_check.py --events 1086=cache/1086_events_v4.jsonl [--split 2230]
"""
import argparse
import csv
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "eval"))
from gate import BASKET_TOL, BOARD_WINDOW, GAMES_FILE, load_truth, window  # noqa: E402,F401
from baba_stats.schemas import read_events  # noqa: E402

MATCH_S = 1.5               # detection to hand label, seconds
TRIP_S = 40.0               # free throws of one trip lie this close to each other (substitutions between them)


def near(d, lab):
    """Distance in seconds of label lab from detection d's time span (0 inside), or None
    if it is at another hoop or further than MATCH_S."""
    t0, t1 = d["time_s"], d["time_s"] + d.get("zone_s", 0.0)
    dt = max(t0 - lab["t"], lab["t"] - t1, 0.0)
    return dt if d.get("hoop") == lab["hoop"] and dt <= MATCH_S else None


def match_labels(dets, labels):
    """One-to-one pairs (detection, label), nearest first (see near). Returns (pairs,
    duplicates, unlabelled) with the unmatched detections split by whether a label (taken by
    another detection) is near."""
    cand = sorted((near(d, lab), i, j) for i, d in enumerate(dets) for j, lab in enumerate(labels)
                  if near(d, lab) is not None)
    di, lj, pairs = set(), set(), []
    for _, i, j in cand:
        if i not in di and j not in lj:
            di.add(i)
            lj.add(j)
            pairs.append((dets[i], labels[j]))
    rest = [d for i, d in enumerate(dets) if i not in di]
    close = {id(d) for d in rest for lab in labels if near(d, lab) is not None}
    return pairs, [d for d in rest if id(d) in close], [d for d in rest if id(d) not in close]


def score_fg(misses, labels):
    pairs, dup, unl = match_labels(misses, labels)
    tp = sum(lab["label"] == "miss" for _, lab in pairs)
    n_lab = sum(lab["label"] == "miss" for lab in labels)
    judged = len(pairs) + len(dup)
    return dict(n_labels=n_lab, n_det=len(misses), tp=tp, recall=tp / n_lab if n_lab else None,
                precision=tp / judged if judged else None, on_make=sum(lab["label"] == "make" for _, lab in pairs),
                on_not_a_shot=sum(lab["label"] == "not-a-shot" for _, lab in pairs), duplicates=len(dup),
                unlabelled=[d["time_s"] for d in unl], duplicate_s=[d["time_s"] for d in dup],
                wrong=[(d["time_s"], lab["label"]) for d, lab in pairs if lab["label"] != "miss"],
                missed=[lab["t"] for lab in labels if lab["label"] == "miss" and not any(lab is lb for _, lb in pairs)])


def ft_windows(game_cfg, lag):
    """Windows (lo, hi) in video seconds of the timed missed free throws, with the sheet row."""
    rows = list(csv.DictReader(open(ROOT / game_cfg["gt"])))
    made, _, _ = load_truth(game_cfg)
    by_row = {g["row"]: g for g in made}
    out = []
    for i, r in enumerate(rows):
        if r["made"] != "0" or r["shot"] != "FT" or not r["board_s"]:
            continue
        prev = max((g for g in made if g["row"] < i), key=lambda g: g["row"], default=None)
        nxt = min((g for g in made if g["row"] > i), key=lambda g: g["row"], default=None)
        lo = window(prev, lag)[0] if prev else 0.0      # the gate's window: basket +-3 s with a lag,
        hi = window(nxt, lag)[1] if nxt else 1e9        # else the board window (no lag measured)
        for step in (-1, 1):            # the made free throws of the same trip
            j = i + step
            while (0 <= j < len(rows) and rows[j]["shot"] == "FT"
                   and (rows[j]["team"], rows[j]["player"]) == (r["team"], r["player"])):
                if j in by_row:
                    w = window(by_row[j], lag)
                    lo, hi = max(lo, w[0] - TRIP_S), min(hi, w[1] + TRIP_S)
                    break
                j += step
        out.append(dict(row=i, team=r["team"], player=r["player"], lo=lo, hi=hi))
    return out


def score_ft(misses, wins):
    used, pairs = set(), []
    for w in sorted(wins, key=lambda w: (w["hi"] - w["lo"], w["row"])):
        cand = [i for i, e in enumerate(misses) if i not in used and w["lo"] <= e["time_s"] <= w["hi"]]
        if cand:
            i = min(cand, key=lambda i: abs(misses[i]["time_s"] - (w["lo"] + w["hi"]) / 2))
            used.add(i)
            pairs.append((w, misses[i]))
    return dict(n_gt=len(wins), n_det=len(misses), found=len(pairs), recall=len(pairs) / len(wins) if wins else None,
                precision=len(pairs) / len(misses) if misses else None, pairs=pairs,
                free=[e["time_s"] for i, e in enumerate(misses) if i not in used])


def ft_players(pairs, team_map):
    """(named, right) of the matched missed free throws: the event's player against the sheet row."""
    named = [(w, e) for w, e in pairs if e.get("player") is not None]
    right = sum((team_map or {}).get(e.get("team")) == w["team"] and e["player"] == int(w["player"]) for w, e in named)
    return len(named), right


def fmt(v):
    return "-" if v is None else f"{v:.2f}"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", action="append", required=True, metavar="GAME=PATH")
    ap.add_argument("--games", default=str(GAMES_FILE))
    ap.add_argument("--labels", help="hand labels (default eval/games/<game>_make_labels.csv)")
    ap.add_argument("--split", type=float, help="also report the parts before and after this second")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)
    games = yaml.safe_load(open(a.games))["games"]
    for spec in a.events:
        game, _, path = spec.partition("=")
        cfg = games[game]
        start = cfg.get("ignore_before_s", 0)
        ev = [e for e in read_events(path) if e["kind"] == "miss" and e["time_s"] >= start]
        lab_path = Path(a.labels) if a.labels else ROOT / f"eval/games/{game}_make_labels.csv"
        if not lab_path.exists():       # a new game without hand labels: only the free throws are scored
            print(f"game {game}: no {lab_path.name}, field-goal misses are not scored")
        labels = [dict(r, t=float(r["time_s"])) for r in csv.DictReader(open(lab_path))] if lab_path.exists() else []
        labels = [r for r in labels if r["t"] >= start]
        _, _, lag = load_truth(cfg)
        wins = ft_windows(cfg, lag)
        parts = [("all", -1e9, 1e9)]
        if a.split:
            parts += [(f"<{a.split:g}", -1e9, a.split), (f">={a.split:g}", a.split, 1e9)]
        print(f"game {game}: {len(ev)} miss events ({sum(e.get('shot') == 'FT' for e in ev)} FT)")
        ft_all = score_ft([e for e in ev if e.get("shot") == "FT"], wins)
        ft_labels = {id(lab) for _, lab in match_labels([e for _, e in ft_all["pairs"]], labels)[0] if lab["label"] == "miss"}
        print(f"  {len(ft_labels)} labelled misses are free throws of the sheet (matched FT-miss detections)")
        for name, lo, hi in parts:
            fg = score_fg([e for e in ev if e.get("shot") != "FT" and lo <= e["time_s"] < hi],
                          [r for r in labels if lo <= r["t"] < hi and id(r) not in ft_labels])
            ft = score_ft([e for e in ev if e.get("shot") == "FT" and lo <= e["time_s"] < hi],
                          [w for w in wins if lo <= (w["lo"] + w["hi"]) / 2 < hi])
            print(f"  {name:>7} FG vs labels: recall {fmt(fg['recall'])} ({fg['tp']}/{fg['n_labels']}), precision "
                  f"{fmt(fg['precision'])} (on miss {fg['tp']}, make {fg['on_make']}, not-a-shot {fg['on_not_a_shot']}, "
                  f"duplicate {fg['duplicates']}; {len(fg['unlabelled'])} unlabelled)")
            print(f"  {name:>7} FT vs sheet:  recall {fmt(ft['recall'])} ({ft['found']}/{ft['n_gt']}), precision "
                  f"{fmt(ft['precision'])} ({ft['found']}/{ft['n_det']})")
            part = [e for e in ev if lo <= e["time_s"] < hi]
            if any("player" in e for e in part):
                named, right = ft_players(ft["pairs"], cfg.get("team_map"))
                print(f"  {name:>7} players: {sum(e.get('player') is not None for e in part)}/{len(part)} misses named; "
                      f"matched missed FTs: {right}/{named} named right ({ft['found']} matched)")
            if a.verbose and name == "all":
                print("    FG labels missed:", fg["missed"])
                print("    FG unlabelled detections:", fg["unlabelled"])
                print("    FG detections on other labels:", fg["wrong"], "duplicates:", fg["duplicate_s"])
                for w in sorted(wins, key=lambda w: w["row"]):
                    m = [e["time_s"] for x, e in ft["pairs"] if x is w]
                    print(f"    FT row {w['row']} {w['team']}#{w['player']} window {w['lo']:.1f}..{w['hi']:.1f} "
                          f"({w['hi'] - w['lo']:.0f} s): {m[0] if m else '-'}")
                print("    FT detections without a window:", ft["free"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
