import numpy as np
import pytest
import yaml

from baba_stats.calibrate import ref_width
from baba_stats.events import (AUTO_COVER, ZONE_GAP, AttemptDetector, Hoop, MakeDetector, StaticMap, ball_track, is_make, run,
                               trajectory)
from baba_stats.schemas import read_events, write_events

RIM = (500.0, 300.0)
RIM_W = 30.0


def test_make_detector_above_then_below():
    d = MakeDetector()
    assert d.update(0.0, [(0.1, -1.0, 0.6)]) is None
    assert d.update(0.5, [(0.0, 1.0, 0.4)]) == (0.5, (0.0, 1.0))
    # one drop is one candidate
    d.update(0.6, [(0.0, -1.0, 0.6)])
    assert d.update(0.8, [(0.0, 1.0, 0.6)]) is None


def test_make_detector_too_slow_or_beside():
    d = MakeDetector()
    d.update(0.0, [(0.0, -1.0, 0.6)])
    assert d.update(2.0, [(0.0, 1.0, 0.6)]) is None
    d.update(3.0, [(2.0, -1.0, 0.6)])
    assert d.update(3.2, [(2.0, 1.0, 0.6)]) is None


def _path(fps, xs, ys, t0=0.0):
    """Ball path through the points (dx, dy) at the given times (seconds), sampled at fps."""
    ts = np.arange(xs[0][0], xs[-1][0], 1 / fps)
    return [(t0 + t, np.interp(t, *zip(*xs)), np.interp(t, *zip(*ys))) for t in ts]


def _features(fps, xs, ys, t_anchor):
    hist = _path(fps, xs, ys)
    anchor = min(hist, key=lambda p: abs(p[0] - t_anchor))
    return trajectory(ball_track(hist, anchor), anchor[0])


@pytest.mark.parametrize("fps", [25.0, 59.94])
def test_trajectory_make_and_misses(fps):
    down = [(0.0, -2.0), (0.5, 0.0), (0.8, 2.0)]
    # through the rim on its axis
    assert is_make(_features(fps, [(0.0, 0.1), (0.8, 0.0)], down, 0.6))
    # crossing the rim plane beside the rim
    assert not is_make(_features(fps, [(0.0, 0.8), (0.8, 0.8)], down, 0.6))
    # through the rim, then out to the side right below the net (rim-out)
    assert not is_make(_features(fps, [(0.0, 0.2), (0.45, 0.2), (0.8, 1.5)], down, 0.6))
    # down into the rim and back up above it (in and out)
    up = [(0.0, -2.0), (0.4, 0.1), (0.8, -1.5)]
    assert not is_make(_features(fps, [(0.0, 0.0), (0.8, 0.0)], up, 0.42))
    # never above the rim
    assert _features(fps, [(0.0, 0.0), (0.8, 0.0)], [(0.0, 0.2), (0.8, 2.0)], 0.4) is None


def test_ball_track_skips_a_far_detection():
    hist = _path(30.0, [(0.0, 0.0), (0.8, 0.0)], [(0.0, -2.0), (0.8, 2.0)])
    hist += [(t, 1.5, -0.5) for t, _, _ in hist]      # a ball-like sign beside the rim
    tr = ball_track(hist, hist[18])
    assert np.all(tr[:, 1] == 0.0) and len(tr) == 24


