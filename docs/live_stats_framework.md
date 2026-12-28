# Live Basketball Statistics: Strategy and Framework

Goal: extract live statistics from basketball video. Count baskets, classify them as
free throw, 2-pointer or 3-pointer, and assign them to a team and a player (jersey
number). It must work with several hoops in the hall, other balls and spectators,
and it must not depend on a detection in every frame.

## Target product

- A **live statistics app for phones (iOS and Android)**. It records the statistics while
  the game is running.
- **Every event belongs to one player** (jersey number) and through the player to a team.
  Events now: made baskets as free throw, 2-pointer or 3-pointer. **Later: rebounds,
  assists and turnovers.**
- Running the live statistics produces a **record of all actions** (the action log). It is
  saved, and all statistics are computed from it.
- On the touchscreen of the running app a **simple menu corrects the latest actions or adds
  events** (section 7).
- **Prototype camera:** a centred position at medium height, as in our recordings (Staige
  hall cameras, 1080p). In the final stage the video may come from any position.
- Retraining needs videos. Users cannot be required to share them, so the app asks for
  consent ("help improve the app and share your data"); see "Data and labelling".

Status: an offline pipeline (`baba_stats/`, `docs/adding_a_game.md`) runs on recorded games
and is measured against the scoresheets of six games (`eval/`). It counts made baskets with
shot type and team. Jersey numbers are its weakest part. Live operation and the app are
not started. Everything below builds on the YOLO26 model (`yolo_model_report.md`).

## Starting point

| Area | Today | Gap |
|---|---|---|
| Detection | YOLO26n, classes `Hoop`, `Ball`, `Player`, 640/960 px | no referee class, no jersey numbers, ball in the net missed in about 10% of cases |
| Tracking | SORT for players and ball, IoU only | IDs switch on occlusion; ball is lost for several frames at the rim |
| Hoop | best detection per frame | side hoops and backboards in the background can be picked |
| Teams | jersey colour picked by hand in the GUI | referees and spectators can be assigned to a team |
| Scoring | ball passes the rim → +1 basket | no 2/3/FT, no player, no attempt/miss |
| Court | not modelled | no metres, no 3-point line, no court mask |

The camera in our videos (first `video/beuter_seg*.mp4`, 1280×720, 25 fps; now Staige hall
recordings of six games, 720p25 to 1080p60) stays in one place, centred at medium height,
and only pans. It shows about half the court, with spectators in the foreground and
other hoops on the side walls. The prototype assumes this camera position.

## Architecture

```
 video / stream
      │
 1 Ingest ── cut detection ── frame timestamps
      │
 2 Camera model ── hall calibration + pan tracking ──► image ↔ court (metres), court mask
      │
 3 Detection ── YOLO26 full frame ── high-res crop around each hoop
      │
 4 Tracking ── players (ByteTrack + appearance) ── ball (physics filter) ── hoops (fixed on court)
      │
 5 Identity ── team (colour clustering) ── jersey number (per-track voting) ── roster
      │
 6 Events ── possession ── shot attempt ── make/miss ── shot type ── shooter
      │
 7 Stats ── live overlay, event log (JSON), box score, shot chart
```

Each stage only uses the outputs of the stages above it. Events carry a confidence.
Uncertain events are flagged for review instead of being dropped or guessed.

## 1. Ingest

- Read files, RTMP/HLS streams or capture devices with PyAV or OpenCV. Keep the original
  timestamp of each frame so that statistics refer to game time, even when frames are skipped.
- **Cut detection** (broadcasts): a large change in the colour histogram between two frames
  means a camera cut or replay. Reset camera pose and tracks, and ignore replays for scoring.
- Decode, inference and event logic run in separate threads with small queues. When
  inference falls behind, drop frames rather than adding delay.

## 2. Camera model and court

This is the most important single building block. It turns many hard image problems
into simple geometric ones.

- **Hall calibration, once per hall:** click 4–8 court points (corners, free-throw line
  ends, centre line, 3-point line ends) on a reference frame. Result: a homography
  from image to court metres (FIBA: 28 × 15 m). Save it as YAML per hall.
- **Pan tracking:** the camera only rotates, so each frame relates to the reference frame by
  a homography. Estimate it with ORB/SIFT features and RANSAC on the background, masking
  players, the ball and the spectator area. Check it against the detected hoop positions.
  Broadcasts with zoom need court-line keypoints instead (see HoopVision), which is a later step.
