import numpy as np
import yaml

from baba_stats.calibrate import camera_from_hall
from baba_stats.schemas import validate_arrays
from baba_stats.calibrate import Camera
from baba_stats.tracking import (BODY, ByteTracker, body_colour, cluster_colours, court_positions, covered, frame_ab, iou, reproject,
                                 torso_colour,
                                 torso_rect, track, track_teams, warp_boxes, N_BINS, HIST_EDGES)

FPS = 60.0


def box(cx, cy, w=60, h=150):
    return [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2]


def test_iou():
    a = np.array([[0, 0, 10, 10]], float)
    b = np.array([[0, 0, 10, 10], [5, 0, 15, 10], [20, 20, 30, 30]], float)
    assert np.allclose(iou(a, b), [[1.0, 1 / 3, 0.0]])


def test_tracks_keep_ids_while_moving():
    tr = ByteTracker(FPS)
    ids = []
    for f in range(30):
        boxes = np.array([box(100 + 3 * f, 500), box(800 - 3 * f, 500)], float)
        ids.append(tr.update(f, boxes, np.array([0.9, 0.9])))
    assert all((i == ids[0]).all() for i in ids)
    assert ids[0][0] != ids[0][1]


def test_low_confidence_box_continues_but_does_not_start_track():
    tr = ByteTracker(FPS)
    a = tr.update(0, np.array([box(100, 500)], float), np.array([0.9]))
    b = tr.update(1, np.array([box(101, 500)], float), np.array([0.2]))       # occluded, weak box
    assert b[0] == a[0]
    c = tr.update(2, np.array([box(101, 500), box(900, 500)], float), np.array([0.9, 0.3]))
    assert c[0] == a[0] and c[1] == -1


def test_pan_compensation():
    # the camera pans 80 px per frame: without the homography the boxes no longer overlap
    M = np.array([[1, 0, -80], [0, 1, 0], [0, 0, 1]], float)
    assert np.allclose(warp_boxes(M, np.array([box(500, 500)], float)), [box(420, 500)])
    with_m, without = ByteTracker(FPS), ByteTracker(FPS)
    first = with_m.update(0, np.array([box(500, 500)], float), np.array([0.9]))
    without.update(0, np.array([box(500, 500)], float), np.array([0.9]))
    for f in range(1, 5):
        b = np.array([box(500 - 80 * f, 500)], float)
        assert with_m.update(f, b, np.array([0.9]), M)[0] == first[0]
    assert without.update(1, np.array([box(420, 500)], float), np.array([0.9]))[0] != first[0]


def test_lost_track_found_again_and_cut_resets():
    n = 200
    frames = [f for f in range(n) if not 50 <= f < 70]      # 20 frames without a box
    frame = np.array(frames)
    xyxy = np.array([box(500, 500) for _ in frames], np.float32)
    conf = np.full(len(frames), 0.9, np.float32)
    tid = track(frame, xyxy, conf, n, FPS)
    assert len(np.unique(tid)) == 1 and tid[0] >= 0
    tid = track(frame, xyxy, conf, n, FPS, cuts=[100])
    assert tid[frame == 99][0] != tid[frame == 100][0]


def test_short_tracks_dropped():
    frame = np.arange(10)
    tid = track(frame, np.array([box(500, 500)] * 10, np.float32), np.full(10, 0.9, np.float32), 10, FPS)
    assert (tid == -1).all()


def test_court_positions_round_trip():
    hall = yaml.safe_load(open("halls/freibeuter.yaml"))
    cam = camera_from_hall(hall)
    G = cam.floor_homography()
    court = np.array([[0.0, 0.0], [-10.0, 3.0], [12.0, -5.0]])
    q = np.column_stack([court, np.ones(3)]) @ G.T
    feet = q[:, :2] / q[:, 2:]
    xyxy = np.column_stack([feet[:, 0] - 20, feet[:, 1] - 100, feet[:, 0] + 20, feet[:, 1]])
    Hs = np.repeat(np.eye(3)[None], 2, axis=0)
    ok = np.array([True, False])
    out = court_positions(np.array([0, 0, 1]), xyxy, Hs, ok, cam)
    assert np.allclose(out[:2], court[:2], atol=1e-6)
    assert np.isnan(out[2]).all()


def test_court_positions_per_camera_setup():
    # frame 1 belongs to camera setup 1: its feet go through the second camera
    hall = yaml.safe_load(open("halls/freibeuter.yaml"))
    cams = [camera_from_hall(hall), Camera([1000.0, 0.0, -12.0, 2.5, 0.0, 0.05, 0.0], [960.0, 540.0])]
    xyxy = np.array([box(900, 700), box(900, 700)], np.float32)
    Hs, ok = np.repeat(np.eye(3)[None], 2, axis=0), np.ones(2, bool)
    out = court_positions(np.array([0, 1]), xyxy, Hs, ok, cams, np.array([0, 1]))
    for k in (0, 1):
        assert np.allclose(out[k], court_positions(np.array([k]), xyxy[k:k + 1], Hs, ok, cams[k])[0])
    assert not np.allclose(out[0], out[1])


