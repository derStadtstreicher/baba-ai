"""Jersey numbers of the players and of the shooter of every shot, made or missed (AP8, AP7b).

Steps:
1. extract: torso crops of the tracked players from the poses (baba_stats/pose.py; shoulders
   and hips give the torso, their left/right order the facing). Only crops whose torso is at
   least MIN_TORSO px tall at REF_HEIGHT (scaled with the video's frame height) are kept, one per track every STEP frames; stored as JPEG bytes
   with frame, track, torso height, facing and how much other people cover the torso.
2. train: torchvision ResNet-18 (ImageNet weights) with two heads, the tens digit (single
   digit, 0-9, or no number visible) and the units digit, so numbers seen rarely share their
   digits with others. Labels are stretches of tracks read by eye (track, frame range, number;
   eval/games/<game>_number_labels.csv); every crop in a stretch takes its number, also the
   ones where it cannot be seen (label noise the vote tolerates). Referees and staff: "none".
   Several games train one model (--also); with --shown only the larger half of the crops of a
   track_sheet stretch by torso height is used: the crops the labeller saw (number_sheet.py),
   since a track can switch to another person within the stretch.
3. predict: per crop the probability of every number 0-99 (product of the heads) and the
   jersey colour (white / dark). tracks: a soft vote per track over its confident crops
   (max probability >= CROP_CONF), optionally restricted to the team's numbers on the
   scoresheet (the closed set of valid numbers).
4. makes: the shooter candidates of every shot (makes and misses) are, for free throws, the
   player on the free-throw spot (ft_track of shots.py), then the pose shooters of
   shots.pose_shooters (AP7c: a raw ball box at the wrists of a shooting pose), then the
   release box of shots.find_shooter (fitted flight). Each is followed through the poses by
   IoU over CHAIN_WIN s, plus all crops of its track. The chain's crops may be smaller than
   the stored ones (CHAIN_MIN_TORSO: shots at the far hoop). Crops of the other team's jersey
   colour do not vote; when they are the majority, the candidate is the wrong player. The
   first candidate with the team's colour and a number is the shooter (else the first one
   with the team's colour, which gets no number). Adds player (int or null), player_conf
   (vote share, damped for few votes), player_votes, player_jersey_ok (false: every
   candidate wears the other colour) and player_source ("ft_spot", "pose", "flight" or null).

Usage: python -m baba_stats.numbers extract VIDEO POSES.npz TRACKS.npz OUT_CROPS.npz [--step 8]
       python -m baba_stats.numbers train CROPS.npz LABELS.csv WEIGHTS.pt [--max-frame F]
                                    [--also CROPS.npz LABELS.csv ...] [--shown]
       python -m baba_stats.numbers evaluate CROPS.npz PROBS.npz LABELS.csv
       python -m baba_stats.numbers predict CROPS.npz WEIGHTS.pt OUT_PROBS.npz
       python -m baba_stats.numbers tracks CROPS.npz PROBS.npz OUT.csv [--roster GT.csv]
       python -m baba_stats.numbers makes EVENTS.jsonl CROPS.npz PROBS.npz WEIGHTS.pt VIDEO OUT.jsonl
                                    --det CACHE_960.npz --tracks TRACKS.npz --pan PAN.npz
                                    --poses POSES.npz --roster GT.csv [--team-map team1=A,team2=B]
"""
import argparse
import csv
import os
import time
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

from baba_stats.pose import L_SHO, R_SHO, assign_tracks, by_frame

L_HIP, R_HIP = 11, 12
KPT_CONF = 0.3
MIN_TORSO = 40              # px from the shoulders' to the hips' mid-height, at REF_HEIGHT
REF_HEIGHT = 1080           # frame height the pixel limits were set at (game 1086); scaled to the video
STEP = 8                    # frames between crops of one track (poses exist on every 4th frame)
CROP = 64                   # stored crop size (square, px)
PAD_X = 0.75                # crop half-width as a share of the torso width (at least half its height)
PAD_TOP, PAD_BOTTOM = 0.15, 0.1     # shares of the torso height above the shoulders / below the hips
JPEG_Q = 90
MAX_COVER = 0.3             # crops covered more by other people are not used
N_TENS = 12                 # single digit, tens 0..9, no number visible (NO_NUMBER)
NONE = 100                  # label of crops without a number (referees, staff)
NO_NUMBER = N_TENS - 1
CROP_CONF = 0.5             # a crop votes when its most likely number has this probability
COLOUR_SHARE = 0.3          # a jersey colour needs this share of the torso centre's pixels


