import csv
import json

import yaml

from eval import miss_check

# quarter, minute, team, player, shot, made, board_s, board_last_old_s, board_first_new_s
SHEET = [
    (1, 1, "A", 4, "2P", 1, 100, 99, 100),
    (1, 2, "B", 5, "FT", 0, 300, "", ""),         # missed, then made: same trip
    (1, 2, "B", 5, "FT", 1, 300, 200, 300),
    (1, 3, "A", 4, "FT", 0, 300, "", ""),         # alone between two made baskets
    (1, 4, "B", 7, "2P", 1, 600, 599, 600),
]


def setup_game(tmp_path):
    gt = tmp_path / "gt.csv"
    with open(gt, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["quarter", "minute", "team", "player", "shot", "made", "score_a", "score_b", "board_s",
                    "time_source", "board_last_old_s", "board_first_new_s"])
        for q, m, t, p, s, made, b, lo, hi in SHEET:
            w.writerow([q, m, t, p, s, made, 0, 0, b, "board", lo, hi])
    lag = tmp_path / "lag.csv"
    lag.write_text("event_index,basket_s,board_s,lag_s\n0,0,0,2\n")
    return {"gt": str(gt), "lag": str(lag)}


def test_ft_windows_bracket_by_the_made_rows_and_the_trip(tmp_path):
    cfg = setup_game(tmp_path)
    w = {x["row"]: x for x in miss_check.ft_windows(cfg, 2.0)}
    tol = miss_check.BASKET_TOL
    # row 1: after the 2P (lo 99), before the made FT (hi 300), and within TRIP_S of that FT's window
    assert w[1]["lo"] == max(99 - 2 - tol, 200 - 2 - tol - miss_check.TRIP_S) and w[1]["hi"] == 300 - 2 + tol
    # row 3: the trip rule does not apply (other team), bracket from the made FT to the 2P
    assert (w[3]["lo"], w[3]["hi"]) == (200 - 2 - tol, 600 - 2 + tol)


def test_score_ft_one_to_one_narrow_first(tmp_path):
    wins = miss_check.ft_windows(setup_game(tmp_path), 2.0)
    misses = [{"time_s": 250.0}, {"time_s": 500.0}, {"time_s": 700.0}]
    r = miss_check.score_ft(misses, wins)
    assert r["found"] == 2 and r["free"] == [700.0]
    assert {w["row"]: e["time_s"] for w, e in r["pairs"]} == {1: 250.0, 3: 500.0}


def test_score_fg_against_labels():
    labels = [dict(t=10.0, hoop="left", label="miss"), dict(t=50.0, hoop="left", label="not-a-shot"),
              dict(t=90.0, hoop="right", label="miss"), dict(t=130.0, hoop="left", label="miss")]
    dets = [dict(time_s=9.0, hoop="left"), dict(time_s=10.5, hoop="left"),        # the second one a duplicate
            dict(time_s=50.2, hoop="left"),                                         # on a not-a-shot
            dict(time_s=88.0, hoop="right", zone_s=1.5),                            # label inside its zone time
            dict(time_s=129.0, hoop="right"),                                       # other hoop: unlabelled
            dict(time_s=300.0, hoop="left")]
    r = miss_check.score_fg(dets, labels)
    assert (r["tp"], r["n_labels"], r["on_not_a_shot"], r["duplicates"]) == (2, 3, 1, 1)
    assert r["precision"] == 2 / 4 and r["missed"] == [130.0] and r["unlabelled"] == [129.0, 300.0]


def test_main_runs(tmp_path, capsys):
    cfg = setup_game(tmp_path)
    games = tmp_path / "games.yaml"
    games.write_text(yaml.safe_dump({"games": {"9": cfg}}))
    labels = tmp_path / "labels.csv"
    labels.write_text("time_s,hoop,label,uncertain,found_by,note\n250.0,left,miss,0,x,\n")
    ev = tmp_path / "ev.jsonl"
    rows = [{"time_s": 250.0, "frame": 6000, "kind": "miss", "hoop": "left", "shot": "FT"},
            {"time_s": 98.0, "frame": 2400, "kind": "make", "hoop": "left", "shot": "2P"}]
    ev.write_text("".join(json.dumps(e) + "\n" for e in rows))
    assert miss_check.main(["--games", str(games), "--labels", str(labels), "--events", f"9={ev}"]) == 0
    out = capsys.readouterr().out
    assert "1 miss events (1 FT)" in out and "recall 0.50 (1/2)" in out


def test_ft_players():
    w1, w2 = dict(team="B", player="5"), dict(team="A", player="4")
    pairs = [(w1, {"team": "team2", "player": 5}), (w2, {"team": "team2", "player": 4}),
             (w1, {"team": "team2", "player": None})]
    assert miss_check.ft_players(pairs, {"team1": "A", "team2": "B"}) == (2, 1)
    assert miss_check.ft_players(pairs, None) == (2, 0)


def test_ft_windows_without_lag_use_the_board_window(tmp_path):
    cfg = setup_game(tmp_path)
    cfg.pop("lag")
    w = {x["row"]: x for x in miss_check.ft_windows(cfg, None)}
    lo, hi = miss_check.BOARD_WINDOW
    assert (w[3]["lo"], w[3]["hi"]) == (200 + lo, 600 + hi)