- **What it provides:**
  - the **court mask**: only people standing inside the court lines, plus the bench area,
    can be players. This removes spectators and people in the background.
  - the **game hoops**: their position is known in court coordinates (1.575 m in front of the
    end lines, 3.05 m high). Side hoops on the walls never match it. The detector only
    confirms the hoop and refines its image position.
  - the **3-point line and free-throw line** in every frame, which shot classification needs.
  - player positions in metres, for later speed, distance and spacing statistics.
- A player's foot point is the bottom centre of the box. When the feet are hidden,
  estimate it from the box height and the previous position.

## 3. Detection

### Classes

Extend the dataset to: `Player`, `Referee`, `Ball`, `Hoop` (rim), `Backboard`, `Number`
(jersey or shorts digits).

- `Referee` keeps referees out of team and player statistics. Their grey/orange shirts
  are a clear visual cue.
- `Backboard` helps to find the right hoop and to fix the hoop's image position.
- `Number` boxes feed the jersey number recognition (section 5).

### Data (largest effect)

The training data are Roboflow images from many sources. Our own halls look different:
720p, compression, motion blur, a wide view, spectators in the foreground. Steps:

1. **Own frames:** sample 1000–2000 frames from our videos, mainly around shots, spread
   over games and halls. Pre-label them with the current model, then correct them in
   CVAT or Roboflow (much faster than labelling from scratch).
2. **Hard cases on purpose:**
   - ball in the net and behind the rim
   - balls in the warm-up rack or held by spectators
   - side hoops
   - spectators at the court edge
   - players in a cluster
3. **Hard negative mining:** run the model on whole games and collect frames with
   wrong-ball or wrong-hoop detections. Label them, and add frames without a game ball
   as negatives.
4. **Keep a separate test set from our own games** (other days than the training data).
   This replaces the Roboflow test split as the deciding measure.

### Model and training

- Train at **imgsz 960**. At 640 a ball is often only 8–12 px. The report shows +0.09 recall
  near the hoop from 640 to 960 at inference alone, and training at 960 should add to that.
- Check YOLO26s against YOLO26n. Measure fps at 960 on a phone; see "Live operation".
- Augmentations: motion blur and stronger scale changes. Also copy-paste: paste ball crops
  into the net region of hoop images, to multiply "ball in net" examples.

### Hoop crop: second pass at high resolution

The hoop positions are known (section 2). Each frame, cut a region of about 3× the hoop
box around each game hoop and run the detector on it at high resolution (or a separate
small ball-in-net model). In this crop a ball is 3–4× larger in pixels than in the full
frame. The cost is low, because the crop is small. It addresses the main weakness: the
ball in the net.

### Temporal help for the ball

- **Track-aware threshold:** a low-confidence ball candidate (0.10–0.30) is accepted if it
  lies on the predicted ball path. Today's hoop-zone threshold is a simple version of this.
- **Later option:** a ball heatmap model (TrackNet type) uses 3 consecutive frames and is
  much more robust for small, blurred balls. Training data would be our own ball labels.

## 4. Tracking

### Players

- Replace SORT with **ByteTrack** or **BoT-SORT** (`model.track(..., tracker="botsort.yaml")`
  in Ultralytics). Both use low-confidence detections to keep tracks alive, and BoT-SORT
  adds an appearance feature (ReID) and camera motion compensation.
- Pass the camera homography (section 2) to the tracker, so a pan is not mistaken for
  player motion.
- Only tracks whose foot point lies in the court mask count as players.
- **Long-term identity:** when a track is lost and a new one appears, link them by team,
  jersey number and court position (sports-SUSHI does this with jersey numbers). At most
  5 players per team are on court. Use that as a constraint.

### Ball

The ball needs its own tracker, not SORT with IoU (a fast ball barely overlaps between frames).

- **State filter:** Kalman filter with position, velocity and gravity in the image (later
  in court/3D coordinates). States: *held* (ball box inside or near a player box),
  *in flight* (free parabola), *bouncing*, *lost*.
- **Game ball selection:** with several ball candidates, score each one by:
  - distance to the predicted position
  - inside the court mask
  - moving, not static (rules out the warm-up rack and balls on the sideline)
  - near players or on a flight path

  The best candidate is the game ball. The others are ignored and logged.
