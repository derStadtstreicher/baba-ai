package org.babaai.livestats.app

import android.content.Intent
import androidx.activity.ComponentActivity
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.github.takahirom.roborazzi.ExperimentalRoborazziApi
import com.github.takahirom.roborazzi.captureScreenRoboImage
import org.babaai.livestats.app.ui.AppContent
import org.babaai.livestats.app.ui.AppViewModel
import org.babaai.livestats.app.ui.Screen
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/** The app icon on the home screen opens organization, version, the privacy policy, which Google Play requires in the app,
 * and the source code link the AGPL requires. */
@RunWith(AndroidJUnit4::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
abstract class PrivacyLinkTest(private val lang: String) {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    @OptIn(ExperimentalRoborazziApi::class)
    private fun check(vm: AppViewModel, name: String) {
        rule.setContent { AppContent(vm, onShare = {}) }
        rule.waitForIdle()
        captureScreenRoboImage("build/privacy-link/$lang-$name.png") // written only with -PbabaScreenshots
        rule.onNodeWithTag("privacy_link").assertDoesNotExist()
        rule.onNodeWithTag("about").assertIsDisplayed().performClick()
        rule.waitForIdle()
        captureScreenRoboImage("build/privacy-link/$lang-$name-about.png")
        rule.onNodeWithText("FREIBEUTER 2010 e.V.").assertIsDisplayed()
        rule.onNodeWithText("${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})").assertIsDisplayed()
        rule.onNodeWithTag("privacy_link").assertIsDisplayed().performClick()
        val i = shadowOf(rule.activity).nextStartedActivity
        assertEquals(Intent.ACTION_VIEW, i.action)
        assertEquals("https://tomatensalat.io/baba-ai/datenschutz/#$lang", i.dataString)
        rule.onNodeWithTag("source_link").performScrollTo().assertIsDisplayed().performClick()
        assertEquals("https://github.com/derStadtstreicher/baba-ai", shadowOf(rule.activity).nextStartedActivity.dataString)
    }

    private fun vm() = AppViewModel(ApplicationProvider.getApplicationContext<LiveStatsApp>())

    @Test
    fun withoutGames() = check(vm(), "empty")

    @Test
    fun withGames() {
        val vm = vm()
        repeat(2) {
            vm.newGameDraft("Heim", "Gast")
            vm.saveDraft(vm.draft!!, "Spiel ${it + 1}")
        }
        vm.go(Screen.HOME)
        check(vm, "games")
    }
}

@Config(sdk = [34], qualifiers = "de-w405dp-h720dp-port-notnight-xhdpi")
class PrivacyLinkDeTest : PrivacyLinkTest("de")

@Config(sdk = [34], qualifiers = "en-w360dp-h640dp-port-notnight-xhdpi")
class PrivacyLinkEnTest : PrivacyLinkTest("en")
