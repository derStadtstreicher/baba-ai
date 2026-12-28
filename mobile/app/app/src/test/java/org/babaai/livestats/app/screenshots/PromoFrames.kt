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
import androidx.compose.ui.test.SemanticsNodeInteraction
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.github.takahirom.roborazzi.ExperimentalRoborazziApi
import com.github.takahirom.roborazzi.captureScreenRoboImage
import java.io.File
import kotlinx.coroutines.flow.MutableStateFlow
import org.babaai.livestats.app.LiveStatsApp
import org.babaai.livestats.app.R
import org.babaai.livestats.app.game.GameClock
import org.babaai.livestats.app.game.LiveGame
import org.babaai.livestats.app.game.Player
import org.babaai.livestats.app.game.TeamSetup
import org.babaai.livestats.app.ui.AppContent
import org.babaai.livestats.app.ui.AppViewModel
import org.babaai.livestats.app.ui.LocalPreviewStandIn
import org.babaai.livestats.app.video.FilmPhase
import org.babaai.livestats.app.video.FilmState
import org.babaai.livestats.app.video.FilmingController
import org.babaai.livestats.app.video.SegmentRecord
import org.babaai.livestats.app.video.VideoTimeline
import org.babaai.livestats.model.EventKind
import org.babaai.livestats.model.ShotType
import org.babaai.livestats.model.TeamSide
import org.babaai.livestats.model.formatClock
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/**
 * Frames for the Play Store promo video, from the real screens like [StoreScreenshots]:
 *
 *     ./gradlew :app:testDebugUnitTest -PbabaScreenshots --tests '*PromoFrames*'
 *     python3 store/video/make_promo.py
 *
 * Each scene writes app/build/promo/<lang>/<scene>_NN.png and <scene>.txt with one line per
 * frame: file, x and y of the tap that follows it (or "- -").
 */
