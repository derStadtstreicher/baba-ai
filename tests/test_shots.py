import numpy as np

from baba_stats import court, shots
from baba_stats.calibrate import Camera

RIM = 40.0
HOOP = np.array([1000.0, 400.0])


def flight_points(t_rel=-1.2, n=60, g_rim=20.0, seed=0):
    """Ball path from (600, 700) at t_rel to the hoop at t=0, plus clutter."""
    t = np.linspace(t_rel, 0, n)
    a = g_rim * RIM / 2                                  # y'' = 2a = g in px/s^2
    vx = (HOOP[0] - 600) / -t_rel
    vy = (HOOP[1] - 700 - a * t_rel ** 2) / -t_rel       # y(0) = hoop
    x = HOOP[0] + vx * t
    y = HOOP[1] + vy * t + a * t ** 2
    rng = np.random.default_rng(seed)
    clutter_t = rng.uniform(-2.5, 0, 40)
    clutter = rng.uniform([0, 300], [1900, 1000], (40, 2))
    tt = np.r_[t, clutter_t]
    p = np.r_[np.c_[x, y], clutter]
    frame = np.round(tt * 60).astype(int)
    return tt, p, frame


def test_fit_flight_finds_path_and_start():
    t, p, frame = flight_points()
    fl = shots.fit_flight(t, p, frame, HOOP, RIM)
    assert fl is not None
    assert abs(fl["t_first"] + 1.2) < 0.03
    assert abs(fl["g"] - 20.0) < 0.5
    assert fl["apex"] > 2


def test_fit_flight_rejects_implausible_gravity():
    t, p, frame = flight_points(g_rim=60.0)
    fl = shots.fit_flight(t[:60], p[:60], frame[:60], HOOP, RIM)
    assert fl is None


def test_hand_distance():
    boxes = np.array([[100, 100, 140, 200], [300, 100, 340, 200]], float)
    d = shots.hand_distance(np.array([120.0, 95.0]), boxes)       # just above the head of box 0
    assert d[0] == 0 and d[1] > 1
    assert shots.hand_distance(np.array([120.0, 190.0]), boxes)[0] > 0.3    # at the feet


def test_pick_shooter_latest_contact_wins():
    samples = {1: [(-1.5, 0.0), (-1.4, 0.3)],           # had the ball earlier (the passer)
               2: [(-1.3, 0.05), (-1.2, 0.5)],          # last contact: the shooter
               3: [(-1.2, 0.2)]}
    assert shots.pick_shooter(samples) == (2, -1.3, True)
    assert shots.pick_shooter({4: [(-1.0, 0.3)]}) == (4, -1.0, False)
    assert shots.pick_shooter({4: [(-1.0, 0.9)]}) is None


def test_pick_shooter_referee_last():
    samples = {1: [(-1.3, 0.05)],                       # player with an earlier contact
               2: [(-1.2, 0.0)]}                        # referee behind the shooter, later contact
    assert shots.pick_shooter(samples, last={2}) == (1, -1.3, True)
    assert shots.pick_shooter({1: [(-1.3, 0.4)], 2: [(-1.2, 0.0)]}, last={2}) == (1, -1.3, False)
    assert shots.pick_shooter({2: [(-1.2, 0.0)], 1: [(-1.3, 0.9)]}, last={2}) == (2, -1.2, True)   # nobody else


def test_net_speed():
    fps = 10.0
    frame = np.r_[np.arange(20), np.arange(20)]
    track = np.r_[np.zeros(20), np.ones(20)]
    xy = np.r_[np.c_[np.zeros(20), np.zeros(20)], np.c_[np.arange(20) * 0.3, np.zeros(20)]]   # still / 3 m/s
    jitter = np.random.default_rng(0).normal(0, 0.05, xy.shape)
    assert shots.net_speed(track, frame, xy + jitter, fps) < 1.7
    assert shots.net_speed(track[:20], frame[:20], xy[:20] + jitter[:20], fps) < 0.1
    assert np.isnan(shots.net_speed(track[:3], frame[:3], xy[:3], fps))


def test_classify():
    assert shots.classify(0.1) == "FT"
    assert shots.classify(float("nan")) == "2P"
    assert shots.classify(1.5, margin=0.5, flight_s=1.4, apex=3.0, contact=True) == "3P"
    assert shots.classify(1.5, margin=-1.0, flight_s=1.4, apex=3.0, contact=True) == "2P"
    assert shots.classify(1.5, margin=0.5, flight_s=0.8, apex=3.0, contact=True) == "2P"    # too short
    assert shots.classify(1.5, margin=0.5, flight_s=1.4, apex=1.0, contact=True) == "2P"    # flat path
    assert shots.classify(1.5, margin=0.5, flight_s=1.4, apex=3.0, contact=False) == "2P"


def test_link_boxes():
    frame = np.array([0, 0, 1, 1, 3, 3])
    a = [0, 0, 40, 100]
    b = [200, 0, 240, 100]
    boxes = np.array([a, b, [b[0] + 2, 0, b[2] + 2, 100], [a[0] + 2, 0, a[2] + 2, 100],
                      [a[0] + 4, 0, a[2] + 4, 100], [500, 0, 540, 100]], float)
    cid = shots.link_boxes(frame, boxes, gap=2)
    assert cid[0] == cid[3] == cid[4] and cid[1] == cid[2]
    assert len(set(cid.tolist())) == 3


