"""Compare detected scores (replay.py output) with the timed ground truth of a game.

A detection matches a made basket if it lies within [board_s + LO, board_s + HI]: the board
changes a few seconds after the basket, and board_s itself is accurate to about +-10 s.
Matching is one-to-one, in time order (earliest free detection in the window).

Usage:  python eval/compare.py GROUND_TRUTH_timed.csv DETECTIONS.csv [--team1 A]
"""
import argparse
import csv

WINDOWS = [(-10, 5), (-20, 5), (-30, 10)]
MAIN = (-20, 5)


def match(gt, det, lo, hi):
    used, pairs = set(), []
    for g in gt:
        cand = [i for i, d in enumerate(det) if i not in used and lo <= d["time_s"] - g["board_s"] <= hi]
        if cand:
            i = min(cand, key=lambda i: det[i]["time_s"])
            used.add(i)
            pairs.append((g, det[i]))
    return pairs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gt")
    ap.add_argument("det")
    ap.add_argument("--team1", default="A", help="sheet team (A/B) that replay's team1 colour belongs to")
    a = ap.parse_args()
    gt = [dict(r, board_s=float(r["board_s"])) for r in csv.DictReader(open(a.gt)) if r["made"] == "1"]
    det = [dict(r, time_s=float(r["time_s"])) for r in csv.DictReader(open(a.det))]
    team_map = {"team1": a.team1, "team2": "B" if a.team1 == "A" else "A"}

    print(f"ground truth: {len(gt)} made baskets ({sum(g['shot'] == 'FT' for g in gt)} free throws); "
          f"detections: {len(det)}")
    print(f"{'window (s)':>12} {'found':>6} {'recall':>7} {'false':>6} {'precision':>9}")
    for lo, hi in WINDOWS:
        p = match(gt, det, lo, hi)
        mark = "  <-" if (lo, hi) == MAIN else ""
        print(f"{f'{lo:+d}..{hi:+d}':>12} {len(p):6d} {len(p) / len(gt):7.2f} {len(det) - len(p):6d} "
              f"{len(p) / max(1, len(det)):9.2f}{mark}")

    p = match(gt, det, *MAIN)
    for shot in ("2P", "3P", "FT"):
        n = sum(g["shot"] == shot for g in gt)
        k = sum(g["shot"] == shot for g, _ in p)
        print(f"  {shot}: {k}/{n} found")
    known = [(g, d) for g, d in p if d["team"] in team_map]
    if known:
        ok = sum(team_map[d["team"]] == g["team"] for g, d in known)
        print(f"  team: {ok}/{len(known)} correct among found baskets with a team")
    else:
        print("  team: no detection has a team")
    offs = sorted(d["time_s"] - g["board_s"] for g, d in p)
    if offs:
        print(f"  detection - board change: median {offs[len(offs) // 2]:+.1f} s")


if __name__ == "__main__":
    main()
