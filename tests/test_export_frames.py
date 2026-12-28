import numpy as np
import pytest
import yaml

from baba_stats import export_frames as ef
from baba_stats.export_frames import SplitError, build_lists, select_frames, yolo_lines

NAMES = np.array(["Hoop", "Ball", "Player"])


def data_dir(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    (d / "data.yaml").write_text("train: train.txt\nval: val.txt\ntest: test.txt\nnc: 3\nnames: ['Hoop', 'Ball', 'Player']\n")
    for s in ("train", "val", "test"):
        (d / f"{s}.txt").write_text(f"./{s}/images/a.jpg\n")
    return d


def export_dir(tmp_path, game, split, reviewed=True, n=3):
    d = tmp_path / f"exp{game}"
    (d / "images").mkdir(parents=True)
    (d / "labels").mkdir()
    for k in range(n):
        (d / "images" / f"{game}_{k:06d}.jpg").write_bytes(b"x")
        (d / "labels" / f"{game}_{k:06d}.txt").write_text("1 0.5 0.5 0.1 0.1\n")
    (d / "export.yaml").write_text(yaml.safe_dump(dict(game=game, split=split, reviewed=reviewed)))
    return d


def test_registry_needs_one_valid_split(tmp_path):
    p = tmp_path / "own.yaml"
    p.write_text('games:\n  "1": {split: train}\n  "2": test\n')
    assert ef.load_registry(p) == {"1": "train", "2": "test"}
    p.write_text('games:\n  "1": {split: holdout}\n')
    with pytest.raises(SplitError):
        ef.load_registry(p)
    with pytest.raises(SplitError, match="not in"):
        ef.split_of("3", {"1": "train"})


def test_lists_keep_each_game_in_its_split(tmp_path):
    d = data_dir(tmp_path)
    before = {s: (d / f"{s}.txt").read_text() for s in ("train", "val", "test")}
    a, b = export_dir(tmp_path, "1", "train"), export_dir(tmp_path, "2", "test")
    out = build_lists([a, b], {"1": "train", "2": "test"}, d, log=lambda s: None)
    assert len(out["train"]) == 3 and len(out["test"]) == 3 and out["val"] == []
    assert all("/exp1/" in p for p in out["train"]) and all("/exp2/" in p for p in out["test"])
    assert {s: (d / f"{s}.txt").read_text() for s in ("train", "val", "test")} == before   # untouched
    own = yaml.safe_load(open(d / "data_own.yaml"))
    assert own["train"] == ["train.txt", "own_train.txt"] and own["val"] == ["val.txt"]
    assert own["test"] == "own_test.txt" and own["names"] == ["Hoop", "Ball", "Player"]


def test_lists_refuse_a_game_whose_split_changed(tmp_path):
    d = data_dir(tmp_path)
    a = export_dir(tmp_path, "1", "train")
    with pytest.raises(SplitError, match="registry"):
        build_lists([a], {"1": "test"}, d, log=lambda s: None)       # test game exported as train
    with pytest.raises(SplitError, match="not in"):
        build_lists([a], {}, d, log=lambda s: None)


def test_lists_skip_unreviewed(tmp_path):
    d = data_dir(tmp_path)
    a = export_dir(tmp_path, "1", "train", reviewed=False)
    assert build_lists([a], {"1": "train"}, d, log=lambda s: None)["train"] == []
    assert yaml.safe_load(open(d / "data_own.yaml"))["train"] == ["train.txt"]


def test_export_refuses_unregistered_game(tmp_path):
    with pytest.raises(SplitError):
        ef.export("77", "v.mp4", tmp_path, tmp_path / "out", {"1": "train"})
    assert not (tmp_path / "out").exists()


def test_select_frames_caps_and_gap():
    fps, n = 25.0, 25 * 600
    frame = np.arange(0, n, 50)
    det = dict(frame=frame, cls=np.ones(len(frame), np.int8), conf=np.where(frame % 100 == 0, 0.2, 0.9),
               xyxy=np.zeros((len(frame), 4)), names=NAMES)
    caps = {"event": 8, "unsure": 5, "random": 4}
    ch = select_frames([100.0, 100.1, 300.0], det, fps, n, caps)
    reasons = list(ch.values())
    assert reasons.count("event") <= 8 and reasons.count("unsure") == 5 and reasons.count("random") == 4
    f = np.array(sorted(ch))
    assert np.diff(f).min() >= 5                    # 0.2 s at 25 fps
    ev = [k for k, r in ch.items() if r == "event"]
    assert all(abs(k / fps - 100) < 1.5 or abs(k / fps - 300) < 1.5 for k in ev)
    un = [k for k, r in ch.items() if r == "unsure"]
    assert all(k % 100 == 0 for k in un)            # only frames whose best ball is unsure


def test_yolo_lines_threshold_and_class_names():
    rows = [(1, 0.5, (100, 100, 120, 120)), (1, 0.2, (0, 0, 10, 10)), (2, 0.9, (-10, 0, 90, 200))]
    lines = yolo_lines(rows, list(NAMES), {"Hoop": 0, "Ball": 1, "Player": 2}, 1000, 500)
    assert len(lines) == 2
    c, cx, cy, w, h = lines[0].split()
    assert c == "1" and float(cx) == pytest.approx(0.11) and float(w) == pytest.approx(0.02)
    assert lines[1].split()[0] == "2" and float(lines[1].split()[1]) == pytest.approx(0.045)   # clipped at x 0
