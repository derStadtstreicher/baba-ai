"""Training frames from a processed game for the detector (Phase 5 of docs/live_stats_framework.md).

export: candidate frames of one game with the current model's boxes as pre-labels, for review
by hand (docs/adding_a_game.md, "Training frames"). Steps:
1. Candidates from the game's caches (baba_stats/run_game.py):
   - event: EVENT_OFFSETS s around every make and miss (ball above the rim, in the net, below it);
   - unsure: frames whose best ball or hoop box lies in the UNSURE band (the model hesitates:
     ball in the net, side hoops, balls in hands), spread evenly over the game;
   - random: frames spread evenly over the whole video (players, empty court, halftime negatives).
   Each source has a cap; a frame closer than MIN_GAP_S to one already chosen is skipped.
2. Pre-labels: the boxes of the 960 px detection cache with conf >= PRELABEL (per class) in the
   YOLO format of baba_data (class ids from data.yaml, matched by name). Ball and hoop boxes
   between UNSURE[0] and PRELABEL are listed as hints in frames.csv, not labelled.
3. Output folder (default: <game cache>/yolo_frames): images/<game>_<frame>.jpg,
   labels/<game>_<frame>.txt, frames.csv, export.yaml (game, split, source, reviewed: false).

lists: the reviewed export folders into training lists. Split guard: every game must be in
baba_data/own_games.yaml with one split (train, val or test) and all of a game's frames go to
that split, so frames of one game never end up in two splits (consecutive frames are near
duplicates). The existing lists (train.txt, val.txt, test.txt) are not touched: own_<split>.txt
and data_own.yaml are written next to data.yaml.

Usage: python -m baba_stats.export_frames export --game 1080 --video VIDEO [--cache DIR] [--out DIR]
       python -m baba_stats.export_frames lists DIR [DIR ...] [--data baba_data/346_BABA]
"""
import argparse
import csv
import os
import sys
import time
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "baba_data/346_BABA"
REGISTRY = ROOT / "baba_data/own_games.yaml"
SPLITS = ("train", "val", "test")
DET_SIZE = 960
PRELABEL = {"Hoop": 0.35, "Ball": 0.30, "Player": 0.35}   # the apps' thresholds for YOLO26n (4db91d04)
UNSURE = (0.10, {"Hoop": 0.35, "Ball": 0.30})            # best box of the frame in [0.10, threshold)
EVENT_OFFSETS = (-1.0, -0.5, 0.0, 0.3)                    # s around a make or miss
CAPS = {"event": 400, "unsure": 200, "random": 100}
MIN_GAP_S = 0.2
JPEG_Q = 95


class SplitError(Exception):
    pass


def load_registry(path=REGISTRY):
    games = (yaml.safe_load(open(path)) or {}).get("games") or {}
    out = {}
    for g, v in games.items():
        split = (v or {}).get("split") if isinstance(v, dict) else v
        if split not in SPLITS:
            raise SplitError(f"{path}: game {g} has split {split!r}, not one of {SPLITS}")
        out[str(g)] = split
    return out


def split_of(game, registry):
    if str(game) not in registry:
        raise SplitError(f"game {game} is not in {REGISTRY.relative_to(ROOT)}: give it a split "
                         f"({', '.join(SPLITS)}) before exporting; a whole game goes to one split")
    return registry[str(game)]


def pick(cands, taken, cap, min_gap):
    """Up to cap frames of cands (in the given order) at least min_gap frames from every taken one."""
    out = []
    for f in cands:
        if len(out) >= cap:
            break
        if taken.size and np.min(np.abs(taken - f)) < min_gap:
            continue
        out.append(int(f))
        taken = np.append(taken, f)
    return out, taken


def spread(frames, n):
    """Candidates in pick order: n frames spread evenly over the sorted array first, then the rest
    (they fill in where a spread frame is too close to one taken before)."""
    frames = np.asarray(frames, np.int64)
    if len(frames) <= n:
        return list(frames)
    first = np.unique(np.linspace(0, len(frames) - 1, n).round().astype(int))
    rest = np.setdiff1d(np.arange(len(frames)), first)
    return list(frames[first]) + list(frames[rest])


