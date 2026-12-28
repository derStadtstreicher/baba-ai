# Adding a game

How a new game video with its official scoresheet becomes (a) an evaluation game for
`eval/gate.py` and (b) training frames for the detector (Phase 5 of
`docs/live_stats_framework.md`). Games 1080 and 1086 were made this way; `eval/README.md`
has the details of both.

Steps marked **[manual]** need a person; everything else is a command. In the commands,
`GAME` is the game id (the Staige/league game number, e.g. 1080) and `TEAMS` a short name
(`vfl_stade-freibeuter`).

## Short version

```bash
# 1 scoresheet -> eval/games/GAME_TEAMS.csv, then check it
python eval/parse_dbb_sheet.py "GameSheets/Report-1. Regionalliga Herren-GAME.pdf" eval/games/GAME_TEAMS.csv
#   ([manual] for a paper sheet: python eval/check_sheet.py --template eval/games/GAME_TEAMS.csv)
python eval/check_sheet.py eval/games/GAME_TEAMS.csv --quarters 14:21,13:22,24:29,22:22 --final 73:94

# 2 video times from the hall scoreboard ([manual]: board template image and seed seconds)
python eval/scoreboard/extract_board.py VIDEO eval/games/GAME_board_template.png CACHE/board.npy
python eval/scoreboard/align_board.py eval/games/GAME_TEAMS.csv CACHE/board.npy \
       eval/games/GAME_board_seeds.json eval/games/GAME_TEAMS_timed.csv [--intervals]

# 3 [manual] register the game in eval/games.yaml (gt, hall, ignore_before_s, later team_map)

# 4 all pipeline stages (about 4 h for 100 min of 720p25 on the GTX 1060; resumable)
python -m baba_stats.run_game --game GAME --video VIDEO --hall halls/HALL.yaml
#   [manual] check CACHE/GAME_hall_check.jpg; set team_map from CACHE/GAME_teams.jpg; run again

# 5 score it
python eval/gate.py --events GAME=CACHE/GAME_events.jsonl --events 1086=cache/1086_events_players_v5.jsonl

# 6 training frames with pre-labels ([manual]: split in baba_data/own_games.yaml, review)
python -m baba_stats.export_frames export --game GAME --video VIDEO
```

`CACHE` is `/media/stadtstreicher/Volume/baba_cache/GAME` by default (`--out` changes it).
A game needs about 1 GB there; the system disk is too small for more than one game.

## 1. Scoresheet → `eval/games/GAME_TEAMS.csv`

