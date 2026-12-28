"""Data contracts between the pipeline stages (AP0).

Every stage reads only the outputs of the stages above it and writes one of the formats
below. Per-frame data are .npz files with one row per object (the format eval/detect_cache.py
already writes); events are JSONL, one JSON object per line. The key that joins everything
is the frame index of the source video; times are video seconds (frame / fps).

    stage        file                     kind
    detection    <game>_det_<imgsz>.npz   "detections"
    camera       <game>_pan.npz           "pan"
    tracking     <game>_tracks.npz        "tracks"
    pose         <game>_poses.npz         "poses"
    events       <game>_events.jsonl      events (validate_events)

validate_npz(path, kind) and validate_events(path) raise SchemaError on the first problem.
"""
import json

import numpy as np

N_KEYPOINTS = 17                # COCO order: nose, eyes, ears, shoulders, elbows, wrists, hips, knees, ankles
TEAMS = ("A", "B", "unknown")   # A/B as on the scoresheet; team1/team2 before the mapping is known
TEAMS_RAW = TEAMS + ("team1", "team2", "referee")
SHOTS = ("2P", "3P", "FT")
EVENT_KINDS = ("make", "miss", "shot")


class SchemaError(ValueError):
    pass


# name -> (dtype kind(s), trailing shape); the first axis is always the row axis
NPZ_SPECS = {
    "detections": {
        "frame": ("i", ()), "cls": ("i", ()), "conf": ("f", ()), "xyxy": ("f", (4,)),
    },
    "pan": {
        "H": ("f", (3, 3)), "ok": ("b", ()),
    },
    "tracks": {
        "frame": ("i", ()), "track_id": ("i", ()), "cls": ("i", ()), "conf": ("f", ()),
        "xyxy": ("f", (4,)),
        "court_xy": ("f", (2,)),     # metres (baba_stats/court.py); NaN when the camera model failed
        "team": ("U", ()),           # one of TEAMS_RAW
    },
    "poses": {
        "frame": ("i", ()), "track_id": ("i", ()),
        "kpts": ("f", (N_KEYPOINTS, 3)),    # x, y in image pixels, confidence 0..1
    },
}
# scalar metadata every per-frame file carries
NPZ_META = {"detections": ("fps",), "pan": ("fps",), "tracks": ("fps",), "poses": ("fps",)}


def _check_array(name, a, kinds, trailing, rows):
    if a.dtype.kind not in kinds:
        raise SchemaError(f"{name}: dtype {a.dtype} not of kind {kinds!r}")
    if a.shape[1:] != trailing:
        raise SchemaError(f"{name}: shape {a.shape}, expected (N, {', '.join(map(str, trailing))})")
    if rows is not None and len(a) != rows:
        raise SchemaError(f"{name}: {len(a)} rows, other columns have {rows}")


def validate_arrays(arrays, kind):
    """Check a dict of arrays (as loaded from an .npz) against NPZ_SPECS[kind]."""
    if kind not in NPZ_SPECS:
        raise SchemaError(f"unknown kind {kind!r}")
    for m in NPZ_META[kind]:
        if m not in arrays:
            raise SchemaError(f"missing metadata {m!r}")
        if not float(arrays[m]) > 0:
            raise SchemaError(f"{m} must be > 0")
    rows = None
    for name, (kinds, trailing) in NPZ_SPECS[kind].items():
        if name not in arrays:
            raise SchemaError(f"missing column {name!r}")
        a = np.asarray(arrays[name])
        if a.ndim == 0:
            raise SchemaError(f"{name}: scalar, expected one row per object")
        _check_array(name, a, kinds, trailing, rows)
        rows = len(a)
    if "frame" in arrays and len(arrays["frame"]) and int(np.min(arrays["frame"])) < 0:
        raise SchemaError("frame: negative index")
    if "conf" in arrays and len(arrays["conf"]):
        c = np.asarray(arrays["conf"])
        if c.min() < 0 or c.max() > 1:
            raise SchemaError("conf outside 0..1")
    if "team" in arrays:
        bad = set(np.unique(arrays["team"])) - set(TEAMS_RAW)
        if bad:
            raise SchemaError(f"team: unknown values {sorted(bad)}")
    return rows


def validate_npz(path, kind):
    with np.load(path, allow_pickle=False) as d:
        return validate_arrays({k: d[k] for k in d.files}, kind)


def validate_event(e):
    """Check one event dict; returns it unchanged."""
    for k, t in (("time_s", (int, float)), ("frame", int), ("kind", str)):
        if k not in e:
            raise SchemaError(f"event without {k!r}: {e}")
        if not isinstance(e[k], t) or isinstance(e[k], bool):
            raise SchemaError(f"{k} has type {type(e[k]).__name__}: {e}")
    if e["time_s"] < 0 or e["frame"] < 0:
        raise SchemaError(f"negative time or frame: {e}")
    if e["kind"] not in EVENT_KINDS:
        raise SchemaError(f"kind {e['kind']!r} not in {EVENT_KINDS}")
    if e.get("team", "unknown") not in TEAMS_RAW:
        raise SchemaError(f"team {e['team']!r} not in {TEAMS_RAW}")
    if e.get("shot") is not None and e["shot"] not in SHOTS:
        raise SchemaError(f"shot {e['shot']!r} not in {SHOTS}")
    if e.get("conf") is not None and not 0 <= e["conf"] <= 1:
        raise SchemaError(f"conf outside 0..1: {e}")
    for k in ("player", "shooter_track"):
        if e.get(k) is not None and (not isinstance(e[k], int) or isinstance(e[k], bool)):
            raise SchemaError(f"{k} must be an integer or null: {e}")
    return e


def read_events(path):
    """Read and validate a JSONL event file; events are returned in time order."""
    events = []
    with open(path) as fh:
        for n, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError as err:
                raise SchemaError(f"{path}:{n}: {err}") from None
            events.append(validate_event(e))
    return sorted(events, key=lambda e: e["time_s"])


def validate_events(path):
    return len(read_events(path))


def write_events(path, events):
    with open(path, "w") as fh:
        for e in sorted(events, key=lambda e: e["time_s"]):
            fh.write(json.dumps(validate_event(e), separators=(",", ":")) + "\n")
