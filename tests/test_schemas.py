import json

import numpy as np
import pytest

from baba_stats.schemas import SchemaError, read_events, validate_arrays, validate_npz, write_events


def detections(n=3):
    return {"frame": np.arange(n, dtype=np.int32), "cls": np.zeros(n, np.int8),
            "conf": np.full(n, 0.5, np.float32), "xyxy": np.zeros((n, 4), np.float32), "fps": 25.0}


def test_detections_ok(tmp_path):
    p = tmp_path / "d.npz"
    np.savez(p, **detections())
    assert validate_npz(p, "detections") == 3


def test_existing_cache_layout_is_valid():
    # eval/detect_cache.py also stores colour, frames and names; extra keys are allowed
    d = detections()
    d.update(colour=np.zeros((3, 3), np.uint8), frames=100, names=np.array(["Hoop", "Ball", "Player"]))
    assert validate_arrays(d, "detections") == 3


@pytest.mark.parametrize("change, msg", [
    (lambda d: d.pop("conf"), "missing column"),
    (lambda d: d.update(xyxy=np.zeros((3, 5), np.float32)), "shape"),
    (lambda d: d.update(frame=np.arange(2)), "rows"),
    (lambda d: d.update(conf=np.full(3, 1.5, np.float32)), "conf"),
    (lambda d: d.update(fps=0.0), "fps"),
])
def test_detections_errors(change, msg):
    d = detections()
    change(d)
    with pytest.raises(SchemaError, match=msg):
        validate_arrays(d, "detections")


def test_tracks_and_poses():
    n = 2
    tracks = {"frame": np.zeros(n, np.int32), "track_id": np.arange(n), "cls": np.full(n, 2),
              "conf": np.ones(n, np.float32), "xyxy": np.zeros((n, 4), np.float32),
              "court_xy": np.full((n, 2), np.nan, np.float32), "team": np.array(["team1", "referee"]), "fps": 25.0}
    assert validate_arrays(tracks, "tracks") == n
    tracks["team"] = np.array(["team1", "coach"])
    with pytest.raises(SchemaError, match="team"):
        validate_arrays(tracks, "tracks")
    poses = {"frame": np.zeros(n, np.int32), "track_id": np.arange(n),
             "kpts": np.zeros((n, 17, 3), np.float32), "fps": 59.94}
    assert validate_arrays(poses, "poses") == n


def test_events_roundtrip(tmp_path):
    p = tmp_path / "e.jsonl"
    events = [{"time_s": 12.5, "frame": 312, "kind": "make", "team": "A", "shot": "3P", "player": 7, "conf": 0.9},
              {"time_s": 3.0, "frame": 75, "kind": "miss", "hoop": "left"}]
    write_events(p, events)
    back = read_events(p)
    assert [e["frame"] for e in back] == [75, 312]


@pytest.mark.parametrize("event, msg", [
    ({"frame": 1, "kind": "make"}, "time_s"),
    ({"time_s": 1.0, "frame": 1.5, "kind": "make"}, "frame"),
    ({"time_s": 1.0, "frame": 1, "kind": "dunk"}, "kind"),
    ({"time_s": 1.0, "frame": 1, "kind": "make", "shot": "4P"}, "shot"),
    ({"time_s": 1.0, "frame": 1, "kind": "make", "player": "7"}, "player"),
])
def test_event_errors(tmp_path, event, msg):
    p = tmp_path / "e.jsonl"
    p.write_text(json.dumps(event) + "\n")
    with pytest.raises(SchemaError, match=msg):
        read_events(p)
