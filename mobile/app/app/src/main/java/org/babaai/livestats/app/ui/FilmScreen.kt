package org.babaai.livestats.app.ui

import org.babaai.livestats.ui.common.EventOrder
import androidx.compose.material.icons.filled.Replay30
import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import android.content.Intent
import android.content.pm.ActivityInfo
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.camera.view.PreviewView
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.material.icons.filled.PhotoCamera
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.draw.clip
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.Undo
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.FiberManualRecord
import androidx.compose.material.icons.filled.GridOff
import androidx.compose.material.icons.filled.GridOn
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.SwapHoriz
import androidx.compose.material.icons.filled.Videocam
import androidx.compose.material.icons.filled.VideocamOff
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.delay
import org.babaai.livestats.app.R
import org.babaai.livestats.app.game.ClockStage
import org.babaai.livestats.app.video.FilmNotice
import org.babaai.livestats.app.video.FilmPhase
import org.babaai.livestats.app.video.FilmState
import org.babaai.livestats.app.video.StorageBudget
import org.babaai.livestats.app.video.VideoState
import org.babaai.livestats.model.TeamSide
import org.babaai.livestats.model.formatClock
import org.babaai.livestats.ui.common.EditSheet
import org.babaai.livestats.ui.common.JerseyGlyph
import org.babaai.livestats.ui.common.LocalStatsTexts
import org.babaai.livestats.ui.common.ShotGlyph
import org.babaai.livestats.ui.common.describe

private val REC = Baba.Orange

/**
 * Drawn instead of the camera preview when set; null in the app. The screenshot tests
 * (src/test, screenshots/) put a still frame of a game here, as no camera runs on the JVM.
 */
internal val LocalPreviewStandIn = staticCompositionLocalOf<(@Composable () -> Unit)?> { null }

fun Context.findActivity(): Activity? {
    var c: Context? = this
    while (c is ContextWrapper) {
        if (c is Activity) return c
        c = c.baseContext
    }
    return null
}

/** Asked for when a recording starts, not before: microphone (sound on) and storage (Android 8/9). */
fun recordPermissions(audio: Boolean): List<String> = buildList {
    if (audio) add(Manifest.permission.RECORD_AUDIO)
    if (Build.VERSION.SDK_INT <= 28) add(Manifest.permission.WRITE_EXTERNAL_STORAGE)
}

/** Asked for but not needed: the notification of the running recording (Android 13+). */
fun optionalPermissions(): List<String> =
    if (Build.VERSION.SDK_INT >= 33) listOf(Manifest.permission.POST_NOTIFICATIONS) else emptyList()

private fun Context.granted(p: String) = ContextCompat.checkSelfPermission(this, p) == PackageManager.PERMISSION_GRANTED

/**
 * The live screen in its three stages ([LiveStage]): detected objects, camera picture,
 * recording, always with the same log and clock. Without the camera permission (or by
 * choice) the log is kept by hand on the same screen.
 */
@Composable
fun FilmScreen(vm: AppViewModel) {
    val g = vm.game ?: return
    val ctx = LocalContext.current
    var granted by remember { mutableStateOf(ctx.granted(Manifest.permission.CAMERA)) }
    val statsOnly = vm.statsOnly
    var asked by rememberSaveable { mutableStateOf(false) }
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        asked = true
        granted = ctx.granted(Manifest.permission.CAMERA)
    }

    LandscapeImmersive()

    if (!granted && !statsOnly) {
        PermissionRationale(
            deniedBefore = asked,
            onAllow = { launcher.launch((listOf(Manifest.permission.CAMERA) + optionalPermissions()).toTypedArray()) },
            onSettings = {
                ctx.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", ctx.packageName, null)))
            },
            onStatsOnly = { vm.statsOnly = true },
            onBack = { vm.back() },
        )
        return
    }
    FilmOverlayScreen(vm, withCamera = granted && !statsOnly)
}

/** Landscape, screen on, system bars hidden while the filming screen is shown. */
@Composable
private fun LandscapeImmersive() {
    val view = LocalView.current
    DisposableEffect(Unit) {
        val act = view.context.findActivity()
        val before = act?.requestedOrientation ?: ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        act?.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
        view.keepScreenOn = true
        val ctl = act?.window?.let { WindowCompat.getInsetsController(it, view) }
        ctl?.systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        ctl?.hide(WindowInsetsCompat.Type.systemBars())
        onDispose {
            ctl?.show(WindowInsetsCompat.Type.systemBars())
            view.keepScreenOn = false
            act?.requestedOrientation = before
        }
    }
}

