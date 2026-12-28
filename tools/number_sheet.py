"""Labelling sheets for jersey numbers: spreadsheets with torso images, filled in by people.

The sheets are .xlsx files for a shared cloud folder (Nextcloud with OnlyOffice/Collabora:
they open in any browser, also on a phone, and several people can edit at once). Each row is
a stretch of one player track with SHOW torso crops side by side; the labeller enters the
jersey number. The answers become `track_sheet` rows of eval/games/<game>_number_labels.csv,
the training and test labels of baba_stats/numbers.py.

Steps of `make`:
1. Crops of numbers.py extract (<game>_crops.npz) with little cover (< MAX_COVER) are cut
   into stretches of SEG_S seconds per track (a track can switch to another person, so
   stretches stay short).
2. A stretch needs MIN_CROPS crops; its score is the median torso height (larger reads
   better). At most PER_TRACK stretches per track, referees at most REF_SHARE of the rows,
   the best ROWS split evenly between the two halves (half_s), sorted by time.
3. The SHOW crops of a stretch: the larger half of its crops, evenly over time, upscaled to
   THUMB px and put side by side.
4. Files of FILE_ROWS rows each (light enough for phones; one file per person avoids edit
   conflicts) and a README.md for the folder.

`read` collects the rows with an answer from all sheets: a number, or "none" for referees
and staff; "?" (unreadable) and "mixed" (more than one person in the images) are skipped.

Runs without the pipeline environment: needs numpy, Pillow and openpyxl only.

Usage: python tools/number_sheet.py make CROPS.npz OUT_DIR --game 1080 --half-s 2813 [--roster GT.csv]
       python tools/number_sheet.py read SHEET.xlsx|ANSWERS.csv [...] OUT_LABELS.csv
"""
import argparse
import csv
import io
import os
import sys

import numpy as np
from PIL import Image

SEG_S = 10.0            # s per stretch of a track
MIN_CROPS = 6           # crops a stretch needs
SHOW = 6                # crops shown per row
THUMB = 112             # px per crop in the sheet (crops are 64 px)
GAP = 4                 # px between crops
MAX_COVER = 0.3         # crops covered more by other people are not shown (numbers.py)
PER_TRACK = 2           # stretches per track
REF_SHARE = 0.05        # share of rows for referees
ROWS = 400
FILE_ROWS = 100
SPECIAL = ("?", "none", "mixed")    # unreadable, referee / staff, more than one person
HEADER = ("row", "images", "number", "by", "note", "track", "frame_from", "frame_to", "time", "half")
LABEL_FIELDS = ("track", "frame_from", "frame_to", "number", "source", "jersey")


