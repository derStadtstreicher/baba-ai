# BABA.AI (store app)

Android app for Google Play: films a basketball game with the phone's camera while the
operator records the statistics live. Kotlin, Jetpack Compose, Material 3, CameraX.
minSdk 26 (Android 8.0), target/compile SDK 36. German UI by default, English on English
phones. Product background: `docs/live_stats_framework.md` (branch `integration`).

The prototype that replays pipeline events is `mobile/android/`; both projects share
`mobile/core/` (event model, action log, box score, pipeline JSONL, game files; plain Kotlin)
and `mobile/ui-common/` (action log list, box score table, number grid, correction sheet).

## What it does

1. **Game setup**: title, date, home (= scoresheet team A) and away team (B) with name,
   jersey colour and roster (one line per player: number, optional name), video settings (30 or 60 fps, sound on/off, a new
   file every 5/10/15/20 min). "Reuse roster" offers the newest roster of every team name
   from earlier games. Saved per game; editable later.
2. **Filming** (button "Filmen und live mitschreiben"): rationale screen, then camera (+
   microphone if sound is on, + notifications on Android 13+). Landscape, screen kept on,
   system bars hidden. Back camera, 1080p (fallback lower), 16 Mbit/s at 30 fps, 24 Mbit/s at
   60 fps (60 only if the camera reports it, otherwise 30 with a notice), zoom 1.0 by
   default with chips (ultra-wide below 1.0 where the phone has it, 1.5x, 2x). The preview
   shows the whole recorded frame and a framing guide (tripod at mid-height at the centre
   line, both hoops in view). Record / Pause / Resume / Stop (with confirmation).
   - Segments: each file ends at the segment length (CameraX duration limit) and the next one
     starts at once; the gap between two files is a few hundred ms (not seamless; CameraX
     cannot hand over between files without a gap).
   - Files: MediaStore `Movies/BABA.AI/<game>/<game>_<yyyyMMdd-HHmmss>_sNN.mp4`.
   - Storage: estimated from the bit rate; a dialog before recording if less than 2 h fit,
     a warning below 20 min left, a clean stop below 300 MB.
   - Background: a foreground service (type camera, + microphone with sound) owns the camera,
     so the recording continues with the screen off or another app in front. Leaving the
     filming screen while recording keeps recording (the game screen offers "back to the
     running recording"); without a recording the camera is released.
   - "Live only" on the game screen (or no camera permission → "Stats only") runs the same
     overlay without camera: no video, only the event log.
3. **Live stats overlay**: score (team colours), a small countdown in the corner (tap =
   ±1 s / ±10 s, previous quarter) with the quarter flow: "Start quarter", "Pause" / "Resume",
   "Finish quarter" (also at 0:00), then "Start next quarter", "Start overtime" or "End game"
   (quarters 10 min, overtime 5 min), quick add on one side (team → FT/2P/3P made or ✗ missed → player;
   numbers show the names), the last 3 actions with Undo and tap-to-correct (the prototype's
   sheet) on the other side; "Swap sides" for left-handed use.
4. **After the game**: score, action log (tap to correct, "OK?" confirms), box score,
   optional quick add, Undo, export.
5. **Import** of pipeline events (home menu): `<game>_events.jsonl` + optional roster CSV,
   as in the prototype; all events are logged at once and can be corrected.

## Video time of an event

Every event entered while filming carries the pipeline fields plus:

| field | meaning |
|---|---|
| `time_s` | **session time**: position in the concatenation of the segment files in index order. Paused stretches are not in the files and take no time. |
| `frame` | `floor(time_s * fps)` at the session's nominal fps (`session.json` `fps`); null if no video. Phones may record a variable frame rate: match by `time_s`, read the real fps from the file. |
| `video_state` | `recording`; `paused` (filming paused: time_s is where the video resumes); `between_segments` (the ~0.3 s gap between files: time_s is the boundary); `off` (not filming: time_s is the end of the video so far, frame null) |
| `video_segment`, `video_segment_s` | file index in `session.json` and the position in that file |
| `quarter`, `game_clock_s`, `game_clock_running` | the operator's game clock (quarter 5 = first overtime; remaining seconds) |
| `wall_ms` | phone time of the tap |

The recorder reports the recorded duration of the current file now and then; between
reports the position is extrapolated with the monotonic clock (`video/VideoTimeline.kt`).
A corrected time (±1 s / ±5 s in the sheet) moves `frame` and the segment position too.

`<game>_session.json` (`baba.session.v1`): fps, requested fps, resolution, sound, zoom,
segment length, device, app version, and per segment `file`, `uri`, `start_s`,
`duration_s`, `end_s`, wall start/end, `end_reason` (`split`, `stopped`, `error:<code>`,
`interrupted` if the app died while recording: that file may be unreadable) and the pauses
(`segment_s`, `session_s`, wall start/end, `wall_s`). To get one video for the pipeline:

```bash
# files in index order, then
ffmpeg -f concat -safe 0 -i <(for f in *_s*.mp4; do echo "file '$PWD/$f'"; done) -c copy game.mp4
```

## Live stages, replay and detection

- One live screen, three stages switched at any time (`ui/LiveStages.kt`): **Live** (detected
  objects, no picture, nothing kept), **Picture** (camera picture with objects, last 30 s in
  memory), **Recording** (also saved as video; leaving it asks first). Log and clock run through.
  The stage is remembered, a recording never starts by itself. Without the camera permission
  the log is kept by hand. Microphone / storage permission is asked for at the first recording.
- Replay (`video/ReplayBuffer.kt`): about 10 JPEGs a second at 1280 x 720 from the analysis
  stream, at most 30 s and 48 MB (a hall picture takes about 130 KB, so 30 s are about 40 MB), never written to storage, also while recording. An event
  entered from the replay gets the time of the scene.
- Order: events entered live carry `scene_ms` (phone time of the scene); a game in which every
  event has it is sorted by it (`LogFold.ordered`), otherwise by `time_s`. Events without video
  time show quarter and game clock and are moved with "Earlier / Later" in the correction sheet.
- Detector: `assets/detect/baba_detect_384x640.tflite` (9.4 MB; `Hoop`, `Ball`, `Player`),
  exported from the pipeline's `weights/HBP_active.pt` (Ultralytics YOLO26n) with
  `tools/export_detector.py`; LiteRT 1.4.2, GPU delegate where allowed, else CPU. It runs on its
  own thread. No events are made from detections yet (`FrameAnalysis.sink`), so semi- and
  fully automatic logging is not offered. **Before a Play release: settle the model's AGPL licence.**
- Not measured on a phone yet: speed, heat, battery, and picture + recording + analysis together.

## Export

Share icon on the game screen: `<id>_events_corrected.jsonl` (pipeline schema with the
correction fields of the prototype, deleted events flagged), `<id>_actionlog.jsonl`,
`<id>_setup.json` (teams, colours, rosters with names, settings) and, for a filmed game,
`<id>_session.json`. The videos stay in the gallery; copy them from `Movies/BABA Live
Stats/<game>/` (USB, `adb pull /sdcard/Movies/BABA\ Live\ Stats/`).

## Build

Toolchain on this machine (HDD): JDK 17, Android SDK (platform 36, build-tools 36.0.0),
Gradle cache. `/media/stadtstreicher/Volume/android/env.sh` sets `JAVA_HOME`,
`ANDROID_HOME`, `GRADLE_USER_HOME`.

```bash
source /media/stadtstreicher/Volume/android/env.sh
cd mobile/app
./gradlew :app:testDebugUnitTest      # unit tests (also: ../android for the prototype)
./gradlew :app:assembleDebug          # app/build/outputs/apk/debug/app-debug.apk  (id ...app.debug)
./gradlew lint                        # 0 errors required (abortOnError)
./gradlew :app:bundleRelease          # app/build/outputs/bundle/release/app-release.aab  (Play upload)
./gradlew :app:assembleRelease        # app/build/outputs/apk/release/app-release.apk     (sideload test)
```

(or `/media/stadtstreicher/Volume/android/gw.sh mobile/app <tasks>`). The release build runs
R8 (minify) and resource shrinking; the rules are in `app/proguard-rules.pro` (no
reflection in the app; libraries bring their own rules). The mapping file for crash reports
is `app/build/outputs/mapping/release/mapping.txt` and goes into the bundle.

Promo video for the store listing: run `PromoFrames` (`-PbabaScreenshots --tests '*PromoFrames*'`), then
`python3 store/video/make_promo.py`.

After a release build: save `app-release.aab`, `app-release.apk` and `app-debug.apk` in
`/media/stadtstreicher/Volume/android/builds/<date-time>_<commit>_v<version>/`, push the commit, then run
`./publish-build.sh <that folder>`. It puts the AAB and APK on GitHub Releases for the other machine.

Version: `appVersionCode` / `appVersionName` in `app/build.gradle.kts`; raise the code for
every upload. The application id is set in the same file (`playApplicationId`), once.

## Install with adb

```bash
adb devices
adb install -r app/build/outputs/apk/debug/app-debug.apk        # debug, installs as baba.ai.debug
adb install -r app/build/outputs/apk/release/app-release.apk    # release, signed with the upload key
adb logcat -s Filming FilmingService                            # recorder log
adb shell run-as baba.ai.debug ls files/games  # game files (debug build only)
```

For an AAB on a device use bundletool (`build-apks --connected-device`, `install-apks`), or
the Play internal testing track.

## Signing

- Upload key: `/media/stadtstreicher/Volume/android/keys/baba-upload.jks` (PKCS12, RSA 4096,
  alias `baba-upload`, valid 10 000 days), password in
  `/media/stadtstreicher/Volume/android/keys/keystore.properties` (`storeFile`,
  `storePassword`, `keyAlias`, `keyPassword`; mode 600). Both are outside the repository and
  ignored by `.gitignore` (`*.jks`, `keystore.properties`).
- The build finds the properties file through the Gradle property
  `babaUploadKeystoreProperties` (set in `~/.gradle/gradle.properties`; the build script
  reads that file itself as well, because `GRADLE_USER_HOME` points to the HDD) or the
  environment variable `BABA_UPLOAD_KEYSTORE_PROPERTIES`. Without it the release build is
  signed with the debug key and Gradle prints a warning; the Play Console rejects such a
  bundle.
- Google Play App Signing: Google creates and keeps the **app signing key**; this key is
  only the **upload key**. If it is lost or leaked, the account owner asks Play support to
  reset it (new upload key, no change for users).
- Check a bundle: `$JAVA_HOME/bin/jarsigner -verify -verbose:summary -certs app/build/outputs/bundle/release/app-release.aab`
  ("CN=BABA Live Stats upload key", made before the rename).

## What to back up

1. `/media/stadtstreicher/Volume/android/keys/` (the `.jks` **and** `keystore.properties`) —
   to a second medium, e.g. an encrypted USB stick or a password manager; not to the repo.
2. The Play Console account access (2-step verification, recovery codes).
3. Nothing else is secret: the source is in git, the toolchain can be reinstalled.

## Store screenshots

`store/graphics/screenshots/<de|en>/` holds the Play phone screenshots (1215 x 2160 px, 9:16;
the live screen 2752 x 1548, 16:9). They are the real Compose screens rendered on the JVM
by Robolectric (native graphics) and Roborazzi, test-only dependencies; no phone needed:

```bash
./gradlew :app:testDebugUnitTest -PbabaScreenshots --tests '*StoreScreenshots*'
```

`app/src/test/.../screenshots/StoreScreenshots.kt` builds a sample game (made-up player
names) and taps through the screens. The camera cannot run there: a frame of a real game
(`app/src/test/resources/screenshots/`) is drawn where the camera preview would be
(`LocalPreviewStandIn`, null in the app), and the recorder's state is set as while
filming. Without `-PbabaScreenshots` the normal test run skips them.

## Code (`app/src/main/java/org/babaai/livestats/app/`)

- `game/` plain Kotlin, unit-tested: `GameSetup` (teams, rosters, `RosterText`,
  `RosterLibrary`), `GameClock`, `SetupJson`, `LiveGame` (event stamping, `ExportBundle`),
  `GameRepo` (files per game: `setup.json`, `clock.json`, `session.json` next to the core
  `game.json` / `log.jsonl`).
- `video/` `VideoTimeline` (segments, pauses, video time; unit-tested), `SessionRecord`
  (`session.json`), `StorageBudget`, `FilmingController` (CameraX recorder, segments,
  storage watch), `FilmingService` (foreground service), `FrameAnalyzer` (seam for later
  on-device detection: an `ImageAnalysis` use case bound only when `FrameAnalysis.enabled`
  and an analyzer are set; off, no model ships).
- `ui/` Compose screens: `HomeScreen` (+ import), `SetupScreen`, `GameScreen`, `FilmScreen`
  (preview, overlay, permissions), `QuickAdd`, `AppViewModel`.
- `store/` Play listing texts, privacy policy, data safety and content rating answers,
  release checklist, 512 px icon.

## Not verified

No phone or emulator was available while this was written: the camera, the recorder,
the foreground service, permissions, the overlay layout and the R8 release build at runtime
are compiled and linted but **never run**. Test on real phones before any upload
(`store/RELEASE_CHECKLIST.md`, section 5).