@Composable
private fun PermissionRationale(
    deniedBefore: Boolean,
    onAllow: () -> Unit, onSettings: () -> Unit, onStatsOnly: () -> Unit, onBack: () -> Unit,
) {
    Surface(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize().safeDrawingPadding().verticalScroll(rememberScrollState()).padding(24.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = onBack, modifier = Modifier.size(48.dp)) { Icon(Icons.AutoMirrored.Filled.ArrowBack, stringResource(R.string.back)) }
                Text(stringResource(R.string.perm_title), style = MaterialTheme.typography.headlineSmall)
            }
            PermLine(Icons.Default.Videocam, stringResource(R.string.perm_camera))
            if (Build.VERSION.SDK_INT >= 33) PermLine(Icons.Default.Notifications, stringResource(R.string.perm_notifications))
            PermLine(Icons.Default.Lock, stringResource(R.string.perm_private))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = onAllow, modifier = Modifier.height(56.dp)) {
                    Icon(Icons.Default.Check, null); Spacer(Modifier.width(8.dp)); Text(stringResource(R.string.perm_allow))
                }
                if (deniedBefore) OutlinedButton(onClick = onSettings, modifier = Modifier.height(56.dp)) {
                    Icon(Icons.Default.Settings, null); Spacer(Modifier.width(8.dp)); Text(stringResource(R.string.perm_settings))
                }
                OutlinedButton(onClick = onStatsOnly, modifier = Modifier.height(56.dp)) {
                    Icon(Icons.Default.VideocamOff, null); Spacer(Modifier.width(8.dp)); Text(stringResource(R.string.stats_only))
                }
            }
            if (deniedBefore) Text(stringResource(R.string.perm_denied_hint), style = MaterialTheme.typography.bodySmall)
        }
    }
}

@Composable
private fun PermLine(icon: ImageVector, text: String) {
    Row(verticalAlignment = Alignment.Top) {
        Icon(icon, null, tint = Baba.Pink, modifier = Modifier.size(24.dp))
        Spacer(Modifier.width(12.dp))
        Text(text, style = MaterialTheme.typography.bodyMedium)
    }
}

