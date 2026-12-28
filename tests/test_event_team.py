import numpy as np

from baba_stats import court
from baba_stats.event_team import assign, attackers, drop_break, near_team, side_votes

FPS = 60.0
HALF = 600


def synthetic_tracks(n=1200):
    """Play in the left half, then the right, alternating every 100 frames. In the first half team1
    attacks right, so at the right hoop team2 (defending) stands closer; after HALF they switch."""
    rows = []
    for f in range(n):
        side = -1 if (f // 100) % 2 == 0 else 1
        hoop = court.hoop(side)
        t1_attacks = (side == 1) == (f < HALF)
        for k in range(5):
            y = -4 + 2 * k
            near = hoop + [-side * 2.0, y * 0.5]           # defenders, 2 m from the hoop line
            far = hoop + [-side * 6.0, y]                  # attackers, farther out
            rows.append((f, "team1", *(far if t1_attacks else near)))
            rows.append((f, "team2", *(near if t1_attacks else far)))
        rows.append((f, "referee", 0.0, 0.0))
    frame = np.array([r[0] for r in rows])
    team = np.array([r[1] for r in rows])
    xy = np.array([r[2:] for r in rows], float)
    return dict(frame=frame, team=team, court_xy=xy, fps=FPS)


def test_side_votes_and_switch():
    t = synthetic_tracks()
    votes = side_votes(t["frame"], t["team"], t["court_xy"], HALF)
    att, share = attackers(votes)
    assert att[0] == {"left": "team2", "right": "team1"}
    assert att[1] == {"left": "team1", "right": "team2"}
    assert share[0] == share[1] == 1.0


def test_assign_events():
    t = synthetic_tracks()
    ev = [dict(time_s=f / FPS, frame=f, kind="make", hoop=h) for f, h in
          ((150, "right"), (60, "left"), (900, "right"), (1100, "left"))]
    out = assign(ev, t, HALF, log=lambda *_: None)
    assert [e["team"] for e in out] == ["team1", "team2", "team2", "team1"]
    assert "team" not in ev[0]          # input not modified


def test_drop_break_keeps_events_outside():
    ev = [dict(frame=f, kind=k) for f, k in ((99, "make"), (100, "make"), (150, "miss"), (199, "make"), (200, "make"))]
    assert [e["frame"] for e in drop_break(ev, (100, 200), log=lambda *_: None)] == [99, 200]
    assert drop_break(ev, None) == ev


def test_near_team_picks_nearest_players():
    frame = np.repeat(np.arange(100), 3)
    team = np.tile(["team1", "team2", "team2"], 100)
    hoop = court.hoop(1)
    xy = np.tile([hoop + [-1, 0], hoop + [-2, 0], hoop + [-9, 0]], (100, 1))
    e = dict(frame=60, hoop="right")
    assert near_team(frame, team, xy, e, FPS, nearest=1) == "team1"
    assert near_team(frame, team, xy, e, FPS, nearest=3) == "team2"
    assert near_team(frame, team, xy, dict(frame=60), FPS) == "unknown"
