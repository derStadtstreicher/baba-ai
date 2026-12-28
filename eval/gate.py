"""Evaluation gate: score pipeline events against the scoresheet ground truth of each game.

Every PR runs it. It fails (exit code 1) when a rate metric drops by more than TOLERANCE
against the stored baseline, or with --targets when an acceptance target is missed.

Matching of made baskets, one-to-one:
- board lag known (eval/games/<game>_board_lag.csv, from AP1): the basket happened at
  board_s - median lag, and a detection matches within +-BASKET_TOL seconds;
- lag unknown: the window board_s + BOARD_WINDOW, as in eval/compare.py.
When the board was out of view, the timed CSV brackets the change between
board_last_old_s and board_first_new_s, and the window spans that bracket. Baskets with
the narrowest windows are matched first, each to the free detection nearest the window
centre. Several baskets that share one bracket are then re-paired with their detections in
time order (the sheet order is the time order). recall_precise counts only baskets whose bracket is at most PRECISE_BRACKET
seconds. Baskets without a time (before the board was first seen) are left out, and so
are detections before the game's ignore_before_s. Baskets with time_source "cut" happened in
footage cut from the video (checked by eye); they are left out and counted in n_cut.

Team letters are the scoresheet's A/B. Events may still carry team1/team2 (colour clusters):
then the game's team_map in eval/games.yaml is used, or else the better of the two mappings,
which the report marks as inferred.

Usage:  python eval/gate.py --events 1080=out/1080_events.jsonl [--events 1086=...]
                            [--baseline eval/baseline.json] [--update-baseline] [--targets]
                            [--report report.json]
"""
import argparse
import csv
import json
import statistics
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from baba_stats.schemas import read_events  # noqa: E402

GAMES_FILE = ROOT / "eval/games.yaml"
BASELINE_FILE = ROOT / "eval/baseline.json"
BASKET_TOL = 3.0
BOARD_WINDOW = (-20.0, 5.0)
PRECISE_BRACKET = 5.0
TOLERANCE = 0.02
RATES = ("recall", "recall_precise", "precision", "team_acc", "shot_acc")
TARGETS = {"recall": 0.85, "precision": 0.90, "team_acc": 0.95, "shot_acc": 0.85}
MAX_SCORE_ERR = 5
POINTS = {"FT": 1, "2P": 2, "3P": 3}


def load_truth(game_cfg):
    """Made baskets with a time, each with the bracket (lo, hi) of its board change."""
    rows = list(csv.DictReader(open(ROOT / game_cfg["gt"])))
    made = []
    for i, r in enumerate(rows):
        if r["made"] != "1" or not r["board_s"] or r.get("time_source") == "cut":
            continue
        b = float(r["board_s"])
        lo, hi = (float(r["board_last_old_s"]), float(r["board_first_new_s"])) \
            if r.get("board_last_old_s") and r.get("board_first_new_s") else (b, b)
        made.append(dict(r, board_s=b, lo=lo, hi=hi, row=i))
    final = (int(rows[-1]["score_a"]), int(rows[-1]["score_b"]))
    lag = None
    lag_file = game_cfg.get("lag")
    if lag_file and (ROOT / lag_file).exists():
        lags = [float(r["lag_s"]) for r in csv.DictReader(open(ROOT / lag_file))]
        if lags:
            lag = statistics.median(lags)
    return made, final, lag


def count_cut(game_cfg):
    """Made baskets that happened in footage cut from the video."""
    return sum(r["made"] == "1" and r.get("time_source") == "cut"
               for r in csv.DictReader(open(ROOT / game_cfg["gt"])))


def window(g, lag):
    if lag is not None:
        return g["lo"] - lag - BASKET_TOL, g["hi"] - lag + BASKET_TOL
    return g["lo"] + BOARD_WINDOW[0], g["hi"] + BOARD_WINDOW[1]


def match(gt, makes, lag):
    """Pairs (gt row, event), each event used once; narrow windows are matched first."""
    used, pairs = set(), []
    for g in sorted(gt, key=lambda g: (g["hi"] - g["lo"], g["board_s"])):
        lo, hi = window(g, lag)
        cand = [i for i, e in enumerate(makes) if i not in used and lo <= e["time_s"] <= hi]
        if cand:
            i = min(cand, key=lambda i: (abs(makes[i]["time_s"] - (lo + hi) / 2), makes[i]["time_s"]))
            used.add(i)
            pairs.append((g, makes[i]))
    groups = {}
    for g, e in pairs:
        groups.setdefault((g["lo"], g["hi"]), []).append((g, e))
    pairs = []
    for grp in groups.values():
        gs = sorted((g for g, _ in grp), key=lambda g: g["row"])
        es = sorted((e for _, e in grp), key=lambda e: e["time_s"])
        pairs += zip(gs, es)
    return pairs


def team_mapping(pairs, fixed):
    """Map event team labels to sheet letters; returns (mapping, inferred)."""
    raw = {e.get("team") for _, e in pairs}
    if not raw & {"team1", "team2"}:
        return {"A": "A", "B": "B"}, False
    if fixed:
        return dict(fixed), False
    options = [{"team1": "A", "team2": "B"}, {"team1": "B", "team2": "A"}]
    best = max(options, key=lambda m: sum(m.get(e.get("team")) == g["team"] for g, e in pairs))
    return best, True


