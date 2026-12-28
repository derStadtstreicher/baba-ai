"""Read the running score of a DBB e-scoresheet PDF into eval/games/<game>.csv (check_sheet.py format).

The DBB e-scoresheet ("Report-1. Regionalliga Herren-<game>.pdf", games 1038-1118) is a text PDF.
Its running score has one block per quarter (and overtime) with five columns per row, one row per
scoring event or missed free throw:
    team A player | team A score | game minute | team B player | team B score
- the minute is printed only when it changes (carried forward here);
- free throws of one trip are bracketed: only the first row has the player number, the others
  take the player of the row above (same team); a missed free throw has "-" as its score;
- the shot follows from the score step (1 FT, 2 2P, 3 3P). The sheet circles the player of a
  3-pointer, but circles and brackets are graphics, not text, so they are not read: compare the
  3P rows printed at the end with the circles on the sheet by eye.
Words are placed into columns by their position (pdftotext -bbox, poppler-utils): the five
columns sit at fixed offsets from each block's "M" header.

Usage:  python eval/parse_dbb_sheet.py SHEET.pdf eval/games/GAME_TEAMS.csv
        python eval/check_sheet.py eval/games/GAME_TEAMS.csv --quarters A:B,... --final A:B
The quarter scores and the final score for the check are in the boxes below the running score.
A minute past the end of its quarter (game 1054: a last free throw at "41" in Q4) is clamped to
the quarter's last minute, with a note.
"""
import argparse
import csv
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
from check_sheet import COLUMNS, check, minute_range, summary  # noqa: E402

OFFSETS = {"ap": -26.5, "as": -13.3, "min": 0.0, "bp": 13.3, "bs": 26.6}   # pt from the block's "M"
MAX_OFF = 6.0               # pt: a word farther from every column is reported, not used
HEADER_Y = (120, 135)       # pt: y of the A/M/B header row of the running score
LEFT = 255                  # pt: the running score is right of this x
ROW_TOL = 4                 # pt: words closer than this in y are one row
MAX_H = 10                  # pt: taller words are the big quarter totals, not rows
POINTS = {1: "FT", 2: "2P", 3: "3P"}


def words(pdf):
    """(x centre, y centre, height, text) of every word on page 1."""
    html = subprocess.run(["pdftotext", "-f", "1", "-l", "1", "-bbox", pdf, "-"],
                          capture_output=True, text=True, check=True).stdout
    pat = r'xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]*)<'
    return [((float(x0) + float(x1)) / 2, (float(y0) + float(y1)) / 2, float(y1) - float(y0), t)
            for x0, y0, x1, y1, t in re.findall(pat, html)]


def sheet_rows(ws):
    """[(quarter, {column: text})] in sheet order; columns ap, as, min, bp, bs as in OFFSETS."""
    blocks = sorted(x for x, y, h, t in ws if t == "M" and HEADER_Y[0] < y < HEADER_Y[1] and x > LEFT)
    if not blocks:
        sys.exit("no running score header found (not a DBB e-scoresheet?)")
    rows = {}
    for x, y, h, t in ws:
        if not (y > HEADER_Y[1] and x > LEFT and h < MAX_H and re.fullmatch(r"\d+|-", t)):
            continue
        q = min(range(len(blocks)), key=lambda i: abs(x - blocks[i]))
        col, d = min(((c, abs(x - blocks[q] - o)) for c, o in OFFSETS.items()), key=lambda c: c[1])
        if d > MAX_OFF:
            print(f"not placed: {t!r} at x {x:.1f}, y {y:.1f}", file=sys.stderr)
            continue
        key = next((k for k in rows if k[0] == q + 1 and abs(k[1] - y) < ROW_TOL), (q + 1, y))
        rows.setdefault(key, {})[col] = t
    return [(q, r) for (q, y), r in sorted(rows.items())]


def events(rows):
    """check_sheet.py rows (dicts of COLUMNS) from sheet_rows."""
    out, score, last_player, minute = [], {"A": 0, "B": 0}, {}, 1
    for q, r in rows:
        if "min" in r:
            first, last = minute_range(q)
            minute = int(r["min"])
            if minute > last:
                print(f"Q{q}: minute {minute} clamped to {last}", file=sys.stderr)
                minute = last
            minute = max(minute, first)
        team = "A" if "as" in r else "B"
        if f"{team.lower()}s" not in r or ("as" in r and "bs" in r):
            sys.exit(f"Q{q}: row without exactly one team score: {r}")
        s = r[f"{team.lower()}s"]
        player = r.get(f"{team.lower()}p") or last_player.get(team)
        if player is None:
            sys.exit(f"Q{q}: row without a player and no row above to take it from: {r}")
        last_player[team] = player
        if s == "-":
            shot, made = "FT", 0
        else:
            step = int(s) - score[team]
            if step not in POINTS:
                sys.exit(f"Q{q}: team {team} score {score[team]} -> {s}, not 1-3 points: {r}")
            shot, made, score[team] = POINTS[step], 1, int(s)
        out.append(dict(zip(COLUMNS, [q, minute, team, player, shot, made, score["A"], score["B"]])))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("out")
    a = ap.parse_args(argv)
    rows = events(sheet_rows(words(a.pdf)))
    with open(a.out, "w", newline="") as fh:
        w = csv.DictWriter(fh, COLUMNS)
        w.writeheader()
        w.writerows(rows)
    print(f"{a.out}: {summary([{k: str(v) for k, v in r.items()} for r in rows])}")
    print("3P (compare with the circled players on the sheet):")
    print("  " + "  ".join(f"Q{r['quarter']} {r['team']}#{r['player']} {r['score_a']}:{r['score_b']}"
                           for r in rows if r["shot"] == "3P"))
    probs = check([{k: str(v) for k, v in r.items()} for r in rows])
    for p in probs:
        print("FAIL", p)
    print("next: python eval/check_sheet.py", a.out, "--quarters A:B,... --final A:B (from the sheet's boxes)")
    return 1 if probs else 0


if __name__ == "__main__":
    sys.exit(main())
