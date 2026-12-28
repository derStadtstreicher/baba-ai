import csv

from eval import check_sheet

HEADER = ["quarter", "minute", "team", "player", "shot", "made", "score_a", "score_b"]
GOOD = [
    (1, 1, "A", 4, "2P", 1, 2, 0),
    (1, 3, "B", 5, "3P", 1, 2, 3),
    (1, 3, "A", 4, "FT", 0, 2, 3),
    (1, 3, "A", 4, "FT", 1, 3, 3),
    (2, 12, "B", 7, "2P", 1, 3, 5),
    (5, 43, "A", 9, "3P", 1, 6, 5),         # overtime: game minutes 41-45
]


def rows(data):
    return [dict(zip(HEADER, map(str, r))) for r in data]


def test_good_sheet_passes():
    assert check_sheet.check(rows(GOOD), quarters=[(3, 3), (0, 2), (0, 0), (0, 0), (3, 0)], final=(6, 5)) == []


def test_running_score_error_is_found():
    bad = list(GOOD)
    bad[3] = (1, 3, "A", 4, "FT", 1, 4, 3)
    probs = check_sheet.check(rows(bad))
    assert any("line 5" in p and "expected 3:3" in p for p in probs)


def test_missed_free_throw_keeps_the_score_and_missed_field_goal_is_rejected():
    assert any("missed field goals" in p for p in check_sheet.check(rows([(1, 1, "A", 4, "2P", 0, 0, 0)])))


def test_bad_values_and_order():
    probs = check_sheet.check(rows([(1, 1, "C", 4, "2P", 1, 2, 0)]))
    assert any("team 'C'" in p for p in probs)
    probs = check_sheet.check(rows([(1, 5, "A", 4, "2P", 1, 2, 0), (1, 4, "A", 4, "2P", 1, 4, 0)]))
    assert any("before the previous row" in p for p in probs)
    probs = check_sheet.check(rows([(2, 5, "A", 4, "2P", 1, 2, 0)]))
    assert any("out of range" in p for p in probs)          # quarter 2 is minutes 11-20


def test_quarter_totals_and_final():
    probs = check_sheet.check(rows(GOOD), quarters=[(3, 3), (0, 3), (0, 0), (0, 0), (3, 0)], final=(6, 6))
    assert any(p.startswith("quarter 2") for p in probs)
    assert any(p.startswith("final score 6:5") for p in probs)
    probs = check_sheet.check(rows(GOOD), quarters=[(3, 3), (0, 2)])
    assert any("only 2 quarter totals" in p for p in probs)


def test_timed_board_must_not_go_back(tmp_path):
    data = [dict(r, board_s=s) for r, s in zip(rows(GOOD[:3]), ("10", "50", "40"))]
    assert any("board_s 40" in p for p in check_sheet.check(data))


def test_cli_and_template(tmp_path):
    p = tmp_path / "g.csv"
    with open(p, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(HEADER)
        w.writerows(GOOD)
    assert check_sheet.main([str(p), "--final", "6:5"]) == 0
    assert check_sheet.main([str(p), "--final", "6:6"]) == 1
    t = tmp_path / "t.csv"
    assert check_sheet.main(["--template", str(t)]) == 0
    assert t.read_text().strip() == ",".join(HEADER)
