import csv
import json

import yaml

from eval import gate

GT = [  # quarter, minute, team, player, shot, made, score_a, score_b, board_s
    (1, 1, "A", 4, "2P", 1, 2, 0, 30),
    (1, 2, "B", 5, "3P", 1, 2, 3, 100),
    (1, 3, "A", 4, "FT", 0, 2, 3, 150),
    (1, 3, "A", 4, "FT", 1, 3, 3, 160),
]


def setup_game(tmp_path, lag=None):
    gt = tmp_path / "gt.csv"
    with open(gt, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["quarter", "minute", "team", "player", "shot", "made", "score_a", "score_b", "board_s",
                    "time_source"])
        for r in GT:
            w.writerow(list(r) + ["board"])
    cfg = {"gt": str(gt)}
    if lag is not None:
        lag_file = tmp_path / "lag.csv"
        lag_file.write_text("event_index,basket_s,board_s,lag_s\n" + "".join(f"{i},0,0,{v}\n" for i, v in enumerate(lag)))
        cfg["lag"] = str(lag_file)
    games = tmp_path / "games.yaml"
    games.write_text(yaml.safe_dump({"games": {"9": cfg}}))
    return games


def write(tmp_path, events):
    p = tmp_path / "ev.jsonl"
    p.write_text("".join(json.dumps(e) + "\n" for e in events))
    return p


def make(t, team, shot):
    return {"time_s": t, "frame": int(t * 25), "kind": "make", "team": team, "shot": shot}


def run(tmp_path, games, events, *extra):
    return gate.main(["--games", str(games), "--events", f"9={write(tmp_path, events)}",
                      "--baseline", str(tmp_path / "base.json"), "--report", str(tmp_path / "r.json"), *extra])


def test_perfect_with_lag(tmp_path):
    games = setup_game(tmp_path, lag=[4, 5, 6])
    events = [make(25, "A", "2P"), make(95, "B", "3P"), make(155, "A", "FT")]
    assert run(tmp_path, games, events, "--targets") == 0
    r = json.load(open(tmp_path / "r.json"))["9"]
    assert r["recall"] == 1 and r["precision"] == 1 and r["team_acc"] == 1 and r["shot_acc"] == 1
    assert r["score"] == r["final"] == [3, 3] and r["score_err"] == 0


def test_lag_tolerance(tmp_path):
    games = setup_game(tmp_path, lag=[5])
    # 30 - 5 = 25 expected; 29 is 4 s late -> not matched
    run(tmp_path, games, [make(29, "A", "2P")])
    assert json.load(open(tmp_path / "r.json"))["9"]["found"] == 0


def test_board_window_without_lag(tmp_path):
    games = setup_game(tmp_path)
    run(tmp_path, games, [make(12, "A", "2P"), make(500, "A", "2P")])
    r = json.load(open(tmp_path / "r.json"))["9"]
    assert r["found"] == 1 and r["precision"] == 0.5 and "lag unknown" in r["window"]


def test_team_mapping_inferred(tmp_path):
    games = setup_game(tmp_path, lag=[5])
    events = [make(25, "team2", "2P"), make(95, "team1", "3P"), make(155, "team2", "FT")]
    run(tmp_path, games, events)
    r = json.load(open(tmp_path / "r.json"))["9"]
    assert r["team_acc"] == 1 and r["team_map_inferred"]


def test_regression_fails(tmp_path):
    games = setup_game(tmp_path, lag=[5])
    good = [make(25, "A", "2P"), make(95, "B", "3P"), make(155, "A", "FT")]
    assert run(tmp_path, games, good, "--update-baseline") == 0
    assert run(tmp_path, games, good[:2]) == 1          # recall 1.0 -> 0.67
    assert run(tmp_path, games, good) == 0


def test_bracket_and_untimed(tmp_path):
    games = setup_game(tmp_path, lag=[2])
    gt = tmp_path / "gt.csv"
    rows = list(csv.reader(open(gt)))
    rows[0] += ["board_last_old_s", "board_first_new_s"]
    rows[1][8] = ""                                    # first basket has no time
    rows[1] += ["", ""]
    rows[2] += ["40", "100"]                           # board out of view from 40 to 100 s
    rows[3] += ["149", "150"]
    rows[4] += ["159", "160"]
    csv.writer(open(gt, "w", newline="")).writerows(rows)
    events = [make(5, "A", "2P"), make(60, "B", "3P"), make(157, "A", "FT")]
    run(tmp_path, games, events)
    r = json.load(open(tmp_path / "r.json"))["9"]
    assert r["n_gt"] == 2 and r["found"] == 2 and r["n_precise"] == 1 and r["recall_precise"] == 1


def test_shared_bracket_time_order(tmp_path):
    games = setup_game(tmp_path, lag=[2])
    gt = tmp_path / "gt.csv"
    rows = list(csv.reader(open(gt)))
    rows[0] += ["board_last_old_s", "board_first_new_s"]
    for r in rows[1:]:
        r += ["20", "120"]                             # all changes inside one 100 s gap
    csv.writer(open(gt, "w", newline="")).writerows(rows)
    events = [make(30, "A", "2P"), make(60, "B", "3P"), make(110, "A", "FT")]
    run(tmp_path, games, events)
    r = json.load(open(tmp_path / "r.json"))["9"]
    assert r["found"] == 3 and r["team_acc"] == 1 and r["shot_acc"] == 1


def test_cut_basket_left_out(tmp_path):
    games = setup_game(tmp_path, lag=[2])
    gt = tmp_path / "gt.csv"
    rows = list(csv.reader(open(gt)))
    rows[2][9] = "cut"                                 # the 3P happened in footage cut from the video
    csv.writer(open(gt, "w", newline="")).writerows(rows)
    run(tmp_path, games, [make(28, "A", "2P"), make(158, "A", "FT")])
    r = json.load(open(tmp_path / "r.json"))["9"]
    assert r["n_gt"] == 2 and r["n_cut"] == 1 and r["recall"] == 1 and r["expected"] == [3, 0]