def test_reproject_changes_only_court_xy():
    cam = Camera([1000.0, 0.0, -12.0, 2.5, 0.0, 0.05, 0.0], [960.0, 540.0])
    new = Camera([1100.0, 0.5, -13.0, 3.0, 0.02, 0.06, 0.0], [960.0, 540.0])
    xyxy = np.array([box(900, 700), box(1200, 800), box(500, 900)], np.float32)
    frame = np.array([0, 0, 1], np.int32)
    Hs, ok = np.repeat(np.eye(3)[None], 2, axis=0), np.ones(2, bool)
    tracks = dict(frame=frame, track_id=np.array([4, 7, 4], np.int32), xyxy=xyxy, team=np.array(["team1"] * 3),
                  court_xy=court_positions(frame, xyxy, Hs, ok, cam).astype(np.float32))
    out = reproject(tracks, Hs, ok, new)
    assert all(out[k] is tracks[k] for k in ("frame", "track_id", "xyxy", "team"))
    assert np.allclose(out["court_xy"], court_positions(frame, xyxy, Hs, ok, new), atol=1e-4)
    assert not np.allclose(out["court_xy"], tracks["court_xy"])


def test_torso_colour_and_cover():
    img = np.zeros((200, 200, 3), np.uint8)
    img[:] = (40, 20, 10)           # dark blue background (BGR)
    b = np.array(box(100, 100, 80, 160), float)
    r = torso_rect(b)
    img[int(r[1]):int(r[3]) + 1, int(r[0]):int(r[2]) + 1] = 255
    lab, hist = torso_colour(img, r)
    assert lab[0] == 255 and abs(lab[1] - 128) < 2 and abs(lab[2] - 128) < 2
    assert hist.shape == (N_BINS,) and hist.max() == 1.0      # one bin: bright, neutral
    assert covered(r, np.zeros((0, 4))) == 0
    assert covered(r, np.array([r])) == 1.0


def test_body_colour_tells_trousers_from_shorts():
    # white shirt over black trousers (referee) vs white shirt, white shorts, bare legs (player)
    b = np.array(box(100, 100, 80, 160), float)
    y = lambda part: slice(int(torso_rect(b, part)[1]), int(torso_rect(b, part)[3]) + 1)
    ref, player = (np.zeros((200, 200, 3), np.uint8) for _ in range(2))
    for img, shorts, legs in ((ref, 20, 20), (player, 255, (120, 150, 200))):
        img[y(BODY[0])] = 255
        img[y(BODY[1])] = shorts
        img[y(BODY[2])] = legs
    (lab_r, h_r), (lab_p, h_p) = body_colour(ref, b), body_colour(player, b)
    assert h_r.shape == (len(BODY) * N_BINS,) and np.allclose(h_r.reshape(3, -1).sum(1), 1)
    assert np.allclose(lab_r, lab_p)                           # same torso
    assert np.array_equal(h_r[:N_BINS], h_p[:N_BINS])
    assert np.abs(h_r - h_p)[N_BINS:].sum() == 4.0             # shorts and legs in other bins


def test_white_balance_shift():
    # a warm cast on the whole frame is taken out by shifting a, b by target - frame median
    img = np.zeros((200, 200, 3), np.uint8)
    img[:] = (60, 140, 200)                     # warm (yellow-orange) background
    b = np.array(box(100, 100, 80, 160), float)
    r = torso_rect(b)
    img[int(r[1]):int(r[3]) + 1, int(r[0]):int(r[2]) + 1] = (180, 220, 235)   # white in warm light
    cast, _ = torso_colour(img, r)
    shift = np.array([128.0, 128.0]) - frame_ab(img)        # target: neutral
    lab, _ = torso_colour(img, r, shift)
    assert np.allclose(lab[1:], cast[1:] + np.round(shift), atol=1)
    assert lab[2] < cast[2]                     # less yellow after the shift


def test_cluster_and_track_teams():
    rng = np.random.default_rng(0)
    white, navy, black = (230, 125, 130), (75, 125, 105), (25, 125, 130)
    lab = np.vstack([np.tile(c, (n, 1)) for c, n in ((navy, 400), (white, 500), (black, 100))]).astype(float)
    # histograms: 80% of the pixels in the colour's bin, the rest spread at random
    idx = 0
    for c, edges in enumerate(HIST_EDGES):
        idx = idx * (len(edges) + 1) + np.searchsorted(edges, lab[:, c], side="right")
    hists = 0.8 * np.eye(N_BINS)[idx] + 0.2 * rng.dirichlet(np.ones(N_BINS), len(lab))
    labels, centres = cluster_colours(hists, lab)
    assert np.bincount(labels).tolist() == [500, 400, 100]
    assert centres[0, 0] > 200 and centres[1, 2] < 110
    # three tracks: clear white, clear navy, mixed
    tid = np.array([0] * 5 + [1] * 5 + [2] * 6)
    rows = np.arange(16)
    lab = np.array([0] * 5 + [1, 1, 1, 1, 0] + [0, 0, 0, 1, 1, 1])
    team = track_teams(tid, rows, lab)
    assert team.tolist() == ["team1"] * 5 + ["team2"] * 5 + ["unknown"] * 6


def test_output_matches_schema():
    n = 3
    arrays = dict(frame=np.arange(n, dtype=np.int32), track_id=np.zeros(n, np.int32), cls=np.full(n, 2, np.int8),
                  conf=np.full(n, 0.9, np.float32), xyxy=np.zeros((n, 4), np.float32),
                  court_xy=np.zeros((n, 2), np.float32), team=np.array(["team1", "referee", "unknown"]), fps=FPS)
    assert validate_arrays(arrays, "tracks") == n