@Composable
private fun FilmOverlayScreen(vm: AppViewModel, withCamera: Boolean) {
    val g = vm.game ?: return
    @Suppress("UNUSED_VARIABLE") val v = vm.version
    val ctx = LocalContext.current
    val view = LocalView.current
    val film by vm.filming.state.collectAsState()
    val host = remember { SnackbarHostState() }
    MessageHost(vm, host)
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    var editing by remember { mutableStateOf<String?>(null) }
    /** the stage to go to once stopping the recording is confirmed */
    var confirmStop by remember { mutableStateOf<LiveStage?>(null) }
    val stage = when {
        !withCamera -> LiveStage.LIVE
        film.recording -> LiveStage.RECORDING
        else -> vm.stage
    }
    val replay = vm.replay
    /** what is open beside the glyphs */
    var panel by remember { mutableStateOf<LivePanel?>(null) }
    val hint = remember { ButtonHint() }
    BackHandler(panel != null) { panel = null }
    var confirmLowStorage by remember { mutableStateOf(false) }
    var confirmEnd by remember { mutableStateOf(false) }
    val lifecycle = LocalLifecycleOwner.current.lifecycle

    val record: () -> Unit = {
        vm.showStage(LiveStage.BUFFER)
        // the file's orientation is fixed at its start: take the current one (90 or 270)
        view.display?.rotation?.let { vm.filming.setRotation(it) }
        if (vm.filming.enoughForGame()) vm.filming.startRecording() else confirmLowStorage = true
    }
    val recordPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        if (Build.VERSION.SDK_INT <= 28 && !ctx.granted(Manifest.permission.WRITE_EXTERNAL_STORAGE)) {
            vm.message = UiMessage(R.string.perm_storage)
        } else {
            vm.startCamera() // the running service adds the microphone if it is allowed now
            record() // without the microphone it films without sound and says so
        }
    }
    val pickStage: (LiveStage) -> Unit = { st ->
        when {
            st == stage -> Unit
            !withCamera -> { vm.showStage(st); vm.statsOnly = false } // asks for the camera again
            film.recording -> confirmStop = st
            st == LiveStage.RECORDING -> {
                vm.closeReplay()
                val missing = recordPermissions(g.setup.video.audio).filter { !ctx.granted(it) }
                if (missing.isEmpty()) record() else recordPermission.launch(missing.toTypedArray())
            }
            else -> vm.showStage(st)
        }
    }

    // camera: on while the screen is visible, released when it is not (unless recording)
    if (withCamera) DisposableEffect(lifecycle) {
        val obs = LifecycleEventObserver { _, e ->
            when (e) {
                Lifecycle.Event.ON_START -> vm.startCamera()
                Lifecycle.Event.ON_STOP -> vm.releaseCameraIfIdle()
                else -> Unit
            }
        }
        lifecycle.addObserver(obs)
        onDispose {
            lifecycle.removeObserver(obs)
            vm.filming.setSurfaceProvider(null)
            vm.releaseCameraIfIdle()
        }
    }
    LaunchedEffect(Unit) {
        while (true) {
            now = System.currentTimeMillis()
            vm.settleClock()
            delay(200)
        }
    }
    LaunchedEffect(Unit) {
        vm.filming.notices.collect { n ->
            val res = when (n) {
                FilmNotice.STORAGE_LOW -> R.string.notice_storage_low
                FilmNotice.STORAGE_STOPPED -> R.string.notice_storage_stopped
                FilmNotice.STORAGE_NOT_ENOUGH -> R.string.notice_storage_not_enough
                FilmNotice.CAMERA_ERROR -> R.string.notice_camera_error
                FilmNotice.RECORDING_ERROR -> R.string.notice_recording_error
                FilmNotice.FPS_FALLBACK -> R.string.notice_fps_fallback
                FilmNotice.AUDIO_OFF -> R.string.notice_audio_off
            }
            host.showSnackbar(ctx.getString(res))
        }
    }

    val box = g.session.boxScore()
    val pos = remember(now, v, film) { vm.positionNow() }

    CompositionLocalProvider(LocalButtonHint provides hint) { Scaffold(snackbarHost = { SnackbarHost(host) }, containerColor = Color.Black) { pad ->
        Box(Modifier.fillMaxSize().padding(pad)) {
            val standIn = LocalPreviewStandIn.current
            when {
                replay != null -> ReplayPicture(replay)
                !withCamera -> Box(Modifier.fillMaxSize().background(Baba.Navy))
                standIn != null -> standIn()
                else -> CameraPreview(vm)
            }
            if (withCamera && replay == null) DetectionLayer(film.previewAspect)
            if (replay != null && !replay.entering) {
                ReplayControls(replay, onLive = { vm.closeReplay() }, modifier = Modifier.align(Alignment.BottomCenter))
                return@Box
            }
            // between the quarters the choice takes the middle of the picture
            val choosing = g.clock.stage == ClockStage.FINISHED || g.clock.stage == ClockStage.GAME_OVER
            if (withCamera && vm.showGuide && !film.recording && !choosing && replay == null)
                FramingGuide(film.previewAspect ?: (16f / 9f), text = panel == null)

            val actions = QuarterActions(
                start = { vm.toggleClock() }, pause = { vm.toggleClock() }, finish = { vm.finishPeriod() },
                nextQuarter = { vm.startNextQuarter() }, overtime = { vm.startOvertime() }, endGame = { confirmEnd = true },
                reopen = { vm.reopenClock() }, previous = { vm.previousPeriod() }, adjust = { vm.adjustClock(it) },
                boxScore = { vm.back() },
            )
            // a tap beside an open panel closes it
            if (panel != null) Box(Modifier.fillMaxSize().pointerInput(Unit) { detectTapGestures { panel = null } })
            Box(Modifier.fillMaxSize().safeDrawingPadding()) {
                // ---- score, clock, recording: one slim bar over the ceiling of the hall ----
                Column(Modifier.align(Alignment.TopCenter).padding(top = 4.dp), horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Row(Modifier.background(RAIL, RoundedCornerShape(24.dp)).padding(horizontal = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                        ScoreBox(g.setup.home.name, box.score(TeamSide.A), Color(g.setup.home.color), jerseyFirst = true)
                        CornerTimer(g.clock, now, actions)
                        ScoreBox(g.setup.away.name, box.score(TeamSide.B), Color(g.setup.away.color), jerseyFirst = false)
                        QuarterControls(g.clock, now, actions)
                        if (withCamera) RecordControls(film, pos.sessionS, pos.state,
                            onPause = { vm.filming.pauseRecording() }, onResume = { vm.filming.resumeRecording() })
                    }
                    if (withCamera && replay == null && !choosing) DetectionStatus(film)
                    if (replay != null) ReplaySceneBar(replay, onLive = { vm.closeReplay() })
                }
                // ---- glyphs along both edges: beside the picture on 20:9 phones ----
                val addSide = if (vm.leftHanded) Alignment.CenterStart else Alignment.CenterEnd
                val logSide = if (vm.leftHanded) Alignment.CenterEnd else Alignment.CenterStart
                val rail = Modifier.fillMaxHeight().padding(horizontal = 8.dp, vertical = 6.dp).width(66.dp)
                Column(rail.align(logSide), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.SpaceBetween) {
                    RailIcon(Icons.AutoMirrored.Filled.ArrowBack, stringResource(R.string.back), onClick = { vm.back() })
                    RecentRail(vm, onEdit = { panel = null; editing = it })
                    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        if (stage != LiveStage.LIVE && replay == null) RailIcon(Icons.Default.Replay30, stringResource(R.string.replay_open),
                            onClick = { panel = null; vm.openReplay() }, modifier = Modifier.testTag("replay_open"), tint = Baba.Pink)
                        RailIcon(Icons.AutoMirrored.Filled.Undo, stringResource(R.string.undo), onClick = { vm.undo() },
                            modifier = Modifier.testTag("undo"), tint = Baba.Yellow, enabled = g.session.canUndo())
                    }
                }
                Column(rail.align(addSide), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.SpaceBetween) {
                    // camera settings sit on the stage button, both in the middle of the free space above the jerseys
                    Spacer(Modifier)
                    Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        RailIcon(Icons.Default.PhotoCamera, stringResource(R.string.camera_settings), modifier = Modifier.testTag("camera_settings"),
                            onClick = { panel = if (panel == LivePanel.CAMERA) null else LivePanel.CAMERA })
                        StageButton(stage, open = panel == LivePanel.STAGE,
                            onClick = { panel = if (panel == LivePanel.STAGE) null else LivePanel.STAGE })
                    }
                    Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
                        TeamSide.entries.forEach { side ->
                            val p = if (side == TeamSide.A) LivePanel.ADD_A else LivePanel.ADD_B
                            val t = g.setup.team(side)
                            RailButton("+ " + t.name, onClick = { panel = if (panel == p) null else p }, size = 62.dp, shape = RoundedCornerShape(18.dp),
                                modifier = Modifier.testTag("quickadd_team_$side"),
                                border = BorderStroke(2.dp, if (panel == p) Baba.Pink else Color.White.copy(alpha = 0.55f))) {
                                JerseyGlyph("+", Color(t.color), 46.dp)
                            }
                        }
                    }
                }
                // ---- opened from the glyphs ----
                val beside = Modifier.padding(horizontal = 80.dp, vertical = 6.dp)
                    .background(Baba.Navy.copy(alpha = 0.92f), RoundedCornerShape(20.dp)).padding(10.dp)
                when (val p = panel) {
                    null -> Unit
                    LivePanel.STAGE -> StageMenu(stage, canRecord = !withCamera || film.canRecord, onPick = { panel = null; pickStage(it) },
                        modifier = Modifier.align(if (vm.leftHanded) Alignment.TopStart else Alignment.TopEnd).padding(top = 50.dp).then(beside))
                    LivePanel.CAMERA -> CameraPanel(film, zoom = withCamera, guide = vm.showGuide,
                        onZoom = { vm.filming.setZoom(it) }, onGuide = { vm.toggleGuide() }, onSwap = { vm.leftHanded = !vm.leftHanded },
                        modifier = Modifier.align(if (vm.leftHanded) Alignment.TopStart else Alignment.TopEnd).padding(top = 50.dp).then(beside))
                    else -> QuickAdd(g.setup, narrow = true, onAdd = { t, k, st, n -> vm.add(t, k, st, n) },
                        startTeam = if (p == LivePanel.ADD_A) TeamSide.A else TeamSide.B, onClose = { panel = null },
                        modifier = Modifier.align(if (vm.leftHanded) Alignment.BottomStart else Alignment.BottomEnd).then(beside))
                }
                ButtonHintLine(hint)
            }
            if (choosing && replay == null) QuarterChoice(g.clock, tied = box.score(TeamSide.A) == box.score(TeamSide.B),
                canLeave = film.phase != FilmPhase.STOPPING, act = actions,
                // below the top bar, so the score and the recording buttons stay free
                modifier = Modifier.align(Alignment.BottomCenter).safeDrawingPadding().padding(bottom = 8.dp))
        }
    } }

    editing?.let { id ->
        val le = g.session.find(id)
        if (le == null) editing = null else EditSheet(
            g.session, le,
            onDismiss = { editing = null },
            onSave = { vm.edit(id, it); editing = null },
            onDelete = { vm.delete(id); editing = null },
            onConfirm = { vm.confirm(id); editing = null },
            playerLabels = { side -> g.setup.team(side).labels },
            order = eventOrder(vm, id),
        )
    }
    if (confirmEnd) {
        val filmed = film.recording && film.gameId == g.setup.id
        AlertDialog(
            onDismissRequest = { confirmEnd = false },
            title = { Text(stringResource(R.string.end_game_q)) },
            text = { Text(stringResource(if (filmed) R.string.end_game_text_filming else R.string.end_game_text)) },
            confirmButton = {
                TextButton(onClick = { confirmEnd = false; vm.endGame(); if (filmed) vm.filming.stopRecording() },
                    modifier = Modifier.testTag("end_game_confirm")) { Text(stringResource(R.string.end_game)) }
            },
            dismissButton = { TextButton(onClick = { confirmEnd = false }) { Text(stringResource(R.string.cancel)) } },
        )
    }
    confirmStop?.let { to -> AlertDialog(
        onDismissRequest = { confirmStop = null },
        title = { Text(stringResource(R.string.stop_q)) },
        text = { Text(stringResource(R.string.stop_text)) },
        confirmButton = { TextButton(onClick = { confirmStop = null; vm.filming.stopRecording(); vm.showStage(to) }, modifier = Modifier.testTag("stop_confirm")) { Text(stringResource(R.string.stop_filming)) } },
        dismissButton = { TextButton(onClick = { confirmStop = null }) { Text(stringResource(R.string.cancel)) } },
    ) }
    if (confirmLowStorage) AlertDialog(
        onDismissRequest = { confirmLowStorage = false },
        title = { Text(stringResource(R.string.storage_q)) },
        text = { Text(stringResource(R.string.storage_text, film.secondsLeft / 60)) },
        confirmButton = { TextButton(onClick = { confirmLowStorage = false; vm.filming.startRecording() }) { Text(stringResource(R.string.start_anyway)) } },
        dismissButton = { TextButton(onClick = { confirmLowStorage = false }) { Text(stringResource(R.string.cancel)) } },
    )
}