def score_game(events, game_cfg):
    gt, final, lag = load_truth(game_cfg)
    start = game_cfg.get("ignore_before_s", 0)
    makes = [e for e in events if e["kind"] == "make" and e["time_s"] >= start]
    pairs = match(gt, makes, lag)
    mapping, inferred = team_mapping(pairs, game_cfg.get("team_map"))
    precise = [g for g in gt if g["hi"] - g["lo"] <= PRECISE_BRACKET]
    found_precise = sum(g["hi"] - g["lo"] <= PRECISE_BRACKET for g, _ in pairs)
    m = {"n_gt": len(gt), "n_cut": count_cut(game_cfg), "n_det": len(makes), "found": len(pairs),
         "recall": len(pairs) / len(gt) if gt else 0.0,
         "recall_precise": found_precise / len(precise) if precise else None,
         "n_precise": len(precise),
         "precision": len(pairs) / len(makes) if makes else 0.0,
         "window": f"basket +-{BASKET_TOL:g} s (lag {lag:.1f} s)" if lag is not None
         else f"board {BOARD_WINDOW[0]:+g}..{BOARD_WINDOW[1]:+g} s (lag unknown)"}
    with_team = [(g, e) for g, e in pairs if mapping.get(e.get("team")) in ("A", "B")]
    m["team_acc"] = (sum(mapping[e["team"]] == g["team"] for g, e in with_team) / len(with_team)
                     if with_team else None)
    m["team_map_inferred"] = inferred
    with_shot = [(g, e) for g, e in pairs if e.get("shot")]
    m["shot_acc"] = sum(e["shot"] == g["shot"] for g, e in with_shot) / len(with_shot) if with_shot else None
    pts = {"A": 0, "B": 0}
    for e in makes:
        t = mapping.get(e.get("team"))
        if t in pts:
            pts[t] += POINTS.get(e.get("shot"), 2)
    m["score"] = [pts["A"], pts["B"]]
    m["final"] = list(final)
    exp = {t: sum(POINTS[g["shot"]] for g in gt if g["team"] == t) for t in ("A", "B")}
    m["expected"] = [exp["A"], exp["B"]]       # final score without the untimed and cut baskets
    m["score_err"] = max(abs(pts[t] - exp[t]) for t in exp) if with_team else None
    return m


def regressions(report, baseline):
    out = []
    for game, m in report.items():
        base = baseline.get(game, {})
        for k in RATES:
            if m.get(k) is not None and base.get(k) is not None and m[k] < base[k] - TOLERANCE:
                out.append(f"{game} {k}: {m[k]:.3f} < baseline {base[k]:.3f} - {TOLERANCE}")
    return out


def target_misses(report):
    out = []
    for game, m in report.items():
        for k, v in TARGETS.items():
            if m.get(k) is None or m[k] < v:
                out.append(f"{game} {k}: {m.get(k)} < target {v}")
        if m.get("score_err") is None or m["score_err"] > MAX_SCORE_ERR:
            out.append(f"{game} score_err: {m.get('score_err')} > {MAX_SCORE_ERR}")
    return out


def fmt(v):
    return "-" if v is None else f"{v:.2f}" if isinstance(v, float) else str(v)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", action="append", required=True, metavar="GAME=PATH")
    ap.add_argument("--games", default=str(GAMES_FILE))
    ap.add_argument("--baseline", default=str(BASELINE_FILE))
    ap.add_argument("--update-baseline", action="store_true")
    ap.add_argument("--targets", action="store_true", help="also fail on missed acceptance targets")
    ap.add_argument("--report")
    a = ap.parse_args(argv)

    games = yaml.safe_load(open(a.games))["games"]
    report = {}
    for spec in a.events:
        game, _, path = spec.partition("=")
        if game not in games:
            ap.error(f"unknown game {game!r}; known: {', '.join(games)}")
        report[game] = score_game(read_events(path), games[game])

    print(f"{'game':>6} {'found':>9} {'recall':>7} {'precise':>8} {'prec':>6} {'team':>6} {'shot':>6} "
          f"{'score':>9} {'expect':>7} {'final':>7}  window")
    for game, m in report.items():
        team = fmt(m["team_acc"]) + ("*" if m["team_map_inferred"] else "")
        print(f"{game:>6} {m['found']:>4}/{m['n_gt']:<4} {fmt(m['recall']):>7} {fmt(m['recall_precise']):>8} "
              f"{fmt(m['precision']):>6} "
              f"{team:>6} {fmt(m['shot_acc']):>6} {'%d:%d' % tuple(m['score']):>9} {'%d:%d' % tuple(m['expected']):>7} {'%d:%d' % tuple(m['final']):>7}  "
              f"{m['window']}" + (f", {m['n_cut']} in cuts left out" if m["n_cut"] else ""))
    if any(m["team_map_inferred"] for m in report.values()):
        print("* team1/team2 mapped to A/B by best fit; set team_map in eval/games.yaml")
    if a.report:
        json.dump(report, open(a.report, "w"), indent=1)

    baseline_path = Path(a.baseline)
    baseline = json.load(open(baseline_path)) if baseline_path.exists() else {}
    if a.update_baseline:
        baseline.update({g: {k: m[k] for k in RATES} for g, m in report.items()})
        json.dump(baseline, open(baseline_path, "w"), indent=1, sort_keys=True)
        print(f"baseline updated: {baseline_path}")
        return 0
    problems = regressions(report, baseline) + (target_misses(report) if a.targets else [])
    for p in problems:
        print("FAIL", p)
    if not baseline:
        print("no baseline yet (run with --update-baseline once)")
    print("gate:", "FAIL" if problems else "PASS")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
