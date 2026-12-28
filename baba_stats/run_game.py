"""Run every pipeline stage for one game, in order and resumable (docs/adding_a_game.md).

Stages (outputs in OUT, all named <game>_*; the formats of docs/pipeline_contracts.md):

    stage        output                     module, parameters as used for game 1086
    detect       _det_960.npz               eval/detect_cache.py --imgsz 960 (GPU, batch 1)
    pan          _pan.npz                   camera.py --ref auto, camera_mask of the hall file
    hall         _hall.yaml, _hall_check.jpg calibrate.py (game hoops, camera) + camera_mask
    hoop         _hoopdet_pan.npz           hoop_pass.py --pan --hall (GPU; crops at the projected game hoops)
    events       _events_raw.jsonl          events.py --hoop-pass --pan --hall --mode auto
    tracks       _tracks_raw.npz, _teams.jpg tracking.py --colours _colours.npz
    team         _events_team.jsonl         event_team.py --half-frame (halftime, see below)
    pose         _poses_raw.npz             pose.py run (GPU)
    pose_assign  _poses.npz                 pose.py assign (track ids from _tracks_raw)
    refine       _events_refine.jsonl       shots.py --refine --save-camera _hall.yaml
    reproject    _tracks.npz                tracking.py --reproject (court_xy with the refined camera)
    shots        _events_full.jsonl         shots.py --poses (shot type, shooter)
    crops        _crops.npz                 numbers.py extract
    numprobs     _numprobs.npz              numbers.py predict (weights/numbers_1086_1054.pt)
    players      _events.jsonl              numbers.py makes --roster --team-map: the final events

A stage runs when one of its outputs is missing or a stage it reads from ran in this call;
--from STAGE forces a stage (and so everything that reads from it). Every module writes its
output atomically, so an existing file is a finished one. Each stage logs to
<game>_<stage>.log; run times go to <game>_run.json. GPU stages are retried after a CUDA
out-of-memory error (the GPU is shared).

Game settings come from eval/games.yaml when the game is registered there (CLI options win):
- team_map (team1/team2 -> sheet A/B): needed by the players stage. Without it the run stops
  before that stage; set it from _teams.jpg (team1 is the brightest jersey colour).
- gt: the timed scoresheet; its numbers per team restrict the jersey numbers (roster).
- half_s: video second of the second half's start. Default: the middle between the last Q2
  and the first Q3 board change of the timed sheet (gt).
- break_s: [from, to] video seconds of the halftime break; events there (the teams' warm-up)
  are dropped by the team stage and so never count for the score. Default: the last Q2 and
  the first Q3 board change of the timed sheet, each BREAK_MARGIN_S further inside.
- game_hoops: [[u, v], [u, v]] the game hoops in reference pixels, marked by hand when
  calibrate.py picked wall hoops (see _hall_check.jpg); calibrate then takes the nearest
  hoop candidates.
- floor_points: [court x, court y, reference u, v] marked by hand in this game's pan
  reference (optional, shots.py --refine); written into _hall.yaml by the refine stage.
  game_hoops and floor_points are for the first camera setup (camera.py: a camera moved
  during the video gets a new setup; calibrate.py fits every setup on its own frames).

The hoop pass and the events take the game hoops from the camera model (pan + hall), not from
hoop detections: in a hall where the detector hardly sees the game hoops (game 1080: 4 % of the
hoop boxes are on them) a --det hoop pass crops the wall hoops and events --mode both hardly sees a
hoop. So the hoop stage waits for the pan and hall stages (run detect and pan in parallel).

Video format (fps, size, frame count) is read from the file by every module; nothing here
assumes 25 or 60 fps. The hall file (halls/*.yaml) gives only hall-level settings
(camera_mask); its hoop positions belong to the reference view of the game it was made from,
so every game gets its own _hall.yaml from calibrate.py.

Usage: python -m baba_stats.run_game --game 1080 --video VIDEO --hall halls/stade_vfl.yaml
                                     [--out DIR] [--from STAGE] [--to STAGE] [--only STAGE ...] [--dry-run]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[1]
GAMES_FILE = ROOT / "eval/games.yaml"
# games are ~1 GB each: external disk, which mounts as .../Volume or .../Volume1 (BABA_CACHE overrides)
CACHE_ROOT = Path(os.environ.get("BABA_CACHE", "/media/stadtstreicher/Volume/baba_cache"))
DET_SIZE = 960
EVENTS_MODE = "auto"        # events.py: detected game hoops where the detector sees them, else the projection
WEIGHTS = {"det": "HBP_active.pt", "pose": "yolo26n-pose.pt", "numbers": "numbers_1086_1054.pt"}
OOM = re.compile(r"CUDA out of memory|OutOfMemoryError|CUBLAS_STATUS_ALLOC_FAILED")
OOM_RETRIES = 3
OOM_WAIT_S = 120
BREAK_MARGIN_S = 30.0       # board changes lag the basket by up to ~20 s; keep the first Q3 basket


class ManualStep(Exception):
    """A stage needs input from a person; the message says what."""


@dataclass
class Stage:
    name: str
    outputs: list               # file suffixes after "<game>_"
    deps: list = field(default_factory=list)
    gpu: bool = False


STAGES = [
    Stage("detect", [f"det_{DET_SIZE}.npz"], [], gpu=True),
    Stage("pan", ["pan.npz"]),
    Stage("hall", ["hall.yaml"], ["detect", "pan"]),
    Stage("hoop", ["hoopdet_pan.npz"], ["pan", "hall"], gpu=True),
    Stage("events", ["events_raw.jsonl"], ["detect", "hoop", "pan", "hall"]),
    Stage("tracks", ["tracks_raw.npz"], ["detect", "pan", "hall"]),
    Stage("team", ["events_team.jsonl"], ["tracks", "events"]),
    Stage("pose", ["poses_raw.npz"], ["detect", "events", "pan", "hall"], gpu=True),
    Stage("pose_assign", ["poses.npz"], ["pose", "tracks"]),
    Stage("refine", ["events_refine.jsonl"], ["team", "detect", "tracks", "pan", "hall", "pose_assign"]),
    Stage("reproject", ["tracks.npz"], ["tracks", "pan", "refine"]),
    Stage("shots", ["events_full.jsonl"], ["team", "detect", "reproject", "pan", "refine", "pose_assign"]),
    Stage("crops", ["crops.npz"], ["pose_assign", "reproject"]),
    Stage("numprobs", ["numprobs.npz"], ["crops"], gpu=True),
    Stage("players", ["events.jsonl"], ["shots", "crops", "numprobs", "detect", "reproject", "pan", "pose_assign"],
          gpu=True),
]
NAMES = [s.name for s in STAGES]


def plan(stages, exists, force=(), stop=None):
    """Stages to run, in order: outputs missing, forced, or reading from a stage that runs.
    exists(suffix) tells whether an output is there; stop: last stage to consider."""
    run, force = [], set(force)
    for s in stages:
        if s.name in force or any(d in run for d in s.deps) or not all(exists(o) for o in s.outputs):
            run.append(s.name)
        if s.name == stop:
            break
    return run


def board_gap(rows):
    """(last board change of Q2, first of Q3) in video seconds from a timed scoresheet (rows as
    dicts); None if either is missing."""
    def times(q):
        return [float(r["board_s"]) for r in rows if r.get("board_s") and int(r["quarter"]) == q]
    q2, q3 = times(2), times(3)
    if not q2 or not q3:
        return None
    return max(q2), min(q3)


def half_from_sheet(rows):
    """Video second of the second half's start from a timed scoresheet: the middle between the
    last board change of Q2 and the first of Q3. None if either is missing.
    Halftime is game structure the operator knows; the shot events cannot give it (teams warm
    up at halftime: game 1080 has makes and misses all through it)."""
    gap = board_gap(rows)
    return None if gap is None else sum(gap) / 2


def break_from_sheet(rows, margin=BREAK_MARGIN_S):
    """Halftime break (from, to) in video seconds: the Q2/Q3 board gap shrunk by margin at both
    ends (the first Q3 basket happens before its board change). None without a gap."""
    gap = board_gap(rows)
    if gap is None or gap[1] - gap[0] <= 2 * margin:
        return None
    return gap[0] + margin, gap[1] - margin


def video_info(path):
    import cv2
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise SystemExit(f"cannot open video {path}")
    info = {"fps": cap.get(cv2.CAP_PROP_FPS), "frames": int(cap.get(cv2.CAP_PROP_FRAME_COUNT)),
            "width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))}
    cap.release()
    return info


def game_config(game, games_file=GAMES_FILE):
    if not Path(games_file).exists():
        return {}
    return (yaml.safe_load(open(games_file)) or {}).get("games", {}).get(str(game), {}) or {}


def set_key(path, key, value, comment=None):
    """Write `key: value` (flow style) into a YAML file as a text edit, replacing an earlier
    top-level entry of that key; other lines and comments stay. Atomic."""
    lines = open(path).read().splitlines()
    out, skip = [], False
    for ln in lines:
        if ln.startswith(f"{key}:"):
            skip = True
            continue
        if comment and ln == f"# {comment}":   # written with the old entry
            continue
        if skip and ln.startswith(" "):     # block-style continuation of the old entry
            continue
        skip = False
        out.append(ln)
    while out and not out[-1].strip():
        out.pop()
    if comment:
        out.append(f"# {comment}")
    out.append(f"{key}: " + yaml.safe_dump(value, default_flow_style=True).strip())
    tmp = f"{path}.tmp"
    with open(tmp, "w") as fh:
        fh.write("\n".join(out) + "\n")
    os.replace(tmp, path)


def hall_check(video, pan_file, hall_file, out_jpg):
    """One frame per game hoop and camera setup with all hall hoops of that setup drawn (game
    hoops green, wall hoops red), so a person can check that calibrate.py picked the game hoops."""
    import cv2
    from baba_stats.calibrate import hall_setups, pan_setup
    from baba_stats.camera import to_image
    pan, hall = np.load(pan_file), yaml.safe_load(open(hall_file))
    Hs, ok, (w, h) = pan["H"].astype(np.float64), pan["ok"], (int(v) for v in pan["size"])
    setup = pan_setup(pan)
    cap, tiles = cv2.VideoCapture(str(video)), []
    for s, hs in enumerate(hall_setups(hall)):
        pts = [(hp["name"], hp["ref"], (0, 200, 0)) for hp in hs["hoops"]]
        pts += [(f"wall{k}", p, (0, 0, 230)) for k, p in enumerate(hs.get("wall_hoops", []))]
        for hp in hs["hoops"]:
            idx = np.flatnonzero(ok & (setup == s))[::25]
            xy = np.array([to_image(Hs[f], [hp["ref"]])[0] for f in idx])
            d = np.hypot(xy[:, 0] - w / 2, xy[:, 1] - h / 2)      # the frame that shows the hoop most centrally
            f = int(idx[np.argmin(d)])
            cap.set(cv2.CAP_PROP_POS_FRAMES, f)
            good, img = cap.read()
            if not good:
                continue
            for name, ref, col in pts:
                x, y = to_image(Hs[f], [ref])[0]
                if -50 < x < w + 50 and -50 < y < h + 50:
                    cv2.circle(img, (int(x), int(y)), 18, col, 3)
                    cv2.putText(img, name, (int(x) + 20, int(y) - 20), cv2.FONT_HERSHEY_SIMPLEX, 0.9, col, 2)
            label = f"frame {f}" + (f", camera setup {s}" if setup.max() > 0 else "")
            cv2.putText(img, label, (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
            tiles.append(cv2.resize(img, (960, int(960 * h / w))))
    if tiles:
        cv2.imwrite(str(out_jpg), np.vstack(tiles))


def team_sheet(video, tracks_file, out_jpg, per_team=12):
    """Torso-up crops of the longest tracks of team1, team2 and the referees, one row each, to
    set team_map by eye (jersey colour and numbers against the sheet)."""
    import cv2
    t = np.load(tracks_file)
    frame, tid, team, xyxy = t["frame"], t["track_id"], t["team"], t["xyxy"]
    cap, rows = cv2.VideoCapture(str(video)), []
    for label in ("team1", "team2", "referee"):
        ids, counts = np.unique(tid[team == label], return_counts=True)
        tiles = []
        for k in ids[np.argsort(-counts)][:per_team]:
            r = np.flatnonzero(tid == k)
            r = r[np.argmax(xyxy[r, 3] - xyxy[r, 1])]           # the largest box of the track
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(frame[r]))
            good, img = cap.read()
            if not good:
                continue
            x1, y1, x2, y2 = (int(v) for v in xyxy[r])
            c = img[max(0, y1):max(y1 + 1, y2), max(0, x1):max(x1 + 1, x2)]
            tiles.append(cv2.resize(c, (80, 160)))
        while len(tiles) < per_team:
            tiles.append(np.zeros((160, 80, 3), np.uint8))
        row = np.hstack(tiles)
        cv2.putText(row, label, (4, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
        rows.append(row)
    cv2.imwrite(str(out_jpg), np.vstack(rows))


class Game:
    """Paths and settings of one game; commands(stage) gives what a stage runs."""

    def __init__(self, game, video, hall, out, cfg=None, weights=ROOT / "weights", python=sys.executable,
                 half_s=None, team_map=None, roster=None):
        self.game, self.video, self.hall_template = str(game), str(video), str(hall)
        self.out, self.cfg, self.python, self.weights = Path(out), cfg or {}, python, Path(weights)
        self.half_s = half_s if half_s is not None else self.cfg.get("half_s")
        self.break_s = self.cfg.get("break_s")
        self.team_map = team_map or self.cfg.get("team_map")
        gt = roster or self.cfg.get("gt")
        self.roster = str(ROOT / gt) if gt and not os.path.isabs(gt) else gt

    def p(self, suffix):
        return str(self.out / f"{self.game}_{suffix}")

    def exists(self, suffix):
        return os.path.exists(self.p(suffix))

    def m(self, module, *args):
        return [self.python, "-m", f"baba_stats.{module}", *map(str, args)]

    def w(self, key):
        return str(self.weights / WEIGHTS[key])

    def commands(self, name, dry=False):
        p, v = self.p, self.video
        det, pan, hall = p(f"det_{DET_SIZE}.npz"), p("pan.npz"), p("hall.yaml")
        if name == "detect":
            return [[self.python, str(ROOT / "eval/detect_cache.py"), v, p("det"), "--imgsz", str(DET_SIZE),
                     "--weights", self.w("det")]]
        if name == "pan":
            return [self.m("camera", v, pan, "--hall", self.hall_template, "--ref", "auto")]
        if name == "hall":
            given = [str(v) for q in self.cfg.get("game_hoops", []) for v in q]
            return [self.m("calibrate", p("det"), pan, hall, "--imgsz", DET_SIZE,
                           *(["--game-hoops", *given] if given else [])), self.finish_hall]
        if name == "hoop":
            return [self.m("hoop_pass", v, p("hoopdet_pan.npz"), "--pan", pan, "--hall", hall, "--weights", self.w("det"))]
        if name == "events":
            return [self.m("events", p("det"), p("events_raw.jsonl"), "--hoop-pass", p("hoopdet_pan.npz"),
                           "--pan", pan, "--hall", hall, "--mode", EVENTS_MODE)]
        if name == "tracks":
            return [self.m("tracking", p("det"), pan, hall, v, p("tracks_raw.npz"), "--colours", p("colours.npz")),
                    self.team_sheet]
        if name == "team":
            return [self.m("event_team", p("tracks_raw.npz"), p("events_raw.jsonl"), p("events_team.jsonl"),
                           *(["--half-frame", "<auto>"] if dry else self.halftime()))]
        if name == "pose":
            return [self.m("pose", "run", v, p("poses_raw.npz"), "--det", det, "--events", p("events_raw.jsonl"),
                           "--pan", pan, "--hall", hall, "--weights", self.w("pose"))]
        if name == "pose_assign":
            return [self.m("pose", "assign", p("poses_raw.npz"), p("tracks_raw.npz"), p("poses.npz"))]
        if name == "refine":
            return [self.floor_points,
                    self.m("shots", p("events_team.jsonl"), det, p("tracks_raw.npz"), pan, hall,
                           p("events_refine.jsonl"), "--poses", p("poses.npz"), "--refine", "--save-camera", hall)]
        if name == "reproject":
            return [self.m("tracking", "--reproject", p("tracks_raw.npz"), pan, hall, p("tracks.npz"))]
        if name == "shots":
            return [self.m("shots", p("events_team.jsonl"), det, p("tracks.npz"), pan, hall, p("events_full.jsonl"),
                           "--poses", p("poses.npz"))]
        if name == "crops":
            return [self.m("numbers", "extract", v, p("poses.npz"), p("tracks.npz"), p("crops.npz"))]
        if name == "numprobs":
            return [self.m("numbers", "predict", p("crops.npz"), self.w("numbers"), p("numprobs.npz"))]
        if name == "players":
            if not self.team_map or not self.roster:
                if dry:
                    return [["<needs team_map and gt in eval/games.yaml>"]]
                raise ManualStep(
                    f"game {self.game}: the players stage needs the team_map (and gt, the roster) in eval/games.yaml. "
                    f"Look at {p('teams.jpg')} (rows team1, team2, referee; team1 is the brightest jersey colour) and "
                    "set e.g. team_map: {team1: A, team2: B} (A = home team, left on the sheet), then run again.")
            tm = ",".join(f"{k}={val}" for k, val in self.team_map.items())
            return [self.m("numbers", "makes", p("events_full.jsonl"), p("crops.npz"), p("numprobs.npz"),
                           self.w("numbers"), v, p("events.jsonl"), "--det", det, "--tracks", p("tracks.npz"),
                           "--pan", pan, "--poses", p("poses.npz"), "--roster", self.roster, "--team-map", tm)]
        raise KeyError(name)

    def halftime(self):
        """event_team options: --half-frame (half_s from the CLI or eval/games.yaml, else from the
        timed sheet, gt) and --break-frames (break_s, else from the sheet; none without either)."""
        import csv
        with np.load(self.p(f"det_{DET_SIZE}.npz")) as d:
            fps = float(d["fps"])
        rows = list(csv.DictReader(open(self.roster))) if self.roster else []
        half_s, how = self.half_s, "half_s"
        if half_s is None and rows:
            half_s, how = half_from_sheet(rows), "Q2/Q3 board changes of the sheet"
        if half_s is None:
            raise ManualStep(f"game {self.game}: halftime unknown; set half_s (video second of the second half's "
                             "start) in eval/games.yaml or give a timed sheet (gt)")
        f = int(round(float(half_s) * fps))
        print(f"second half from frame {f} ({half_s:.0f} s, {how})", flush=True)
        brk, how = self.break_s, "break_s"
        if brk is None and rows:
            brk, how = break_from_sheet(rows), "Q2/Q3 board changes of the sheet"
        if brk is None:
            print("halftime break unknown: warm-up events are kept (set break_s)", flush=True)
            return ["--half-frame", f]
        a, b = (int(round(float(t) * fps)) for t in brk)
        print(f"halftime break frames {a}-{b} ({brk[0]:.0f}-{brk[1]:.0f} s, {how}): its events are dropped", flush=True)
        return ["--half-frame", f, "--break-frames", a, b]

    def finish_hall(self):
        """camera_mask of the hall file into the game's hall, then the check image."""
        tpl = yaml.safe_load(open(self.hall_template)) or {}
        hall = self.p("hall.yaml")
        if "camera_mask" in tpl:
            set_key(hall, "camera_mask", tpl["camera_mask"], f"camera_mask from {os.path.basename(self.hall_template)}")
        hall_check(self.video, self.p("pan.npz"), hall, self.p("hall_check.jpg"))
        from baba_stats.calibrate import hall_setups
        refs = [[h["ref"] for h in hs["hoops"]] for hs in hall_setups(yaml.safe_load(open(hall)))]
        print(f"{hall}: game hoops {refs[0] if len(refs) == 1 else refs}; check {self.p('hall_check.jpg')}", flush=True)

    def team_sheet(self):
        team_sheet(self.video, self.p("tracks_raw.npz"), self.p("teams.jpg"))
        print(f"team colours: {self.p('teams.jpg')}", flush=True)

    def floor_points(self):
        pts = self.cfg.get("floor_points")
        if pts:
            set_key(self.p("hall.yaml"), "floor_points", pts,
                    "floor_points from eval/games.yaml: [court x, court y, reference u, v], marked by hand")
            print(f"{len(pts)} floor points from eval/games.yaml", flush=True)