def select_frames(event_times, det, fps, n_frames, caps=CAPS, min_gap_s=MIN_GAP_S):
    """Chosen frames as {frame: reason}; det: dict of the detection cache with names."""
    names = [str(x) for x in det["names"]]
    gap = max(1, int(round(min_gap_s * fps)))
    taken, chosen = np.zeros(0, np.int64), {}
    ev = sorted({int(round((t + o) * fps)) for t in event_times for o in EVENT_OFFSETS})
    ev = [f for f in ev if 0 <= f < n_frames]
    fs, taken = pick(spread(np.array(ev), caps["event"]), taken, caps["event"], gap)
    chosen.update({f: "event" for f in fs})
    best = {}
    for name in UNSURE[1]:
        m = det["cls"] == names.index(name)
        b = np.zeros(n_frames, np.float32)
        np.maximum.at(b, det["frame"][m], det["conf"][m])
        best[name] = b
    unsure = np.zeros(n_frames, bool)
    for name, hi in UNSURE[1].items():
        unsure |= (best[name] >= UNSURE[0]) & (best[name] < hi)
    fs, taken = pick(spread(np.flatnonzero(unsure), caps["unsure"]), taken, caps["unsure"], gap)
    chosen.update({f: "unsure" for f in fs})
    fs, taken = pick(spread(np.arange(n_frames), caps["random"]), taken, caps["random"], gap)
    chosen.update({f: "random" for f in fs})
    return dict(sorted(chosen.items()))


def yolo_lines(rows, names, class_ids, w, h):
    """Label lines 'cls cx cy bw bh' (normalised) for the rows with conf >= PRELABEL of their class."""
    out = []
    for c, conf, (x1, y1, x2, y2) in rows:
        name = names[c]
        if name not in class_ids or conf < PRELABEL.get(name, 1.1):
            continue
        x1, x2 = max(0.0, x1), min(float(w), x2)
        y1, y2 = max(0.0, y1), min(float(h), y2)
        if x2 <= x1 or y2 <= y1:
            continue
        out.append(f"{class_ids[name]} {(x1 + x2) / 2 / w:.6f} {(y1 + y2) / 2 / h:.6f} "
                   f"{(x2 - x1) / w:.6f} {(y2 - y1) / h:.6f}")
    return out


def find_events(cache, game):
    for name in ("events", "events_full", "events_raw"):
        p = Path(cache) / f"{game}_{name}.jsonl"
        if p.exists():
            return p
    raise SystemExit(f"no events of game {game} in {cache} (run baba_stats.run_game first)")


