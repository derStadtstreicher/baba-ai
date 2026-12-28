import numpy as np

from baba_stats.pose import assign_tracks, ball_near_hoop, match, raised_arms, select_frames, windows
from baba_stats.schemas import validate_arrays


def box(x, y, w=40, h=100):
    return [x, y, x + w, y + h]


def test_match_one_to_one():
    a = np.array([box(0, 0), box(100, 0), box(500, 500)], np.float32)
    b = np.array([box(102, 0), box(1, 0)], np.float32)
    idx, val = match(a, b, 0.3)
    assert idx.tolist() == [1, 0, -1]
    assert val[2] == 0 and val[0] > 0.9


def test_assign_tracks_by_frame_and_iou():
    pf = np.array([5, 5, 6, 7])
    px = np.array([box(0, 0), box(200, 0), box(0, 0), box(0, 0)], np.float32)
    tf = np.array([5, 5, 6, 6])
    tx = np.array([box(205, 2), box(3, 1), box(400, 0), box(1, 1)], np.float32)
    tid = np.array([11, 12, 13, 12])
    # frame 7 has no tracks; a box of another frame never matches
    assert assign_tracks(pf, px, tf, tx, tid).tolist() == [12, 11, 12, -1]
    assert assign_tracks(pf, px, tf, np.array([box(900, 0)] * 4, np.float32), tid).tolist() == [-1] * 4


def test_windows_and_selection():
    assert np.flatnonzero(windows(20, [5, 18], 2, 1)).tolist() == [3, 4, 5, 6, 16, 17, 18, 19]
    sel = select_frames(100, 10.0, event_frames=[50], hoop_frames=[90], every=10)
    on = set(np.flatnonzero(sel))
    assert set(range(30, 71)) <= on and set(range(70, 100)) <= on and 15 not in on and 10 in on


def kp(wrist_y, elbow_y):
    k = np.zeros((17, 3), np.float32)
    k[:, 2] = 0.9
    k[0, 1] = 100                   # nose
    k[5, 1] = k[6, 1] = 130         # shoulders
    k[7, 1] = k[8, 1] = elbow_y
    k[9, 1] = k[10, 1] = wrist_y
    return k


def test_raised_arms():
    k = np.stack([kp(60, 110), kp(180, 160), kp(60, 110)])
    k[2, [9, 10], 2] = 0.1          # wrists not seen
    assert raised_arms(k).tolist() == [True, False, False]


def test_ball_near_hoop_identity_pan():
    det = {"frame": np.array([0, 1, 2, 3]), "cls": np.array([1, 1, 1, 2]), "conf": np.full(4, 0.9),
           "xyxy": np.array([box(495, 240, 10, 10), box(800, 240, 10, 10), box(495, 330, 10, 10),
                             box(495, 240, 10, 10)], np.float32)}
    pan = {"H": np.tile(np.eye(3), (4, 1, 1)), "ok": np.array([True, True, True, True])}
    hall = {"hoops": [{"ref": [500, 300], "rim_width": 30}]}
    # 2 rim widths above: near; far beside it, below the rim, or a player box: not
    assert ball_near_hoop(det, pan, hall, 4).tolist() == [0]


def test_output_layout_is_valid():
    n = 3
    d = {"frame": np.arange(n, dtype=np.int32), "track_id": np.full(n, -1, np.int32),
         "kpts": np.zeros((n, 17, 3), np.float16), "conf": np.full(n, 0.5, np.float32),
         "xyxy": np.zeros((n, 4), np.float32), "det_idx": np.full(n, -1, np.int32),
         "fps": 59.94, "covered": np.arange(10, dtype=np.int32)}
    assert validate_arrays(d, "poses") == n
