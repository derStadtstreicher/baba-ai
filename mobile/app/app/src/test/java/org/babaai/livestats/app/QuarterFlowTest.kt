package org.babaai.livestats.app

import androidx.activity.ComponentActivity
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.github.takahirom.roborazzi.ExperimentalRoborazziApi
import com.github.takahirom.roborazzi.captureScreenRoboImage
import org.babaai.livestats.app.game.ClockStage
import org.babaai.livestats.app.game.Player
import org.babaai.livestats.app.ui.AppContent
import org.babaai.livestats.app.ui.AppViewModel
import org.babaai.livestats.app.ui.Screen
import org.babaai.livestats.model.TeamSide
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/** The quarter flow tapped through on the live screen ("live only"), on a common and on a small phone. */
@RunWith(AndroidJUnit4::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
abstract class QuarterFlowTest(private val size: String) {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private fun settle() = repeat(4) {
        rule.mainClock.advanceTimeBy(400)
        shadowOf(android.os.Looper.getMainLooper()).idle()
    }

    private fun tap(tag: String) {
        rule.onNodeWithTag(tag).assertIsDisplayed().performClick()
        settle()
    }

    /** Written only with -PbabaScreenshots (app/build/quarter-flow). */
    @OptIn(ExperimentalRoborazziApi::class)
    private fun shot(name: String) = captureScreenRoboImage("build/quarter-flow/$size-$name.png")

    /** A tapped basket shows up under "last actions" at once, and undo takes it away again. */
    @Test
    fun recentActionsFollowTheTaps() {
        val vm = AppViewModel(ApplicationProvider.getApplicationContext<LiveStatsApp>())
        vm.newGameDraft("Heim", "Gast")
        val d = vm.draft!!
        vm.saveDraft(d.copy(home = d.home.copy(players = listOf(Player(7, "Tim")))), "Test")
        vm.goLive()
        vm.statsOnly = true
        rule.mainClock.autoAdvance = false
        rule.setContent { AppContent(vm, onShare = {}) }
        settle()
        rule.onNodeWithTag("recent_0").assertDoesNotExist()
        tap("quickadd_team_A")
        tap("quickadd_MAKE_P3")
        rule.onNodeWithText("Tim").performClick()
        settle()
        assertEquals(3, vm.game!!.score(TeamSide.A))
        rule.onNodeWithTag("recent_0").assertIsDisplayed()
        rule.onNodeWithTag("undo").performClick()
        settle()
        assertEquals(0, vm.game!!.score(TeamSide.A))
        rule.onNodeWithTag("recent_0").assertDoesNotExist()
    }

    @Test
    fun wholeGame() {
        val vm = AppViewModel(ApplicationProvider.getApplicationContext<LiveStatsApp>())
        vm.newGameDraft("Heim", "Gast")
        vm.saveDraft(vm.draft!!, "Test")
        vm.goLive()
        vm.statsOnly = true
        rule.mainClock.autoAdvance = false
        rule.setContent { AppContent(vm, onShare = {}) }
        settle()
        fun clock() = vm.game!!.clock

        shot("1-ready")
        tap("quarter_start")
        assertTrue(clock().running)
        shot("2-running")
        tap("quarter_pause")
        assertFalse(clock().running)
        assertEquals(ClockStage.PLAYING, clock().stage)
        shot("3-paused")
        tap("quarter_resume")
        assertTrue(clock().running)
        tap("quarter_finish")
        assertEquals(ClockStage.FINISHED, clock().stage)
        shot("4-finished")
        tap("quarter_reopen")
        assertEquals(ClockStage.PLAYING, clock().stage)
        tap("quarter_finish")
        for (q in 2..4) {
            tap("next_quarter")
            assertEquals("Q$q", clock().periodLabel())
            assertTrue(clock().running)
            tap("quarter_finish")
        }
        rule.onNodeWithTag("next_quarter").assertIsNotEnabled()
        tap("overtime_start")
        assertEquals("OT1", clock().periodLabel())
        shot("5-overtime")
        tap("quarter_finish")
        tap("end_game")
        assertEquals(ClockStage.FINISHED, clock().stage) // asks first
        tap("end_game_confirm")
        assertEquals(ClockStage.GAME_OVER, clock().stage)
        shot("6-over")
        // saved with the game
        assertEquals(ClockStage.GAME_OVER, vm.repo.load(vm.game!!.setup.id).clock.stage)
        tap("to_box_score")
        assertEquals(Screen.GAME, vm.screen)
    }
}

@Config(sdk = [34], qualifiers = "de-w915dp-h412dp-land-notnight-xhdpi")
class QuarterFlowLargeTest : QuarterFlowTest("large")

@Config(sdk = [34], qualifiers = "de-w640dp-h360dp-land-notnight-xhdpi")
class QuarterFlowSmallTest : QuarterFlowTest("small")