- **Gaps:** if the ball is lost for a few frames, predict it with the filter. When it
  reappears, fill the gap with a fitted parabola. Shot detection works on this
  smoothed path, not on single detections.

### Hoops

- Each game hoop is a fixed object on the court. Average its image position over many
  frames (corrected by the pan homography), so it does not jump when a detection is
  missed or the ball hides the rim.
- Detections far from the expected position (side hoops, mini-hoops) are ignored.

## 5. Identity: team and jersey number

### Team

- Automatic instead of a manual colour choice: crop the upper body of each player track,
  compute a colour histogram (Lab) or a SigLIP embedding, and cluster it into 2 teams
  plus referees (K-means, as in the Roboflow basketball pipeline). Average over the
  track, so one bad frame does not change the team.
- Keep the manual colour choice as a fallback and for naming the teams.

### Jersey number

At 720p with a wide view, numbers are often only 15–25 px high. Expect that a number
can only be read in some frames. The strategy is to read rarely but reliably, and to
**vote over the whole track**:

1. **Find the number:** `Number` class in the detector (section 3), or a fixed region of the
   player box (upper back/chest, shorts) as a simple first step.
2. **Legibility filter:** a small classifier decides whether the crop is readable at all.
   Without it, blurred crops produce confident wrong readings (the approach of the
   jersey-number-pipeline paper).
3. **Read:** fine-tuned PARSeq (scene-text model) or a small VLM (SmolVLM2 with LoRA,
   as Roboflow does). The VLM was at 56% accuracy before fine-tuning, so fine-tuning on
   our own crops is necessary either way.
4. **Vote:** accumulate the readings per track, weighted by confidence. Assign a number
   once one value clearly leads.
5. **Constraints:** the roster (numbers per team from the scoresheet or entered before the
   game), numbers unique per team, at most 5 per team on court.
6. Numbers on shorts are read the same way; they are an extra observation for the same track.

## 6. Events

### Possession

The ball is *held* by the nearest player when it lies inside or close to their box for
several frames. Possession changes give passes, turnovers and the shooter, and later
rebounds (first holder after a missed shot) and assists (last pass before a made basket).

The scoresheet has no possession, rebounds, assists or turnovers. Their ground truth is
labelled by our own team (see "Data and labelling").

### Shot attempt

An attempt starts when the ball leaves a player (held → in flight) on an upward path
towards one of the two game hoops. A fitted parabola must pass the hoop region. The
**shooter** is the last holder, and the **release point** is the shooter's foot position on the court.

Pump fakes and passes do not reach the hoop region, so the trajectory check filters them out.

### Make or miss

Several independent signals, combined into one score:

1. **Trajectory:** the ball is above the rim, then below the rim, and inside the rim's width,
   within about 1 s. Missing frames are filled by the parabola (section 4).
2. **Ball in hoop crop:** the high-res hoop crop pass (section 3) sees the ball inside the net.
3. **Net motion:** frame difference in the net region below the rim. A make moves the net;
   a ball passing behind the rim barely does. This works even when the ball is not detected.
4. **Exit speed:** after a make the ball drops slowly through the net, then falls straight
   down under the hoop. A miss bounces off sideways or upwards.
5. **Later:** a small classifier on the sequence of hoop crops (made / missed), trained on
   the events collected by the rules above and corrected in review.

A make is counted when the combined score is high. In between, the event goes to review.

### Shot type

| Type | Rule |
|---|---|
| Free throw | release point within about 0.5 m of the free-throw line centre, **and** game situation: other players lined up along the lane, nobody within 1 m of the shooter, the ball given by the referee. Several attempts in a row from the same spot are a strong sign. |
| 3-pointer | release point outside the 3-point line (FIBA: 6.75 m from the point below the hoop, 6.60 m in the corners) |
| 2-pointer | every other made field goal |

Release points within about 0.3 m of the 3-point line are uncertain (the foot may be on
the line or hidden). Flag them, and use the scoreboard to decide.

### Scoreboard as a second source

When a scoreboard is visible (hall display or broadcast overlay), read it with OCR, using a
fixed region per hall or overlay. A score change of +1/+2/+3 for a team confirms the
basket and its type, and catches missed or false events. The video still provides the
shooter, the location and the time.