def test_refine_camera_recovers_camera():
    pp = [960.0, 540.0]
    true = Camera([1400, 0.2, -13.8, 3.2, 0.16, 0.09, -0.04], pp)
    start = Camera([1350, 1.5, -12.5, 2.6, 0.1, 0.15, 0.0], pp)
    P = np.array([[-court.HOOP_X, 0, 2.9], [court.HOOP_X, 0, 2.9], [0, 1.8, 0], [0, -1.8, 0],
                  [-8.4, 0, 0], [8.4, 0, 0]])
    points = list(zip(P, true.project(P)))
    lane_xy = np.array([[10, 2.8, 0], [11.5, -2.8, 0], [-10, -2.8, 0], [-12, 2.8, 0]])
    lanes = [(q, y) for q, y in zip(true.project(lane_xy), lane_xy[:, 1])]
    cam, err, lerr = shots.refine_camera(start, points, pp, lanes)
    assert err.max() < 0.5 and np.abs(lerr).max() < 0.02
    floor = np.array([[7.0, -5.0, 0], [-12.0, 6.0, 0]])
    assert np.abs(cam.floor(true.project(floor))[:, :2] - floor[:, :2]).max() < 0.05


def test_refine_camera_with_four_points_stays_near_the_fitted_camera():
    # only the 2 hoops and 2 free-throw spots (8 residuals for 7 parameters), the spots a few px
    # off: unpulled, the fit slid to a focal length near 0 (games 1054, 1038)
    pp = [960.0, 540.0]
    true = Camera([1700, -0.5, -13.5, 3.0, 0.03, 0.11, -0.01], pp)
    start = Camera([1788, -1.1, -13.2, 2.6, 0.03, 0.09, -0.02], pp)
    P = np.array([[-court.HOOP_X, 0, 2.9], [court.HOOP_X, 0, 2.9], [-shots.FT_X, 0, 0], [shots.FT_X, 0, 0]])
    uv = true.project(P) + np.array([[3, -4], [-5, 2], [25, 10], [-20, 15]])
    cam, err, lerr = shots.refine_camera(start, list(zip(P, uv)), pp)
    assert len(lerr) == 0 and err.max() < 20
    assert 1500 < cam.p[0] < 1900 and cam.p[2] < -12 and cam.p[3] > 2


def test_plausible_camera():
    fitted = [1323, 2.3, -12.2, 4.8, -0.3, 0.2, 0.0]
    assert shots.plausible(Camera([1500, 0, -13, 4, 0, 0.2, 0], [960, 540]), fitted)
    assert not shots.plausible(Camera([418, -1.9, -3.9, 4.5, 0, 0.45, 0], [960, 540]), fitted)     # game 1038
    assert not shots.plausible(Camera([-0.27, -0.2, 0.0, 1.5, 0, 0, 0], [960, 540]), fitted)       # game 1054


def test_shooting_arms():
    k = np.zeros((2, 17, 3), np.float32)
    k[:, :, 2] = 0.9
    k[:, [5, 6], 1] = 100                   # shoulders
    k[:, 0, 1] = 80                         # nose
    k[0, [9, 10], 1] = 90                   # both wrists above the shoulders, below the nose
    k[0, [7, 8], 1] = 110
    k[1, [9, 10], 1] = 200                  # arms down
    k[1, [7, 8], 1] = 150
    assert shots.shooting_arms(k).tolist() == [True, False]


def test_rank_pose_shooters_tiers_and_chains():
    t = np.array([-1.5, -1.0, -0.8, -0.5, -0.4])
    dist = np.array([0.1, 0.2, 0.4, 0.1, np.inf])
    arms = np.array([True, True, True, False, True])
    chain = np.array([0, 0, 1, 2, 3])
    # raised arms with the ball close first (latest of chain 0), then the looser tier (chain 1)
    assert shots.rank_pose_shooters(t, dist, arms, chain, n=2) == [1, 2]
    # then the ball at the wrist without raised arms; no ball (inf) never counts
    assert shots.rank_pose_shooters(t, dist, arms, chain, n=5) == [1, 2, 3]
    assert shots.rank_pose_shooters(t, dist, arms, chain, tiers=((0.15, False),), n=5) == [3, 0]


class FloorCm:
    """Stub camera: reference pixels are centimetres on the floor."""
    @staticmethod
    def floor(uv):
        return np.c_[np.asarray(uv) / 100.0, np.zeros(len(uv))]


def test_ft_shooter_on_the_spot():
    fps, f_ev = 50.0, 500
    frames, tids, teams, boxes = [], [], [], []
    spots = {1: (shots.FT_X + 0.3, 0.2, "team1"),        # shooter just behind the line
             2: (shots.FT_X + 1.5, shots.LANE_Y, "team2"),  # lane player
             3: (shots.FT_X, 0.0, "referee")}              # a referee on the spot never counts
    for f in range(f_ev - 200, f_ev + 1):
        for t, (x, y, team) in spots.items():
            u, v = x * 100, y * 100
            frames.append(f), tids.append(t), teams.append(team), boxes.append([u - 20, v - 180, u + 20, v])
    n = f_ev + 1
    det = {"fps": fps, "frame": np.zeros(0, int), "cls": np.zeros(0, int), "conf": np.zeros(0), "xyxy": np.zeros((0, 4))}
    tracks = {"frame": np.array(frames), "track_id": np.array(tids), "team": np.array(teams),
              "xyxy": np.array(boxes, float)}
    pan = {"H": np.tile(np.eye(3), (n, 1, 1)), "ok": np.ones(n, bool)}
    g = shots.Game(det, tracks, pan)
    tr, last, d = shots.ft_shooter(g, {"frame": f_ev}, FloorCm, 1)
    assert tr == 1 and d < 0.5 and last == f_ev + int(shots.FT_WIN[1] * fps)
    assert shots.ft_shooter(g, {"frame": f_ev}, FloorCm, -1) is None     # nobody at the other spot
