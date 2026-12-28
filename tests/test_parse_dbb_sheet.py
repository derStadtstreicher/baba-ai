from eval import check_sheet, parse_dbb_sheet


def test_rows_become_events():
    # minute printed only on change; FT bracket rows without a player; "-" = missed FT
    rows = [
        (1, {"min": "1", "bp": "15", "bs": "2"}),
        (1, {"ap": "11", "as": "3"}),
        (1, {"min": "7", "ap": "19", "as": "4"}),
        (1, {"as": "-"}),
        (2, {"min": "11", "bp": "22", "bs": "5"}),
    ]
    ev = parse_dbb_sheet.events(rows)
    got = [(e["quarter"], e["minute"], e["team"], e["player"], e["shot"], e["made"]) for e in ev]
    assert got == [(1, 1, "B", "15", "2P", 1), (1, 1, "A", "11", "3P", 1), (1, 7, "A", "19", "FT", 1),
                   (1, 7, "A", "19", "FT", 0), (2, 11, "B", "22", "3P", 1)]
    assert check_sheet.check([{k: str(v) for k, v in e.items()} for e in ev]) == []


def test_minute_past_quarter_is_clamped():
    ev = parse_dbb_sheet.events([(4, {"min": "41", "bp": "8", "bs": "1"})])
    assert ev[0]["minute"] == 40