def torso(kpts, min_conf=KPT_CONF):
    """Torso crop rectangles from COCO keypoints (N, 17, 3): (rect (N, 4) xyxy, torso height (N,),
    back (N,) bool: the back faces the camera, ok (N,) bool: all four points confident)."""
    k = np.asarray(kpts, np.float32).reshape(-1, 17, 3)
    pts = k[:, [L_SHO, R_SHO, L_HIP, R_HIP]]
    ok = (pts[:, :, 2] >= min_conf).all(1)
    sho_y, hip_y = pts[:, :2, 1].mean(1), pts[:, 2:, 1].mean(1)
    h = hip_y - sho_y
    x0, x1 = pts[:, :, 0].min(1), pts[:, :, 0].max(1)
    w = np.maximum(x1 - x0, 0.5 * np.abs(h))
    cx = (x0 + x1) / 2
    rect = np.c_[cx - PAD_X * w, sho_y - PAD_TOP * h, cx + PAD_X * w, hip_y + PAD_BOTTOM * h]
    back = k[:, L_SHO, 0] < k[:, R_SHO, 0]      # the person's left shoulder on the image left
    return rect, h, back, ok & (h > 0)


def cover(rect, others):
    """Share of rect covered by the union-free sum of the other boxes (N, 4), clipped to 1."""
    if len(others) == 0:
        return 0.0
    ix = np.clip(np.minimum(rect[2], others[:, 2]) - np.maximum(rect[0], others[:, 0]), 0, None)
    iy = np.clip(np.minimum(rect[3], others[:, 3]) - np.maximum(rect[1], others[:, 1]), 0, None)
    return float(min((ix * iy).sum() / max((rect[2] - rect[0]) * (rect[3] - rect[1]), 1e-9), 1.0))


def cut(img, rect, size=CROP):
    """Crop rect (xyxy, may leave the image; the border is replicated) resized to size x size."""
    x0, y0, x1, y1 = np.round(rect).astype(int)
    h, w = img.shape[:2]
    pad = max(0, -x0, -y0, x1 - w, y1 - h)
    if pad:
        img = cv2.copyMakeBorder(img, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
        x0, y0, x1, y1 = x0 + pad, y0 + pad, x1 + pad, y1 + pad
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    return cv2.resize(img[y0:y1, x0:x1], (size, size), interpolation=cv2.INTER_AREA)


def scaled(px, frame_h):
    """A pixel limit set at REF_HEIGHT, for a video of frame height frame_h."""
    return px * frame_h / REF_HEIGHT


def select_rows(frame, track, h, ok, step=STEP, min_torso=MIN_TORSO):
    """Pose rows to crop: tracked, confident torso of at least min_torso px, and per track
    at most one row every step frames (the first of each step-long slot)."""
    keep = ok & (track >= 0) & (h >= min_torso)
    idx = np.flatnonzero(keep)
    slot = frame[idx] // step
    key = track[idx].astype(np.int64) * (int(frame.max(initial=0)) // step + 2) + slot
    _, first = np.unique(key, return_index=True)
    return np.sort(idx[first])


def encode(crop):
    return np.frombuffer(cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, JPEG_Q])[1], np.uint8)


def decode_crops(data, offsets, rows=None):
    """BGR crops (N, CROP, CROP, 3) from the concatenated JPEG bytes."""
    rows = np.arange(len(offsets) - 1) if rows is None else np.asarray(rows)
    out = np.empty((len(rows), CROP, CROP, 3), np.uint8)
    for i, r in enumerate(rows):
        out[i] = cv2.imdecode(data[offsets[r]:offsets[r + 1]], cv2.IMREAD_COLOR)
    return out


def jersey_colour(crops, min_share=COLOUR_SHARE):
    """Jersey colour per BGR crop (N, H, W, 3): 0 white (team1 of game 1086), 1 dark (navy
    team2; under the hall light navy and the referees' black are not separable), -1 unclear.
    Pixel shares in the torso centre, OpenCV 8-bit Lab."""
    crops = np.asarray(crops)
    if not len(crops):
        return np.zeros(0, np.int8)
    h, w = crops.shape[1:3]
    c = np.ascontiguousarray(crops[:, int(0.2 * h):int(0.8 * h), int(0.25 * w):int(0.75 * w)])
    lab = cv2.cvtColor(c.reshape(-1, c.shape[2], 3), cv2.COLOR_BGR2Lab).reshape(c.shape).astype(np.int16)
    L, b = lab[..., 0], lab[..., 2] - 128
    shares = np.stack([((L > 170) & (np.abs(b) < 15)).mean((1, 2)),
                       ((L < 110) & (b < 8)).mean((1, 2))], 1)
    out = shares.argmax(1).astype(np.int8)
    out[shares.max(1) < min_share] = -1
    return out


def save_npz(path, **arrays):
    """Write atomically: temp name in the same directory, then rename."""
    tmp = str(path) + ".tmp.npz"
    np.savez_compressed(tmp, **arrays)
    os.replace(tmp, path)


