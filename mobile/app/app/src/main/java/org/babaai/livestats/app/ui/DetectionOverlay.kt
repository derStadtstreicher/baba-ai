package org.babaai.livestats.app.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.babaai.livestats.app.BuildConfig
import org.babaai.livestats.app.R
import org.babaai.livestats.app.detect.DetectorModel
import org.babaai.livestats.app.detect.LiveDetections
import org.babaai.livestats.app.detect.PreviewMapping
import org.babaai.livestats.app.video.FilmPhase
import org.babaai.livestats.app.video.FilmState
import java.util.Locale

/** ball orange, hoop lime, players thin white */
private fun boxColor(cls: Int): Color = when (cls) {
    DetectorModel.BALL -> Baba.Orange
    DetectorModel.HOOP -> Baba.Yellow
    else -> Baba.White
}

/**
 * The detector's boxes over the camera preview (same size as the `PreviewView`, which shows
 * the preview stream FIT_CENTER). [previewAspect]: upright width / height of the preview
 * stream ([FilmState.previewAspect]); the mapping is [PreviewMapping]. [filled]: there is no
 * picture behind the boxes (stage "live"), so they are drawn as solid shapes. Draws nothing until the
 * first analysed frame.
 */
@Composable
fun DetectionLayer(previewAspect: Float?, modifier: Modifier = Modifier, filled: Boolean = false) {
    val frame by LiveDetections.frame.collectAsState()
    Canvas(modifier.fillMaxSize()) {
        val f = frame ?: return@Canvas
        val m = PreviewMapping(f.frameW, f.frameH, previewAspect, size.width, size.height)
        for (b in f.boxes) {
            val c = boxColor(b.cls)
            val l = m.x(b.left)
            val t = m.y(b.top)
            val w = m.x(b.right) - l
            val h = m.y(b.bottom) - t
            val stroke = if (b.cls == DetectorModel.PLAYER) 1.dp.toPx() else 2.5.dp.toPx()
            if (filled && b.cls == DetectorModel.BALL) drawCircle(c, maxOf(w, h, 10.dp.toPx()) / 2, Offset(l + w / 2, t + h / 2))
            else {
                if (filled) drawRect(c.copy(alpha = 0.35f), Offset(l, t), Size(w, h))
                drawRect(c, Offset(l, t), Size(w, h), style = Stroke(stroke))
            }
        }
    }
}

/**
 * Small status in a corner while detection is on: backend, inference time and analysed frames
 * per second, or why there are no boxes (starting, camera cannot do it).
 */
@Composable
fun DetectionStatus(film: FilmState, modifier: Modifier = Modifier) {
    val frame by LiveDetections.frame.collectAsState()
    val failed by LiveDetections.failed.collectAsState()
    val f = frame
    val text = when {
        failed -> stringResource(R.string.detection_unavailable)
        (film.phase == FilmPhase.READY || film.recording) && !film.analysis -> stringResource(R.string.detection_unavailable)
        f == null -> stringResource(R.string.detection_loading)
        // running: the speed is for testing on phones, not for the game
        !BuildConfig.DEBUG || f.fps == 0f -> return
        else -> String.format(Locale.ROOT, "%s %.0f ms · %.1f fps", f.backend, f.inferenceMs, f.fps)
    }
    Text(
        text, color = Baba.White, fontSize = 11.sp, maxLines = 1, fontWeight = FontWeight.Medium,
        modifier = modifier.background(Baba.Panel, RoundedCornerShape(6.dp)).padding(horizontal = 6.dp, vertical = 2.dp),
    )
}
