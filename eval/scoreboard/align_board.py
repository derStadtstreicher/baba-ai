"""Give every scoresheet event a video time by aligning the running score with the hall scoreboard.

Input:  the game's event CSV (from the scoresheet), the board images from extract_board.py and
        a seeds JSON with a few hand-read seconds ({"reference_second": t, "seeds": {t: [a, b]}};
        null for a score that cannot be read, e.g. [76, null]: only A is known).
Method: four digit slots (home tens/units, guest tens/units) are read per second. The scores
        must follow the sheet's running score in order, so a left-to-right Viterbi over the
        score states finds when each state starts; single misread seconds do not matter.
        Pass 0 uses mean digit templates from the seeds. Passes 1-2 train a softmax classifier
        on the middle part of long states of the previous pass (the 6/8, 3/5 and 0/3 digits
        differ in only one or two segments, which mean templates do not separate).
Output: the event CSV with two added columns: board_s (video second at which the board shows
        the new score) and time_source (board, inferred for missed free throws, or
        before_board / after_video, see free_start / free_end below).

Usage:  python align_board.py EVENTS.csv BOARD.npy SEEDS.json OUT.csv [--intervals]

Board layout: the defaults below are those of game 1080 (150x95 board). A seeds JSON can
override them with a "layout" object:
  {"slots": {"At": x, "Au": x, "Bt": x, "Bu": x}, "digit_w": w, "digit_y": [y0, y1],
   "led_weights": [b, g, r], "single_digit": {"A": "units", "B": "tens"},
   "min_match": m, "min_frames": f, "free_start": true, "free_end": true, "train_on_seeds": true,
   "max_misfit": x, "pin_seeds": true, "seconds": [start, end]}
- led_weights turn the board into one LED-brightness channel (default r - 0.5 b, orange LEDs).
- slots: a slot may be left out when the board does not show it (game 1044, second half: the
  inset of the board cuts off the home tens); the other slots still decide.
- single_digit: the slot of a one-digit score (default units for both teams).
- min_match: if BOARD_match.npy (from extract_board.py) exists, seconds whose match score is
  below it count as "board not visible".
- min_frames: likewise with BOARD_frames.npy (extract_board.py --per-frame): seconds in which
  fewer than this fraction of the frames showed the board count as "board not visible".
- seconds: [start, end]: only these seconds count (game 1044: one half per run, as the other
  half's view of the board also matches the template now and then).
- free_start: the video may begin after the tip-off. The score shown when the board is first
  seen and all earlier scores get an empty board_s and time_source "before_board".
- free_end: the video may stop before the final score. Scores the board never reaches get
  an empty board_s and time_source "after_video".
- train_on_seeds: the classifier is also trained on the seed seconds (for digits that are
  only seen in short states, e.g. a board that is mostly out of view).
- max_misfit: seconds in which even the best-fitting state has a log-likelihood below
  -max_misfit are ignored (board smeared by a pan within that second).
- pin_seeds: the path must be in the seed's state at each seed second (for a board whose
  digits are too small to read reliably, game 1038: ~7 px wide). Errors are then confined to
  the stretches between seeds. A seed with a null score allows every sheet state with the
  other score. A seed that fits no sheet state stops the run.
--intervals: add the columns board_last_old_s (last second the board was read with the
previous score) and board_first_new_s (first second it was read with the new score).
With the board out of view for long stretches the change can lie anywhere between them;
board_s is then the earliest possible second (board_last_old_s + 1).
"""
import csv
import json
import os
import sys

import cv2
import numpy as np
import torch

SLOTS = {"At": 42, "Au": 51, "Bt": 91, "Bu": 100}   # x of each digit in the 150x95 board
W, Y0, Y1 = 9, 3, 23
LED = (-0.5, 0.0, 1.0)                              # BGR weights: orange LEDs
STEP = -20.0                                        # log-penalty for a score change
CLASSES = ["blank"] + list(range(10))
CI = {c: i for i, c in enumerate(CLASSES)}