def extract(video, poses, tracks, out, step=STEP, log=print):
    p = np.load(poses)
    t = np.load(tracks)
    pf, kp, pbox = p["frame"], p["kpts"], p["xyxy"].astype(np.float64)
    tid = p["track_id"]
    if (tid < 0).all():
        log("assigning track ids to the poses")
        tid = assign_tracks(pf, p["xyxy"], t["frame"], t["xyxy"], t["track_id"])
    team_of = {}
    for i, tm in zip(t["track_id"], t["team"]):
        team_of.setdefault(int(i), tm)
    rect, h, back, ok = torso(kp)
    cap = cv2.VideoCapture(str(video))
    min_torso = scaled(MIN_TORSO, cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    rows = select_rows(pf, tid, h, ok, step, min_torso)
    log(f"{len(rows)} crops of {len(np.unique(tid[rows]))} tracks (torso >= {min_torso:.0f} px)")
    n = int(pf.max()) + 1
    order, starts = by_frame(pf, n)
    want = np.zeros(n, bool)
    want[pf[rows]] = True
    sel = {}
    for r in rows:
        sel.setdefault(int(pf[r]), []).append(r)
    done, blobs, covers, t0 = [], [], [], time.time()
    for f in range(n):
        if not want[f]:
            if not cap.grab():
                break
            continue
        good, img = cap.read()
        if not good:
            break
        same = order[starts[f]:starts[f + 1]]
        for r in sel[f]:
            c = cut(img, rect[r])
            if c is None:
                continue
            done.append(r)
            blobs.append(encode(c))
            covers.append(cover(rect[r], pbox[same[same != r]]))
        if len(done) and len(done) % 20000 < len(sel[f]):
            log(f"  frame {f}: {len(done)} crops, {time.time() - t0:.0f} s")
    rows = np.array(done, np.int64)
    offsets = np.r_[0, np.cumsum([len(b) for b in blobs])].astype(np.int64)
    save_npz(out, data=np.concatenate(blobs) if blobs else np.zeros(0, np.uint8), offsets=offsets,
             frame=pf[rows].astype(np.int32), track_id=tid[rows].astype(np.int32),
             team=np.array([team_of.get(int(i), "unknown") for i in tid[rows]]),
             torso_h=h[rows].astype(np.float32), back=back[rows], cover=np.array(covers, np.float32),
             pose_row=rows, rect=rect[rows].astype(np.float32), fps=float(p["fps"]))
    log(f"{out}: {len(rows)} crops, {offsets[-1] / 1e6:.0f} MB of JPEG")


def read_labels(path, source=None):
    """Label segments of the labels CSV: (track, frame_from, frame_to, number); only the rows of
    that source (e.g. "track_sheet") if given."""
    out = []
    for r in csv.DictReader(open(path)):
        n = r["number"].strip()
        if n and (source is None or r.get("source") == source):
            out.append((int(r["track"]), int(r["frame_from"]), int(r["frame_to"]), NONE if n == "none" else int(n)))
    return out


def crop_labels(track, frame, segments):
    """Number per crop from the label segments (-1: none)."""
    lab = np.full(len(track), -1, np.int32)
    for t, f0, f1, n in segments:
        lab[(track == t) & (frame >= f0) & (frame <= f1)] = n
    return lab


def shown_crops(track, frame, torso_h, segments):
    """Mask of the crops a labeller saw in each segment: its larger half by torso height
    (number_sheet.show_rows draws its images from these)."""
    keep = np.zeros(len(track), bool)
    for t, f0, f1, _ in segments:
        rows = np.flatnonzero((track == t) & (frame >= f0) & (frame <= f1))
        if len(rows):
            keep[rows[torso_h[rows] >= np.median(torso_h[rows])]] = True
    return keep


def labelled_crops(crops_path, labels_path, max_frame=None, shown=False):
    """(BGR crops, number per crop) of the labelled crops of one game with little cover;
    shown: track_sheet stretches only by their crops the labeller saw (shown_crops)."""
    d = np.load(crops_path)
    track, frame = d["track_id"], d["frame"]
    lab = crop_labels(track, frame, read_labels(labels_path))
    keep = (lab >= 0) & (d["cover"] < MAX_COVER)
    if shown:
        sheet = read_labels(labels_path, "track_sheet")
        in_sheet = crop_labels(track, frame, sheet) >= 0
        keep &= ~in_sheet | shown_crops(track, frame, d["torso_h"], sheet)
    if max_frame is not None:
        keep &= frame < max_frame
    rows = np.flatnonzero(keep)
    return decode_crops(d["data"], d["offsets"], rows), lab[rows]


def label_accuracy(track, frame, cover, P, segments):
    """Per labelled segment the vote over its crops (cover < MAX_COVER) against the label.
    Returns counts: numbers right / wrong / without a vote, and of the "none" segments how many
    got no number (no vote) or a number."""
    out = dict(right=0, wrong=0, no_vote=0, none_ok=0, none_number=0)
    for t, f0, f1, n in segments:
        rows = np.flatnonzero((track == t) & (frame >= f0) & (frame <= f1) & (cover < MAX_COVER))
        got = vote(P[rows])[0] if len(rows) else None
        if n == NONE:
            out["none_ok" if got is None else "none_number"] += 1
        else:
            out["right" if got == n else "no_vote" if got is None else "wrong"] += 1
    return out


def digits(numbers):
    """(tens class, units) per number 0-99: tens 0 = single digit, else tens digit + 1;
    NONE -> (NO_NUMBER, -100: no units target)."""
    n = np.asarray(numbers)
    none = n == NONE
    return np.where(none, NO_NUMBER, np.where(n >= 10, n // 10 + 1, 0)), np.where(none, -100, n % 10)


def number_probs(p_tens, p_units):
    """Probability of every number 0-99 (N, 100) from the two digit heads (N, N_TENS), (N, 10);
    the rows sum to 1 - P(no number)."""
    t, u = digits(np.arange(100))
    return p_tens[:, t] * p_units[:, u]


INPUT = 96                  # network input size (px)
MEAN, STD = (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)    # ImageNet, RGB
EPOCHS = 12
BATCH = 128
LR = 1e-3


def build_model(pretrained=True):
    """ResNet-18 with one linear layer for both digit heads (N_TENS + 10 outputs)."""
    import torch
    import torchvision
    w = torchvision.models.ResNet18_Weights.IMAGENET1K_V1 if pretrained else None
    m = torchvision.models.resnet18(weights=w)
    m.fc = torch.nn.Linear(m.fc.in_features, N_TENS + 10)
    return m


def to_tensor(crops, device):
    """BGR uint8 crops (N, H, W, 3) -> normalised RGB float tensor (N, 3, INPUT, INPUT)."""
    import torch
    x = torch.from_numpy(np.ascontiguousarray(crops[..., ::-1])).to(device).permute(0, 3, 1, 2).float() / 255
    x = torch.nn.functional.interpolate(x, size=(INPUT, INPUT), mode="bilinear", align_corners=False)
    m = torch.tensor(MEAN, device=device).view(1, 3, 1, 1)
    s = torch.tensor(STD, device=device).view(1, 3, 1, 1)
    return (x - m) / s


def augment(x, gen):
    """Random shift/scale/rotation (no flips: digits are not symmetric), colour and blur, on GPU."""
    import torch
    import torch.nn.functional as F
    n = len(x)
    ang = (torch.rand(n, generator=gen) - 0.5) * 0.35
    sc = 1 + (torch.rand(n, generator=gen) - 0.5) * 0.3
    sx = sc * (1 + (torch.rand(n, generator=gen) - 0.5) * 0.2)
    tx, ty = ((torch.rand(2, n, generator=gen) - 0.5) * 0.25)
    theta = torch.stack([torch.stack([sx * torch.cos(ang), -sc * torch.sin(ang), tx], 1),
                         torch.stack([sx * torch.sin(ang), sc * torch.cos(ang), ty], 1)], 1).to(x.device)
    x = F.grid_sample(x, F.affine_grid(theta, x.shape, align_corners=False), padding_mode="border",
                      align_corners=False)
    gain = (1 + (torch.rand(n, 3, 1, 1, generator=gen) - 0.5) * 0.4).to(x.device)
    bias = ((torch.rand(n, 1, 1, 1, generator=gen) - 0.5) * 0.6).to(x.device)
    x = x * gain + bias
    blur = torch.rand(n, generator=gen) < 0.3
    if blur.any():
        k = torch.tensor([1.0, 2.0, 1.0], device=x.device)
        k = (k[:, None] * k[None]) / 16
        xb = F.conv2d(F.pad(x[blur.to(x.device)], (1, 1, 1, 1), mode="replicate"),
                      k.expand(3, 1, 3, 3).contiguous(), groups=3)
        x[blur.to(x.device)] = xb
    return x


def train(crops_path, labels_path, out, max_frame=None, epochs=EPOCHS, seed=0, log=print, also=(), shown=False):
    """Train the digit heads on the labelled crops (frames below max_frame only) and on those of
    the games in also ((crops, labels) pairs, all frames)."""
    import torch
    parts = [labelled_crops(crops_path, labels_path, max_frame, shown)]
    parts += [labelled_crops(c, lb, None, shown) for c, lb in also]
    for (c, _), (x, lab) in zip([(crops_path, labels_path), *also], parts):
        log(f"  {c}: {len(lab)} crops of {len(np.unique(lab))} numbers")
    x_all = np.concatenate([x for x, _ in parts])
    lab = np.concatenate([lb for _, lb in parts])
    rows = np.arange(len(lab))
    tens, units = digits(lab)
    log(f"training on {len(rows)} crops of {len(np.unique(lab))} numbers")
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    torch.manual_seed(seed)
    gen = torch.Generator().manual_seed(seed)
    model = build_model().to(dev)
    opt = torch.optim.AdamW(model.parameters(), lr=LR, weight_decay=1e-4)
    steps = epochs * int(np.ceil(len(rows) / BATCH))
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, LR, total_steps=steps)
    # balance the numbers: rare numbers are drawn more often
    _, inv, cnt = np.unique(lab, return_inverse=True, return_counts=True)
    p = 1 / np.sqrt(cnt[inv])
    p /= p.sum()
    rng = np.random.default_rng(seed)
    t_t, t_u = torch.from_numpy(tens).long(), torch.from_numpy(units).long()
    ce = torch.nn.CrossEntropyLoss(label_smoothing=0.05, ignore_index=-100)
    for ep in range(epochs):
        model.train()
        order = rng.choice(len(rows), len(rows), p=p)
        tot, n = 0.0, 0
        for i in range(0, len(order), BATCH):
            b = order[i:i + BATCH]
            x = augment(to_tensor(x_all[b], dev), gen)
            y = model(x)
            loss = ce(y[:, :N_TENS], t_t[b].to(dev)) + ce(y[:, N_TENS:], t_u[b].to(dev))
            opt.zero_grad()
            loss.backward()
            opt.step()
            sched.step()
            tot, n = tot + loss.item() * len(b), n + len(b)
        log(f"  epoch {ep + 1}/{epochs}: loss {tot / n:.3f}")
    torch.save({"state_dict": model.state_dict(), "max_frame": max_frame, "n_crops": len(rows),
                "games": [str(c) for c in (crops_path, *(c for c, _ in also))]}, out)
    log(f"{out}: saved")


def predict(crops_path, weights, out, batch=512, log=print):
    """Digit probabilities of every crop: p_tens (N, N_TENS), p_units (N, 10), float16."""
    import torch
    d = np.load(crops_path)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    model = build_model(pretrained=False).to(dev)
    model.load_state_dict(torch.load(weights, map_location=dev)["state_dict"])
    model.eval()
    n = len(d["offsets"]) - 1
    pt, pu = np.empty((n, N_TENS), np.float16), np.empty((n, 10), np.float16)
    colour = np.empty(n, np.int8)
    data, offsets = d["data"], d["offsets"]
    batches = [np.arange(i, min(i + batch, n)) for i in range(0, n, batch)]
    with torch.no_grad(), ThreadPoolExecutor(4) as pool:     # JPEG decoding is the bottleneck
        for r, x in zip(batches, pool.map(lambda r: decode_crops(data, offsets, r), batches)):
            colour[r] = jersey_colour(x)
            y = model(to_tensor(x, dev))
            pt[r] = torch.softmax(y[:, :N_TENS], 1).cpu().numpy()
            pu[r] = torch.softmax(y[:, N_TENS:], 1).cpu().numpy()
    save_npz(out, p_tens=pt, p_units=pu, colour=colour, frame=d["frame"], track_id=d["track_id"])
    log(f"{out}: {n} crops")


CHAIN_IOU = 0.4             # pose boxes linked into the shooter's chain from the release box
CHAIN_GAP = 8               # frames a chain may miss
CHAIN_WIN = (-1.5, 0.5)     # s around the release followed (after it the chain drifts to others)
CHAIN_MIN_TORSO = 30        # px at REF_HEIGHT: smallest torso of a chain crop (half 1 of game 1086: 40 misses the
                            # far-hoop shooters, 22-34 read one more make right)
VOTE_PRIOR = 1.0            # added to the vote total: few votes give a low confidence
COLOUR_RATIO = 1.0          # the shooter's crops show the other team's colour more often: no player
TEAM_COLOUR = {"team1": 0, "team2": 1}     # tracking.py: team1 is the brightest colour cluster


def link_chain(frame, xyxy, f0, box0, lo, hi, gap=CHAIN_GAP, min_iou=CHAIN_IOU):
    """Rows of the boxes (frame, xyxy) linked by IoU to box0 at frame f0, forward to hi and
    backward to lo (frames); each step takes the best box of the next frame with boxes."""
    from baba_stats.pose import iou
    out = []
    for direction, stop in ((1, hi), (-1, lo)):
        last_f, last_b = f0, np.asarray(box0, float)
        cand = np.flatnonzero((frame >= min(f0, stop)) & (frame <= max(f0, stop)))
        for f in sorted(np.unique(frame[cand]), reverse=direction < 0):
            if direction > 0 and f < f0 or direction < 0 and f >= f0:
                continue
            if abs(f - last_f) > gap:
                break
            rows = cand[frame[cand] == f]
            m = iou(last_b[None], xyxy[rows])[0]
            if m.max() >= min_iou:
                r = rows[m.argmax()]
                out.append(r)
                last_f, last_b = f, xyxy[r].astype(float)
    return np.array(sorted(set(out)), np.int64)


def vote(P, valid=None, min_conf=CROP_CONF, prior=VOTE_PRIOR):
    """Soft vote of the crops (N, 100): crops whose most likely number has at least min_conf
    vote with their probabilities, restricted to the valid numbers if given.
    Returns (number or None, confidence, number of votes)."""
    P = np.asarray(P, np.float64).reshape(-1, 100)
    use = P.max(1) >= min_conf
    if not use.any():
        return None, 0.0, 0
    s = P[use].sum(0)
    if valid is not None:
        mask = np.zeros(100, bool)
        mask[list(valid)] = True
        s = np.where(mask, s, 0.0)
    if s.sum() <= 0:
        return None, 0.0, int(use.sum())
    best = int(s.argmax())
    return best, float(s[best] / (P[use].sum() + prior)), int(use.sum())


def shooter_number(P, colour, valid=None, want=None, ratio=COLOUR_RATIO):
    """Number of one shooter from his crops: P (N, 100), colour (N,) from jersey_colour.
    want: the jersey colour of the make's team; when the crops show the other colour more
    than ratio times as often, the shooter is the wrong player (no number). Otherwise the
    crops of the other colour do not vote. Returns (number, confidence, votes, jersey_ok)."""
    P, colour = np.asarray(P).reshape(-1, 100), np.asarray(colour)
    if want is not None and len(colour):
        own, other = (colour == want).sum(), ((colour >= 0) & (colour != want)).sum()
        if other > ratio * max(own, 1):
            return None, 0.0, 0, False
        P = P[(colour == want) | (colour < 0)]
    return vote(P, valid) + (True,)


def chain_crops(video, makes, release, poses, fps, win=CHAIN_WIN, log=print):
    """Torso crops of every shooter candidate's chain: the release box (release[i] = dict(rel_frame,
    box) or None) linked through the pose boxes over win s around it.
    Returns dict(make (index into release), frame, crop, torso_h, back, colour) of arrays."""
    pf, pbox = poses["frame"], poses["xyxy"].astype(np.float64)
    rect, h, back, ok = torso(poses["kpts"])
    cap = cv2.VideoCapture(str(video))
    min_torso = scaled(CHAIN_MIN_TORSO, cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cols = {k: [] for k in ("make", "frame", "crop", "torso_h", "back")}
    for i, r in enumerate(release):
        if not r or r.get("rel_frame") is None:
            continue
        f0 = int(r["rel_frame"])
        lo, hi = f0 + int(win[0] * fps), f0 + int(win[1] * fps)
        near = np.flatnonzero((pf >= lo) & (pf <= hi))
        rows = near[link_chain(pf[near], pbox[near], f0, r["box"], lo, hi)]
        rows = rows[ok[rows] & (h[rows] >= min_torso)]
        if not len(rows):
            continue
        f = int(pf[rows].min())
        cap.set(cv2.CAP_PROP_POS_FRAMES, f)
        todo = {int(pf[k]): k for k in rows}
        while f <= pf[rows].max():
            good, img = cap.read()
            if not good:
                break
            if f in todo:
                k = todo[f]
                c = cut(img, rect[k])
                if c is not None:
                    for key, v in (("make", i), ("frame", f), ("crop", c), ("torso_h", h[k]), ("back", back[k])):
                        cols[key].append(v)
            f += 1
    out = {k: np.array(v) for k, v in cols.items()}
    if not len(out["frame"]):
        out["crop"] = np.zeros((0, CROP, CROP, 3), np.uint8)
    out["colour"] = jersey_colour(out["crop"])
    log(f"{len(out['frame'])} chain crops of {len(set(out['make'].tolist()))} shooter candidates")
    return out


def predict_crops(crops, weights, batch=512):
    """Number probabilities (N, 100) of BGR crops (N, CROP, CROP, 3)."""
    import torch
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    model = build_model(pretrained=False).to(dev)
    model.load_state_dict(torch.load(weights, map_location=dev)["state_dict"])
    model.eval()
    out = np.zeros((len(crops), 100), np.float32)
    with torch.no_grad():
        for i in range(0, len(crops), batch):
            y = model(to_tensor(crops[i:i + batch], dev))
            out[i:i + batch] = number_probs(torch.softmax(y[:, :N_TENS], 1).cpu().numpy(),
                                            torch.softmax(y[:, N_TENS:], 1).cpu().numpy())
    return out


def read_roster(gt_csv, team_map):
    """Valid numbers per raw team label: the scoresheet's numbers of the mapped team letter."""
    rows = list(csv.DictReader(open(gt_csv)))
    return {raw: {int(r["player"]) for r in rows if r["team"] == letter} for raw, letter in team_map.items()}


def track_numbers(track_id, P, colour, roster=None, cover=None):
    """Vote per track over all its crops. roster: team colour index -> valid numbers (the
    track's majority jersey colour picks the set). Returns a list of dicts."""
    keep = np.ones(len(track_id), bool) if cover is None else cover < MAX_COVER
    o = np.flatnonzero(keep)[np.argsort(track_id[keep], kind="stable")]
    ids, starts = np.unique(track_id[o], return_index=True)
    out = []
    for t, rows in zip(ids, np.split(o, starts[1:])):
        c = colour[rows]
        jersey = int(np.bincount(c[c >= 0], minlength=2).argmax()) if (c >= 0).any() else -1
        valid = roster.get(jersey) if roster else None
        n, conf, v = vote(P[rows], valid)
        out.append(dict(track_id=int(t), number=n, conf=round(conf, 3), votes=v, crops=len(rows), jersey=jersey))
    return out


def release_boxes(makes, det_path, tracks_path, pan_path, poses_path=None):
    """The shooter candidates of every shot, best first: the free-throw spot's player (ft_track),
    the pose shooters of shots.pose_shooters, then the box shots.find_shooter chose at the
    release. Returns per shot a list of dict(rel_frame, box, track, source ("ft_spot" / "pose" /
    "flight"))."""
    from baba_stats import shots
    det = np.load(det_path)
    fps = float(det["fps"])
    tr = np.load(tracks_path)
    poses = None
    if poses_path:
        p = np.load(poses_path)
        f = np.array([e["frame"] for e in makes])
        back = max(shots.FLIGHT_MAX + shots.BACK + 0.2, -shots.POSE_WIN[0])
        lo, hi = f - int(back * fps), f + int(shots.FLIGHT_END * fps) + 1
        keep = np.zeros(len(p["frame"]), bool)
        for a, b in zip(lo, hi):
            keep |= (p["frame"] >= a) & (p["frame"] < b)
        poses = {k: p[k][keep] for k in ("frame", "kpts", "xyxy")}
    g = shots.Game({k: det[k] for k in ("frame", "cls", "conf", "xyxy", "fps")},
                   {k: tr[k] for k in ("frame", "track_id", "xyxy", "team")}, np.load(pan_path), poses)
    out = []
    for e in makes:
        a = shots.analyse(g, e)
        c = []
        if e.get("ft_track") is not None:
            s = g.rows(g.trk, e["ft_frame"], e["ft_frame"])
            k = g.trk["track_id"][s] == e["ft_track"]
            if k.any():
                c.append(dict(rel_frame=e["ft_frame"], box=g.trk["xyxy"][s][k][0].tolist(), track=e["ft_track"],
                              source="ft_spot"))
        c += [dict(rel_frame=p["frame"], box=p["box"], track=p["track"], source="pose") for p in a["pose_shooters"]]
        sh = a["shooter"]
        if sh:
            c.append(dict(rel_frame=sh["frame"], box=sh["box"], track=sh["track"], source="flight"))
        out.append(c)
    return out


def make_players(makes, cands, chain, P_chain, crops, P_store, roster):
    """player, player_conf, player_votes, player_jersey_ok and player_source for every shot.
    cands[i]: the shot's candidates as (row of chain["make"], track or None, source), best
    first; each votes with its chain around the release plus all crops of its track. The first
    with the team's colour and a number wins, else the first with the team's colour."""
    out = []
    for i, e in enumerate(makes):
        team = e.get("team")
        res = []
        for j, tr, src in cands[i]:
            k = chain["make"] == j
            Ps, cs = [P_chain[k]], [chain["colour"][k]]
            if tr is not None:
                kt = (crops["track_id"] == tr) & (crops["cover"] < MAX_COVER)
                Ps.append(P_store[kt])
                cs.append(crops["colour"][kt])
            res.append(shooter_number(np.concatenate(Ps), np.concatenate(cs), roster.get(team),
                                      TEAM_COLOUR.get(team)) + (src,))
        pick = next((r for r in res if r[3] and r[0] is not None), None) or next((r for r in res if r[3]), None)
        n, conf, v, ok, src = pick or ((None, 0.0, 0, False, None) if res else (None, 0.0, 0, None, None))
        e = dict(e, player=n, player_conf=round(conf, 3), player_votes=v, player_jersey_ok=ok, player_source=src)
        out.append(e)
    return out


def write_jsonl_atomic(path, events):
    from baba_stats.schemas import write_events
    tmp = os.path.join(os.path.dirname(os.path.abspath(path)), "." + os.path.basename(path) + ".tmp")
    write_events(tmp, events)
    os.replace(tmp, path)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("extract")
    for k in ("video", "poses", "tracks", "out"):
        a.add_argument(k)
    a.add_argument("--step", type=int, default=STEP)
    a = sub.add_parser("train")
    for k in ("crops", "labels", "out"):
        a.add_argument(k)
    a.add_argument("--max-frame", type=int, help="train only on frames below (held-out rest)")
    a.add_argument("--epochs", type=int, default=EPOCHS)
    a.add_argument("--also", nargs=2, action="append", default=[], metavar=("CROPS", "LABELS"),
                   help="another game's crops and labels (all frames)")
    a.add_argument("--shown", action="store_true", help="sheet stretches: only the crops the labeller saw")
    a = sub.add_parser("evaluate")
    for k in ("crops", "probs", "labels"):
        a.add_argument(k)
    a = sub.add_parser("predict")
    for k in ("crops", "weights", "out"):
        a.add_argument(k)
    a = sub.add_parser("tracks")
    for k in ("crops", "probs", "out"):
        a.add_argument(k)
    a.add_argument("--roster", help="timed scoresheet CSV: restrict to its numbers per team")
    a.add_argument("--team-map", default="team1=A,team2=B")
    a = sub.add_parser("makes")
    for k in ("events", "crops", "probs", "weights", "video", "out"):
        a.add_argument(k)
    for k in ("--det", "--tracks", "--pan", "--poses", "--roster"):
        a.add_argument(k, required=True)
    a.add_argument("--team-map", default="team1=A,team2=B")
    args = ap.parse_args()
    log = lambda s: print(s, flush=True)    # noqa: E731
    team_map = dict(kv.split("=") for kv in getattr(args, "team_map", "").split(",") if kv)
    if args.cmd == "extract":
        extract(args.video, args.poses, args.tracks, args.out, args.step, log)
    elif args.cmd == "train":
        train(args.crops, args.labels, args.out, args.max_frame, args.epochs, log=log,
              also=[tuple(x) for x in args.also], shown=args.shown)
    elif args.cmd == "evaluate":
        d, pr = np.load(args.crops), np.load(args.probs)
        P = number_probs(pr["p_tens"].astype(np.float32), pr["p_units"].astype(np.float32))
        m = label_accuracy(d["track_id"], d["frame"], d["cover"], P, read_labels(args.labels))
        n = m["right"] + m["wrong"] + m["no_vote"]
        log(f"{args.labels}: numbers {m['right']}/{n} right, {m['wrong']} wrong, {m['no_vote']} without a vote; "
            f"none {m['none_ok']}/{m['none_ok'] + m['none_number']} without a number")
    elif args.cmd == "predict":
        predict(args.crops, args.weights, args.out, log=log)
    elif args.cmd == "tracks":
        d, pr = np.load(args.crops), np.load(args.probs)
        P = number_probs(pr["p_tens"].astype(np.float32), pr["p_units"].astype(np.float32))
        roster = None
        if args.roster:
            r = read_roster(args.roster, team_map)
            roster = {TEAM_COLOUR[k]: v for k, v in r.items()}
        res = track_numbers(d["track_id"], P, pr["colour"], roster, d["cover"])
        tmp = args.out + ".tmp"
        with open(tmp, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(res[0]))
            w.writeheader()
            w.writerows(res)
        os.replace(tmp, args.out)
        log(f"{args.out}: {len(res)} tracks, {sum(r['number'] is not None for r in res)} with a number")
    else:
        from baba_stats.schemas import read_events
        from baba_stats.shots import SHOTS
        events = read_events(args.events)
        makes = [e for e in events if e["kind"] in SHOTS]
        d, pr = np.load(args.crops), np.load(args.probs)
        crops = {"track_id": d["track_id"], "cover": d["cover"], "colour": pr["colour"]}
        P = number_probs(pr["p_tens"].astype(np.float32), pr["p_units"].astype(np.float32))
        log("finding the shooter candidates (shots.analyse)")
        cand = release_boxes(makes, args.det, args.tracks, args.pan, args.poses)
        flat = [c for cs in cand for c in cs]
        idx, n = [], 0
        for cs in cand:
            idx.append([(n + j, c["track"], c["source"]) for j, c in enumerate(cs)])
            n += len(cs)
        p = np.load(args.poses)
        chain = chain_crops(args.video, flat, flat, {k: p[k] for k in ("frame", "xyxy", "kpts")},
                            float(p["fps"]), log=log)
        Pc = predict_crops(chain["crop"], args.weights)
        out = make_players(makes, idx, chain, Pc, crops, P, read_roster(args.roster, team_map))
        write_jsonl_atomic(args.out, sorted(out + [e for e in events if e["kind"] not in SHOTS], key=lambda e: e["time_s"]))
        for kind in SHOTS:
            n = [e["player"] is not None for e in out if e["kind"] == kind]
            src = [e.get("player_source") for e in out if e["kind"] == kind and e["player"] is not None]
            log(f"{len(n)} {kind} events, {sum(n)} with a player ({src.count('pose')} from a pose shooter, "
                f"{src.count('ft_spot')} from the free-throw spot)")
        log(f"{args.out}: {len(events)} events")


if __name__ == "__main__":
    main()