def test_rejected_candidate_does_not_hide_the_next_make():
    fps = 30.0
    h = Hoop(fps, "left")
    h.see((0.0, 0.0), 1.0, 0.0)
    # a ball that drops just beside the rim and out to the side, then a make 1.5 s later
    miss = _path(fps, [(0.0, 0.3), (0.45, 0.3), (0.8, 1.2)], [(0.0, -2.0), (0.5, 0.0), (0.8, 2.0)])
    make = _path(fps, [(0.0, 0.0), (0.8, 0.0)], [(0.0, -2.0), (0.5, 0.0), (0.8, 2.0)], t0=1.5)
    path = {round(t * fps): (x, y) for t, x, y in miss + make}
    done = []
    for f in range(int(4 * fps)):
        p = path.get(f)
        done += h.update(f / fps, f, [(p[0], p[1], 0.5)]) if p else h.decide(f / fps)
    cands = [c for c in done if c.get("kind") != "attempt"]
    assert [c["make"] for c in cands] == [False, True]
    assert 1.5 < cands[1]["t"] < 2.3
    # two attempts at the rim: the rim-out is a miss, the second one the make
    assert [c["miss"] for c in done if c.get("kind") == "attempt"] == [True, False]


def test_static_map_counts_one_hit_per_frame():
    a, b = StaticMap(10.0), StaticMap(10.0)
    for f in range(8):
        a.add((0.0, 0.0), f)
        b.add((0.0, 0.0), f)
        b.add((0.05, 0.05), f)          # the same ball seen in the hoop crop
    assert not a.is_static((0.0, 0.0), 8) and not b.is_static((0.0, 0.0), 8)


def test_ref_width_divides_by_the_local_scale():
    # image -> reference homography that halves sizes: a 40 px rim is 20 reference pixels wide
    Hs = np.diag([0.5, 0.5, 1.0])[None]
    assert np.allclose(ref_width(Hs, np.array([0]), np.array([[100.0, 100.0, 140.0, 136.0]])), 20.0)


def test_static_map_is_fps_independent():
    # a ball at the same place for 1.5 s is static at 25 and at 60 fps, after 0.5 s it is not
    for fps in (25, 59.94):
        m = StaticMap(fps)
        n = int(1.5 * fps)
        for f in range(n):
            m.add((1.0, 2.0), f)
            if f == int(0.5 * fps):
                assert not m.is_static((1.0, 2.0), f)
        assert m.is_static((1.0, 2.0), n)


def test_attempt_detector_needs_the_ball_from_above():
    def feed(path, fps=30.0):
        d, out = AttemptDetector(), []
        for f in range(int(3 * fps)):
            p = path(f / fps)
            ep = d.update(f / fps, f, [(*p, 0.5)] if p else [])
            out += [ep] if ep else []
        return out + ([d.flush()] if d.flush() else [])
    # onto the rim from above, off to the side and away
    off = feed(lambda t: (0.3 + 2 * max(t - 0.5, 0), -1.5 + 2 * min(t, 0.5)) if t < 1.0 else None)
    assert len(off) == 1 and off[0]["t"] < 0.1 and off[0]["above"] > 0
    # a pass under the rim: in the zone's box, but never above the rim plane
    assert feed(lambda t: (-1.0 + 2 * t, -0.2) if t < 1.0 else None) == []
    # one stray frame is no attempt
    assert feed(lambda t: (0.0, -1.0) if t < 0.03 else None) == []
    # a ball that bounces high and comes back within ZONE_GAP is one attempt
    two = feed(lambda t: (0.2, -1.0) if t < 0.3 or ZONE_GAP * 0.8 < t < ZONE_GAP * 0.8 + 0.3 else None)
    assert len(two) == 1


