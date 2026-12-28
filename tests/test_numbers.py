import csv

import numpy as np

from baba_stats import numbers
from eval import player_check


def kpts(lsho, rsho, lhip, rhip, conf=0.9):
    k = np.zeros((17, 3), np.float32)
    for i, p in ((5, lsho), (6, rsho), (11, lhip), (12, rhip)):
        k[i] = (*p, conf)
    return k


def test_torso_rect_and_facing():
    back = kpts((100, 100), (140, 100), (105, 160), (135, 160))     # left shoulder on the image left
    front = kpts((140, 100), (100, 100), (135, 160), (105, 160))
    rect, h, is_back, ok = numbers.torso(np.stack([back, front, kpts((0, 0), (1, 0), (0, 1), (1, 1), 0.1)]))
    assert ok.tolist() == [True, True, False]
    assert is_back[:2].tolist() == [True, False]
    assert h[0] == 60
    x0, y0, x1, y1 = rect[0]
    assert x0 < 100 and x1 > 140 and y0 < 100 and y1 > 160
    assert abs((x0 + x1) / 2 - 120) < 1e-3


def test_select_rows_one_per_track_and_step():
    frame = np.array([0, 4, 8, 12, 16, 0, 4])
    track = np.array([1, 1, 1, 1, 1, 2, -1])
    h = np.array([50, 50, 50, 30, 50, 50, 50])
    ok = np.ones(7, bool)
    rows = numbers.select_rows(frame, track, h, ok, step=8, min_torso=40)
    assert rows.tolist() == [0, 2, 4, 5]        # frame 12 too small, track -1 dropped


def test_digits_and_number_probs():
    t, u = numbers.digits([7, 35, 10, numbers.NONE])
    assert t.tolist() == [0, 4, 2, numbers.NO_NUMBER]
    assert u.tolist() == [7, 5, 0, -100]
    pt = np.zeros((2, numbers.N_TENS))
    pu = np.zeros((2, 10))
    pt[0, 4], pu[0, 5] = 1, 1                   # 35
    pt[1, numbers.NO_NUMBER], pu[1, 3] = 1, 1   # no number visible
    P = numbers.number_probs(pt, pu)
    assert P.shape == (2, 100) and P[0].argmax() == 35 and P[0, 35] == 1
    assert P[1].sum() == 0


def onehot(n, p=0.9):
    r = np.full(100, (1 - p) / 99)
    r[n] = p
    return r


def test_vote_restricted_and_damped():
    P = np.stack([onehot(8), onehot(8), onehot(3), onehot(5, 0.3)])    # the last does not vote
    n, conf, v = numbers.vote(P)
    assert (n, v) == (8, 3)
    assert abs(conf - 1.8 / 4) < 0.01           # 1.8 of 3 votes plus the prior 1
    n, _, _ = numbers.vote(P, valid={3, 14})
    assert n == 3
    assert numbers.vote(P[3:]) == (None, 0.0, 0)


def test_shooter_number_jersey_colour():
    P = np.stack([onehot(8)] * 3 + [onehot(14)] * 2)
    colour = np.array([0, 0, 0, 1, 1])
    n, _, v, ok = numbers.shooter_number(P, colour, want=1)     # the dark team scored ...
    assert (n, ok) == (None, False)                             # ... the shooter wears white
    n, _, v, ok = numbers.shooter_number(P, colour, want=0)
    assert (n, v, ok) == (8, 3, True)                           # the dark crops do not vote
    n, _, _, ok = numbers.shooter_number(P, colour)
    assert n == 8 and ok


def test_link_chain_follows_box_and_ignores_others():
    frame, boxes = [], []
    for f in range(0, 40, 4):
        frame += [f, f]
        boxes += [[100 + f, 100, 150 + f, 250], [400, 100, 450, 250]]   # moving shooter, standing player
    frame, boxes = np.array(frame), np.array(boxes, float)
    rows = numbers.link_chain(frame, boxes, 16, boxes[8], 0, 36)
    assert rows.tolist() == list(range(0, 20, 2))
    rows = numbers.link_chain(frame, boxes, 16, boxes[8], 8, 24)
    assert frame[rows].min() == 8 and frame[rows].max() == 24


def test_jersey_colour():
    white = np.full((64, 64, 3), 235, np.uint8)
    navy = np.zeros((64, 64, 3), np.uint8)
    navy[:] = (90, 30, 20)                      # BGR: dark blue
    floor = np.zeros((64, 64, 3), np.uint8)
    floor[:] = (120, 170, 210)                  # light wood
    assert numbers.jersey_colour(np.stack([white, navy, floor])).tolist() == [0, 1, -1]


