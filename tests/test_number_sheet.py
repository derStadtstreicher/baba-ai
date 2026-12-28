import numpy as np

from tools import number_sheet as ns


def crops(n_tracks=4, fps=25.0, seconds=30):
    frame, track, team, h = [], [], [], []
    for t in range(n_tracks):
        for f in range(0, int(seconds * fps), 8):
            frame.append(f), track.append(t), team.append("referee" if t == 3 else "team1"), h.append(20 + t)
    return (np.array(frame), np.array(track), np.array(team), np.array(h, float), np.zeros(len(frame)))


def test_stretches_are_short_and_per_track():
    frame, track, team, h, cover = crops()
    segs = ns.stretches(frame, track, team, h, cover, 25.0)
    assert len(segs) == 4 * 3                                   # 30 s in stretches of 10 s
    for s in segs:
        assert len(set(track[s["rows"]])) == 1
        assert np.ptp(frame[s["rows"]]) < ns.SEG_S * 25


def test_choose_balances_halves_and_limits_tracks_and_referees():
    frame, track, team, h, cover = crops()
    segs = ns.stretches(frame, track, team, h, cover, 25.0)
    picked = ns.choose(segs, frame, half_s=15.0, fps=25.0, n=4, per_track=2, ref_share=0.0)
    assert sum(p["half"] == 0 for p in picked) == 2 and sum(p["half"] == 1 for p in picked) == 2
    assert sum(p["team"] == "referee" for p in picked) == 0        # ref_share 0: no referee rows
    assert max(np.unique([p["track"] for p in picked], return_counts=True)[1]) <= 2


def test_show_rows_takes_larger_crops_over_time():
    rows = np.arange(20)
    h = np.r_[np.full(10, 10.0), np.full(10, 30.0)]
    shown = ns.show_rows(rows, h, k=4)
    assert len(shown) == 4 and (h[shown] == 30).all()


def test_gui_answers_read_like_a_sheet(tmp_path):
    from tools import number_label_gui as gui
    rows = [dict(row=k, track=k, team="team1", frame_from=10 * k, frame_to=10 * k + 9, time="0:00", half=1)
            for k in (1, 2, 3)]
    answers = {1: dict(number="7", by="AB", note=""), 2: dict(number="?", by="AB", note=""),
               3: dict(number="none", by="AB", note="coach")}
    path = str(tmp_path / "answers.csv")
    gui.save_answers(path, rows, answers)
    assert gui.load_answers(path, rows) == answers
    out = str(tmp_path / "labels.csv")
    ns.read(type("A", (), dict(sheets=[path], out=out))())
    labels = open(out).read().splitlines()
    assert labels[1:] == ["1,10,19,7,track_sheet,", "3,30,39,none,track_sheet,"]       # "?" is skipped
    assert [gui.clean(v) for v in ("07", " None", "123", "abc", "")] == ["7", "none", None, None, ""]
