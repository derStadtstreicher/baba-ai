package org.babaai.livestats.app.ui

import androidx.compose.foundation.Image
import androidx.compose.material.icons.filled.Replay30
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.EditNote
import androidx.compose.material.icons.filled.FiberManualRecord
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Sensors
import androidx.compose.material.icons.filled.SlowMotionVideo
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import org.babaai.livestats.app.R
import org.babaai.livestats.app.video.ReplayFrame

/**
 * The three stages of the live screen; each adds something to the one before. The camera picture
 * and the detected objects are always shown; the log and the clock run through all of them.
 * The screen always opens in [LIVE].
 */
enum class LiveStage(val label: Int, val text: Int) {
    /** picture and objects; nothing of the picture is kept */
    LIVE(R.string.stage_live, R.string.stage_live_text),
    /** the last 30 s at most are kept in memory for the replay */
    BUFFER(R.string.stage_buffer, R.string.stage_buffer_text),
    /** the same, and the game is saved as video */
    RECORDING(R.string.stage_recording, R.string.stage_recording_text),
}

private fun LiveStage.icon(): ImageVector = when (this) {
    LiveStage.LIVE -> Icons.Default.Sensors
    LiveStage.BUFFER -> Icons.Default.Replay30
    LiveStage.RECORDING -> Icons.Default.FiberManualRecord
}

/** Shows the current stage; a tap opens [StageMenu]. */
@Composable
fun StageButton(current: LiveStage, open: Boolean, onClick: () -> Unit, modifier: Modifier = Modifier) {
    val rec = current == LiveStage.RECORDING
    val label = stringResource(current.label)
    RailButton(stringResource(R.string.stage_choose) + ": " + label, onClick, modifier.testTag("stage_button"),
        size = 62.dp, shape = RoundedCornerShape(20.dp), container = if (rec) Baba.Orange else Baba.Pink,
        border = if (open) BorderStroke(2.dp, Baba.White) else null) {
        Column(Modifier.align(Alignment.Center), horizontalAlignment = Alignment.CenterHorizontally) {
            Icon(current.icon(), null, tint = Baba.Black, modifier = Modifier.size(22.dp))
            Text(label, color = Baba.Black, fontFamily = BabaFonts.Headline, fontSize = 17.sp, lineHeight = 18.sp)
        }
    }
}

/** LIVE - 30s - REC with one line each; one tap changes the stage. */
@Composable
fun StageMenu(current: LiveStage, canRecord: Boolean, onPick: (LiveStage) -> Unit, modifier: Modifier = Modifier) {
    Column(modifier.width(300.dp).selectableGroup().testTag("stage_menu"), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        LiveStage.entries.forEach { st ->
            val sel = st == current
            val rec = st == LiveStage.RECORDING
            val enabled = !rec || canRecord || sel
            Row(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(if (sel) (if (rec) Baba.Orange else Baba.Pink) else Color.Transparent)
                    .selectable(sel, enabled = enabled, onClick = { onPick(st) }).testTag("stage_${st.name}")
                    .padding(horizontal = 12.dp, vertical = 9.dp),
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                val fg = when {
                    sel -> Baba.Black
                    !enabled -> Baba.Muted.copy(alpha = 0.5f)
                    rec -> Baba.Orange
                    else -> Baba.White
                }
                Text(stringResource(st.label), color = fg, fontFamily = BabaFonts.Headline, fontSize = 21.sp, modifier = Modifier.width(48.dp))
                Text(stringResource(st.text), color = if (sel) Baba.Black else if (enabled) Baba.Muted else Baba.Muted.copy(alpha = 0.5f),
                    fontSize = 13.sp, lineHeight = 16.sp)
            }
        }
    }
}

/**
 * Looking at the last seconds again. While it is open, an event that is entered belongs to the
 * moment shown ([sceneMs]), so it lands in the right place of the log.
 */
class Replay(val frames: List<ReplayFrame>) {
    var index by mutableIntStateOf(frames.indexOfFirst { frames.last().wallMs - it.wallMs <= START_MS }.coerceAtLeast(0))
    var playing by mutableStateOf(true)
    var slow by mutableStateOf(false)
    /** the panels for entering and correcting are back over the frozen scene */
    var entering by mutableStateOf(false)
    val sceneMs: Long get() = frames[index].wallMs
    /** seconds between the scene and the newest picture */
    val secondsAgo: Int get() = ((frames.last().wallMs - sceneMs + 500) / 1000).toInt()

