# Evaluation data

Ground truth for measuring the scoring pipeline on whole games (Phase 1 in
`docs/live_stats_framework.md`).

## Games

| Game | Video | Result | Events |
|---|---|---|---|
| 1080: VfL Stade vs Freibeuter 2010, 21/11/2026, 1. Regionalliga Herren | `sl_1456111_2026-11-22_1456111_vfl_stade-freibeuter_2010_mp4_720p25_4109kbps.mp4` (Staige, 720p, 25 fps, 99:47 min; not in git) | 82:75 | 89 (82 made, 7 missed free throws) |
| 1086: Freibeuter 2010 vs Humanas BASKETS Rookie Academy, 29/11/2026, 1. Regionalliga Herren | `sl_1460092_2026-11-30_1460092_freibeuter_2010-humanas_baskets_rookie_academy_mp4_1080p59_9746kbps.mp4` (Staige, 1080p, 59.94 fps, 74:21 min, starts in Q1 at about 9:10 on the game clock, breaks cut; not in git) | 73:94 | 98 (84 made, 14 missed free throws) |
| 1054: Freibeuter 2010 vs TSG Bergedorf, 01/11/2026 | `sl_1456102_2026-11-01_1456102_freibeuter_2010-tsg_bergedorf_stargazers_1080p59_14214kbps.mp4` (Staige, 1080p59, starts in Q1 at 9:32, end of Q2 and halftime cut) | 77:82 | 100 (84 made, 16 missed free throws) |
| 1038: Freibeuter 2010 vs MTV/BG Wolfenbüttel, 18/10/2026 | `sl_1456095_2026-10-18_1456095_freibeuter_2010-mtv_bg_wolfenbuettel_1080p59_14381kbps.mp4` (Staige, 1080p59, second home hall, starts at tip-off) | 80:71 | 85 (75 made, 10 missed free throws) |
| 1118: Freibeuter 2010 vs Oldenburger TB, 20/12/2026 | `sl_1457037_2026-12-21_1457037_freibeuter_2010-oldenburger_tb_mp4_1080p60_10000kbps.mp4` (Staige, 1080p60, 72 min) | 67:56 | 78 (66 made, 12 missed free throws) |
| 1044: BG Zehlendorf vs Freibeuter 2010, 24/10/2026 | `sl_1457116_2026-10-24_1457116_bg_zehlendorf-freibeuter_2010_1080p25_5000kbps.mp4` (Pixellot, 1080p25, 114:40 min, scoreboard as a picture-in-picture inset) | 76:64 | 88 (76 made, 12 missed free throws) |

Tuning and holdout games (`role` in `eval/games.yaml`): methods and thresholds are chosen on
1086, 1054 and 1038 only; 1080, 1118 and 1044 are measured, never tuned on.

Team A is the home team (left on the hall scoreboard, "H"), team B the guest team ("G").

A new game (scoresheet, board times, hall file, pipeline run, gate, training frames) is added
as described in `docs/adding_a_game.md`; `eval/check_sheet.py` checks a transcribed sheet.

## Files per game

| File | Content |
|---|---|
| `games/<game>.csv` | Running score transcribed from the official scoresheet: quarter, game minute, team, jersey number, shot (`2P`, `3P`, `FT`), made, score after the event. Quarter totals are checked against the sheet. |
| `games/<game>_timed.csv` | Same events plus `board_s`, the video second at which the hall scoreboard shows the new score, and `time_source` (`board`, or `inferred` for missed free throws, which take the time of the neighbouring free throw). Game 1086 has three more `time_source` values and two more columns, see its accuracy section. |
| `games/<id>_board_template.png` | Image of the hall scoreboard, used to find it in the video. |
| `games/<id>_board_seeds.json` | A few seconds whose score was read by eye, used to start the digit recognition; for game 1086 also the board layout and options (`layout`, see the docstring of `align_board.py`). |
| `games/<id>_board_lag.csv` | Baskets whose time was found by eye: `event_index` (0-based row in `<game>.csv`), `basket_s` (ball through the net), `board_s` (first visible change of the board), `lag_s`. |
| `games/<id>_make_labels.csv` | Hoop events labelled by eye on frame strips: `time_s`, `hoop`, `label` (`make`, `miss`, `not-a-shot`), `uncertain`, `found_by` (the run that proposed the event: `v2`, `relaxed`, `window`, `v3` from AP5b, `ap5c` for the misses of the attempt detector), `note`. Not exhaustive: only events some detector proposed. |
| `games/<id>_team_labels.csv` | Team of 120 random player tracks read by eye (games 1054, 1038; used to tune the colour clustering in `baba_stats/tracking.py`): `frame`, `track_id`, box `x0`..`y1` in that frame, `label` (`A`, `B` = sheet teams, `R` referee, `O` other: staff, spectators, `?`). The track ids are those of the tracks stage with the detections of 2026-12-24; the box identifies the person if the tracker changes. |
| `games/<id>_number_labels.csv` | Jersey numbers read by eye (AP8). `track_*` rows: a stretch of one player track (`track`, `frame_from`..`frame_to`, `number`, or `none` for referees and staff), training labels for `baba_stats/numbers.py` (half 1) and its test set (half 2). `make_shooter` rows: the number and jersey (`white`/`dark`/`black`) of the shooter that `baba_stats/shots.py` picked, at the make in frame `frame_from`, empty when unreadable; used by `player_check.py` to separate wrong shooters from misread numbers. |