**DBB e-scoresheet** (the league's PDF, `GameSheets/Report-1. Regionalliga Herren-GAME.pdf`,
games 1038 to 1118): `eval/parse_dbb_sheet.py` reads the running score from the PDF's text
(poppler's `pdftotext`) and writes the CSV below. **[manual]** Compare the 3-pointers it prints
with the circled players on the sheet, then run `check_sheet.py` with the quarter scores and the
final score from the boxes below the running score. 1038, 1054 and 1118 were made this way.

**Paper sheet [manual]:** the FIBA scoresheet's running score lists every point in order with the player's number,
free throws and 3-pointers marked, and the game minute. Transcribe it row by row, one row
per scoring event and one per missed free throw (the sheet marks them; missed field goals
are not on the sheet):

| Column | Value |
|---|---|
| `quarter` | 1-4, 5+ for overtime |
| `minute` | game minute as on the sheet: 1-10 in Q1, 11-20 in Q2, ... 41-45 in the first overtime |
| `team` | `A` home team (left on the sheet and the hall board, "H"), `B` guest |
| `player` | jersey number |
| `shot` | `2P`, `3P`, `FT` |
| `made` | 1, or 0 for a missed free throw |
| `score_a`, `score_b` | running score after the row |

`python eval/check_sheet.py --template eval/games/GAME_TEAMS.csv` writes the header.
The checker then verifies every row, that the running score follows from the made points,
that quarters and minutes do not go backwards, and, with `--quarters`, the points per
quarter and with `--final` the final score as printed on the sheet:

```bash
python eval/check_sheet.py eval/games/1086_freibeuter-humanas.csv --quarters 14:21,13:22,24:29,22:22 --final 73:94
```

Only jersey numbers go into git; the scoresheet PDF (names, signatures) stays in
`GameSheets/` (ignored).

## 2. Video times from the hall scoreboard

The sheet has no video times. The hall scoreboard is in the video, so
`eval/scoreboard/` reads it once per second and aligns its scores with the sheet's
running score (method and accuracy: `eval/README.md`, "How the times were found").

1. **[manual] Board template:** cut the scoreboard out of one video frame where it is
   sharp and fully in view, at the size it usually has, and save it as
   `eval/games/GAME_board_template.png` (150 x 95 px for 1080).
2. `extract_board.py VIDEO TEMPLATE CACHE/board.npy` (about 11 min at 720p25, 50 min at
   1080p59 with `--per-frame`). Options for a board that is often out of view or at the
   frame edge (`--min-match`, `--cut`, `--per-frame`) are in the script's docstring;
   game 1086 used `--min-match 0.76 --cut 30 --per-frame`.
3. **[manual] Seeds:** read the score by eye at 20-60 seconds spread over the game
   (`eval/games/GAME_board_seeds.json`, `{"reference_second": t, "seeds": {"t": [a, b]}}`).
   If the board differs from the VfL Stade board (digit positions, LED colour, one-digit
   scores in the tens slot, video starting after tip-off), add a `layout` object
   (`align_board.py` docstring; `1086_board_seeds.json` is an example).
4. `align_board.py ... GAME_TEAMS_timed.csv [--intervals]`; `--intervals` when the board
   is out of view for long stretches (adds the bracket columns the gate uses).
5. `python eval/check_sheet.py eval/games/GAME_TEAMS_timed.csv` (board times must not
   go backwards), then **[manual]** spot-check about 30 random seconds by eye and note the
   result in `eval/README.md` as for 1080 and 1086.
6. Optional **[manual]**: board lag, `eval/games/GAME_board_lag.csv`: for about 10
   baskets the second the ball goes through the net and the first visible board change.
   With it the gate matches within ±3 s of the basket; without it the board window
   -20..+5 s is used (wider, so recall and precision are less strict).

## 3. Register the game in `eval/games.yaml` [manual]

```yaml
  "GAME":
    gt: eval/games/GAME_TEAMS_timed.csv
    lag: eval/games/GAME_board_lag.csv     # optional
    hall: halls/HALL.yaml                  # used by run_game when --hall is not given
    ignore_before_s: 61                    # only if the video starts after the tip-off
    team_map: {team1: A, team2: B}         # after step 4, see below
    # half_s: 2230                         # optional: second half start (video s)
    # break_s: [1900, 2400]                # optional: halftime break (video s), events dropped
    # floor_points: [[0.0, 1.8, u, v], [0.0, -1.8, u, v]]   # optional, see below
```

## 4. The pipeline: `python -m baba_stats.run_game`

```bash
python -m baba_stats.run_game --game GAME --video VIDEO --hall halls/HALL.yaml [--out DIR] [--dry-run]
```

It runs the stages of `docs/pipeline_contracts.md` in order with the parameters used for
game 1086, and skips stages whose outputs exist (the stage table and the file names are
in the module docstring; `--dry-run` prints the plan and the commands). A stage reruns
when its output is missing or a stage it reads from ran; `--from STAGE` forces one,
`--only STAGE ...` runs just those (e.g. `--only detect` on the GPU and `--only pan` on the
CPU in two shells; then the plain command, which goes on with `hall`, `hoop`, ...).
Every stage logs to `CACHE/GAME_<stage>.log`, run times go to `CACHE/GAME_run.json`. The
video's frame rate, size and length are read from the file; 720p25 and 1080p59 run the
same way. GPU stages retry after a CUDA out-of-memory error, so a run can share the GPU.

Times on the GTX 1060 for a 100 min 720p25 game (game 1080): detection 42 min, pan 60 min
(CPU; run it with `--only pan` beside the detection), hoop pass 41 min, poses 76 min, all
other stages about 10 min. Results and known limits of that run (game hoops hardly detected
in that hall, jersey numbers at 720p): `eval/README.md`, "Pipeline run on game 1080".

**Hoops.** The hoop pass crops around the game hoops projected from the hall file
(`hoop_pass.py --pan --hall`), so it waits for the `pan` and `hall` stages. The events
stage (`events.py --mode auto`) prints per game hoop how often the detector sees it
(`CACHE/GAME_events.log`: "a hoop box at the projection in ..."): at 0.95 or more the rim
comes from the detected hoop boxes (as for game 1086), below that from the projection,
moved onto a detected box where there is one (game 1080: the game hoops are small and
side-on, the detector finds the frontal wall hoops instead). Both need a correct hall file:
check `_hall_check.jpg`.

**Hall file** (`halls/HALL.yaml`). A new hall needs a file with at least a comment that
names the hall and camera; the driver takes only `camera_mask` from it:

- `camera_mask` **[manual, once per hall]**: boxes (`[x0, y0, x1, y1]` as shares of the
  frame) of broadcaster overlays (logo, score bug) that move with the image and must not
  be used for pan tracking. `[]` for none; without the key the default box at the bottom
  left (the Staige logo of game 1080) is masked.
- Everything else is automatic per game: `calibrate.py` finds the game hoops among the
  hoop detections, fits the camera from the hoops and the players' heights, and writes
  `CACHE/GAME_hall.yaml` in this game's pan reference view. The hoop positions in
  `halls/*.yaml` belong to the reference view of the game they were made from and are not
  used for other games.
- **[manual] check:** `CACHE/GAME_hall_check.jpg` shows one frame per game hoop with the
  hall's game hoops (green) and wall hoops (red). Both green circles must sit on the hoops
  at the end walls. If calibrate picked a wall hoop, mark the game hoops in eval/games.yaml
  (`game_hoops: [[u, v], [u, v]]`, reference pixels, e.g. read off the `wall` circles of the
  check image's hall file: `CACHE/GAME_hall.yaml` lists every candidate's `ref`) and rerun
  `--from hall`.
- **Camera moved during the video** (game 1118: from 1994 s no frame matches the frames
  before): the pan stage starts a new camera setup when the camera stays lost for 60 s while
  the new view can be followed (`done: ... 2 camera setups from frames [...]` in
  `GAME_pan.log`). Each setup gets its own reference view and its own calibration (the
  `setups` list of `GAME_hall.yaml`), and the check image has a row per setup and hoop.
  `game_hoops` and `floor_points` in `eval/games.yaml` are for the first setup.
- `floor_points` **[manual, optional]**: two or more floor points `[court x, court y,
  reference u, v]` in metres and reference pixels of this game's pan (`shots.py --refine`
  uses them together with the game's free-throw spots). For 1086 the two points where the
  centre circle meets the centre line (`[0, ±1.8]`) were marked on a median background
  image. Put them under the game in `eval/games.yaml` and rerun with `--from refine`.

**Halftime** (`event_team.py --half-frame`): the teams change sides at halftime. Without
`half_s` the driver takes the middle between the last Q2 and the first Q3 board change of
the timed sheet (`gt`) and prints it (`second half from frame ...`). Without either it
stops and asks for `half_s`. (The shot events cannot give it: on game 1080 the teams'
halftime warm-up produced makes and misses all through the break.)
The same stage drops the events of the halftime break (`--break-frames`), so warm-up makes
never count for the score: `break_s` from `eval/games.yaml`, else the last Q2 to the first
Q3 board change of the sheet, each 30 s further inside (the first Q3 basket happens before
its board change). Without either the warm-up events stay in (the driver says so).

**Teams [manual]:** `tracking.py` clusters jersey colours into `team1` (brightest),
`team2` and referees. The run stops before the last stage (`players`) until the game has
a `team_map` in `eval/games.yaml`. `CACHE/GAME_teams.jpg` shows the longest tracks of each
cluster; decide which sheet team wears which colour (jersey numbers seen against the
sheet's numbers, as for 1086), set `team_map`, and run the same command again: only the
last stage runs. The gate can map the clusters by best fit without `team_map`, but marks
that as inferred.

**Jersey numbers:** the numbers model is `weights/numbers_1086_1054.pt`, trained on games 1086
and 1054 (`numbers.py train … --also … --shown`, see below).
The roster comes from the sheet (`gt`). Hand labels for a new game
(`eval/games/GAME_number_labels.csv`, `eval/README.md`) are only needed to measure or
retrain it.

## 5. Score it

```bash
python eval/gate.py --events GAME=CACHE/GAME_events.jsonl --events 1086=cache/1086_events_players_v5.jsonl
python eval/miss_check.py --events GAME=CACHE/GAME_events.jsonl                       # misses (FT part)
python eval/player_check.py --events GAME=CACHE/GAME_events.jsonl                     # jersey numbers
```

A new game is not in `eval/baseline.json`, so the gate does not fail on it.
`--update-baseline` adds it (with the numbers of every game given). Decide this
deliberately: once in the baseline, a later drop of more than 0.02 fails every PR.

## 6. Training frames for the detector (Phase 5)

```bash
python -m baba_stats.export_frames export --game GAME --video VIDEO [--event 400 --unsure 200 --random 100]
```

1. **[manual]** Give the game a split in `baba_data/own_games.yaml` first (`train`,
   `val` or `test`); export refuses unlisted games. A whole game goes to one split:
   frames of one game are near-duplicates, so splitting a game leaks. Keep test games
   from other days than the training games; the gate games (1080, 1086) are best kept as
   test games, otherwise the gate becomes optimistic for detector changes.
2. The export writes `CACHE/yolo_frames/` (`--out` changes it): `images/GAME_<frame>.jpg`,
   `labels/GAME_<frame>.txt` with the current model's boxes as pre-labels (YOLO format,
   classes of `baba_data/346_BABA/data.yaml`: Hoop 0, Ball 1, Player 2; conf >= 0.35 /
   0.30 / 0.35), `frames.csv` (frame, time, why it was chosen, box counts, and `hints`:
   uncertain ball and hoop boxes that are not in the labels) and `export.yaml`.
   Frames: around every make and miss (-1.0, -0.5, 0, +0.3 s), frames where the best ball
   or hoop box is uncertain (conf 0.10 to the threshold), and evenly spread frames, each
   source capped, at least 0.2 s apart.
3. **[manual] Review** in CVAT or Roboflow (import as YOLO 1.1 with the class names
   above): correct and add boxes (balls in the net, behind the rim; side hoops count as
   Hoop like in the existing data), delete wrong ones, keep frames without a ball as
   negatives. Export back in YOLO format into the same `labels/` folder, then set
   `reviewed: true` in `export.yaml`.
4. Build the lists:
   ```bash
   python -m baba_stats.export_frames lists /media/stadtstreicher/Volume/baba_cache/*/yolo_frames
   ```
   It writes `baba_data/346_BABA/own_{train,val,test}.txt` (absolute paths) and
   `data_own.yaml` (Roboflow train/val plus our own train/val games; test = our own test
   games). It refuses unlisted games and a game whose split changed after its export
   (export it again), and skips folders not marked reviewed. `train.txt`, `val.txt`,
   `test.txt` and `data.yaml` are not touched; the generated files are not in git.
5. Training is a separate decision: point `baba_train.py` at `data_own.yaml` (e.g.
   `data=str(HERE / "data_own.yaml")`, imgsz 960 as in the roadmap), compare on our own
   test games and on the event gate before replacing `weights/HBP_active.pt`.

## 7. Jersey number labels [manual]

The numbers model (`weights/numbers_1086_1054.pt`) is trained on games 1086 and 1054; on the
1080 labels it reads 89 of 178 numbers right (the 1086-only model: 23). Labels from more games
should raise that further:

```bash
# sheets: 400 stretches of player tracks, 6 torso images each, 4 files of 100 rows
python tools/number_sheet.py make CACHE/GAME_crops.npz CACHE/number_sheets --game GAME \
       --half-s HALF_S --roster eval/games/GAME_TEAMS_timed.csv
# ... put the .xlsx files and README.md into a shared cloud folder, label them ...
python tools/number_sheet.py read SHEETS/*.xlsx eval/games/GAME_number_labels.csv
```

- The sheets open in the browser of a Nextcloud with OnlyOffice or Collabora, also on a
  phone; one file per person avoids edit conflicts. The yellow column takes the number, `?`
  (unreadable), `none` (referees, staff) or `mixed` (more than one person in the images).
- `tools/number_sheet.py` needs numpy, Pillow and openpyxl only; openpyxl is not in the
  pipeline environment, so run it from a small separate one
  (`python3 -m venv xl && xl/bin/pip install openpyxl==3.1.5 pillow==12.3.0 numpy`).
- Labelling on this computer instead: `tools/number_label_gui.py` shows the same rows (same
  options as `make`, so the row numbers match the sheets) in the browser, typed with the
  keyboard (digits + Enter, `?`, `n` none, `x` mixed, ←/→, `u` next open row, `m` more
  images). It needs numpy only and saves every answer at once to a CSV that `read` takes next
  to the .xlsx files:
  ```bash
  python tools/number_label_gui.py CACHE/GAME_crops.npz CACHE/GAME_number_answers.csv --game GAME \
         --half-s HALF_S --roster eval/games/GAME_TEAMS_timed.csv
  python tools/number_sheet.py read SHEETS/*.xlsx CACHE/GAME_number_answers.csv eval/games/GAME_number_labels.csv
  ```
  If a row has answers in both, `read` keeps both labels, so split the rows between the
  sheets and the GUI.
- The labels are `track_sheet` rows for `numbers.py train` (half 1 for training with
  `--max-frame`, half 2 as test, as for 1086).
- Game 1080: the sheets are in the shared folder `PlayerLabeling` on cloud.freibeuter2010.org
  (generated copy in `/media/stadtstreicher/Volume/baba_cache/1080/number_sheets/`).