def run_stage(game, stage, log_path, retries=OOM_RETRIES, wait=OOM_WAIT_S):
    """Run a stage's commands, logging to log_path; GPU stages retry after CUDA OOM."""
    for cmd in game.commands(stage.name):
        for attempt in range(retries + 1):
            with open(log_path, "a") as log:
                log.write(f"\n## {time.strftime('%Y-%m-%d %H:%M:%S')} {stage.name}: "
                          f"{cmd.__name__ if callable(cmd) else ' '.join(cmd)}\n")
                log.flush()
                if callable(cmd):
                    stdout = sys.stdout
                    sys.stdout = log
                    try:
                        cmd()
                    finally:
                        sys.stdout = stdout
                    break
                start = log.tell()
                rc = subprocess.call(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=ROOT)
            if rc == 0:
                break
            with open(log_path) as fh:
                fh.seek(start)
                tail = fh.read()
            if stage.gpu and OOM.search(tail) and attempt < retries:
                print(f"  CUDA out of memory; retry in {wait} s", flush=True)
                time.sleep(wait)
                continue
            raise SystemExit(f"stage {stage.name} failed (exit {rc}); see {log_path}")
    missing = [o for o in stage.outputs if not game.exists(o)]
    if missing:
        raise SystemExit(f"stage {stage.name} finished without {missing}; see {log_path}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--game", required=True)
    ap.add_argument("--video", required=True)
    ap.add_argument("--hall", help="hall file (halls/*.yaml); default: hall in eval/games.yaml")
    ap.add_argument("--out", help=f"cache directory (default {CACHE_ROOT}/<game>)")
    ap.add_argument("--from", dest="start", choices=NAMES, help="rerun from this stage (and what reads from it)")
    ap.add_argument("--to", dest="stop", choices=NAMES, help="stop after this stage")
    ap.add_argument("--only", nargs="+", choices=NAMES, help="run just these stages (e.g. the hoop pass on the GPU "
                    "while the pan runs in another shell); their inputs must exist")
    ap.add_argument("--half-s", type=float, help="video second where the second half starts")
    ap.add_argument("--team-map", help="team1=A,team2=B (default: team_map in eval/games.yaml)")
    ap.add_argument("--roster", help="scoresheet CSV for the numbers (default: gt in eval/games.yaml)")
    ap.add_argument("--weights", default=str(ROOT / "weights"), help="directory with " + ", ".join(WEIGHTS.values()))
    ap.add_argument("--games", default=str(GAMES_FILE))
    ap.add_argument("--dry-run", action="store_true", help="print the plan and commands only")
    a = ap.parse_args(argv)

    cfg = game_config(a.game, a.games)
    hall = a.hall or cfg.get("hall")
    if not hall:
        ap.error("--hall is needed (or hall in eval/games.yaml)")
    out = Path(a.out).resolve() if a.out else CACHE_ROOT / a.game
    a.video = os.path.abspath(a.video)
    tm = dict(kv.split("=") for kv in a.team_map.split(",")) if a.team_map else None
    g = Game(a.game, a.video, ROOT / hall if not os.path.isabs(hall) else hall, out, cfg, a.weights,
             half_s=a.half_s, team_map=tm, roster=a.roster)
    todo = a.only or plan(STAGES, g.exists, [a.start] if a.start else (), a.stop)
    info = video_info(a.video)
    print(f"game {a.game}: {info['width']}x{info['height']}, {info['fps']:.2f} fps, {info['frames']} frames "
          f"({info['frames'] / info['fps'] / 60:.1f} min); cache {out}")
    print("stages to run: " + (", ".join(todo) or "none (all outputs exist)"))
    if a.dry_run:
        for name in todo:
            for c in g.commands(name, dry=True):
                print(f"  {name}: {c.__name__ if callable(c) else ' '.join(map(str, c))}")
        return 0
    out.mkdir(parents=True, exist_ok=True)
    for k in WEIGHTS:
        if not os.path.exists(g.w(k)):
            raise SystemExit(f"missing weights {g.w(k)}")
    for s in STAGES:
        if s.name not in todo:
            continue
        print(f"[{time.strftime('%H:%M:%S')}] {s.name} ...", flush=True)
        t0 = time.time()
        try:
            run_stage(g, s, g.p(f"{s.name}.log"))
        except ManualStep as e:
            print(f"STOP (manual step): {e}")
            return 2
        runs = json.load(open(g.p("run.json"))) if g.exists("run.json") else {}     # reread: --only runs in parallel
        runs["video"] = dict(info, path=a.video)
        runs.setdefault("stages", {})[s.name] = {"seconds": round(time.time() - t0),
                                                 "finished": time.strftime("%Y-%m-%d %H:%M:%S")}
        json.dump(runs, open(g.p("run.json"), "w"), indent=1)
        print(f"  done in {(time.time() - t0) / 60:.1f} min", flush=True)
    if g.exists("events.jsonl"):
        print(f"final events: {g.p('events.jsonl')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