Scoresheet PDFs (`GameSheets/`) are not in git, as they contain names and signatures.
The CSVs contain jersey numbers only.

## Replay: measuring the scoring logic

Runs the scoring logic of the HBP apps on a whole game without GUI, with video time as the
clock, and compares the counted baskets with the ground truth.

```bash
python eval/detect_cache.py VIDEO cache/1080             # YOLO once per frame, 640/960/1280 px (~2 h)
python eval/replay.py cache/1080 centric det.csv          # apps: centric, centric1, pro, pro1 (minutes)
python eval/compare.py eval/games/1080_vfl_stade-freibeuter_timed.csv det.csv
```

- `detect_cache.py` stores every box with confidence >= 0.05 and the mean colour at its
  centre. It infers one frame at a time like the apps; batched inference gives slightly
  different boxes, enough to change which baskets the box logic counts.
- `replay.py` mirrors the apps' logic (see its docstring). For `centric` it was checked
  against the real `main_centric_HBP.py` run headless on a 4-minute clip: ball and hoop
  identical in all 3000 compared frames. The pro apps draw player labels onto the frame before
  the ball/hoop model runs; the replay uses clean frames, so `pro` matches the app with that
  bug fixed.
- `--fix` applies corrections for known bugs in the apps; `--shooter-rule` restores a team
  assignment (the apps never set the shooting team).
- `compare.py` counts a detection as a found basket if it lies between 20 s before and 5 s
  after the board change (other windows are listed too).

### Baseline: game 1080 (YOLO26n, 2026-12-01)

82 made baskets (43 2P, 16 3P, 23 FT). Window -20..+5 s around the board change.

| App | Variant | Detections | Found | Recall | Precision |
|---|---|---|---|---|---|
| centric | as-is | 0 | 0 | 0.00 | – |
| centric1 | as-is | 9 | 3 | 0.04 | 0.33 |
| pro | as-is | 8 | 2 | 0.02 | 0.25 |
| pro1 | as-is | 19 | 4 | 0.05 | 0.21 |
| centric | `--fix` | 0 | 0 | 0.00 | – |
| centric1 | `--fix` | 36 | 12 | 0.15 | 0.33 |
| pro | `--fix` | 0 | 0 | 0.00 | – |
| pro1 | `--fix` | 41 | 15 | 0.18 | 0.37 |

The windows cover about a third of the playing time, so random detections would score
similar numbers. Placing the same number of detections at random times finds 13.4 baskets
on average for centric1 `--fix` (12 found) and 15.1 for pro1 `--fix` (15 found). **The
scoring logic of all four apps is at chance level on this game, with or without the bug
fixes.**

With `--shooter-rule` (team1 = white = home team A), pro1 `--fix` names the right team for
8 of its 15 found baskets, which is also chance.

`centric` and `pro` pick the hoop with the highest confidence, which is often a hoop where no
shot is taken; the score boxes then never see the ball. The `*1` apps pick the hoop closest
to mid-height and count something, but not the baskets.