def export(game, video, cache, out, registry, data_dir=DATA_DIR, caps=CAPS, log=print):
    import cv2
    from baba_stats.schemas import read_events
    split = split_of(game, registry)
    out = Path(out)
    man = out / "export.yaml"
    if man.exists() and str(yaml.safe_load(open(man)).get("game")) != str(game):
        raise SplitError(f"{out} holds frames of another game")
    class_ids = {n: i for i, n in enumerate(yaml.safe_load(open(Path(data_dir) / "data.yaml"))["names"])}
    d = np.load(Path(cache) / f"{game}_det_{DET_SIZE}.npz")
    det = {k: d[k] for k in ("frame", "cls", "conf", "xyxy", "names")}
    fps, n = float(d["fps"]), int(d["frames"])
    names = [str(x) for x in det["names"]]
    ev_file = find_events(cache, game)
    times = [e["time_s"] for e in read_events(ev_file) if e["kind"] in ("make", "miss")]
    chosen = select_frames(times, det, fps, n, caps)
    log(f"{len(chosen)} frames: " + ", ".join(f"{r} {sum(v == r for v in chosen.values())}" for r in caps))
    (out / "images").mkdir(parents=True, exist_ok=True)
    (out / "labels").mkdir(parents=True, exist_ok=True)
    order = np.argsort(det["frame"], kind="stable")
    fr = det["frame"][order]
    cap = cv2.VideoCapture(str(video))
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    rows, todo, f, t0 = [], list(chosen), 0, time.time()
    for target in todo:
        while f < target:
            if not cap.grab():
                break
            f += 1
        good, img = cap.read()
        f += 1
        if not good:
            break
        lo, hi = np.searchsorted(fr, [target, target + 1])
        idx = order[lo:hi]
        boxes = [(int(det["cls"][i]), float(det["conf"][i]), det["xyxy"][i]) for i in idx]
        stem = f"{game}_{target:06d}"
        cv2.imwrite(str(out / "images" / f"{stem}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_Q])
        lines = yolo_lines(boxes, names, class_ids, w, h)
        (out / "labels" / f"{stem}.txt").write_text("".join(ln + "\n" for ln in lines))
        hints = [f"{names[c]}:{conf:.2f}:{','.join(str(int(v)) for v in xy)}" for c, conf, xy in boxes
                 if names[c] in UNSURE[1] and UNSURE[0] <= conf < PRELABEL[names[c]]]
        counts = {k: sum(ln.split()[0] == str(v) for ln in lines) for k, v in class_ids.items()}
        rows.append(dict(image=f"images/{stem}.jpg", frame=target, time_s=round(target / fps, 2),
                         reason=chosen[target], **{f"n_{k.lower()}": v for k, v in counts.items()},
                         hints=" ".join(hints)))
    with open(out / "frames.csv", "w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)
    with open(man, "w") as fh:
        yaml.safe_dump(dict(game=str(game), split=split, video=os.path.basename(str(video)), events=ev_file.name,
                            detections=f"{game}_det_{DET_SIZE}.npz", prelabel=PRELABEL, frames=len(rows),
                            created=time.strftime("%Y-%m-%d"), reviewed=False), fh, sort_keys=False)
    log(f"{out}: {len(rows)} images ({sum(r['reason'] == 'event' for r in rows)} event), split {split}, "
        f"{time.time() - t0:.0f} s; review the labels, then set reviewed: true in export.yaml")
    return rows


def build_lists(folders, registry, data_dir=DATA_DIR, log=print):
    """own_<split>.txt and data_own.yaml from the reviewed export folders; returns {split: [images]}."""
    by_split, game_split = {s: [] for s in SPLITS}, {}
    for folder in folders:
        folder = Path(folder).resolve()
        man = yaml.safe_load(open(folder / "export.yaml"))
        game = str(man["game"])
        split = split_of(game, registry)
        if man.get("split") != split:
            raise SplitError(f"{folder}: exported as {man.get('split')}, but {game} is {split} in the registry now; "
                             "export the game again")
        if game_split.setdefault(game, split) != split:
            raise SplitError(f"game {game} in two splits")
        if not man.get("reviewed"):
            log(f"skipped {folder}: not reviewed (reviewed: false in export.yaml)")
            continue
        imgs = sorted(p for p in (folder / "images").glob("*.jpg") if (folder / "labels" / f"{p.stem}.txt").exists())
        by_split[split] += [str(p) for p in imgs]
        log(f"{game}: {len(imgs)} images -> {split}")
    data_dir = Path(data_dir)
    for s in SPLITS:
        (data_dir / f"own_{s}.txt").write_text("".join(p + "\n" for p in by_split[s]))
    base = yaml.safe_load(open(data_dir / "data.yaml"))
    own = dict(train=[base["train"]] + (["own_train.txt"] if by_split["train"] else []),
               val=[base["val"]] + (["own_val.txt"] if by_split["val"] else []),
               test="own_test.txt" if by_split["test"] else base["test"], nc=base["nc"], names=base["names"])
    with open(data_dir / "data_own.yaml", "w") as fh:
        fh.write("# Written by baba_stats/export_frames.py lists: the Roboflow split plus our own reviewed games\n"
                 "# (one split per game, baba_data/own_games.yaml). Test is our own games when there are any.\n")
        yaml.safe_dump(own, fh, sort_keys=False, default_flow_style=None)
    return by_split


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("--game", required=True)
    e.add_argument("--video", required=True)
    e.add_argument("--cache", help="game cache (default: run_game's default for the game)")
    e.add_argument("--out", help="default: <cache>/yolo_frames")
    for k, v in CAPS.items():
        e.add_argument(f"--{k}", type=int, default=v, help=f"cap of {k} frames (default {v})")
    li = sub.add_parser("lists")
    li.add_argument("folders", nargs="+")
    li.add_argument("--data", default=str(DATA_DIR))
    a = ap.parse_args(argv)
    try:
        registry = load_registry()
        if a.cmd == "export":
            from baba_stats.run_game import CACHE_ROOT
            cache = Path(a.cache) if a.cache else CACHE_ROOT / a.game
            export(a.game, a.video, cache, a.out or cache / "yolo_frames", registry,
                   caps={k: getattr(a, k) for k in CAPS})
        else:
            build_lists(a.folders, registry, a.data)
    except SplitError as err:
        print(f"split guard: {err}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