def stretches(frame, track, team, torso_h, cover, fps, seg_s=SEG_S, min_crops=MIN_CROPS):
    """Stretches of tracks: list of dict(track, team, rows (crop indices), score)."""
    ok = np.flatnonzero(cover < MAX_COVER)
    seg = (frame[ok] // max(1, int(round(seg_s * fps)))).astype(np.int64)
    key = track[ok].astype(np.int64) * (int(seg.max(initial=0)) + 1) + seg
    o = np.argsort(key, kind="stable")
    _, starts = np.unique(key[o], return_index=True)
    out = []
    for rows in np.split(ok[o], starts[1:]):
        if len(rows) < min_crops:
            continue
        rows = rows[np.argsort(frame[rows], kind="stable")]
        teams, counts = np.unique(team[rows], return_counts=True)
        out.append(dict(track=int(track[rows[0]]), team=str(teams[counts.argmax()]), rows=rows,
                        score=float(np.median(torso_h[rows]))))
    return out


def choose(segs, frame, half_s, fps, n=ROWS, per_track=PER_TRACK, ref_share=REF_SHARE):
    """The best stretches (step 2), sorted by time."""
    segs = sorted(segs, key=lambda s: -s["score"])
    per, picked = {}, []
    n_ref = int(round(n * ref_share))
    for half in (0, 1):
        want, refs = n // 2 + (n % 2 if half else 0), 0
        for s in segs:
            if len([p for p in picked if p["half"] == half]) >= want:
                break
            if (frame[s["rows"][0]] / fps >= half_s) != bool(half) or per.get(s["track"], 0) >= per_track:
                continue
            if s["team"] == "referee":
                if refs >= (n_ref + 1 - half) // 2:     # the referee rows split between the halves
                    continue
                refs += 1
            per[s["track"]] = per.get(s["track"], 0) + 1
            picked.append(dict(s, half=half))
    return sorted(picked, key=lambda s: frame[s["rows"][0]])


def show_rows(rows, torso_h, k=SHOW):
    """k crops of a stretch: the larger half by torso height, evenly over time."""
    big = rows[torso_h[rows] >= np.median(torso_h[rows])]
    if len(big) < k:
        big = rows
    idx = np.linspace(0, len(big) - 1, min(k, len(big))).round().astype(int)
    return big[np.unique(idx)]


def strip(crops):
    """Crops (PIL images) side by side, upscaled to THUMB px."""
    out = Image.new("RGB", (len(crops) * (THUMB + GAP) - GAP, THUMB), "white")
    for i, c in enumerate(crops):
        out.paste(c.resize((THUMB, THUMB), Image.BICUBIC), (i * (THUMB + GAP), 0))
    return out


def crop_image(data, offsets, i):
    return Image.open(io.BytesIO(bytes(data[offsets[i]:offsets[i + 1]]))).convert("RGB")


def read_roster(gt_csv):
    nums = set()
    for r in csv.DictReader(open(gt_csv)):
        if r.get("player", "").strip().isdigit():
            nums.add(int(r["player"]))
    return sorted(nums)


def write_sheet(path, game, rows, images, choices, first_row):
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = Workbook()
    ws = wb.active
    ws.title = f"{game}"
    ws.append(HEADER)
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.freeze_panes = "C2"
    width_px = SHOW * (THUMB + GAP)
    ws.column_dimensions["A"].width = 5
    ws.column_dimensions["B"].width = width_px / 7
    ws.column_dimensions["C"].width = 10
    ws.column_dimensions["D"].width = 8
    ws.column_dimensions["E"].width = 16
    dv = DataValidation(type="list", formula1='"' + ",".join(choices) + '"', allow_blank=True,
                        showErrorMessage=False)     # other numbers may be typed in
    ws.add_data_validation(dv)
    grey = PatternFill("solid", fgColor="EEEEEE")
    yellow = PatternFill("solid", fgColor="FFF6CC")
    for j, (r, img) in enumerate(zip(rows, images)):
        n = j + 2
        ws.append([first_row + j, None, None, None, None, *r])
        ws.row_dimensions[n].height = THUMB * 0.75 + 4         # points
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85)
        buf.seek(0)
        xi = XLImage(buf)
        ws.add_image(xi, f"B{n}")
        ws[f"C{n}"].fill = yellow
        ws[f"C{n}"].font = Font(size=16, bold=True)
        dv.add(f"C{n}")
        for col in "FGHIJ":
            ws[f"{col}{n}"].fill = grey
        for col in "ACDE":
            ws[f"{col}{n}"].alignment = Alignment(vertical="center")
    tmp = os.path.join(os.path.dirname(os.path.abspath(path)), "." + os.path.basename(path) + ".tmp")
    wb.save(tmp)
    os.replace(tmp, path)


README = """# Trikotnummern labeln – Spiel {game}

Jede Datei `{game}_numbers_XX.xlsx` hat {file_rows} Zeilen. Eine Zeile zeigt {show} Bilder
**eines** Spielers aus 10 Sekunden Video (Rücken oder Brust).

1. Datei antippen – sie öffnet sich im Browser (auch am Handy). Bitte **eine Datei pro
   Person**; in Spalte **by** dein Kürzel eintragen.
2. In der gelben Spalte **number** die Trikotnummer eintragen (Auswahlliste oder tippen):
   - eine Zahl, wenn du sie sicher erkennst – auch wenn sie nur auf einem Bild lesbar ist,
   - `?`, wenn sie nicht lesbar ist,
   - `none` bei Schiedsrichtern, Trainern, Zuschauern,
   - `mixed`, wenn die Bilder verschiedene Personen zeigen.
3. Lieber `?` als raten. Die grauen Spalten bitte nicht ändern.

Es wird automatisch gespeichert. Fertig? Einfach schließen.

---
*English:* one file per person, put your initials in **by**, enter the jersey number in the
yellow **number** column (`?` unreadable, `none` referee/staff, `mixed` different people).
Don't guess, and don't edit the grey columns.
"""


