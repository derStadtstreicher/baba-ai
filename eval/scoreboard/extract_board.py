"""Extract the hall scoreboard from a game video, one image per second.

The camera pans and zooms, so the board is found by multi-scale template matching
(local search around the last position, full search when lost). The LED digits are
multiplexed and each camera frame shows only some of them, so every output image is
the per-pixel maximum over all frames of that second, each frame matched separately.

Usage:  python extract_board.py VIDEO TEMPLATE.png OUT.npy [--top FRACTION] [--min-match M] [--cut N]
                                [--per-frame]
Output: OUT.npy, uint8 array (seconds, h, w, 3), the board normalised to the template size
        (w x h of TEMPLATE.png), and OUT_match.npy, float32 (seconds,), the template match
        score of the board position of each second (below --min-match: board not found, e.g.
        out of view; the image of that second is then not the board).
Second t covers the frames with t <= frame_index / fps < t + 1 (fps as stored in the video,
which need not be an integer, e.g. 59.94).
--top: the board is searched in the upper FRACTION of the frame (default 5/9, i.e. the top
       400 rows of a 720p or 600 rows of a 1080p video).
--min-match: match score below which the board counts as lost (default 0.55; game 1086,
       where the board is often out of view and ceiling lights reach 0.74, uses 0.76).
--cut: match only the template columns from N on, and pad the frame on the left, so a board
       whose left N columns are outside the frame is still found (default 0; game 1086,
       where the board often sits at the left frame edge, uses 30). Pixels outside the frame
       are black in the output.
--per-frame: frames whose own match score is below --min-match (the camera pans away within
       the second) are left out of the maximum, and OUT_frames.npy, float32 (seconds,), stores
       the fraction of frames of each second that were used. Without it every frame is used
       (game 1080); with a fast-panning camera the images then mix board and background.
"""
import sys

import cv2
import numpy as np

MIN_MATCH = 0.55
TOP = 5 / 9


SCALES = np.round(np.arange(0.6, 1.45, 0.05), 2)


def padding(cut):
    return int(np.ceil(cut * SCALES.max())) + 1 if cut else 0


def pad(img, cut):
    """Frame with black columns on the left, so a board partly left of the frame can be matched."""
    return cv2.copyMakeBorder(img, 0, 0, padding(cut), 0, cv2.BORDER_CONSTANT, value=0) if cut else img


def track(video, tpl, top=TOP, min_match=MIN_MATCH, cut=0):
    """Board position and scale once per second: list of (x, y, scale) and match scores.

    (x, y) is the top-left corner of the matched template part tpl[:, cut:] in the padded frame."""
    tpl = tpl[:, cut:]
    th, tw = tpl.shape[:2]
    scales = SCALES
    tpls = {s: cv2.resize(tpl, None, fx=s, fy=s) for s in scales}

    def search(g, ss, x0=0, y0=0):
        best = (-1, None)
        for s in ss:
            tp = tpls[s]
            if tp.shape[0] >= g.shape[0] or tp.shape[1] >= g.shape[1]:
                continue
            _, sc, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(g, tp, cv2.TM_CCOEFF_NORMED))
            if sc > best[0]:
                best = (sc, (x + x0, y + y0, s))
        return best

    cap = cv2.VideoCapture(video)
    fps = cap.get(cv2.CAP_PROP_FPS)
    rows = int(round(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) * top))
    pos, score, last, i = [], [], None, -1
    while cap.grab():
        i += 1
        if int(i / fps) < len(pos):        # first frame of each second only
            continue
        _, f = cap.retrieve()
        g = pad(cv2.cvtColor(f[:rows], cv2.COLOR_BGR2GRAY), cut)
        res = (-1, None)
        if last:
            x, y, s = last
            k = list(scales).index(s)
            x0, y0 = max(0, x - 80), max(0, y - 50)
            res = search(g[y0:y + int(th * s) + 50, x0:x + int(tw * s) + 80],
                         scales[max(0, k - 2):k + 3], x0, y0)
        if res[0] < min_match:
            res = search(g, scales[::2])
        if res[1] is None:                 # nothing fitted: keep the previous position
            res = (-1, pos[-1] if pos else (0, 0, 1.0))
        pos.append(res[1])
        score.append(res[0])
        last = res[1] if res[0] > min_match else None
    return pos, np.array(score, np.float32), fps


def max_crops(video, tpl, pos, fps, cut=0, min_match=None):
    """Per second: per-pixel maximum of the board over all frames of that second.

    With min_match, frames whose match score is below it are skipped; also returns the
    fraction of frames used per second."""
    th, tw = tpl.shape[:2]
    out = np.zeros((len(pos), th, tw, 3), np.uint8)
    used = np.zeros((2, len(pos)), np.float32)            # used frames, all frames
    full = tpl
    tpl = tpl[:, cut:]
    tpls, fulls = {}, {}
    cap = cv2.VideoCapture(video)
    i = -1
    while cap.grab():
        i += 1
        sec = int(i / fps)
        if sec >= len(pos):
            break
        _, f = cap.retrieve()
        f = pad(f, cut)
        x, y, s = pos[sec]
        tp = tpls.setdefault(s, cv2.resize(tpl, None, fx=s, fy=s))
        x0, y0 = max(0, x - 30), max(0, y - 20)
        g = cv2.cvtColor(f[y0:y + tp.shape[0] + 20, x0:x + tp.shape[1] + 30], cv2.COLOR_BGR2GRAY)
        used[1, sec] += 1
        sc = -1
        if g.shape[0] > tp.shape[0] and g.shape[1] > tp.shape[1]:
            _, sc, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(g, tp, cv2.TM_CCOEFF_NORMED))
            x, y = x0 + dx, y0 + dy
        if min_match is not None and sc < min_match:
            continue
        if cut:                            # from the matched part to the whole board
            fw = fulls.setdefault(s, cv2.resize(full, None, fx=s, fy=s).shape[1])
            x -= fw - tp.shape[1]
            if x < 0:
                continue
            c = f[y:y + tp.shape[0], x:x + fw]
        else:
            c = f[y:y + tp.shape[0], x:x + tp.shape[1]]
        c = cv2.resize(c, (tw, th), interpolation=cv2.INTER_AREA)
        out[sec] = np.maximum(out[sec], c)
        used[0, sec] += 1
    if min_match is None:
        return out
    return out, used[0] / np.maximum(used[1], 1)


def main():
    args = sys.argv[1:]
    per_frame = "--per-frame" in args
    args = [a for a in args if a != "--per-frame"]
    opt = {"--top": TOP, "--min-match": MIN_MATCH, "--cut": 0}
    for name in opt:
        if name in args:
            k = args.index(name)
            opt[name] = float(args[k + 1])
            del args[k:k + 2]
    video, template, out = args[:3]
    tpl = cv2.cvtColor(cv2.imread(template), cv2.COLOR_BGR2GRAY)
    cut = int(opt["--cut"])
    pos, score, fps = track(video, tpl, opt["--top"], opt["--min-match"], cut)
    found = (score > opt["--min-match"]).sum()
    print(f"tracked {len(pos)} s at {fps:.3f} fps, board found in {found} s", flush=True)
    stem = out[:-4] if out.endswith(".npy") else out
    if per_frame:
        crops, frac = max_crops(video, tpl, pos, fps, cut, opt["--min-match"])
        np.save(stem + "_frames.npy", frac)
    else:
        crops = max_crops(video, tpl, pos, fps, cut)
    np.save(out, crops)
    np.save(stem + "_match.npy", score)


if __name__ == "__main__":
    main()