The hall scoreboard is typed in by hand. It **can be late**, by a whole possession or more
when the scorer forgets the latest basket, and **sometimes wrong** (corrections, typos).
Measured so far it was prompt (game 1086: 1.2–2.8 s after the basket; game 1038: no late
entries found), but a late board is the first thing to check when the gate misses baskets
near board changes. So it never gives the time of an event, only a latest possible time,
and it never overrides the video: it confirms or flags. The same holds for the ground truth: board
times are upper bounds of the basket times (`eval/README.md`, board lag).

## 7. Statistics and output

- **Action log** (JSON lines): time, event type, player number, team, court position,
  confidence, source (detected or entered by hand), edit history. It is the result of
  running the live statistics in the app and is saved with the game. All statistics are
  computed from this log, so a corrected event updates everything.
- **Live outputs:** score per team, points per player (FT / 2P / 3P made and attempted),
  shot chart; later rebounds, assists, turnovers, and possession, distance and speed.
- **Correction menu** on the touchscreen of the running app, built for one hand during play:
  the latest actions as a short list; tap one to change the player, team or shot type, or to
  delete it; a button to add an event (type, then player from the roster). Uncertain events
  are shown flagged, so the user confirms them with one tap. Every correction is kept in
  the log (who, when, old value) and is a training example (active learning).
- Export of the log and the box score (CSV/JSON) for other apps.

## Live operation on a phone

The app runs on iOS and Android, so the models run on the phone's neural engine (Core ML
on iOS, TensorFlow Lite / NNAPI on Android). The desktop GPU (GTX 1060) stays the
development and evaluation machine for the offline pipeline.

- Budget: 25 fps leaves 40 ms per frame. YOLO26n is about 14 ms + 8 ms post-processing at
  640 on the GTX 1060 (`yolo_model_report.md`); the phone numbers are still to be measured
  (export, quantisation to INT8/FP16, input size).
- Full frame every 2nd or 3rd frame. Trackers predict the frames in between.
- Hoop crops every frame (small, cheap), because made shots last only a few frames.
- Heavy parts run rarely and in the background: pose, jersey number reading and team
  clustering only on new or uncertain tracks. Their result is not needed in every frame.
- Heat and battery limit long sessions: a full game is about 1.5 h. Measure sustained fps,
  not peak fps.
- A delay of 1–2 s for confirmed events is acceptable. A make is only certain after the
  ball has passed the net anyway.

## Data and labelling

- **Ground truth for every critical detection problem is labelled by our own team**:
  jersey numbers, possession, rebounds, assists, turnovers, and hard cases of the detector.
  The workflow: spreadsheets with images in a shared Nextcloud folder, filled in in the
  browser or on a phone, several people at once (`tools/number_sheet.py`; game 1080's
  numbers were labelled this way). It scales by adding files and people.
