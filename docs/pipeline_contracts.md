# Pipeline contracts and gate (AP0)

Each pipeline stage reads only the outputs of the stages above it and writes one of the
formats in `baba_stats/schemas.py`. The join key is the frame index of the source video;
times are video seconds (frame / fps). Per-frame data are `.npz` with one row per object,
the layout `eval/detect_cache.py` already writes. Events are JSONL.

| Stage | File | Columns | Written by |
|---|---|---|---|
| Detection | `<game>_det_<imgsz>.npz` | frame, cls, conf, xyxy; fps | AP3 (today: `eval/detect_cache.py`) |
| Camera | `<game>_pan.npz` | H (3x3 frame to the reference of its camera setup), ok, setup; fps, size, cuts, ref_frame, setup_ref | AP4 (`baba_stats/camera.py`) |
| Tracking | `<game>_tracks.npz` | frame, track_id, cls, conf, xyxy, court_xy (m), team; fps | AP6 (`baba_stats/tracking.py`; team per make: `baba_stats/event_team.py`) |
| Pose | `<game>_poses.npz` | frame, track_id, kpts (17 x [x, y, conf], COCO order); fps | AP10 |
| Events | `<game>_events.jsonl` | time_s, frame, kind (make/miss/shot), optional hoop, team, shot, player, shooter_track, conf, source, review | AP5, AP7 |

Team values: `A`/`B` as on the scoresheet, `team1`/`team2` for colour clusters before the
mapping is known, `referee`, `unknown`. Shot values: `2P`, `3P`, `FT`.

`baba_stats/shots.py` (AP7) sets `shot` and `shooter_track` on every make and miss (`<game>_events_full.jsonl`)
and adds informative fields that are not part of the checked contract: `release_s`, `shooter_xy`
(court metres), `three_margin` (m), `shooter_pose`, `still` (m/s), `flight_s`, `apex` (rim widths),
`pose_release_s` (AP7c: release of the first pose shooter, found without the fitted flight),
`ft_track`, `ft_frame`, `ft_dist` (m) on free throws (the tracked player on the free-throw spot).
A rerun on its own output replaces these fields. `baba_stats/numbers.py makes` (AP8, AP7b, AP7c) sets
`player` (jersey number or null) on every make and miss, plus the informative `player_conf`,
`player_votes`, `player_jersey_ok` and `player_source` (`ft_spot`, `pose` or `flight`: which shooter
candidate gave the number).

`python -m baba_stats.run_game --game G --video V --hall H` runs all stages of a game in this
order, resumable, with the file names above under `<game>_*` (`docs/adding_a_game.md`).
Between camera and events it runs the hoop pass at the projected game hoops
(`<game>_hoopdet_pan.npz`, `baba_stats/hoop_pass.py --pan --hall`: frame, slot, cls, conf,
xyxy of the boxes in the high-resolution crops, plus crop rows and net motion) and
`events.py --mode auto`.

A schema change goes through the lead agent and updates `schemas.py`, this table and the
tests in one PR.

## Gate

```bash
python tools/check_repo.py                                   # repository safety check
python -m pytest                                             # unit tests
python eval/gate.py --events 1080=out/1080_events.jsonl \
                    --events 1086=out/1086_events.jsonl      # scores against the scoresheets
```

`eval/gate.py` matches made baskets one-to-one with the timed ground truth
(`eval/games.yaml`). With measured board lag (`eval/games/<game>_board_lag.csv`) a
detection must lie within ±3 s of the basket; without it, the board window -20..+5 s of
`eval/compare.py` is used. Where the board was out of view (most of game 1086), the
window spans the bracket `board_last_old_s`..`board_first_new_s`; `recall_precise` counts
only baskets whose bracket is at most 5 s. It reports recall, precision, team accuracy, shot-type
accuracy and the final score per team, and fails when a rate drops by more than 0.02
against `eval/baseline.json`. `--targets` also fails on the acceptance targets
(recall 0.85, precision 0.90, team 0.95, shot type 0.85, score within 5 points of the
sheet points of the timed baskets, column `expect`).
`--update-baseline` stores the current numbers after an accepted improvement.

`tools/check_repo.py` rejects editor configs that run code on folder open (`.vscode/`,
`runOn: folderOpen`), git hook directories, blockchain payload lookups, downloads piped
into a shell, lines over 1000 characters in code files and unpinned packages in
`requirements-pipeline.txt`.

## Environment

The pipeline runs in `.venv` (PyTorch with CUDA takes about 7 GB, so there is only one
environment). Direct dependencies are in `requirements-pipeline.in`, the full lock in
`requirements-pipeline.txt`:

```bash
python3 -m venv .venv                                         # needs the python3.12-venv package
.venv/bin/pip install -r requirements-pipeline.txt
```

After changing `requirements-pipeline.in`, install it and regenerate the lock with
`pip freeze` (keep the two header lines).