SINGLE = {"A": "units", "B": "units"}               # slot of a one-digit score


def digits(v, single="units"):
    if v < 10 and single == "tens":                 # left-aligned: digit in the tens slot
        return (v, "blank")
    return ("blank" if v < 10 else v // 10 % 10, v % 10)


def slot_digits(state):
    """Digit per slot; the slots of a score that is None (unreadable in a seed) and slots the
    layout leaves out are left out."""
    a, b = state
    out = {}
    if a is not None:
        out.update(zip(("At", "Au"), digits(a, SINGLE["A"])))
    if b is not None:
        out.update(zip(("Bt", "Bu"), digits(b, SINGLE["B"])))
    return {k: d for k, d in out.items() if k in SLOTS}


def fits(seed, state):
    return all(v is None or v == s for v, s in zip(seed, state))


def register(crops, ref_second):
    """LED-channel boards aligned to the reference second by phase correlation."""
    ref = cv2.cvtColor(crops[ref_second], cv2.COLOR_BGR2GRAY)
    size = (crops.shape[2], crops.shape[1])
    red, valid = [], []
    for c in crops:
        (dx, dy), _ = cv2.phaseCorrelate(ref, cv2.cvtColor(c, cv2.COLOR_BGR2GRAY))
        w = cv2.warpAffine(c, np.float32([[1, 0, -dx], [0, 1, -dy]]), size)
        if LED == (-0.5, 0.0, 1.0):
            red.append(np.clip(w[..., 2] - 0.5 * w[..., 0], 0, None))   # orange LEDs
        else:
            red.append(np.clip(w @ np.float32(LED), 0, None))
        valid.append(abs(dx) < 8 and abs(dy) < 8)
    return np.stack(red), np.array(valid)


def pin(E, states, seeds):
    """Emissions that allow only the seed's state at each seed second."""
    E = E.copy()
    for t, v in seeds.items():
        ok = [fits(v, s) for s in states]
        if not any(ok):
            sys.exit(f"seed {t}: {v} fits no score of the sheet")
        E[t, ~np.array(ok)] = -1e6
    return E


def viterbi(E, free_end=False, free_start=False):
    """Monotone path through the states (stay, +1, or +2 with a higher penalty).

    The path starts in the first state (with free_start in any state, for videos that begin
    after the tip-off) and ends in the last state (with free_end in the best-scoring state,
    for videos that stop before the final score is shown)."""
    T, K = E.shape
    D = np.full(K, -1e9)
    D[0] = E[0, 0]
    if free_start:
        D = E[0].copy()
    back = np.zeros((T, K), np.int8)
    for t in range(1, T):
        st = np.stack([D, np.r_[-1e9, D[:-1] + STEP], np.r_[-1e9, -1e9, D[:-2] + 3 * STEP]])
        back[t] = st.argmax(0)
        D = st.max(0) + E[t]
    k = int(D.argmax()) if free_end else K - 1
    path = [k]
    for t in range(T - 1, 0, -1):
        k -= back[t, k]
        path.append(k)
    return np.array(path[::-1])


def template_emission(R, valid, states, seeds):
    """Pass 0: normalised correlation with mean digit templates from the seed seconds."""
    def nrm(p):
        p = p - p.mean()
        return p / (np.linalg.norm(p) + 1e-6)

    def cut(t, x, sx=0, sy=0):
        return nrm(R[t, Y0 + sy:Y1 + sy, x + sx:x + sx + W])

    acc = {}
    for t, st in seeds.items():
        for slot, d in slot_digits(st).items():
            acc.setdefault(d, []).append(cut(t, SLOTS[slot]))
    P = {d: nrm(np.mean(v, 0)) for d, v in acc.items()}
    keys = list(P)
    SS = {}
    for slot, x in SLOTS.items():
        M = np.full((len(R), len(keys)), -1.0)
        for t in range(len(R)):
            for sx in (-1, 0, 1):
                for sy in (-1, 0, 1):
                    p = cut(t, x, sx, sy)
                    M[t] = np.maximum(M[t], [float((p * P[k]).sum()) for k in keys])
        SS[slot] = M
    ki = {k: i for i, k in enumerate(keys)}
    E = np.zeros((len(R), len(states)))
    for s, st in enumerate(states):
        for slot, d in slot_digits(st).items():
            M = SS[slot]
            E[:, s] += 10 * (M[:, ki[d]] - M.max(1)) if d in ki else -3
    conf = np.stack([SS[s].max(1) for s in SLOTS]).min(0)
    E[~valid | (conf < 0.5)] = 0          # smeared or hidden board: no information
    return E


def classifier_emission(R, valid, states, path, seeds=None, max_misfit=None):
    """Passes 1-2: softmax regression trained on the middle of long states of `path`
    (and, if given, on the seed seconds: digits that only occur in short states are
    otherwise never trained)."""
    def cut(t, x, sx=0, sy=0):
        p = R[t, Y0 + 1 + sy:Y1 - 1 + sy, x + sx:x + sx + W]
        p = p - p.mean()
        return (p / (p.std() + 1e-6)).ravel()

    entry = {}
    for t, k in enumerate(path):
        entry.setdefault(int(k), t)
    ks = sorted(entry)
    X, Y = [], []
    for i, k in enumerate(ks[:-1]):
        a, b = entry[k], entry[ks[i + 1]]
        if b - a < 20:
            continue
        m = (b - a) // 5
        for t in range(a + m, b - m):
            if not valid[t]:
                continue
            for slot, d in slot_digits(states[k]).items():
                for sx in (-1, 0, 1):
                    for sy in (-1, 0, 1):
                        X.append(cut(t, SLOTS[slot], sx, sy))
                        Y.append(CI[d])
    for t, st in (seeds or {}).items():
        if not valid[t]:
            continue
        for slot, d in slot_digits(st).items():
            for sx in (-1, 0, 1):
                for sy in (-1, 0, 1):
                    X.append(cut(t, SLOTS[slot], sx, sy))
                    Y.append(CI[d])
    X = torch.tensor(np.array(X), dtype=torch.float32)
    Y = torch.tensor(Y)
    torch.manual_seed(0)
    model = torch.nn.Linear(X.shape[1], len(CLASSES))
    opt = torch.optim.Adam(model.parameters(), 1e-2, weight_decay=1e-4)
    w = 1.0 / torch.bincount(Y, minlength=len(CLASSES)).clamp(min=1).float()
    w = w / w.mean()
    for _ in range(300):
        opt.zero_grad()
        loss = torch.nn.functional.cross_entropy(model(X), Y, weight=w)
        loss.backward()
        opt.step()
    print(f"  classifier: {len(Y)} patches, train acc {(model(X).argmax(1) == Y).float().mean():.3f}")

    LP = {}
    with torch.no_grad():
        for slot, x in SLOTS.items():
            LP[slot] = torch.stack([
                torch.log_softmax(model(torch.tensor(np.array([cut(t, x, sx) for t in range(len(R))]),
                                                     dtype=torch.float32)), 1)
                for sx in (-1, 0, 1)]).max(0).values.numpy()
    E = np.zeros((len(R), len(states)))
    for s, st in enumerate(states):
        for slot, d in slot_digits(st).items():
            E[:, s] += np.maximum(LP[slot][:, CI[d]], -8)
    E[~valid] = 0
    if max_misfit is not None:          # no state fits (smeared board): no information
        E[E.max(1) < -max_misfit] = 0
    return E


def main():
    global SLOTS, W, Y0, Y1, LED, SINGLE
    args = [a for a in sys.argv[1:] if a != "--intervals"]
    intervals = "--intervals" in sys.argv
    events_csv, board_npy, seeds_json, out_csv = args[:4]
    rows = list(csv.DictReader(open(events_csv)))
    states = [(0, 0)]
    for r in rows:
        sc = (int(r["score_a"]), int(r["score_b"]))
        if sc != states[-1]:
            states.append(sc)
    cfg = json.load(open(seeds_json))
    seeds = {int(t): tuple(v) for t, v in cfg["seeds"].items()}
    lay = cfg.get("layout", {})
    SLOTS = lay.get("slots", SLOTS)
    W = lay.get("digit_w", W)
    Y0, Y1 = lay.get("digit_y", (Y0, Y1))
    LED = tuple(lay.get("led_weights", LED))
    SINGLE = lay.get("single_digit", SINGLE)

    R, valid = register(np.load(board_npy).astype(np.float32), cfg["reference_second"])
    for key, suffix in (("min_match", "_match.npy"), ("min_frames", "_frames.npy")):
        side = board_npy[:-4] + suffix
        if key in lay and os.path.exists(side):
            valid &= np.load(side)[:len(valid)] >= lay[key]
    if "seconds" in lay:
        valid[:lay["seconds"][0]] = False
        valid[lay["seconds"][1]:] = False
    if "min_match" in lay or "min_frames" in lay or "seconds" in lay:
        print(f"board visible in {valid.sum()}/{len(valid)} s")
    free_end, free_start = lay.get("free_end", False), lay.get("free_start", False)
    train_seeds = lay.get("train_on_seeds", False)
    fix = (lambda E: pin(E, states, seeds)) if lay.get("pin_seeds") else (lambda E: E)
    path = viterbi(fix(template_emission(R, valid, states, seeds)), free_end, free_start)
    for i in range(2):
        path = viterbi(fix(classifier_emission(R, valid, states, path, seeds if train_seeds else None,
                                               lay.get("max_misfit"))), free_end, free_start)
    on_path = sum(fits(v, states[path[t]]) for t, v in seeds.items())
    print(f"seeds on final path: {on_path}/{len(seeds)}")

    entry = {}
    for t, k in enumerate(path):
        entry.setdefault(states[k], t)
    seen = np.flatnonzero(valid)
    def last_old(t):                    # last visible second before t
        i = np.searchsorted(seen, t) - 1
        return int(seen[i]) if i >= 0 else None
    def first_new(t):                   # first visible second at or after t
        i = np.searchsorted(seen, t)
        return int(seen[i]) if i < len(seen) else None
    # missed free throws do not change the board: take the time of the neighbouring free throw
    times = [entry.get((int(r["score_a"]), int(r["score_b"]))) if r["made"] == "1" else None for r in rows]
    reached = [(int(r["score_a"]), int(r["score_b"])) in entry for r in rows]
    first = states.index(states[path[0]]) if free_start else 0
    before = [states.index((int(r["score_a"]), int(r["score_b"]))) <= first and first > 0 for r in rows]
    for i, r in enumerate(rows):
        if times[i] is None and reached[i]:
            nxt = rows[i + 1] if i + 1 < len(rows) else None
            same_next = nxt and nxt["shot"] == "FT" and (nxt["team"], nxt["player"]) == (r["team"], r["player"])
            times[i] = times[i + 1] if same_next and times[i + 1] is not None else times[i - 1]
    with open(out_csv, "w", newline="") as f:
        w = csv.writer(f)
        extra = ["board_last_old_s", "board_first_new_s"] if intervals else []
        w.writerow(list(rows[0]) + ["board_s", "time_source"] + extra)
        for r, t, ok, bef in zip(rows, times, reached, before):
            if bef or not ok:
                w.writerow(list(r.values()) + ["", "before_board" if bef else "after_video"]
                           + (["", ""] if intervals else []))
                continue
            iv = [last_old(t), first_new(t)] if intervals else []
            w.writerow(list(r.values()) + [t, "board" if r["made"] == "1" else "inferred"] + iv)


if __name__ == "__main__":
    main()