    companion object {
        /** starts this long before the end: what one wants to see has usually just happened */
        const val START_MS = 10_000L
    }
}

/** The picture of the scene, in the place of the camera picture. */
@Composable
fun ReplayPicture(r: Replay) {
    LaunchedEffect(r, r.playing, r.slow) {
        while (r.playing) {
            if (r.index >= r.frames.lastIndex) { r.playing = false; break }
            val step = (r.frames[r.index + 1].wallMs - r.frames[r.index].wallMs).coerceIn(20, 1000)
            delay(if (r.slow) step * 3 else step)
            if (r.playing) r.index = (r.index + 1).coerceAtMost(r.frames.lastIndex)
        }
    }
    val bmp = remember(r, r.index) {
        val b = r.frames[r.index].jpeg
        runCatching { android.graphics.BitmapFactory.decodeByteArray(b, 0, b.size)?.asImageBitmap() }.getOrNull()
    }
    Box(Modifier.fillMaxSize().background(Color.Black).testTag("replay_picture")) {
        if (bmp != null) Image(bmp, null, Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
    }
}

/** Slider, play, slow motion, "enter / correct" and back to live, at the bottom of the full picture. */
@Composable
fun ReplayControls(r: Replay, onLive: () -> Unit, modifier: Modifier = Modifier) {
    Column(modifier.fillMaxWidth().background(Baba.Panel).safeDrawingPadding().padding(horizontal = 12.dp, vertical = 6.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(stringResource(R.string.replay_ago, r.secondsAgo), color = Baba.White, fontSize = 16.sp, fontWeight = FontWeight.Bold,
                modifier = Modifier.width(76.dp))
            Slider(value = r.index.toFloat(), onValueChange = { r.playing = false; r.index = it.toInt().coerceIn(0, r.frames.lastIndex) },
                valueRange = 0f..r.frames.lastIndex.coerceAtLeast(1).toFloat(), modifier = Modifier.weight(1f).testTag("replay_slider"))
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            GlyphButton(if (r.playing) Icons.Default.Pause else Icons.Default.PlayArrow,
                stringResource(if (r.playing) R.string.replay_pause else R.string.replay_play), onClick = {
                    if (!r.playing && r.index >= r.frames.lastIndex) r.index = 0
                    r.playing = !r.playing
                }, container = Baba.NavyHighest, content = Baba.White, modifier = Modifier.testTag("replay_play"))
            GlyphButton(Icons.Default.SlowMotionVideo, stringResource(R.string.replay_slow), onClick = { r.slow = !r.slow },
                container = Baba.NavyHighest, content = if (r.slow) Baba.Pink else Baba.White)
            Spacer(Modifier.weight(1f))
            Button(onClick = { r.playing = false; r.entering = true }, shape = RoundedCornerShape(16.dp),
                modifier = Modifier.height(52.dp).testTag("replay_enter")) {
                Icon(Icons.Default.EditNote, null); Spacer(Modifier.width(6.dp))
                Text(stringResource(R.string.replay_enter), fontWeight = FontWeight.Bold, maxLines = 1)
            }
            BackToLive(onLive)
        }
    }
}

/** While entering: which moment the next event belongs to, and the ways back. */
@Composable
fun ReplaySceneBar(r: Replay, onLive: () -> Unit, modifier: Modifier = Modifier) {
    Row(modifier.background(Baba.Panel, RoundedCornerShape(24.dp)).padding(start = 14.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(stringResource(R.string.replay_scene, r.secondsAgo), color = Baba.Pink, fontSize = 14.sp, fontWeight = FontWeight.Bold,
            modifier = Modifier.clickable { r.entering = false }.padding(vertical = 14.dp, horizontal = 4.dp))
        RailIcon(Icons.Default.Close, stringResource(R.string.replay_close), onLive, Modifier.testTag("replay_close"), container = Color.Transparent, tint = Baba.Yellow)
    }
}

@Composable
private fun BackToLive(onLive: () -> Unit) {
    Button(onClick = onLive, shape = RoundedCornerShape(16.dp), modifier = Modifier.height(52.dp).testTag("replay_close"),
        contentPadding = PaddingValues(horizontal = 16.dp),
        colors = ButtonDefaults.buttonColors(containerColor = Baba.Yellow, contentColor = Baba.Black)) {
        Icon(Icons.Default.Close, null); Spacer(Modifier.width(6.dp))
        Text(stringResource(R.string.replay_close), fontWeight = FontWeight.Bold, maxLines = 1)
    }
}
