package org.babaai.livestats.app

import android.Manifest
import android.app.Notification
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import kotlinx.coroutines.flow.MutableStateFlow
import org.babaai.livestats.app.video.FilmPhase
import org.babaai.livestats.app.video.FilmState
import org.babaai.livestats.app.video.FilmingController
import org.babaai.livestats.app.video.FilmingService
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config

/** Coming back to the filming screen starts the service again: the notification must keep saying what the camera does. */
@RunWith(AndroidJUnit4::class)
@Config(sdk = [34], qualifiers = "en")
class FilmingNotificationTest {
    private val app = ApplicationProvider.getApplicationContext<LiveStatsApp>()

    @Suppress("UNCHECKED_CAST")
    private fun setPhase(phase: FilmPhase) {
        val f = FilmingController::class.java.getDeclaredField("_state").apply { isAccessible = true }
        (f.get(app.filming) as MutableStateFlow<FilmState>).value = FilmState(phase = phase)
    }

    private fun textAfterSecondStart(phase: FilmPhase): String {
        shadowOf(app).grantPermissions(Manifest.permission.CAMERA)
        val c = Robolectric.buildService(FilmingService::class.java).create().startCommand(0, 1)
        setPhase(phase)
        c.startCommand(0, 2)
        val n = shadowOf(c.get()).lastForegroundNotification
        return n.extras.getCharSequence(Notification.EXTRA_TEXT).toString()
    }

    @Test
    fun recording() = assertEquals(app.getString(R.string.notif_recording), textAfterSecondStart(FilmPhase.RECORDING))

    @Test
    fun paused() = assertEquals(app.getString(R.string.notif_paused), textAfterSecondStart(FilmPhase.PAUSED))

    @Test
    fun ready() = assertEquals(app.getString(R.string.notif_camera_ready), textAfterSecondStart(FilmPhase.READY))
}