@Composable
private fun CameraPreview(vm: AppViewModel) {
    // read so the rotation is passed on again after the switch to landscape
    val orientation = LocalConfiguration.current.orientation
    AndroidView(
        modifier = Modifier.fillMaxSize(),
        factory = { c ->
            PreviewView(c).apply {
                // the whole recorded frame is visible (no crop), so the framing can be checked
                scaleType = PreviewView.ScaleType.FIT_CENTER
                implementationMode = PreviewView.ImplementationMode.COMPATIBLE
                vm.filming.setSurfaceProvider(surfaceProvider)
            }
        },
        update = { pv ->
            if (orientation >= 0) pv.display?.rotation?.let { vm.filming.setRotation(it) }
        },
        // stage "live": the picture goes, the camera keeps running for the detection
        onRelease = { vm.filming.setSurfaceProvider(null) },
    )
}

/**
 * Framing hint for the position the pipeline expects: tripod at mid-height near the centre
 * line, both hoops in view, the near sideline at the bottom of the picture.
 */
@Composable
private fun BoxScope.FramingGuide(aspect: Float, text: Boolean) {
    val guide = Baba.Pink.copy(alpha = 0.8f)
    // over the picture only, not over the edges beside it
    Canvas(Modifier.align(Alignment.Center).aspectRatio(aspect, matchHeightConstraintsFirst = true)) {
        val w = size.width
        val h = size.height
        val dash = PathEffect.dashPathEffect(floatArrayOf(18f, 12f))
        // court as seen from the side: far sideline high and short, near sideline low and wide
        val court = Path().apply {
            moveTo(w * 0.16f, h * 0.42f); lineTo(w * 0.84f, h * 0.42f)
            lineTo(w * 0.99f, h * 0.88f); lineTo(w * 0.01f, h * 0.88f); close()
        }
        drawPath(court, guide, style = Stroke(width = 4f, pathEffect = dash))
        drawLine(guide, Offset(w * 0.5f, h * 0.42f), Offset(w * 0.5f, h * 0.88f), strokeWidth = 3f, pathEffect = dash)
        // hoops near both ends, above the baselines
        listOf(0.09f, 0.91f).forEach { x ->
            drawCircle(guide, radius = h * 0.035f, center = Offset(w * x, h * 0.36f), style = Stroke(width = 5f))
            drawLine(guide, Offset(w * x, h * 0.36f - h * 0.08f), Offset(w * x, h * 0.36f + h * 0.02f), strokeWidth = 3f)
        }
    }
    if (text) Text(
        stringResource(R.string.guide_text), color = Baba.Black, fontSize = 14.sp, textAlign = TextAlign.Center,
        modifier = Modifier.align(Alignment.Center).background(guide, RoundedCornerShape(8.dp)).padding(horizontal = 10.dp, vertical = 6.dp),
    )
}