def test_labels_and_crop_labels(tmp_path):
    p = tmp_path / "labels.csv"
    with open(p, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["track", "frame_from", "frame_to", "number", "source", "jersey"])
        w.writerows([[5, 10, 20, 35, "track_sheet", ""], [6, 0, 100, "none", "track_sheet", ""],
                     [-1, 50, 50, "", "make_shooter", "white"]])
    seg = numbers.read_labels(p)
    assert seg == [(5, 10, 20, 35), (6, 0, 100, numbers.NONE)]
    lab = numbers.crop_labels(np.array([5, 5, 6, 7]), np.array([15, 25, 3, 3]), seg)
    assert lab.tolist() == [35, -1, numbers.NONE, -1]
    assert player_check.eye_labels(p) == {50: None}
    assert numbers.read_labels(p, "make_shooter") == []


def test_shown_crops_are_the_larger_half_of_a_segment():
    track = np.array([1, 1, 1, 1, 2, 2])
    frame = np.array([0, 8, 16, 24, 0, 8])
    torso = np.array([30, 50, 40, 60, 20, 20], np.float32)
    keep = numbers.shown_crops(track, frame, torso, [(1, 0, 24, 7)])
    assert keep.tolist() == [False, True, False, True, False, False]


def test_label_accuracy():
    P = np.zeros((6, 100), np.float32)
    P[0:2, 12] = 0.9            # track 1 reads 12
    P[2:4, 7] = 0.9             # track 2 reads 7
    P[4:6, 3] = 0.01            # track 3: no confident crop
    track, frame, cover = np.repeat([1, 2, 3], 2), np.zeros(6, int), np.zeros(6)
    segs = [(1, 0, 0, 12), (2, 0, 0, 9), (3, 0, 0, numbers.NONE), (2, 0, 0, numbers.NONE)]
    assert numbers.label_accuracy(track, frame, cover, P, segs) == dict(
        right=1, wrong=1, no_vote=0, none_ok=1, none_number=1)


def test_crop_jpeg_roundtrip():
    rng = np.random.default_rng(0)
    img = np.zeros((200, 200, 3), np.uint8)
    img[50:150, 50:150] = 200
    c = numbers.cut(img, (-10, -10, 60, 60))                    # leaves the image: padded
    assert c.shape == (numbers.CROP, numbers.CROP, 3)
    crops = [numbers.cut(img + rng.integers(0, 5, img.shape, dtype=np.uint8), (40, 40, 160, 160)) for _ in range(3)]
    blobs = [numbers.encode(x) for x in crops]
    offsets = np.r_[0, np.cumsum([len(b) for b in blobs])]
    out = numbers.decode_crops(np.concatenate(blobs), offsets, [2, 0])
    assert out.shape == (2, numbers.CROP, numbers.CROP, 3)
    assert np.abs(out[0].astype(int) - crops[2]).mean() < 3


def test_player_check_causes():
    g = {"team": "B", "player": "14"}
    m = {"team2": "B", "team1": "A"}
    ev = {"frame": 100, "team": "team2", "player": 14, "release_s": 3.0}
    assert player_check.cause(g, ev, m, {}) == "correct"
    assert player_check.cause(g, dict(ev, player=6), m, {100: 6}) == "shooter wrong (by eye)"
    assert player_check.cause(g, dict(ev, player=6), m, {100: 14}) == "number wrong (shooter right)"
    assert player_check.cause(g, dict(ev, player=None, player_jersey_ok=False), m, {}) == \
        "shooter wrong (jersey colour)"
    assert player_check.cause(g, dict(ev, team="team1"), m, {}) == "team wrong"


def test_make_players_tries_candidates():
    chain = {"make": np.array([0, 0, 1, 1, 1]), "colour": np.array([1, 1, 0, 0, 0])}
    P = np.stack([onehot(14)] * 2 + [onehot(8)] * 3)
    crops = {"track_id": np.zeros(0, int), "cover": np.zeros(0), "colour": np.zeros(0, np.int8)}
    roster = {"team1": {8, 9}, "team2": {14}}
    e = {"kind": "make", "team": "team1"}
    # the pose candidate wears the dark jersey: the flight's candidate (white, #8) is taken
    out = numbers.make_players([e], [[(0, None, "pose"), (1, None, "flight")]], chain, P, crops, np.zeros((0, 100)), roster)
    assert (out[0]["player"], out[0]["player_source"], out[0]["player_jersey_ok"]) == (8, "flight", True)
    out = numbers.make_players([e], [[(0, None, "pose")]], chain, P, crops, np.zeros((0, 100)), roster)
    assert (out[0]["player"], out[0]["player_source"], out[0]["player_jersey_ok"]) == (None, None, False)
    out = numbers.make_players([e], [[]], chain, P, crops, np.zeros((0, 100)), roster)
    assert (out[0]["player"], out[0]["player_jersey_ok"]) == (None, None)


def test_scaled_torso_limits():
    assert numbers.scaled(numbers.MIN_TORSO, 1080) == numbers.MIN_TORSO      # game 1086 unchanged
    assert numbers.scaled(numbers.MIN_TORSO, 720) == numbers.MIN_TORSO * 2 / 3
