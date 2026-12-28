package org.babaai.livestats.app.video

/** One upright camera frame, 4 bytes per pixel; [pixels] is reused after [FrameAnalyzer.analyze] returns. */
class RgbaFrame(val pixels: ByteArray, val width: Int, val height: Int, val rowStride: Int, val rotationDegrees: Int)

/**
 * Seam for on-device detection: [org.babaai.livestats.app.detect.LiveDetector] (LiteRT model:
 * ball, hoop, players) plugs in here and shows the objects on the live screen.
 * [FilmingController] binds a CameraX `ImageAnalysis` use case next to the preview and the
 * video recording (RGBA, upright, 16:9 like the video, 1280 x 720) and hands a copy of a frame
 * to [analyze] on a thread of its own whenever the last one is done, with the frame's position
 * in the video, so a detection can become an event with the same `time_s` / `frame` as a tapped one.
 *
 * Events (a make at the hoop) will go through [FrameAnalysis.sink]; nothing is reported yet.
 * Not every camera can bind a third use case: the controller then falls back to preview +
 * video ([FilmState.analysis] stays false: no objects, no replay).
 */
interface FrameAnalyzer {
    fun analyze(frame: RgbaFrame, position: VideoPosition)

    /** The camera was closed: forget the last result. */
    fun reset() {}
}

/** A detection from a [FrameAnalyzer]; mapped onto the pipeline event fields. */
data class Detection(
    val position: VideoPosition,
    /** "make", "miss", "shot" */
    val kind: String,
    /** "A", "B", "team1", "team2" or null */
    val team: String? = null,
    val shot: String? = null,
    val player: Int? = null,
    val conf: Double? = null,
)

object FrameAnalysis {
    @Volatile var enabled: Boolean = true
    @Volatile var analyzer: FrameAnalyzer? = null
    @Volatile var sink: ((Detection) -> Unit)? = null

    val active: Boolean get() = enabled && analyzer != null
}