/** Jersey and points; the team's name comes with a tap or by holding it. */
@Composable
private fun ScoreBox(name: String, score: Int, color: Color, jerseyFirst: Boolean) {
    val hint = LocalButtonHint.current
    Row(Modifier.clip(RoundedCornerShape(14.dp)).clickable { hint.show(name) }.semantics { contentDescription = "$name $score" }
        .padding(horizontal = 6.dp).height(48.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        if (jerseyFirst) JerseyGlyph("", color, 22.dp)
        Text("$score", color = Color.White, fontSize = 26.sp, fontWeight = FontWeight.Black)
        if (!jerseyFirst) JerseyGlyph("", color, 22.dp)
    }
}

/** What can be open beside the glyphs of the live screen. */
private enum class LivePanel { CAMERA, STAGE, ADD_A, ADD_B }

/** Zoom, framing help and the side of the buttons: only open while they are needed. */
@Composable
private fun CameraPanel(
    film: FilmState, zoom: Boolean, guide: Boolean, onZoom: (Float) -> Unit, onGuide: () -> Unit, onSwap: () -> Unit, modifier: Modifier,
) {
    Column(modifier.testTag("camera_panel"), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (zoom) ZoomRow(film, onZoom)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (zoom) RailIcon(if (guide) Icons.Default.GridOff else Icons.Default.GridOn, stringResource(if (guide) R.string.guide_hide else R.string.guide_show),
                onClick = onGuide, modifier = Modifier.testTag("guide"), container = Baba.NavyHighest, tint = if (guide) Baba.Pink else Baba.White)
            RailIcon(Icons.Default.SwapHoriz, stringResource(R.string.swap_sides), onClick = onSwap, modifier = Modifier.testTag("swap_sides"), container = Baba.NavyHighest)
        }
    }
}