def make(a):
    npz = np.load(a.crops)
    d = {k: npz[k] for k in ("data", "offsets", "frame", "track_id", "team", "torso_h", "cover", "fps")}  # read once
    fps = float(d["fps"])
    frame, track, team = d["frame"], d["track_id"], d["team"]
    segs = stretches(frame, track, team, d["torso_h"], d["cover"], fps)
    picked = choose(segs, frame, a.half_s, fps, a.rows)
    nums = read_roster(a.roster) if a.roster else []
    choices = list(SPECIAL) + [str(n) for n in nums]
    os.makedirs(a.out_dir, exist_ok=True)
    rows, images = [], []
    for s in picked:
        show = show_rows(s["rows"], d["torso_h"])
        images.append(strip([crop_image(d["data"], d["offsets"], i) for i in show]))
        f0, f1 = int(frame[s["rows"][0]]), int(frame[s["rows"][-1]])
        t = f0 / fps
        rows.append([s["track"], f0, f1, f"{int(t // 60)}:{int(t % 60):02d}", s["half"] + 1])
    files = []
    for k in range(0, len(rows), FILE_ROWS):
        path = os.path.join(a.out_dir, f"{a.game}_numbers_{k // FILE_ROWS + 1:02d}.xlsx")
        write_sheet(path, a.game, rows[k:k + FILE_ROWS], images[k:k + FILE_ROWS], choices, k + 1)
        files.append(path)
    with open(os.path.join(a.out_dir, "README.md"), "w") as fh:
        fh.write(README.format(game=a.game, file_rows=FILE_ROWS, show=SHOW))
    n_ref = sum(s["team"] == "referee" for s in picked)
    print(f"{len(segs)} stretches, {len(picked)} rows ({sum(s['half'] == 0 for s in picked)} in half 1, "
          f"{n_ref} referee), {len(files)} files in {a.out_dir}")


def sheet_rows(path):
    """Header and value rows of a sheet: .xlsx, or the .csv of tools/number_label_gui.py."""
    if path.lower().endswith(".csv"):
        return iter(list(csv.reader(open(path, newline=""))))
    from openpyxl import load_workbook
    return load_workbook(path, read_only=True).active.iter_rows(values_only=True)


def read(a):
    out, skipped = [], {}
    for path in a.sheets:
        rows = sheet_rows(path)
        head = list(next(rows))
        col = {h: head.index(h) for h in HEADER if h in head}
        for r in rows:
            v = r[col["number"]]
            if v is None or str(v).strip() == "":
                continue
            v = str(v).strip().lower()
            if v.endswith(".0"):
                v = v[:-2]
            if v in ("?", "mixed") or not (v == "none" or (v.isdigit() and 0 <= int(v) <= 99)):
                skipped[v] = skipped.get(v, 0) + 1
                continue
            out.append(dict(track=int(r[col["track"]]), frame_from=int(r[col["frame_from"]]),
                            frame_to=int(r[col["frame_to"]]), number=v if v == "none" else int(v),
                            source="track_sheet", jersey=""))
    out.sort(key=lambda r: (r["frame_from"], r["track"]))
    tmp = a.out + ".tmp"
    with open(tmp, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=LABEL_FIELDS)
        w.writeheader()
        w.writerows(out)
    os.replace(tmp, a.out)
    print(f"{a.out}: {len(out)} labels from {len(a.sheets)} sheets; skipped {skipped or 'none'}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("crops")
    m.add_argument("out_dir")
    m.add_argument("--game", required=True)
    m.add_argument("--half-s", type=float, required=True, help="video second of halftime")
    m.add_argument("--roster", help="timed scoresheet CSV: its numbers go into the choice list")
    m.add_argument("--rows", type=int, default=ROWS)
    r = sub.add_parser("read")
    r.add_argument("sheets", nargs="+")
    r.add_argument("out")
    a = ap.parse_args(argv)
    make(a) if a.cmd == "make" else read(a)


if __name__ == "__main__":
    sys.exit(main())
