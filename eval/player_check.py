"""Player check (AP8): score the jersey number of every made basket against the scoresheet.

The gate does not score players; this script reuses its matching (eval/gate.py) and reports
- player accuracy on the matched makes (team and number right): overall, on the precise
  makes (board bracket <= PRECISE_BRACKET s), and per half (half 2 from --half-s on is held
  out from the number model's training);
- coverage: the share of makes with a player, and how often a named player is right (also
  above player_conf CONF_LEVELS);
- per-player points of all makes vs the timed baskets of the sheet;
- with --labels (eval/games/<game>_number_labels.csv, rows of source make_shooter: the
  shooter's number at the release read by eye), why a player is wrong: the shooter was
  the wrong person (AP7, or the jersey colour check said so) or the number was misread.

Usage:  python eval/player_check.py --events 1086=cache/1086_events_players.jsonl
                                    [--labels eval/games/1086_number_labels.csv] [--half-s 2230]
"""
import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "eval"))
from baba_stats.schemas import read_events  # noqa: E402
from gate import GAMES_FILE, POINTS, PRECISE_BRACKET, load_truth, match, team_mapping  # noqa: E402

HALF_S = 2230.0     # game 1086: half 2 starts at about 37:10 video time
CONF_LEVELS = (0.5,)    # precision of the named players above these player_conf (0.5 set on half 1)


def eye_labels(path):
    """Shooter number at the release read by eye, per make frame (None: unreadable)."""
    out = {}
    if path:
        for r in csv.DictReader(open(path)):
            if r["source"] == "make_shooter":
                out[int(r["frame_from"])] = int(r["number"]) if r["number"].strip() else None
    return out


def cause(g, e, mapping, eye):
    """Category of one matched make."""
    p, ok_team = e.get("player"), mapping.get(e.get("team")) == g["team"]
    if ok_team and p == int(g["player"]):
        return "correct"
    if not ok_team:
        return "team wrong"
    if e.get("player_jersey_ok") is False:
        return "shooter wrong (jersey colour)"
    if p is None and e.get("release_s") is None and e.get("shooter_track") is None:
        return "no shooter"
    seen = eye.get(e["frame"], "missing")
    if seen == "missing" or seen is None:
        return "no number" if p is None else "wrong, shooter unreadable"
    if seen != int(g["player"]):
        return "shooter wrong (by eye)"
    return "no number (shooter right)" if p is None else "number wrong (shooter right)"


def check(events, game_cfg, eye=None, half_s=HALF_S):
    gt, _, lag = load_truth(game_cfg)
    start = game_cfg.get("ignore_before_s", 0)
    makes = [e for e in events if e["kind"] == "make" and e["time_s"] >= start]
    pairs = match(gt, makes, lag)
    mapping, _ = team_mapping(pairs, game_cfg.get("team_map"))
    groups = {"all": pairs,
              "precise": [(g, e) for g, e in pairs if g["hi"] - g["lo"] <= PRECISE_BRACKET],
              "half 1": [(g, e) for g, e in pairs if e["time_s"] < half_s],
              "half 2": [(g, e) for g, e in pairs if e["time_s"] >= half_s]}
    rep = {}
    for name, ps in groups.items():
        ok = sum(cause(g, e, mapping, {}) == "correct" for g, e in ps)
        named = sum(e.get("player") is not None for _, e in ps)
        rep[name] = dict(n=len(ps), correct=ok, named=named,
                         acc=ok / len(ps) if ps else None, precision=ok / named if named else None)
    for th in CONF_LEVELS:
        named = [(g, e) for g, e in pairs if e.get("player") is not None and e.get("player_conf", 0) >= th]
        rep[f"conf>={th}"] = (sum(cause(g, e, mapping, {}) == "correct" for g, e in named), len(named))
    rep["coverage"] = sum(e.get("player") is not None for e in makes) / len(makes) if makes else None
    rep["n_makes"] = len(makes)
    pts_sheet, pts_pred = Counter(), Counter()
    for g in gt:
        pts_sheet[(g["team"], int(g["player"]))] += POINTS[g["shot"]]
    for e in makes:
        if e.get("player") is not None and mapping.get(e.get("team")) in ("A", "B"):
            pts_pred[(mapping[e["team"]], e["player"])] += POINTS.get(e.get("shot"), 2)
    rep["points"] = {k: (pts_sheet[k], pts_pred[k]) for k in sorted(set(pts_sheet) | set(pts_pred))}
    rep["causes"] = Counter(cause(g, e, mapping, eye or {}) for g, e in pairs)
    return rep


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", action="append", required=True, metavar="GAME=PATH")
    ap.add_argument("--games", default=str(GAMES_FILE))
    ap.add_argument("--labels", help="number labels CSV with make_shooter rows (eye check)")
    ap.add_argument("--half-s", type=float, default=HALF_S)
    a = ap.parse_args(argv)
    games = yaml.safe_load(open(a.games))["games"]
    for spec in a.events:
        game, _, path = spec.partition("=")
        rep = check(read_events(path), games[game], eye_labels(a.labels), a.half_s)
        print(f"game {game}: {rep['n_makes']} makes, coverage {rep['coverage']:.2f}")
        print(f"{'':>8} {'matched':>8} {'correct':>8} {'acc':>6} {'named':>6} {'prec':>6}")
        for name in ("all", "precise", "half 1", "half 2"):
            r = rep[name]
            fmt = lambda v: "-" if v is None else f"{v:.2f}"   # noqa: E731
            print(f"{name:>8} {r['n']:>8} {r['correct']:>8} {fmt(r['acc']):>6} {r['named']:>6} {fmt(r['precision']):>6}")
        for th in CONF_LEVELS:
            ok, n = rep[f"conf>={th}"]
            print(f"player_conf >= {th}: {ok}/{n} named players right")
        print("causes on the matched makes:")
        for k, v in rep["causes"].most_common():
            print(f"  {v:3d}  {k}")
        print("points per player (timed baskets of the sheet vs all makes with that player):")
        err = 0
        for (t, n), (s, p) in rep["points"].items():
            err += abs(s - p)
            print(f"  {t} #{n:<3d} sheet {s:3d}  pred {p:3d}  {p - s:+d}")
        print(f"  sum |pred - sheet| = {err}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