@Composable
private fun RecordControls(
    film: FilmState, sessionS: Double, state: VideoState,
    onPause: () -> Unit, onResume: () -> Unit,
) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        if (film.recording) Column(Modifier.padding(start = 10.dp), horizontalAlignment = Alignment.End) {
            val dot = when (state) {
                VideoState.RECORDING -> "● "
                VideoState.PAUSED -> "❚❚ "
                else -> ""
            }
            Text(dot + formatClock(sessionS), color = if (state == VideoState.RECORDING) REC else Color.White,
                fontSize = 15.sp, lineHeight = 17.sp, fontWeight = FontWeight.Bold)
            val storage = stringResource(R.string.storage_left, film.secondsLeft / 60)
            val seg = film.segmentIndex?.let { stringResource(R.string.segment_n, it + 1) } ?: ""
            Text("$seg $storage".trim(), fontSize = 10.sp, lineHeight = 12.sp,
                color = if (film.storageLevel == StorageBudget.Level.OK) Baba.Muted else Baba.Yellow)
        }
        when (film.phase) {
            FilmPhase.READY -> Unit
            FilmPhase.RECORDING, FilmPhase.SWITCHING -> {
                RailIcon(Icons.Default.Pause, stringResource(R.string.record_pause), onClick = onPause, container = Color.Transparent, tint = REC)
            }
            FilmPhase.PAUSED -> {
                RailIcon(Icons.Default.FiberManualRecord, stringResource(R.string.record_resume), onClick = onResume, container = REC, tint = Baba.Black)
            }
            FilmPhase.ERROR -> Icon(Icons.Default.VideocamOff, stringResource(R.string.camera_error_short), tint = Baba.Error, modifier = Modifier.size(32.dp))
            else -> Text(stringResource(R.string.camera_opening), color = Color.White, fontSize = 12.sp)
        }
    }
}

