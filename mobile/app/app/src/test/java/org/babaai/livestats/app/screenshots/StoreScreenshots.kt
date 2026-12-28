package org.babaai.livestats.app.screenshots

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import androidx.activity.ComponentActivity
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.github.takahirom.roborazzi.ExperimentalRoborazziApi
import com.github.takahirom.roborazzi.captureScreenRoboImage
import org.babaai.livestats.app.LiveStatsApp
import org.babaai.livestats.app.R
import org.babaai.livestats.app.game.GameClock
import org.babaai.livestats.app.game.Player
import org.babaai.livestats.app.game.TeamSetup
import org.babaai.livestats.app.ui.AppContent
import org.babaai.livestats.app.ui.AppViewModel
import org.babaai.livestats.app.detect.DetBox
import org.babaai.livestats.app.detect.DetectionFrame
import org.babaai.livestats.app.detect.LiveDetections
import org.babaai.livestats.app.ui.LiveStage
import org.babaai.livestats.app.ui.LocalPreviewStandIn
import org.babaai.livestats.app.video.FilmPhase
import org.babaai.livestats.app.video.FilmState
import org.babaai.livestats.app.video.FilmingController
import org.babaai.livestats.app.video.SegmentRecord
import org.babaai.livestats.app.video.VideoTimeline
import org.babaai.livestats.model.EventKind
import org.babaai.livestats.model.ShotType
import org.babaai.livestats.model.TeamSide
import kotlinx.coroutines.flow.MutableStateFlow
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File

/**
 * Google Play phone screenshots, rendered from the real screens on the JVM (Robolectric
 * native graphics + Roborazzi). Not part of the normal test run:
 *
 *     ./gradlew :app:testDebugUnitTest -PbabaScreenshots --tests '*StoreScreenshots*'
 *
 * writes store/graphics/screenshots/<lang>/0N_*.png|jpg. The screens are 9:16 (405 x 720 dp)
 * or 16:9 for the landscape filming screen, at 3x: 1215 x 2160 px. The camera cannot run
 * here, so a frame of a real game (src/test/resources/screenshots) is drawn where the
 * camera preview would be.
 */
