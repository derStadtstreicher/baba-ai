"""Check a scoresheet transcription (eval/games/<game>.csv) before it is used as ground truth.

Checks every row (columns, team A/B, shot 2P/3P/FT, made 0/1, quarter and game minute: 1-40,
overtime 41-45, ...), that the running score follows from the made points row by row (a
missed free throw keeps it), that quarters and minutes do not go backwards, and optionally
the points per quarter and the final score against the sheet. A timed CSV (`_timed.csv`, eval/scoreboard/align_board.py)
is accepted too: its board_s must not go backwards.

Usage:  python eval/check_sheet.py eval/games/1086_freibeuter-humanas.csv
                                   [--quarters 14:21,13:22,24:29,22:22] [--final 73:94]
        python eval/check_sheet.py --template NEW.csv      # writes an empty CSV with the header
Exit code 1 lists every problem.
"""
import argparse
import csv
import sys

COLUMNS = ["quarter", "minute", "team", "player", "shot", "made", "score_a", "score_b"]
POINTS = {"FT": 1, "2P": 2, "3P": 3}
QUARTER_MIN = 10            # FIBA: 4 x 10 minutes, overtime 5
OVERTIME_MIN = 5


def minute_range(q):
    """Game minutes of quarter q as the sheet counts them (1-10, 11-20, ...; overtime 41-45, ...)."""
    if q <= 4:
        return (q - 1) * QUARTER_MIN + 1, q * QUARTER_MIN
    start = 4 * QUARTER_MIN + (q - 5) * OVERTIME_MIN
    return start + 1, start + OVERTIME_MIN


def parse_score(s):
    a, b = s.split(":")
    return int(a), int(b)


def check(rows, quarters=None, final=None):
    """Problems of a transcription (list of dicts as read by csv.DictReader); [] when it is fine.
    quarters: [(points A, points B)] per quarter; final: (A, B)."""
    probs = []
    if not rows:
        return ["no rows"]
    missing = [c for c in COLUMNS if c not in rows[0]]
    if missing:
        return [f"missing columns: {', '.join(missing)}"]
    score, last_q, last_min, last_board = (0, 0), 1, 0, None
    per_q = {}
    for n, r in enumerate(rows, 2):     # line numbers as in an editor (header is line 1)
        where = f"line {n}"
        try:
            q, minute, made = int(r["quarter"]), int(r["minute"]), int(r["made"])
            sa, sb = int(r["score_a"]), int(r["score_b"])
        except ValueError as e:
            probs.append(f"{where}: {e}")
            continue
        if r["team"] not in ("A", "B"):
            probs.append(f"{where}: team {r['team']!r} is not A or B")
            continue
        if r["shot"] not in POINTS:
            probs.append(f"{where}: shot {r['shot']!r} is not one of {', '.join(POINTS)}")
            continue
        if made not in (0, 1):
            probs.append(f"{where}: made {made} is not 0 or 1")
        if not r["player"].strip().isdigit():
            probs.append(f"{where}: player {r['player']!r} is not a jersey number")
        if r["shot"] != "FT" and made == 0:
            probs.append(f"{where}: missed field goals are not on the sheet (only missed free throws)")
        if q < 1 or not minute_range(q)[0] <= minute <= minute_range(q)[1]:
            probs.append(f"{where}: quarter {q} minute {minute} out of range")
        if q < last_q or (q == last_q and minute < last_min):
            probs.append(f"{where}: quarter/minute {q}/{minute} before the previous row ({last_q}/{last_min})")
        last_q, last_min = q, minute
        pts = POINTS[r["shot"]] * made
        want = (score[0] + pts, score[1]) if r["team"] == "A" else (score[0], score[1] + pts)
        if (sa, sb) != want:
            probs.append(f"{where}: score {sa}:{sb}, expected {want[0]}:{want[1]} "
                         f"({r['team']} {r['shot']} {'made' if made else 'missed'} after {score[0]}:{score[1]})")
        score = (sa, sb)
        qa, qb = per_q.get(q, (0, 0))
        per_q[q] = (qa + pts, qb) if r["team"] == "A" else (qa, qb + pts)
        if r.get("board_s"):
            b = float(r["board_s"])
            if last_board is not None and b < last_board:
                probs.append(f"{where}: board_s {b:g} before the previous one ({last_board:g})")
            last_board = b
    if quarters is not None:
        for q, want in enumerate(quarters, 1):
            got = per_q.get(q, (0, 0))
            if tuple(got) != tuple(want):
                probs.append(f"quarter {q}: {got[0]}:{got[1]} points, sheet {want[0]}:{want[1]}")
        extra = sorted(set(per_q) - set(range(1, len(quarters) + 1)))
        if extra:
            probs.append(f"rows in quarters {extra}, but only {len(quarters)} quarter totals given")
    if final is not None and tuple(score) != tuple(final):
        probs.append(f"final score {score[0]}:{score[1]}, sheet {final[0]}:{final[1]}")
    return probs


def summary(rows):
    made = [r for r in rows if r["made"] == "1"]
    n = {s: sum(r["shot"] == s for r in made) for s in POINTS}
    return (f"{len(rows)} events ({len(made)} made: {n['2P']} 2P, {n['3P']} 3P, {n['FT']} FT; "
            f"{len(rows) - len(made)} missed FT), final {rows[-1]['score_a']}:{rows[-1]['score_b']}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", nargs="?")
    ap.add_argument("--quarters", help="points per quarter as on the sheet, A:B,A:B,... (e.g. 14:21,13:22,24:29,22:22)")
    ap.add_argument("--final", help="final score A:B")
    ap.add_argument("--template", metavar="OUT", help="write an empty CSV with the header and exit")
    a = ap.parse_args(argv)
    if a.template:
        with open(a.template, "w", newline="") as fh:
            csv.writer(fh).writerow(COLUMNS)
        print(f"{a.template}: header written; one row per point event in sheet order")
        return 0
    if not a.csv:
        ap.error("CSV needed")
    rows = list(csv.DictReader(open(a.csv)))
    quarters = [parse_score(s) for s in a.quarters.split(",")] if a.quarters else None
    probs = check(rows, quarters, parse_score(a.final) if a.final else None)
    for p in probs:
        print("FAIL", p)
    if rows and not probs:
        print(summary(rows))
    print("sheet:", "FAIL" if probs else "OK")
    return 1 if probs else 0


if __name__ == "__main__":
    sys.exit(main())