@RunWith(AndroidJUnit4::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w405dp-h720dp-port-notnight-xhdpi")
abstract class PromoFrames(private val lang: String) {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private val app get() = ApplicationProvider.getApplicationContext<LiveStatsApp>()
    private fun str(id: Int, vararg args: Any) = rule.activity.getString(id, *args)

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

    /** The view model with the sample game open (game screen). */
    private fun vmWithGame(events: List<Ev>): AppViewModel {
        val vm = AppViewModel(app)
        vm.newGameDraft(home.name, away.name)
        vm.draft = vm.draft!!.copy(title = "Freibeuter 2010 – Oldenburger TB", date = "2026-12-21", home = home, away = away)
        vm.saveDraft(vm.draft!!, "")
        val g = vm.game!!
        events.forEach { e ->
            g.session.advanceTo(e.t)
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

    private lateinit var scene: String
    private val lines = ArrayList<String>()

    @OptIn(ExperimentalRoborazziApi::class)
    private fun frame(tap: SemanticsNodeInteraction? = null) {
        settle()
        val name = "%s_%02d.png".format(scene, lines.size)
        val dir = File("build/promo/$lang").apply { mkdirs() }
        captureScreenRoboImage(File(dir, name).path)
        val at = tap?.fetchSemanticsNode()?.boundsInRoot?.center
        lines += "$name ${at?.x?.toInt() ?: "-"} ${at?.y?.toInt() ?: "-"}"
        File(dir, "$scene.txt").writeText(lines.joinToString("\n"))
        tap?.performClick()
    }

    /** The clock running (or stopped) with [s] seconds left, for the next frame. */
    private fun clock(g: LiveGame, vm: AppViewModel, period: Int, s: Double, running: Boolean = true) {
        g.clock = GameClock(600, 300, 4, period, (s * 1000).toLong(), if (running) System.currentTimeMillis() else null)
        vm.settleClock()
    }

    /** The recorder's state as while filming; the camera itself cannot run on the JVM. */
    private fun recording(vm: AppViewModel, videoS: Double) {
        val f = vm.filming
        val now = android.os.SystemClock.elapsedRealtimeNanos()
        val done = (videoS / 600).toInt()
        val timeline = VideoTimeline((0 until done).map { i ->
            SegmentRecord(i, "s${i + 1}.mp4", i * 600.0, 600.0, 0L, 1L, endReason = "split")
        })
        timeline.segmentStarted("s${done + 1}.mp4", now, 2L)
        timeline.status(now, ((videoS - done * 600.0) * 1e9).toLong())
        FilmingController::class.java.getDeclaredField("timeline").apply { isAccessible = true }.set(f, timeline)
        @Suppress("UNCHECKED_CAST")
        val state = FilmingController::class.java.getDeclaredField("_state").apply { isAccessible = true }.get(f)
            as MutableStateFlow<FilmState>
        state.value = FilmState(phase = FilmPhase.RECORDING, gameId = vm.game!!.setup.id, segmentIndex = done, segmentCount = done + 1,
            secondsLeft = 9600, zoom = 1f, minZoom = 0.6f, maxZoom = 10f, fps = 30, width = 1920, height = 1080)
    }

    private fun film(vm: AppViewModel) {
        vm.go(org.babaai.livestats.app.ui.Screen.FILM)
        val img = javaClass.classLoader!!.getResourceAsStream("screenshots/game_frame_900s.jpg")!!
            .use { BitmapFactory.decodeStream(it) }.asImageBitmap()
        show(vm) { Image(img, null, Modifier.fillMaxSize(), contentScale = ContentScale.Fit) }
    }

    private fun grant() = shadowOf(app).grantPermissions(android.Manifest.permission.CAMERA, android.Manifest.permission.POST_NOTIFICATIONS)

    @Test
    @Config(qualifiers = "+w915dp-h412dp-land")
    fun start() {
        scene = "start"; grant()
        val vm = vmWithGame(emptyList())
        recording(vm, 4.0); film(vm)
        frame()
        frame(rule.onNodeWithTag("quarter_start"))
        for (s in 600 downTo 597) { recording(vm, 604.0 - s); clock(vm.game!!, vm, 1, s.toDouble()); frame() }
    }

    @Test
    @Config(qualifiers = "+w915dp-h412dp-land")
    fun live() {
        scene = "live"; grant()
        val all = fullGame()
        val upTo = all[all.size * 62 / 100].t
        val vm = vmWithGame(all.filter { it.t <= upTo })
        val g = vm.game!!
        var s = 402
        fun tick() { s--; recording(vm, upTo + 19.0 + (402 - s)); clock(vm.game!!, vm, 3, s.toDouble()) }
        tick(); film(vm)
        frame(); tick()
        frame(rule.onNodeWithTag("quickadd_team_A")); tick()
        frame(rule.onNodeWithTag("quickadd_MAKE_P3")); tick()
        frame(rule.onAllNodesWithText("Tim R.")[0]); tick()
        frame(); tick(); frame(); tick()
        frame(rule.onNodeWithTag("undo")); tick()
        frame(); tick(); frame()
        check(g.setup.id == vm.game!!.setup.id)
    }

    @Test
    @Config(qualifiers = "+w915dp-h412dp-land")
    fun quarter() {
        scene = "quarter"; grant()
        val all = fullGame()
        val upTo = all[all.size * 74 / 100].t
        val vm = vmWithGame(all.filter { it.t <= upTo })
        fun at(period: Int, s: Double, v: Double) { recording(vm, upTo + v); clock(vm.game!!, vm, period, s) }
        at(3, 1.4, 20.0); film(vm)
        frame(); at(3, 0.7, 20.7)
        frame(rule.onNodeWithTag("quarter_finish"))
        frame(); frame(rule.onNodeWithTag("next_quarter"))
        for (s in 600 downTo 598) { at(4, s.toDouble(), 622.0 - s); frame() }
    }

    @Test
    fun box() {
        scene = "box"
        val vm = vmWithGame(fullGame())
        vm.game!!.clock = GameClock(600, 300, 4, period = 4, remainingMs = 0).endGame()
        show(vm)
        rule.onNodeWithText(str(R.string.tab_box)).performClick()
        frame()
    }

    @Test
    fun setup() {
        scene = "setup"
        val vm = AppViewModel(app)
        vm.newGameDraft(home.name, away.name)
        vm.draft = vm.draft!!.copy(date = "2026-12-21", home = home, away = away)
        show(vm)
        frame()
    }
}

@Config(qualifiers = "+de")
class PromoFramesDe : PromoFrames("de")

@Config(qualifiers = "+en")
class PromoFramesEn : PromoFrames("en")