@RunWith(AndroidJUnit4::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w405dp-h720dp-port-notnight-xxhdpi")
abstract class StoreScreenshots(private val lang: String) {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private val app get() = ApplicationProvider.getApplicationContext<LiveStatsApp>()
    private fun str(id: Int, vararg args: Any) = rule.activity.getString(id, *args)

    // ---- sample game: rosters with made-up names ----

    private val home = TeamSetup("Freibeuter 2010", 0xFF212121, listOf(
        Player(4, "Jonas K."), Player(5, "Malik B."), Player(7, "Tim R."), Player(8, "Leon S."),
        Player(9, "Finn H."), Player(10, "Paul W."), Player(11, "Noah D."), Player(13, "Emil F."),
        Player(14, "Ben A."), Player(21, "Elias G."), Player(23, "Max T."), Player(33, "Luca P."),
    ))
    private val away = TeamSetup("Oldenburger TB", 0xFFF4511E, listOf(
        Player(1, "Jannik O."), Player(3, "David L."), Player(6, "Moritz N."), Player(12, "Tom E."),
        Player(15, "Nils V."), Player(17, "Ole J."), Player(19, "Hannes C."), Player(22, "Kevin Z."),
        Player(24, "Felix B."), Player(30, "Erik M."),
    ))

    private data class Ev(val t: Double, val team: TeamSide, val kind: EventKind, val shot: ShotType, val player: Int)

    /** A whole game, Freibeuter 76 : 69 Oldenburg, deterministic. */
    private fun fullGame(until: Double = Double.MAX_VALUE): List<Ev> {
        val rnd = java.util.Random(1118)
        val scorers = mapOf(
            TeamSide.A to listOf(7, 7, 7, 23, 23, 23, 10, 10, 4, 4, 9, 11, 13, 21, 5, 33),
            TeamSide.B to listOf(12, 12, 12, 3, 3, 3, 22, 22, 15, 6, 17, 24, 1, 30),
        )
        val out = ArrayList<Ev>()
        var t = 30.0
        val target = mapOf(TeamSide.A to 76, TeamSide.B to 69)
        val pts = mutableMapOf(TeamSide.A to 0, TeamSide.B to 0)
        while (pts.values.sum() < 145) {
            t += 25 + rnd.nextInt(40)
            val side = if (pts[TeamSide.A]!! * 69 <= pts[TeamSide.B]!! * 76) TeamSide.A else TeamSide.B
            val left = target[side]!! - pts[side]!!
            if (left <= 0) continue
            val r = rnd.nextInt(100)
            val shot = when {
                r < 18 -> ShotType.FT
                r < 72 -> ShotType.P2
                else -> ShotType.P3
            }.let { if (it.points > left) ShotType.FT else it }
            val p = scorers[side]!![rnd.nextInt(scorers[side]!!.size)]
            val made = rnd.nextInt(100) < 52
            out += Ev(t, side, if (made) EventKind.MAKE else EventKind.MISS, shot, p)
            if (made) pts[side] = pts[side]!! + shot.points
        }
        return out.filter { it.t <= until }
    }

    private val gameS by lazy { fullGame().last().t }

    /** The game clock at [t] of the sample game (four quarters spread over it), stopped. */
    private fun clockAt(t: Double): GameClock {
        val played = (t / gameS * 2396).toLong()
        return GameClock(600, 300, 4, period = (played / 600).toInt() + 1, remainingMs = (600 - played % 600) * 1000)
    }

    /** The view model with the sample game open (game screen). */
    private fun vmWithGame(events: List<Ev>): AppViewModel {
        val vm = AppViewModel(app)
        vm.newGameDraft(home.name, away.name)
        vm.draft = vm.draft!!.copy(title = "Freibeuter 2010 – Oldenburger TB", date = "2026-12-21", home = home, away = away)
        vm.saveDraft(vm.draft!!, "")
        val g = vm.game!!
        events.forEach { e ->
            g.session.advanceTo(e.t)
            g.clock = clockAt(e.t)
            vm.add(e.team, e.kind, e.shot, e.player)
        }
        return vm
    }

    private fun show(vm: AppViewModel, previewStandIn: (@androidx.compose.runtime.Composable () -> Unit)? = null) {
        rule.mainClock.autoAdvance = false
        rule.setContent {
            CompositionLocalProvider(LocalPreviewStandIn provides previewStandIn) {
                AppContent(vm, onShare = {})
            }
        }
        settle()
    }

    private fun settle() {
        repeat(5) {
            rule.mainClock.advanceTimeBy(400)
            shadowOf(android.os.Looper.getMainLooper()).idle()
        }
    }

    @OptIn(ExperimentalRoborazziApi::class)
    private fun capture(name: String, jpeg: Boolean = false) {
        settle()
        val outDir = File(System.getProperty("baba.screenshotDir") ?: "build/screenshots", lang).apply { mkdirs() }
        val raw = File("build/screenshots-raw/$lang-$name.png").apply { parentFile!!.mkdirs() }
        captureScreenRoboImage(raw.path)
        // Play: exactly 9:16 or 16:9, no alpha channel. A wider phone (20:9) gets black bars.
        val src = BitmapFactory.decodeFile(raw.path)
        val land = src.width > src.height
        val unit = if (land) 16 else 9 // the width is a multiple of it, so the height is exact
        val minW = if (land) maxOf(src.width, (src.height * 16 + 8) / 9) else maxOf(src.width, (src.height * 9 + 15) / 16)
        val w = (minW + unit - 1) / unit * unit
        val h = if (land) w * 9 / 16 else w * 16 / 9
        check(h >= src.height && (if (land) w * 9 == h * 16 else w * 16 == h * 9)) { "$name: ${w}x$h" }
        val rgb = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
        Canvas(rgb).apply {
            drawColor(android.graphics.Color.BLACK)
            drawBitmap(src, ((w - src.width) / 2).toFloat(), ((h - src.height) / 2).toFloat(), null)
        }
        rgb.setHasAlpha(false)
        File(outDir, if (jpeg) "$name.jpg" else "$name.png").outputStream().use { out ->
            rgb.compress(if (jpeg) Bitmap.CompressFormat.JPEG else Bitmap.CompressFormat.PNG, 90, out)
        }
        raw.delete()
    }

    // ---- the live screen in its stages (landscape; a 20:9 phone, padded to 16:9) ----

    /**
     * A frame of a real game (1118, 875 s; all heads made unrecognisable) and what the shipped
     * detector's weights find in it at 640 px: not touched up, only scaled to the analysis size.
     */
    private val picture by lazy {
        javaClass.classLoader!!.getResourceAsStream("screenshots/game_frame_875s.jpg")!!.use { BitmapFactory.decodeStream(it) }
    }
    private val found = listOf(
        listOf(2f, .88f, 226f, 441f, 371f, 846f), listOf(2f, .85f, 625f, 429f, 739f, 767f), listOf(2f, .73f, 997f, 444f, 1092f, 681f),
        listOf(0f, .66f, 717f, 297f, 757f, 342f), listOf(2f, .52f, 590f, 375f, 634f, 559f), listOf(0f, .48f, 1839f, 386f, 1883f, 419f),
        listOf(2f, .46f, 816f, 382f, 860f, 532f), listOf(2f, .39f, 1089f, 444f, 1144f, 606f), listOf(2f, .36f, 781f, 398f, 824f, 536f),
        listOf(1f, .32f, 683f, 273f, 705f, 301f), listOf(2f, .27f, 1371f, 473f, 1412f, 542f), listOf(2f, .25f, 995f, 417f, 1055f, 601f),
    ).map { (c, conf, l, t, r, b) -> DetBox(c.toInt(), conf, l / 1.5f, t / 1.5f, r / 1.5f, b / 1.5f) }
    private operator fun List<Float>.component6() = this[5]

    /** The live screen in the third quarter with the camera "open" (it cannot run on the JVM). */
    private fun live(phase: FilmPhase): AppViewModel {
        shadowOf(app).grantPermissions(android.Manifest.permission.CAMERA, android.Manifest.permission.POST_NOTIFICATIONS)
        val all = fullGame()
        val upTo = all[all.size * 62 / 100].t
        val vm = vmWithGame(all.filter { it.t <= upTo })
        val g = vm.game!!
        g.clock = clockAt(upTo + 12).start(System.currentTimeMillis())
        vm.showStage(LiveStage.PICTURE)
        vm.goLive()
        LiveDetections.publish(DetectionFrame(found, 1280, 720, 0f, 0f, ""))
        show(vm) { Image(picture.asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.Fit) }
        // the framing help is for setting up the tripod
        tap("camera_settings"); tap("guide"); tap("camera_settings")
        film(vm, phase)
        return vm
    }

    private fun film(vm: AppViewModel, phase: FilmPhase) {
        @Suppress("UNCHECKED_CAST")
        val state = FilmingController::class.java.getDeclaredField("_state").apply { isAccessible = true }.get(vm.filming)
            as MutableStateFlow<FilmState>
        if (phase == FilmPhase.RECORDING) {
            val now = android.os.SystemClock.elapsedRealtimeNanos()
            val timeline = VideoTimeline(listOf(0, 1).map { SegmentRecord(it, "s$it.mp4", it * 600.0, 600.0, 0L, 1L, endReason = "split") })
            timeline.segmentStarted("s3.mp4", now, 2L)
            timeline.status(now, 214_000_000_000L)
            FilmingController::class.java.getDeclaredField("timeline").apply { isAccessible = true }.set(vm.filming, timeline)
        }
        state.value = FilmState(phase = phase, gameId = vm.game!!.setup.id, segmentIndex = 2, segmentCount = 3, secondsLeft = 9600,
            zoom = 1f, minZoom = 0.6f, maxZoom = 10f, fps = 30, width = 1920, height = 1080, analysis = true)
        settle()
    }

    private fun fillReplay(vm: AppViewModel) {
        val jpg = java.io.ByteArrayOutputStream().also { Bitmap.createScaledBitmap(picture, 1280, 720, true).compress(Bitmap.CompressFormat.JPEG, 70, it) }.toByteArray()
        val now = System.currentTimeMillis()
        for (i in 0..290) vm.filming.replay.add(now - 29_000 + i * 100L, jpg)
    }

    private fun tap(tag: String) { rule.onNodeWithTag(tag).performClick(); settle() }

    @Test
    @Config(qualifiers = "+w915dp-h412dp-land")
    fun s01_live() {
        val vm = live(FilmPhase.READY)
        capture("01_picture", jpeg = true)
        walk("picture")
        tap("quickadd_team_A"); walk("add_type")
        tap("quickadd_MAKE_P2"); walk("add_player")
        rule.onNodeWithText("Tim R.").performClick(); settle(); walk("added")
        film(vm, FilmPhase.RECORDING)
        capture("04_recording", jpeg = true)
        walk("recording")
        tap("stage_LIVE"); walk("stop")
        rule.onNodeWithText(str(R.string.cancel)).performClick()
        film(vm, FilmPhase.READY)
        tap("stage_LIVE")
        capture("02_live")
        walk("live")
    }

    @Test
    @Config(qualifiers = "+w915dp-h412dp-land")
    fun s03_replay() {
        val vm = live(FilmPhase.READY)
        fillReplay(vm)
        tap("replay_open")
        vm.replay!!.playing = false
        vm.replay!!.index = 209
        capture("03_replay", jpeg = true)
        walk("replay")
        tap("replay_enter")
        walk("replay_enter")
        vm.filming.setBuffering(false)
    }

    /** Screens for the clickable tour (build/walkthrough, German only). */
    @OptIn(ExperimentalRoborazziApi::class)
    private fun walk(name: String) {
        if (lang != "de") return
        settle()
        captureScreenRoboImage("build/walkthrough/$name.png")
    }

    @Test
    fun walkthroughPortrait() {
        if (lang != "de") return
        val vm = vmWithGame(fullGame(until = 1000.0))
        show(vm)
        walk("game")
        vm.go(org.babaai.livestats.app.ui.Screen.HOME); walk("home")
        rule.onNodeWithTag("about").performClick(); walk("about")
    }

    // ---- 2: game setup ----

    @Test
    fun s02_setup() {
        val vm = AppViewModel(app)
        vm.newGameDraft(home.name, away.name)
        vm.draft = vm.draft!!.copy(date = "2026-12-21", home = home, away = away)
        show(vm)
        capture("07_setup"); walk("setup")
    }

    // ---- 5: game setup, further down: away roster, quarter length, video settings ----

    @Test
    fun s05_setup_rules() {
        val vm = AppViewModel(app)
        vm.newGameDraft(home.name, away.name)
        vm.draft = vm.draft!!.copy(date = "2026-12-21", home = home, away = away)
        show(vm)
        rule.mainClock.autoAdvance = true
        rule.onNodeWithText(str(R.string.save_setup)).performScrollTo()
        rule.mainClock.autoAdvance = false
        walk("setup_rules")
    }

    // ---- 6: the team sheet with the roster (jersey numbers, at most 12) ----

    @Test
    fun s06_roster() {
        val vm = AppViewModel(app)
        vm.newGameDraft(home.name, away.name)
        // the away team with 10 of 12 numbers
        vm.draft = vm.draft!!.copy(date = "2026-12-21", home = home, away = away)
        show(vm)
        rule.mainClock.autoAdvance = true
        // the team sheet: name, colour, roster
        rule.onNodeWithTag("team_edit_B").performClick()
        rule.waitForIdle()
        rule.mainClock.autoAdvance = false
        capture("08_roster"); walk("roster")
    }

    // ---- 3: action log with the correction sheet ----

    @Test
    fun s03_correction() {
        val events = fullGame(until = 1000.0)
        val vm = vmWithGame(events)
        val g = vm.game!!
        // one recent entry corrected (player), one deleted: as after a few fixes
        val live = g.session.events.filter { !it.deleted }
        live[live.size - 3].let { le -> vm.edit(le.event.id, le.event.copy(player = if (le.event.team == TeamSide.A) 23 else 22)) }
        vm.delete(live[live.size - 5].event.id)
        show(vm)
        val pick = events[events.size - 2] // the log shows the latest on top
        rule.onNodeWithText(vm.game!!.session.events.first { it.event.timeS == pick.t }.event.timeLabel()).performClick()
        capture("05_correction"); walk("correction")
    }

    // ---- 4: box score after the game ----

    @Test
    fun s04_boxscore() {
        val vm = vmWithGame(fullGame())
        vm.game!!.clock = GameClock(600, 300, 4, period = 4, remainingMs = 0)
        show(vm)
        rule.onNodeWithText(str(R.string.tab_box)).performClick()
        capture("06_boxscore"); walk("boxscore")
    }
}

@Config(qualifiers = "+de")
class StoreScreenshotsDe : StoreScreenshots("de")

@Config(qualifiers = "+en")
class StoreScreenshotsEn : StoreScreenshots("en")