The detector alone does not separate baskets from other play either: frames with a ball
(conf > 0.10) next to a hoop (conf > 0.35) occur in 87% of the basket windows but also in
80% of random 25 s windows (median 35 vs 33 frames at 640 px). The broadcast camera follows
the play, so a hoop is in view most of the time, and players hold the ball near it.
Counting baskets needs the ball's trajectory through the active hoop (Phase 2–4 in
`docs/live_stats_framework.md`), not ball and hoop in the same frame.

### Known bugs in the apps (found while building the replay)

| Bug | Effect |
|---|---|
| `last_shooting_team` is never set (the rule from the original `main.py` was lost) | every basket is "Unknown"; the team counters stay at 0 |
| YOLO is called without `conf=`, so its default 0.25 applies | the hoop-zone ball threshold of 0.15 never takes effect |
| `gaussian_filter` smooths the ball positions across x and y | a ball at (600, 200) is moved to (557, 243) in centric and (458, 342) in pro, far outside the 50 px hoop boxes |
| pro apps: `ball_position` is only replaced when a new ball is detected | a lost ball stays at its last position |
| pro apps: player labels are drawn onto the frame before the ball/hoop model runs | ball and hoop detections change |

## Missed shots

`eval/gate.py` scores made baskets only (it ignores events of other kinds). Misses are scored
by `eval/miss_check.py`:

```bash
python eval/miss_check.py --events 1086=cache/1086_events_v4.jsonl --split 2230 [-v]
```

- Field-goal misses (miss events not classified FT) against the hand labels: recall over the
  labelled misses, precision over the detections that fall on a label (a second detection
  on the same label is a duplicate and counts as false). Labelled misses that the FT
  scoring below matches to a missed free throw of the sheet are left out of the field goals.
- Missed free throws (miss events classified FT) against the sheet rows with made=0. They
  have no board time of their own: each lies after the made basket before it in the sheet
  and before the made basket after it, so its window runs from the board bracket of the
  previous made row to that of the next one, shifted by the board lag (as in the gate). When
  a neighbouring row of the same trip to the line (same team and player) is a made free
  throw, the miss lies within 40 s of it. Matching is one to one, narrowest window first.
  The windows are wide where the board was out of view (up to 300 s in game 1086), so a
  match there says little.

## Player check (AP8)

`eval/player_check.py` scores the jersey number (`player`) of every make with the gate's
matching: accuracy (team and number right) overall, on the precise makes and per half,
coverage, per-player points against the sheet, and with `--labels` why a player is wrong.

```bash
python eval/player_check.py --events 1086=cache/1086_events_players.jsonl --labels eval/games/1086_number_labels.csv
```

The `make_shooter` rows of the labels were read at the shooter AP7 chose before AP7b; where a
later version picks another person at that make, the "by eye" causes refer to the old pick.
Since AP7c the shooter candidates of a shot are the pose shooters (a raw ball box at the
wrists of a shooting pose, `shots.pose_shooters`) and then the flight's shooter; free throws
first try the tracked player on the free-throw spot (`ft_track`); the first with
the team's jersey colour and a number is taken (`player_source`). A "shooter wrong (jersey
colour)" therefore means that every candidate wore the other colour.
Misses get a player too (`numbers.py makes` runs on makes and misses); `miss_check.py` counts
the named misses and checks the player of the matched missed free throws against the sheet
(field-goal misses have no player in the ground truth).

## Pipeline run on game 1080 (held-out, 2026-12-17)

The first game run end to end with `baba_stats/run_game.py` (`docs/adding_a_game.md`), with
the parameters of game 1086 and the shooter logic of AP7d. No parameter was set on 1080.
Manual inputs, as for 1086: `floor_points` (centre circle on a median background of 40 frames
in the pan reference, frame 69720) and `team_map` (team1 = white = A: numbers 12 and 15 seen,
team2 = black = B: 5, 8, 14, 16), both in `eval/games.yaml`; halftime 2813 s from the sheet.
Cache: `/media/stadtstreicher/Volume/baba_cache/1080/` (822 MB incl. 231 MB of training frames).

