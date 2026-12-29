package org.babaai.livestats.app

import android.Manifest
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import androidx.activity.ComponentActivity
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.assertTextEquals
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.longClick
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.github.takahirom.roborazzi.ExperimentalRoborazziApi
import com.github.takahirom.roborazzi.captureScreenRoboImage
import kotlinx.coroutines.flow.MutableStateFlow
import org.babaai.livestats.app.detect.DetBox
import org.babaai.livestats.app.detect.DetectionFrame
import org.babaai.livestats.app.detect.DetectorModel
import org.babaai.livestats.app.detect.LiveDetections
import org.babaai.livestats.app.game.Player
import org.babaai.livestats.app.ui.AppContent
import org.babaai.livestats.app.ui.AppViewModel
import org.babaai.livestats.app.ui.LiveStage
import org.babaai.livestats.app.ui.LocalPreviewStandIn
import org.babaai.livestats.app.video.FilmPhase
import org.babaai.livestats.app.video.FilmState
import org.babaai.livestats.app.video.FilmingController
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.ByteArrayOutputStream

/** The stages live / picture / recording and the replay, tapped through on a common and a small phone (no camera on the JVM). */
@RunWith(AndroidJUnit4::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
abstract class LiveStagesTest(private val size: String) {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()
    private val app get() = ApplicationProvider.getApplicationContext<LiveStatsApp>()
    private lateinit var picture: Bitmap

    @Suppress("UNCHECKED_CAST")
    private fun film(phase: FilmPhase) {
        val f = FilmingController::class.java.getDeclaredField("_state").apply { isAccessible = true }.get(app.filming) as MutableStateFlow<FilmState>
        f.value = FilmState(phase = phase, gameId = f.value.gameId, secondsLeft = 9600, minZoom = 0.6f, maxZoom = 10f, analysis = true)
        settle()
    }

    private fun settle() = repeat(4) {
        rule.mainClock.advanceTimeBy(400)
        shadowOf(android.os.Looper.getMainLooper()).idle()
    }

    private fun tap(tag: String) { rule.onNodeWithTag(tag).assertIsDisplayed().performClick(); settle() }

    @OptIn(ExperimentalRoborazziApi::class)
    private fun shot(name: String) = captureScreenRoboImage("build/live-stages/$size-$name.png")

    @Before
    fun setUp() {
        picture = javaClass.classLoader!!.getResourceAsStream("screenshots/game_frame_875s.jpg")!!.use { BitmapFactory.decodeStream(it) }
        LiveDetections.publish(DetectionFrame(listOf(
            DetBox(DetectorModel.HOOP, 0.9f, 60f, 250f, 110f, 300f), DetBox(DetectorModel.HOOP, 0.8f, 1180f, 250f, 1230f, 300f),
            DetBox(DetectorModel.BALL, 0.7f, 640f, 330f, 656f, 346f), DetBox(DetectorModel.PLAYER, 0.8f, 500f, 330f, 545f, 450f),
            DetBox(DetectorModel.PLAYER, 0.8f, 700f, 340f, 745f, 460f)), 1280, 720, 31f, 12f, "GPU"))
    }

    @After
    fun tearDown() { LiveDetections.clear(); app.filming.setBuffering(false) }

    private fun start(): AppViewModel {
        shadowOf(app).grantPermissions(Manifest.permission.CAMERA)
        val vm = AppViewModel(app)
        vm.newGameDraft("Heim", "Gast")
        val d = vm.draft!!
        vm.saveDraft(d.copy(home = d.home.copy(players = listOf(Player(7, "Tim"), Player(9, "Ali")))), "Test")
        vm.goLive()
        rule.mainClock.autoAdvance = false
        rule.setContent {
            CompositionLocalProvider(LocalPreviewStandIn provides {
                Image(picture.asImageBitmap(), "standin", Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
            }) { AppContent(vm, onShare = {}) }
        }
        settle()
        film(FilmPhase.READY)
        return vm
    }

    private fun basket(name: String) {
        tap("quickadd_team_A"); tap("quickadd_MAKE_P2")
        rule.onNodeWithText(name).performClick(); settle()
    }

    private fun fillBuffer() {
        val jpg = ByteArrayOutputStream().also { picture.compress(Bitmap.CompressFormat.JPEG, 60, it) }.toByteArray()
        val now = System.currentTimeMillis()
        for (i in 0..250) app.filming.replay.add(now - 25_000 + i * 100L, jpg)
    }

    private fun pick(stage: LiveStage) { tap("stage_button"); tap("stage_${stage.name}") }

    @Test
    fun stagesKeepTheLog() {
        val vm = start()
        assertEquals(LiveStage.LIVE, vm.stage)
        rule.onNodeWithTag("replay_open").assertDoesNotExist()
        shot("1-picture")
        tap("stage_button")
        rule.onNodeWithTag("stage_LIVE").assertIsSelected()
        shot("2-live")
        tap("stage_button")
        rule.onNodeWithTag("stage_menu").assertDoesNotExist()
        basket("Tim")

        // 30s keeps the last seconds for the replay, LIVE drops them
        pick(LiveStage.BUFFER)
        fillBuffer()
        assertTrue(app.filming.replay.size > 0)
        rule.onNodeWithTag("replay_open").assertIsDisplayed()
        pick(LiveStage.LIVE)
        assertEquals("no picture is kept in stage live", 0, app.filming.replay.size)
        rule.onNodeWithTag("replay_open").assertDoesNotExist()
        basket("Ali")
        assertEquals(4, vm.game!!.score(org.babaai.livestats.model.TeamSide.A))

        // a recording runs: leaving it asks first, then goes to the stage tapped
        film(FilmPhase.RECORDING)
        tap("stage_button")
        rule.onNodeWithTag("stage_RECORDING").assertIsSelected()
        shot("3-recording")
        tap("stage_LIVE")
        assertTrue("still recording until confirmed", app.filming.state.value.recording)
        tap("stop_confirm")
        film(FilmPhase.READY)
        assertEquals(LiveStage.LIVE, vm.stage)
        assertEquals(4, vm.game!!.score(org.babaai.livestats.model.TeamSide.A))
        film(FilmPhase.OPENING)
        tap("stage_button")
        rule.onNodeWithTag("stage_RECORDING").assertIsNotEnabled()
        tap("stage_button")

        // not remembered: leaving the screen or a new start opens LIVE again
        vm.showStage(LiveStage.BUFFER)
        assertEquals(LiveStage.LIVE, AppViewModel(app).stage)
        vm.go(org.babaai.livestats.app.ui.Screen.HOME)
        assertEquals(LiveStage.LIVE, vm.stage)
    }

    /** The framing help is off until switched on in the camera panel, and the choice is remembered. */
    @Test
    fun framingGuideIsOptIn() {
        val vm = start()
        val hint = app.getString(R.string.guide_text).lines().first()
        rule.onNodeWithText(hint, substring = true).assertDoesNotExist()
        tap("camera_settings"); tap("guide"); tap("camera_settings")
        rule.onNodeWithText(hint, substring = true).assertIsDisplayed()
        assertTrue(vm.showGuide && AppViewModel(app).showGuide)
        tap("camera_settings"); tap("guide")
        assertTrue(!AppViewModel(app).showGuide)
    }

    /** The buttons have no text: a tap or holding one names it at the bottom, holding does nothing else. */
    @Test
    fun glyphsAreNamed() {
        val vm = start()
        rule.onNodeWithTag("camera_panel").assertDoesNotExist()
        rule.onNodeWithTag("camera_settings").performTouchInput { longClick() }; settle()
        rule.onNodeWithTag("button_hint").assertTextEquals(app.getString(R.string.camera_settings))
        rule.onNodeWithTag("camera_panel").assertDoesNotExist()
        repeat(3) { settle() }
        rule.onNodeWithTag("button_hint").assertDoesNotExist()
        tap("camera_settings")
        rule.onNodeWithTag("camera_panel").assertIsDisplayed()
        shot("6-camera")
        val left = rule.onNodeWithTag("undo").getUnclippedBoundsInRoot().left
        tap("swap_sides")
        assertTrue(vm.leftHanded && rule.onNodeWithTag("undo").getUnclippedBoundsInRoot().left > left)
        tap("swap_sides")
        // another glyph takes the place of the open panel, the same one closes it
        tap("quickadd_team_A")
        rule.onNodeWithTag("camera_panel").assertDoesNotExist()
        shot("7-shot")
        tap("quickadd_MAKE_P2")
        shot("8-player")
        tap("quickadd_team_A")
        rule.onNodeWithText("Tim").assertDoesNotExist()
        assertEquals(0, vm.game!!.score(org.babaai.livestats.model.TeamSide.A))
    }

    @Test
    fun eventFromTheReplayBelongsToItsScene() {
        val vm = start()
        pick(LiveStage.BUFFER)
        tap("replay_open") // nothing yet
        assertNull(vm.replay)
        fillBuffer()
        basket("Tim")
        tap("replay_open")
        val r = vm.replay!!
        r.playing = false
        assertTrue(r.secondsAgo in 1..10)
        shot("4-replay")
        r.index = 0
        tap("replay_enter")
        shot("5-replay-enter")
        basket("Ali")
        assertNull("back to the game after the entry", vm.replay)
        assertEquals(listOf(9, 7), vm.game!!.session.events.map { it.event.player })
        // the order can be corrected in the sheet
        vm.openReplay()
        settle()
        assertNotNull(vm.replay)
        vm.back()
        assertNull(vm.replay)
        rule.onNodeWithText("Ali", substring = true).assertDoesNotExist()
        val id = vm.game!!.session.events[0].event.id
        vm.move(id, 1)
        assertEquals(listOf(7, 9), vm.game!!.session.events.map { it.event.player })
    }
}

@Config(sdk = [34], qualifiers = "de-w915dp-h412dp-land-notnight-xhdpi")
class LiveStagesLargeTest : LiveStagesTest("large")

@Config(sdk = [34], qualifiers = "de-w640dp-h360dp-land-notnight-xhdpi")
class LiveStagesSmallTest : LiveStagesTest("small")