- **Videos for retraining:** the app keeps the video of a session on the phone. Sharing it
  is opt-in: a short consent message ("help improve the app and share your data"). Without
  consent, only the user keeps the video. Shared videos and their action logs (with the
  user's corrections) become training and test data.
- **Split by game:** each game is either tune (methods and thresholds may be chosen on it)
  or holdout (measured only), `eval/games.yaml`. Labels of holdout games are test data only.

## Evaluation

mAP measures single images. The product needs event-level metrics:

| Metric | Meaning |
|---|---|
| Basket recall / precision | made baskets found / counted baskets that are correct |
| Shot type accuracy | FT / 2P / 3P correct among the correctly found baskets |
| Attribution accuracy | correct team, and correct player number |
| Score error | difference from the official final score and from each quarter's score |
| Review rate | share of events that needed manual review |

**Ground truth comes almost for free:** the official scoresheet of each game (German
leagues use the FIBA scoresheet) lists every point in its running score with the player
number, and marks free throws and 3-pointers. Together with the game clock (or the
video time at the end of each quarter) it gives the ground truth for counting, type and
player. Video times come from the hall scoreboard, which is late (section 6), so they are
upper bounds; the gate allows for the board lag. Six games are prepared (`eval/games.yaml`).
Rebounds, assists and turnovers are not on the scoresheet; their ground truth comes from
our own labelling.

## Roadmap

| Phase | Content | Done when |
|---|---|---|
| 0 | YOLO26 + new thresholds | done (`yolo_model_report.md`) |
| 1 | Ground truth: games from scoresheets as event lists; offline pipeline run and gate that compares events | done for five of six games (`eval/games.yaml`, `eval/gate.py`); 1044 open |
| 2 | Court calibration per hall, pan tracking, court mask, fixed game hoops | hoops and lines stay on target over a whole game |
| 3 | Tracking: ByteTrack/BoT-SORT for players, ball tracker with gap filling, game-ball selection | fewer ID switches; ball path continuous through the rim |
| 4 | Event engine: possession, attempt, make/miss (trajectory + net motion), shot type | basket recall and shot type accuracy on the ground-truth games |
| 5 | Data: own frames + referee/backboard/number classes, retrain at 960, hoop-crop pass | ball recall near the hoop on our own test set |
| 6 | Identity: automatic teams, jersey numbers with voting, roster | attribution accuracy per player |
| 7 | Mobile prototype: camera input, models on the phone (Core ML / TFLite), action log, correction menu | stable live run over a full game with ≤2 s event delay on a current phone |
| 8 | Consent and data return: opt-in video sharing, upload of video + action log | shared games flow into labelling and retraining |
| 9 | Possession, rebounds, assists, turnovers (own labels as ground truth) | attribution accuracy per player for each event type |
| 10 | Scoreboard OCR as a second source; other camera positions; broadcast support (zoom, cuts, court keypoints) | score error 0 on the ground-truth games |

Phases 2–4 give the largest gain. Phase 1 comes first, so that every later step can be measured.

## Code structure (proposal)

A new package. The existing apps remain until the new pipeline is better on the event metrics.

```
baba_stats/
  ingest.py      video/stream reading, timestamps, cut detection
  camera.py      hall calibration, pan homography, court mask, line geometry
  court.py       FIBA court model (lines, hoops, 3-point arc) in metres
  detect.py      YOLO26 full frame + hoop crop pass
  track.py       player tracker (ByteTrack/BoT-SORT), ball tracker, hoop tracker
  identity.py    team clustering, jersey number reading and voting
  events.py      possession, shot attempt, make/miss, shot type
  stats.py       event log → box score, shot chart
  output.py      overlay, JSON/WebSocket/CSV
  pipeline.py    wiring, threads, config
halls/<hall>.yaml  calibration, hoop positions, scoreboard region
eval/              ground-truth events per game, replay + metrics
```

## Risks

- **720p with a wide view** limits jersey number reading. Some numbers will stay unknown;
  then the event counts for the team only. A 1080p source would help a lot.
- **Only half the court is visible** in our videos. Shots on the far side during the pan
  can be missed. Check how the camera follows play over a whole game.
- **Foot position at the 3-point line** is uncertain in clusters. The scoreboard OCR resolves this.
- **Compute, heat and battery on the phone** may not allow every stage live. Fallbacks:
  run heavy stages less often, analysis a few seconds behind live, or let the user enter
  what the app could not decide (correction menu).
- **Few shared videos:** with opt-in consent, retraining data grows slowly. Our own
  recordings and labels remain the base.
- **Other camera positions** than centred and medium height (final stage) need new
  training data and a camera model without the pan-only assumption.

## Sources

- Roboflow: [Detect, track and identify basketball players](https://blog.roboflow.com/identify-basketball-players/) (RF-DETR, SAM2, SigLIP team clustering, SmolVLM2 numbers)
- Roboflow: [Jersey number recognition](https://blog.roboflow.com/jersey-number-recognition-for-sports/)
- Koshkina et al.: [A general framework for jersey number recognition](https://www.arxiv.org/pdf/2405.13896), code: github.com/mkoshkina/jersey-number-pipeline
- Koshkina et al.: [Long-term player tracking with jersey numbers (sports-SUSHI)](https://arxiv.org/html/2502.21242v1)
- Roboflow: [AI basketball shot evaluator](https://blog.roboflow.com/how-to-build-an-ai-basketball-shot-evaluator/)
- [HoopVision](https://github.com/mosmar99/HoopVision) (court homography for broadcasts)
- [Ultralytics trackers](https://docs.ultralytics.com/modes/track/) (ByteTrack, BoT-SORT)