def _write_inputs(tmp_path, fps, scale, bounce=False, hoop_every=1):
    """A ball dropping through the rim once (bounce: onto the rim and off to the side instead);
    scale = image pixels per reference pixel; the hoop box in every hoop_every-th frame only."""
    n = int(6 * fps)
    H = np.tile(np.diag([1 / scale, 1 / scale, 1.0]).astype(np.float32), (n, 1, 1))
    np.savez(tmp_path / "pan.npz", H=H, ok=np.ones(n, bool), fps=fps)
    yaml.safe_dump({"hoops": [{"name": "left", "side": -1, "ref": list(RIM), "rim_width": RIM_W}]},
                   open(tmp_path / "hall.yaml", "w"))
    frames, cls, boxes = [], [], []
    hx, hy, hr = RIM[0] * scale, RIM[1] * scale, RIM_W * scale / 2
    t0 = 2.0
    for f in range(n):
        t = f / fps
        if f % hoop_every == 0:             # the hoop box
            frames.append(f)
            cls.append(0)
            boxes.append([hx - hr, hy - hr, hx + hr, hy + hr])
        if t0 <= t <= t0 + 0.6:             # from 2 rim widths above to 2 below
            y = RIM[1] + RIM_W * (-2 + 4 * (t - t0) / 0.6)
            x = RIM[0]
            if bounce:                      # down to the rim, then up and out to the side
                u = (t - t0) / 0.6
                y = RIM[1] + RIM_W * (-2 + 3 * min(u, 0.5) - 2 * max(u - 0.5, 0))
                x = RIM[0] + RIM_W * (0.3 + 3 * max(u - 0.5, 0))
            cx, cy, r = x * scale, y * scale, 5 * scale
            frames.append(f)
            cls.append(1)
            boxes.append([cx - r, cy - r, cx + r, cy + r])
    k = len(frames)
    np.savez(tmp_path / "c_960.npz", frame=np.array(frames, np.int32), cls=np.array(cls, np.int8),
             conf=np.full(k, 0.5, np.float32), xyxy=np.array(boxes, np.float32), fps=fps, frames=n)
    np.savez(tmp_path / "hp.npz", frame=np.zeros(0, np.int32), cls=np.zeros(0, np.int8),
             conf=np.zeros(0, np.float32), xyxy=np.zeros((0, 4), np.float32))
    return [str(tmp_path / x) for x in ("c", "hp.npz", "pan.npz", "hall.yaml")]


@pytest.mark.parametrize("mode", ["det", "pan", "both", "snap", "auto"])
def test_run_finds_one_make_at_any_resolution_and_fps(tmp_path, mode):
    for fps, scale in ((25.0, 1.0), (59.94, 1.5)):
        args = _write_inputs(tmp_path, fps, scale)
        ev = run(*(args[:2] if mode == "det" else args), mode=mode)
        assert len(ev) == 1
        e = ev[0]
        assert e["kind"] == "make" and e.get("hoop") == (None if mode == "det" else "left")
        assert 2.0 < e["time_s"] < 2.7
        assert abs(e["frame"] / fps - e["time_s"]) < 0.01
        write_events(tmp_path / "ev.jsonl", ev)
        assert read_events(tmp_path / "ev.jsonl")[0]["conf"] == 0.5


def test_run_reports_a_miss(tmp_path):
    for fps, scale in ((25.0, 1.0), (59.94, 1.5)):
        ev = run(*_write_inputs(tmp_path, fps, scale, bounce=True))
        assert [e["kind"] for e in ev] == ["miss"]
        e = ev[0]
        assert e["hoop"] == "left" and 2.0 < e["time_s"] < 2.4 and e["zone_s"] > 0
        write_events(tmp_path / "ev.jsonl", ev)
        assert read_events(tmp_path / "ev.jsonl")[0]["kind"] == "miss"


def test_auto_uses_the_projection_when_the_hoop_is_rarely_detected(tmp_path):
    """Hoop box in every 20th frame only: "both" loses the hoop between the boxes, "snap"
    (and so "auto", which picks it) keeps the projected hoop and finds the make."""
    fps = 25.0
    args = _write_inputs(tmp_path, fps, 1.0, hoop_every=20)
    assert run(*args, mode="both") == []
    stats = {}
    ev = run(*args, mode="auto", stats=stats)
    assert stats["left"]["mode"] == "snap" and stats["left"]["seen"] < AUTO_COVER
    assert [e["kind"] for e in ev] == ["make"] and ev[0]["hoop"] == "left"
    full = {}
    run(*_write_inputs(tmp_path, fps, 1.0), mode="auto", stats=full)
    assert full["left"]["mode"] == "both" and full["left"]["seen"] == 1.0