| | 1080 | 1086 |
|---|---|---|
| gate: found / recall | 9/82, 0.11 | 68/78, 0.87 |
| recall precise | 0.11 (board window, no lag) | 0.95 |
| precision | 0.45 (9 of 20 makes) | 0.92 |
| team / shot type (found makes) | 0.89 / 1.00 | 0.99 / 0.91 |
| score vs expect | 10:28 vs 82:75 | 64:80 vs 70:86 |
| player per make / coverage | 0/9 / 0.15 | 47/68 / 0.91 (v7) |
| named players right, points error | 0/2, 151 | 0.77, 48 |
| missed FTs vs sheet | 4/7, precision 0.05 (87 FT misses) | 12/13, 1.00 |

The pipeline does not carry over to this game. Causes found (diagnostics only, nothing changed):

- **Game hoops not detected.** The pan model is accurate (hoop boxes within 1 px of the hall
  hoops over the whole game, `calibrate.py` hoops within 6 px of the hand-made
  `halls/stade_vfl.yaml`), but only 4 % of the hoop boxes (conf > 0.3) are at the two game
  hoops (left 597, right 161 of 17948 sampled); the rest are the three frontal wall hoops. In
  1086 the game hoops have 36 %. The game hoops of this hall are seen obliquely at about
  25 px. Events (`--mode both`) need a detected hoop box near the game hoop, and the hoop pass
  (`--det`) crops only around detected hoops, so balls at the game hoops are hardly seen:
  20 makes (all at the left hoop), 349 misses (342 at the left hoop, mostly halftime and
  warm-up). Diagnostic runs, not adopted: `events --mode det` 21 makes (recall 0.11),
  `--mode pan` 29 makes (0.16). A hoop pass at the projected game hoops (`hoop_pass --pan`)
  is the obvious next step; it should be chosen on 1086 and then measured once on 1080.
- **Jersey numbers at 720p.** `numbers.py` kept torsos of at least 40 px (`MIN_TORSO`, set
  at 1080p): 882 crops of 239 tracks (1086: 237k), so the numbers model
  (`weights/numbers_1086.pt`, not retrained) had almost nothing to read. The limits now scale
  with the frame height (`REF_HEIGHT`; 1086 unchanged): 72644 crops, misses named 90 -> 255
  of 349, makes 3 -> 10 of 20. But the model does not carry over: without the roster it reads
  9 on 269 of the 309 confident tracks (votes >= 5, conf >= 0.5) of both colours, and the
  checkable cases are all wrong (0 of 4 named makes, 0 of 4 matched missed free throws).
  Five roster numbers of 1080 (11, 16, 17, 19, 21) never occur in its training labels, and
  the dark jerseys are black, not navy. Numbers need labels from more games
  (`export_frames.py` frames, `number_labels.csv`) and a retrained model.
  2026-12-27: retrained on 1086 + 1054 (`numbers.py train cache/1086_crops.npz
  eval/games/1086_number_labels.csv OUT --also 1054_crops.npz eval/games/1054_number_labels.csv
  --shown`, 18477 crops of 27 numbers) → `weights/numbers_1086_1054.pt`, now the run_game
  default. 1080 labels (`numbers.py evaluate`): 89/178 right, 73 wrong, 16 without a vote;
  180/194 referees/staff without a number (numbers_1086.pt: 23/178, 100, 55; 155/194).
- **Halftime** cannot come from gaps between shot events: the warm-up at halftime produced
  events all through the break (see `run_game.py`).

Stage times (GTX 1060 shared, 149652 frames): detect 42 min, pan 60 min (CPU, in parallel),
hoop pass 41 min, pose 76 min (108797 frames at 1920 px), tracks 3 min, all other stages
about 7 min. 1080 is not in `eval/baseline.json`.

### Hoop pass at the projected game hoops, events --mode auto (2026-12-17)

`run_game.py` now runs `hoop_pass.py --pan --hall` (crops at the game hoops of the hall file,
no hoop detection needed) and `events.py --mode auto`: per game hoop, the share of the frames
with the hoop in view that have a full-frame hoop box within 1.5 rim widths of its
projection decides the hoop's source. At 0.95 or more: the detected hoop boxes ("both", as
before); below: "snap", the projected hoop in every frame, moved onto a hoop box of the full
frame or of the crops when one is near. Everything was chosen on game 1086:

| game 1086 (gate, makes) | recall | precise | precision |
|---|---|---|---|
| hoop pass --det, events both (baseline, `1086_events_v4.jsonl`) | 0.87 (68/78) | 0.95 | 0.92 |
| hoop pass --det, events pan / snap | 0.82 / 0.85 | 0.95 / 0.95 | 0.89 / 0.92 |
| hoop pass --pan, events both = auto (`1086_events_v5.jsonl`) | 0.86 (67/78) | 0.95 | 0.92 |
| hoop pass --pan, events snap / pan | 0.83 / 0.82 | 0.95 / 0.95 | 0.92 / 0.89 |

Game 1086 sees both game hoops in 0.99 / 1.00 of their in-view frames (the projection is
within 0.03 rim widths of the box centre, median), so auto picks "both" and only the new hoop
pass changes the result: one make less (gate PASS, -0.013), team 0.99, shot 0.90, misses
FG 0.97 / 0.89, FT 12/13 / 1.00 (before 0.97 / 0.90, 12/13 / 1.00). The hoop pass runs at
80 fps instead of 47 (two crops per frame at most, 56 min for 1086).

Why not "snap" everywhere: on 1086 it loses 2 makes against "both" (trajectory points that
"both" never sees because it reads balls only in frames with a hoop box; the limits were
chosen with them missing). Why not "both" everywhere: with the 1086 hoop boxes kept only in
random seconds (1 s windows, simulating a detector that misses the game hoop), "both" falls
to recall 0.82 at 95 % of the boxes, 0.74 at 90 %, 0.45 at 50 % and 0.08 at 10 %, while
"snap" stays at 0.82-0.83. AUTO_COVER 0.95 is where the two meet. Also tried: "both" with the
projection only while no detected track is alive (identical on 1086, 0.76 at 10 %); "snap"
with the projected rim width (precision 0.90).

Game 1080, run once with this configuration (`/media/stadtstreicher/Volume/baba_cache/1080_pan/`;
det, pan and tracks of the first run reused):

| | before (--det, both) | after (--pan, auto) |
|---|---|---|
| game hoops in view with a hoop box at the projection | | left 0.13, right 0.04 (with crop boxes 0.20 / 0.07): both "snap" |
| gate: found / recall / precise | 9/82, 0.11 / 0.11 | 24/82, 0.29 / 0.29 |
| precision | 0.45 (9 of 20) | 0.50 (24 of 48) |
| team / shot type (found makes) | 0.89 / 1.00 | 0.92 / 0.71 |
| score vs expect | 10:28 vs 82:75 | 29:61 vs 82:75 |
| player per make / points error | 0/9, 151 | 2/24, 173 |
| missed FTs vs sheet | 4/7, precision 0.05 | 4/7, precision 0.16 (25 FT misses) |

What still limits 1080 (diagnostics, nothing changed after the run): 19 of the 48 makes are
in the halftime warm-up (2324-3302 s; the gate counts them as false); of the 58 baskets
without a matched make, 27 have a miss event in the gate window (the ball was seen at the
rim but the make check failed; rims are about 25 px wide at 720p, so the ball positions are
coarse in rim widths) and 26 have no event at all (the ball not seen at the hoop or the hoop
out of view). Jersey numbers are the known 720p / model problem above. Stage times: hoop pass
27 min (was 41), events 1 min, pose 79 min, all others 7 min.

### Halftime warm-up left out (2026-12-21)

The team stage (`event_team.py --break-frames`) drops the events of the halftime break, so
warm-up makes no longer count for the score. `run_game.py` takes the break from `break_s` in
`eval/games.yaml`, else from the timed sheet: last Q2 to first Q3 board change, 30 s further
inside at both ends (board lag; the first Q3 basket must stay). Game 1086 (break 1942-2003 s,
on `1086_events_v5.jsonl`): one false make dropped, recall 0.86 unchanged, precision
0.92 -> 0.93, gate PASS. Game 1080: break 2354-3272 s (the 19 warm-up makes of the 2026-12-17 run were counted in
2324-3302 s); rerun 2026-12-23 and 2026-12-26, see below.

### Holdout reruns of 1080 and 1118 (2026-12-26)

Both games are holdout games: nothing was tuned on them. Both reruns use the camera refine
from the tune games (a prior toward the fitted camera, implausible refits not used) and the
camera setups (a camera moved during the video gets its own reference and calibration).

