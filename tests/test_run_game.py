import numpy as np
import pytest
import yaml

from baba_stats import run_game
from baba_stats.run_game import STAGES, Game, ManualStep, break_from_sheet, half_from_sheet, plan, set_key


def outputs(*names):
    """exists() for a cache in which the outputs of the given stages are present."""
    have = {o for s in STAGES if s.name in names for o in s.outputs}
    return lambda suffix: suffix in have


ALL = [s.name for s in STAGES]


def test_stage_order_reads_only_earlier_stages():
    seen = set()
    for s in STAGES:
        assert set(s.deps) <= seen, s.name
        seen.add(s.name)


def test_plan_empty_cache_runs_everything_in_order():
    assert plan(STAGES, outputs()) == ALL


def test_plan_skips_finished_stages():
    assert plan(STAGES, outputs(*ALL)) == []
    done = ALL[:ALL.index("pose")]
    assert plan(STAGES, outputs(*done)) == ALL[ALL.index("pose"):]


def test_plan_missing_output_reruns_only_what_reads_from_it():
    have = [n for n in ALL if n != "players"]
    assert plan(STAGES, outputs(*have)) == ["players"]
    have = [n for n in ALL if n != "hoop"]
    # hoop -> events -> everything that reads events; tracks and pan are not rerun
    todo = plan(STAGES, outputs(*have))
    assert todo[:2] == ["hoop", "events"]
    assert "tracks" not in todo and "pan" not in todo and "detect" not in todo
    assert "players" in todo


def test_plan_force_and_stop():
    todo = plan(STAGES, outputs(*ALL), force=["refine"])
    assert todo == ["refine", "reproject", "shots", "crops", "numprobs", "players"]
    assert plan(STAGES, outputs(), stop="hall") == ["detect", "pan", "hall"]


def test_commands_name_each_stage_output(tmp_path):
    g = Game("9", "v.mp4", "halls/stade_vfl.yaml", tmp_path, cfg={"team_map": {"team1": "A", "team2": "B"},
                                                                    "gt": "eval/games/x.csv"})
    for s in STAGES:
        text = " ".join(" ".join(map(str, c)) for c in g.commands(s.name, dry=True) if not callable(c))
        for o in s.outputs:
            assert str(tmp_path / f"9_{o.replace('_960.npz', '')}") in text, (s.name, o)    # detect: a prefix


def test_hoop_stage_uses_the_projected_game_hoops(tmp_path):
    g = Game("9", "v.mp4", "halls/stade_vfl.yaml", tmp_path)
    hoop = " ".join(g.commands("hoop")[0])
    assert "--pan" in hoop and "--hall" in hoop and "--det" not in hoop
    assert "--mode auto" in " ".join(g.commands("events")[0])
    assert {"pan", "hall"} <= set(next(s for s in STAGES if s.name == "hoop").deps)


def test_players_stage_needs_team_map(tmp_path):
    g = Game("9", "v.mp4", "halls/stade_vfl.yaml", tmp_path, cfg={"gt": "eval/games/x.csv"})
    with pytest.raises(ManualStep, match="team_map"):
        g.commands("players")


def test_half_from_sheet():
    rows = [dict(quarter=q, board_s=b) for q, b in ((1, "100"), (2, "1500"), (2, "2300"), (3, ""), (3, "3300"),
                                                    (4, "5000"))]
    assert half_from_sheet(rows) == 2800
    assert half_from_sheet([r for r in rows if r["quarter"] != 3]) is None
    assert break_from_sheet(rows) == (2330, 3270)
    assert break_from_sheet(rows, margin=600) is None          # gap too short for the margin
    assert break_from_sheet([r for r in rows if r["quarter"] != 2]) is None


def test_set_key_replaces_and_keeps_comments(tmp_path):
    p = tmp_path / "hall.yaml"
    p.write_text("# head\nhoops:\n  - {name: left}\nfloor_points: [[0, 1, 2, 3]]\nwall_hoops: [[1, 2]]\n")
    set_key(p, "floor_points", [[0.0, 1.8, 10.0, 20.0]], "by hand")
    d = yaml.safe_load(open(p))
    assert d["floor_points"] == [[0.0, 1.8, 10.0, 20.0]]
    assert d["hoops"] == [{"name": "left"}] and d["wall_hoops"] == [[1, 2]]
    assert p.read_text().startswith("# head\n") and "# by hand" in p.read_text()
    set_key(p, "floor_points", [[0.0, -1.8, 1.0, 2.0]], "by hand")
    assert p.read_text().count("# by hand") == 1 and p.read_text().count("floor_points") == 1
    set_key(p, "camera_mask", [])
    assert yaml.safe_load(open(p))["camera_mask"] == []


def test_dry_run_does_not_write(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(run_game, "video_info", lambda v: {"fps": 25.0, "frames": 100, "width": 1280, "height": 720})
    out = tmp_path / "cache"
    rc = run_game.main(["--game", "9", "--video", "v.mp4", "--hall", "halls/stade_vfl.yaml", "--out", str(out),
                        "--dry-run", "--games", str(tmp_path / "none.yaml")])
    assert rc == 0 and not out.exists()
    text = capsys.readouterr().out
    assert "stages to run: detect, pan" in text and "--half-frame <auto>" in text
    assert np.all([f"  {n}:" in text for n in ALL])
