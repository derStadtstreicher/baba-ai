# BABA.AI – Basketball Analytics In-Game

BABA.AI turns a phone on a tripod into a statistics desk for amateur basketball. The Android app
films the game, keeps score, clock and quarters, and records every shot per player with a few taps;
on-device detection marks ball, hoops and players in the live picture. A PC pipeline reads the
same video afterwards and extracts made and missed shots, teams and jersey numbers automatically.

A project of FREIBEUTER 2010 e.V., Berlin. Free, no ads, no tracking.
Google Play: https://play.google.com/store/apps/details?id=baba.ai

## Contents

| Folder | What |
|---|---|
| `mobile/app` | Android app (Kotlin, Jetpack Compose, CameraX, LiteRT), see `mobile/app/README.md` |
| `mobile/core`, `mobile/ui-common` | shared game model, event log, export, UI pieces |
| `mobile/app/app/src/main/assets/detect/` | the on-device detector (YOLO26n, TFLite, 384 x 640) |
| `mobile/app/tools/export_detector.py` | how that TFLite file is made from the PyTorch weights |
| `baba_stats` | PC pipeline: detection, camera and court calibration, hoop pass, events, tracking, teams, jersey numbers |
| `eval` | evaluation tools (gate, replay, sheet parsing); the game ground truth itself is not published |
| `tests` | pytest suite of the pipeline |
| `halls` | court geometry of the halls we play in |
| `docs` | pipeline contracts, framework notes, how to add a game |

## Build

App: `cd mobile/app && ./gradlew :app:assembleDebug` (JDK 17, Android SDK 36). Release builds need
your own signing key (`mobile/app/README.md`).

Pipeline: Python 3.11, `pip install -r requirements-pipeline.txt`, then `pytest`.

## Not in this repository

Game videos, training images, the labelled game data (score sheets, jersey numbers) and the
PyTorch training weights stay private: they show or describe identifiable players, many of them
minors. The tests use synthetic court drawings instead of real game frames
(`mobile/app/app/src/test/resources/screenshots/`).

Action recognition data: [SpaceJam](https://github.com/simonefrancia/SpaceJam) by Simone Francia
(about 32,560 labelled basketball examples). Not included here; please download it from the original
repository.

## Licence

GNU Affero General Public License v3.0, see `LICENSE`. The detector is trained with Ultralytics
YOLO (AGPL-3.0). Fonts: Archivo and IBM Plex Sans, SIL Open Font License 1.1
(`mobile/app/app/src/main/assets/licenses/`).