| game, run | found | recall | precise | prec | team | shot | score vs expect |
|---|---|---|---|---|---|---|---|
| 1080, 2026-12-23 (`--from team`, halftime break dropped) | 24/82 | 0.29 | 0.29 | 0.83 | 0.92 | 0.71 | |
| 1080, 2026-12-26 (`--from tracks`, new body colours) | 24/82 | 0.29 | 0.29 | 0.83 | 0.92 | 0.79 | 17:34 vs 82:75 |
| 1118, first run (2026-12-25, one camera setup) | 13/46 | 0.28 | | | | | |
| 1118, 2026-12-26 (`--from pan`, camera setups) | 44/46 | 0.96 | 1.00 | 0.80 | 0.80 | 0.77 | 45:44 vs 42:40 |

1118: the camera was moved at frame 119655 (33 min). With one reference the pan lost 140243
frames and no basket after the move was found (11/15 before, 0/31 after). The pan now starts
a second setup there: 223 frames lost, 2 setups, 64 min (was 158). Both camera refits were
rejected by the focal-length limit, so the fitted cameras are used: setup 0 (before the move)
refit f 2353 vs fitted 1359 (the fitted camera itself lies inside the court, y = -5.4 m; the
first run's refit of that view had f 1469, y = -14.6 m), setup 1 refit f 1035 vs fitted 1633.
Positions and shot types are still fine.

1080: the refit (focal 586, residuals 1-7 px, lane players 0.20 m) was rejected because its
focal length is 1.8 times off the fitted 1057 (`MAX_FOCAL_CHANGE` 1.5, set on 1038); the
2026-12-23 run used the refit. Shot type still rose 0.71 -> 0.79. The plausibility rule
was checked on the tune games: there it never decides alone. 1086 (refit f 1392 vs
fitted 1366) and 1054 (1505 vs 1788) pass, 1038 (418 vs 1323) fails, but its refit camera
also stands inside the court (y = -3.9 m), which the position check catches on its own. The
focal limit was not changed: the tune games give no evidence for or against it. Recall stays the main gap on 1080
(58 baskets without a make, see the diagnostics above).

## How the times were found

The scoresheet gives the order of all points but only the game minute. The hall scoreboard
is visible in the video, so `eval/scoreboard/` reads it and aligns it with the sheet:

```bash
python eval/scoreboard/extract_board.py VIDEO eval/games/1080_board_template.png board.npy   # ~11 min
python eval/scoreboard/align_board.py eval/games/1080_vfl_stade-freibeuter.csv board.npy \
       eval/games/1080_board_seeds.json eval/games/1080_vfl_stade-freibeuter_timed.csv     # ~30 s

# game 1086 (board often out of view or at the left frame edge)
python eval/scoreboard/extract_board.py VIDEO eval/games/1086_board_template.png cache/board1086.npy \
       --min-match 0.76 --cut 30 --per-frame                                                # ~50 min
python eval/scoreboard/align_board.py eval/games/1086_freibeuter-humanas.csv cache/board1086.npy \
       eval/games/1086_board_seeds.json eval/games/1086_freibeuter-humanas_timed.csv --intervals
```

`extract_board.py` takes the board size from the template and the frame rate from the video
(seconds are real video seconds, also at 59.94 fps). Its options and the `layout` keys of the
seeds JSON are documented in the scripts' docstrings; without them both scripts behave as for
game 1080 (checked: old and new versions give identical output on the same input).

- The camera pans and zooms, so the board is found by multi-scale template matching.
- The LED digits are multiplexed; one camera frame shows only some of them. Each second
  therefore uses the per-pixel maximum over all 25 frames.
- Four digit slots (home and guest, tens and units) are read per second. The scores must
  follow the sheet's running score in order, so a Viterbi path over the 83 score states finds
  when each state begins. Single misread seconds do not change the result.
- Digit recognition starts from templates built from the seed seconds, then a softmax
  classifier is trained twice on the middle of long states. 6/8, 3/5 and 0/3 differ in only
  one or two LED segments; templates alone placed some score changes 1–2 minutes too late.

### Accuracy (game 1080)

| Check | Result |
|---|---|
| 30 random seconds read by eye (24 readable) | 23/24 match; the one miss is a blurred 3/5, 7 s from the change |
| 7 score changes located by eye on the board (±10 s) | all within that tolerance |
| Seed seconds on the final path | 43/43 |
| End of Q1 / Q2 / Q3 / Q4 on the board | 15:16 / 35:38 / 61:59 / 82:75 |

Limits:

- `board_s` is when the scorer updates the board, usually a few seconds after the basket.
  The delay was not measured on this game (the video was not available for it); on game
  1086 it is 1.2–2.8 s (median 1.6 s), see below. Compare events with a tolerance window.
- The time of missed free throws is inferred.
- Field goal attempts that missed are not on the scoresheet. The ground truth covers made
  baskets and free throws only.

### Video layout of game 1080

| Quarter | First board change | Last board change |
|---|---|---|
| Q1 | 0:23 | 17:13 |
| Q2 | 21:47 | 38:44 |
| Q3 | 55:02 | 70:00 |
| Q4 | 75:20 | 97:46 |

Halftime is roughly 39:00–54:00; the camera points at the stands for part of it.

### Accuracy (game 1086)

The hall scoreboard hangs on the left wall. The camera follows the play and mostly shows the
right half of the hall, so the board is in view in only 1075 of 4462 seconds (24%), often
cut at the left frame edge (hence `--cut`) or passing by during a pan (hence `--per-frame`:
frames that do not show the board are left out of the per-second maximum). Board layout:
`H 49-59 G` on top, period in the middle, game clock below; yellow-white LEDs; a one-digit
guest score is shown in the tens slot.

Consequences for `1086_freibeuter-humanas_timed.csv`:

- Extra columns `board_last_old_s` (last second the board was read with an earlier score) and
  `board_first_new_s` (first second it was read with this score or a later one). The board
  changed somewhere in between. When the board was out of view, several score changes fall in
  the same gap and `board_s` is only the earliest possible second (`board_last_old_s` + 1),
  not a measured time.
- 20 of the 80 timed made baskets are bracketed to 3 s or less (19 to 1 s); the median gap is
  66 s, the largest 269 s. Use `board_s` as a time only where the gap is small.
- `time_source` `before_board`: the video starts at about 9:10 in Q1, and the board is first
  seen at 61 s showing 2:7, so the first 5 events (up to 2:7) have no time.
- `time_source` `cut`: the basket happened in footage cut from the video; `eval/gate.py` leaves
  it out (`n_cut`). Checked by eye for the 12 baskets the AP7b pipeline missed, against the
  hard cuts of the camera model (`cuts` in `1086_pan.npz`) and the game clock on both sides:
  - B #15 FT, 49:64 (cut at 2740.6 s): the board shows 49:63 with 2:42 left before the cut and
    49:64 with 2:11 at 2776 s; 2741–2777 s is live play without a free-throw setup, and 31 s of
    game time in 36 s of video leave no room for one.
  - A #8 FT, 70:94 (cut at 4325.1 s): #8 stands at the free-throw line with 0:38.2 left, the
    next frame after the cut is live play, and the board then shows 70:94.
  - Not in cuts, so real misses: the three Q1 baskets of 243–474 s (cut at 245.2 s, but
    229 s of continuous video for 157 s of game time with visible stoppages), B #35 3P in
    2136–2236 s (continuous play incl. a free-throw setup), the two Q4 baskets of 2988–3174 s
    (the cut at 3079.5 s is the Q3/Q4 break; Q4 starts after it), A #8 2P in 3678–3716 s
    (the cut at 3714.8 s only removes a stoppage), and the baskets at 1238, 2728 and 2956 s
    (no cut near them).
- The scorer counts the board up in steps of one point; after a 3P the board shows each
  intermediate score for a fraction of a second. Once (46:59 → 49:59, around 2610 s) it showed
  48:59 for 2–3 s before 49:59.

| Check | Result |
|---|---|
| 30 random seconds with the board in view, read by eye (29 readable) | 29/29 match (one is in the 5 `before_board` events; the path has the same 2:7); the unreadable one is a second in which the board counts 38 → 40 |
| 10 score changes located by eye frame by frame (the lag baskets below) | `board_s` within 1 s of the first visible change in all 10 |
| Seed seconds on the final path | 58/58 (2 in the `before_board` state). The classifier is also trained on the seeds (`train_on_seeds`), so this check is not independent. |
| End of Q1 / Q2 / Q3 / Q4 on the board | Q1: 14:21 not seen in Q1 (last Q1 view 14:20 at 1:06 left), first seen at the start of Q2. Q2: 27:43 seen in the halftime break. Q3: 51:72 not seen (last Q3 view 51:69 with 14 s left; the 3P to 51:72 came after; first Q4 view 53:74). Q4: 73:94 seen with 13 s and 10 s left. All consistent with the sheet. |

#### Board lag (game 1086)

`1086_board_lag.csv`: 10 baskets at the left hoop, where hoop and board are in the same view
(Q2–Q4; in Q1 the board is hardly seen). Ball through the net found by eye in 0.05 s steps,
first change of the board in 0.1 s steps.

| | Lag (board − basket) |
|---|---|
| Median | 1.6 s (1.55) |
| Range | 1.2–2.8 s |
| Free throws (3) | 1.2, 1.8, 2.3 s |
| Field goals (7) | 1.2, 1.4, 1.4, 1.4, 1.7, 1.9, 2.8 s |

The lag to the final score of a 3P is about 1 s longer (the board counts up one point at a
time). The same measurement for game 1080 was not done: its video was not on this machine.

### Video layout of game 1086

| Quarter | First board change | Last board change |
|---|---|---|
| Q1 | (before 1:01) | 16:04 (earliest bound) |
| Q2 | 16:38 | 31:52 |
| Q3 | 33:53 | 49:49 (earliest bound) |
| Q4 | 49:50 (earliest bound) | 73:50 |

The video starts during Q1; the quarter breaks and most of halftime are cut.

### Board timing of games 1054, 1038, 1118 and 1044

Same scripts; each game has its own template and seeds JSON (`layout` documented in
`align_board.py`). Every alignment was checked on 30 random seconds read by eye (all match
after the fixes noted).

| Game | Board | Layout and options | Seeds | Made baskets bracketed to ≤3 s |
|---|---|---|---|---|
| 1054 | same hall board as 1086, in view only 6 % of the time | 1086 layout, `free_start` false | 53 | 7 of 73 (median gap 92 s; the last 11 makes come after the last board view at 3938 s) |
| 1118 | same as 1054, in view 8 %, first seen at 1150 s (Q2 7:08, 24:16) | 1086 layout | 39 | 7 of 46 (median 113 s); the 22 events before 1150 s are `before_board` (`ignore_before_s` in `games.yaml`) |
| 1038 | other hall: small red-yellow LED board (~55x45 px), in view ~60 % | own slots, `led_weights` r-b, `pin_seeds` (the digits are ~7 px wide; unpinned only 27 of 34 seeds were on the path) | 40, some with one score unreadable (`[76, null]`) | 37 of 74 (median 3.5 s) |
| 1044 | picture-in-picture inset of the hall board, always in view; the inset view shifts at halftime (~3570 s) and then cuts off the home tens digit | one template, seeds file and alignment per half (`_h1`, `_h2`; `seconds` window, H2 without the `At` slot and with `free_start`), outputs concatenated | 32 + 26 | 75 of 76 (median 1 s) |

Scorer corrections seen on the boards and left out of the seeds: 1054 at 274 s (8:10), 1118
at 1150 s and 1607 s (24:16, 32:19), 1044 at 4810 s (41:38 for a moment). The classifier
confuses 6/8, 0/3 and 9/10 on small digits; where it put a change several seconds off, an
extra pinned seed fixed it (1038, 1044 H1).

Game 1054, checked by eye on the video (2026-12-26): it cuts at 1567.7 s from Q2 4:47 (25:20)
straight into Q3 at about 10:00 (32:40; at 1597 s the board shows 32:43, Q3 9:37), so the 12
makes of Q2 4:47-0:00 are `cut`, the halftime break is not in the video (`half_s: 1568`, no
`break_s`) and the first Q3 basket (B #17 3P) lies in 1568-1597 s. The board is not seen after
3938 s (Q4 1:18, 69:74): the 15 rows after it have the bracket 3938 s to the video end
(4606 s). The camera cuts at 4106, 4473 and 4548 s in that minute could not be checked
against the clock, so some of these baskets may lie in cut footage. Gate on the same events:
recall 0.64 -> 0.85 (61/72), precision 0.81 -> 0.91, team 0.76 -> 0.74, shot 0.72 -> 0.69
(the wide last-minute bracket pairs its makes by order, not by time); the rerun from the
team stage with `half_s` gives the same numbers.

