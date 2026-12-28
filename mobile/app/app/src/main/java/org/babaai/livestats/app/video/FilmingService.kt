package org.babaai.livestats.app.video

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.Build
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import androidx.lifecycle.LifecycleService
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch
import org.babaai.livestats.app.LiveStatsApp
import org.babaai.livestats.app.R
import org.babaai.livestats.app.ui.MainActivity

/**
 * Foreground service that owns the camera while filming, so the recording survives the
 * app going to the background (screen off, another app on top). Type camera, plus
 * microphone when sound is recorded (Android 14+ requires the type and its permission
 * at startForeground). It is started from the filming screen while the app is visible,
 * as Android requires for camera / microphone foreground services.
 */
class FilmingService : LifecycleService() {

    private val controller get() = (application as LiveStatsApp).filming

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        super.onStartCommand(intent, flags, startId)
        val audio = intent?.getBooleanExtra(EXTRA_AUDIO, false) == true && hasPermission(Manifest.permission.RECORD_AUDIO)
        if (!hasPermission(Manifest.permission.CAMERA)) {
            stopSelf()
            return START_NOT_STICKY
        }
        createChannel()
        val type = if (Build.VERSION.SDK_INT >= 30) {
            ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA or (if (audio) ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE else 0)
        } else 0
        try {
            // also called when the operator comes back while a recording runs: keep its text
            ServiceCompat.startForeground(this, NOTIFICATION_ID, notification(controller.state.value.phase), type)
        } catch (e: Exception) {
            // e.g. ForegroundServiceStartNotAllowedException when not started from the visible app
            Log.e(TAG, "startForeground failed", e)
            stopSelf()
            return START_NOT_STICKY
        }
        if (!started) {
            started = true
            controller.bind(this)
            lifecycleScope.launch {
                controller.state.map { it.phase }.distinctUntilChanged().collect { phase ->
                    val nm = getSystemService(NotificationManager::class.java)
                    if (canNotify()) nm.notify(NOTIFICATION_ID, notification(phase))
                }
            }
        }
        // not restarted by the system after a crash: a recording cannot be resumed that way
        return START_NOT_STICKY
    }

    private var started = false

    override fun onDestroy() {
        controller.unbind()
        super.onDestroy()
    }

    private fun hasPermission(p: String) = ContextCompat.checkSelfPermission(this, p) == PackageManager.PERMISSION_GRANTED

    private fun canNotify() = Build.VERSION.SDK_INT < 33 || hasPermission(Manifest.permission.POST_NOTIFICATIONS)

    private fun createChannel() {
        val nm = getSystemService(NotificationManager::class.java)
        if (nm.getNotificationChannel(CHANNEL) == null) {
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL, getString(R.string.notif_channel), NotificationManager.IMPORTANCE_LOW).apply {
                    description = getString(R.string.notif_channel_desc)
                    setShowBadge(false)
                }
            )
        }
    }

    private fun notification(phase: FilmPhase): Notification {
        val open = PendingIntent.getActivity(
            this, 0,
            Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val text = when (phase) {
            FilmPhase.RECORDING, FilmPhase.SWITCHING -> R.string.notif_recording
            FilmPhase.PAUSED -> R.string.notif_paused
            else -> R.string.notif_camera_ready
        }
        return NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(getString(R.string.app_name))
            .setContentText(getString(text))
            .setContentIntent(open)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
            .build()
    }

    companion object {
        private const val TAG = "FilmingService"
        private const val CHANNEL = "filming"
        private const val NOTIFICATION_ID = 42
        private const val EXTRA_AUDIO = "audio"

        /** Starts the service (and with it the camera). Call only while the app is visible. */
        fun start(context: Context, audio: Boolean) {
            ContextCompat.startForegroundService(context, Intent(context, FilmingService::class.java).putExtra(EXTRA_AUDIO, audio))
        }

        fun stop(context: Context) {
            context.stopService(Intent(context, FilmingService::class.java))
        }
    }
}