/** The order buttons of the correction sheet; null for an event with video time (that is corrected in seconds). */
@Composable
internal fun eventOrder(vm: AppViewModel, id: String): EventOrder? {
    val (i, n) = vm.game?.orderOf(id) ?: return null
    return EventOrder(stringResource(R.string.order_title, i + 1, n), stringResource(R.string.order_earlier), stringResource(R.string.order_later),
        canEarlier = i > 0, canLater = i < n - 1, onMove = { vm.move(id, it) })
}

/** The last three actions, newest on top: jersey with the shot's glyph; a tap corrects it. */
@Composable
private fun RecentRail(vm: AppViewModel, onEdit: (String) -> Unit) {
    val g = vm.game ?: return
    // the game changes in place: without reading the version Compose skips this part after a tap
    @Suppress("UNUSED_VARIABLE") val v = vm.version
    val tx = LocalStatsTexts.current
    val correct = stringResource(R.string.correct)
    Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
        g.recentIds(3).forEachIndexed { i, id ->
            val e = g.session.find(id)?.event ?: return@forEachIndexed
            val label = listOfNotNull(e.player?.let { "#$it" }, e.describe(tx), e.timeLabel()).joinToString(" ") + ": " + correct
            RailButton(label, onClick = { onEdit(id) }, modifier = Modifier.testTag("recent_$i"), shape = RoundedCornerShape(12.dp)) {
                if (e.player == null) JerseyGlyph("?", Baba.Muted, 36.dp, filled = false, dashed = true)
                else JerseyGlyph("${e.player}", e.team?.let { Color(g.setup.team(it).color) } ?: Color.Gray, 36.dp)
                val sh = e.shot
                if (e.kind.isShot && sh != null) Box(Modifier.align(Alignment.BottomEnd).background(Baba.Navy, CircleShape)) { ShotGlyph(sh, e.kind, 20.dp) }
            }
        }
    }
}

@Composable
private fun ZoomRow(film: FilmState, onZoom: (Float) -> Unit) {
    if (film.maxZoom <= film.minZoom) return
    val stops = buildList {
        if (film.minZoom < 0.95f) add(film.minZoom)
        add(1f)
        if (film.maxZoom >= 1.5f) add(1.5f)
        if (film.maxZoom >= 2f) add(2f)
    }
    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically,
        modifier = Modifier.horizontalScroll(rememberScrollState())) {
        stops.forEach { z ->
            val sel = kotlin.math.abs(film.zoom - z) < 0.05f
            SmallChip(String.format(java.util.Locale.ROOT, "%.1fx", z), selected = sel) { onZoom(z) }
        }
    }
}

@Composable
private fun SmallChip(text: String, selected: Boolean = false, onClick: () -> Unit) {
    Box(
        Modifier.defaultMinSize(minWidth = 56.dp, minHeight = 48.dp).background(if (selected) Baba.Pink else Baba.NavyHighest, RoundedCornerShape(24.dp))
            .clickable(onClick = onClick).padding(horizontal = 12.dp),
        contentAlignment = Alignment.Center,
    ) { Text(text, color = if (selected) Baba.Black else Color.White, fontSize = 15.sp, fontWeight = FontWeight.Bold, maxLines = 1, softWrap = false) }
}
