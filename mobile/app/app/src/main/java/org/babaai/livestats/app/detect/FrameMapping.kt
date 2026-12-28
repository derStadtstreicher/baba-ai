package org.babaai.livestats.app.detect

import kotlin.math.min

/**
 * Geometry between a camera buffer, the upright frame the detector sees and the preview on
 * screen (plain Kotlin, unit-tested).
 *
 * `rotationDegrees` is CameraX' `ImageInfo.rotationDegrees`: how far the buffer must be turned
 * **clockwise** to be upright as on the display (0 when the analysis use case rotates the
 * frames itself, as the controller asks for).
 */
object FrameGeometry {
    fun uprightWidth(w: Int, h: Int, rotationDegrees: Int): Int = if (norm(rotationDegrees) % 180 == 0) w else h
    fun uprightHeight(w: Int, h: Int, rotationDegrees: Int): Int = if (norm(rotationDegrees) % 180 == 0) h else w

    /** Buffer x of the upright pixel ([u], [v]) of a [w] x [h] buffer (pixel indices). */
    fun bufferX(u: Int, v: Int, w: Int, h: Int, rotationDegrees: Int): Int = when (norm(rotationDegrees)) {
        90 -> v
        180 -> w - 1 - u
        270 -> w - 1 - v
        else -> u
    }

    /** Buffer y of upright pixel ([u], [v]); see [bufferX]. */
    fun bufferY(u: Int, v: Int, w: Int, h: Int, rotationDegrees: Int): Int = when (norm(rotationDegrees)) {
        90 -> h - 1 - u
        180 -> h - 1 - v
        270 -> u
        else -> v
    }

    fun norm(deg: Int): Int = ((deg % 360) + 360) % 360
}

/**
 * Maps upright analysis-frame pixels onto the preview view (`PreviewView`, scale type
 * FIT_CENTER: the whole preview frame visible, letterboxed in the view).
 *
 * The analysis stream and the preview stream may have different aspect ratios (the app asks
 * for 16:9 analysis frames, like the video, while CameraX' preview default is 4:3). CameraX
 * crops each stream from the same sensor area, centred, as large as the aspect allows, so the
 * wider of the two covers the full width of the other and a centred band of its height (and
 * the narrower one the full height and a centred band of the width). [previewAspect] =
 * upright preview width / height; null = same as the analysis frame.
 */
class PreviewMapping(
    val frameW: Int, val frameH: Int, previewAspect: Float?, val viewW: Float, val viewH: Float,
) {
    private val frameAspect = frameW.toFloat() / frameH
    private val pAspect = previewAspect?.takeIf { it > 0f && it.isFinite() } ?: frameAspect

    /** the preview's picture inside the view (FIT_CENTER) */
    val contentW: Float
    val contentH: Float
    val contentLeft: Float
    val contentTop: Float

    /** the part of the preview picture the analysis frame covers, as fractions of it */
    private val bandW: Float
    private val bandH: Float

    init {
        val s = min(viewW / pAspect, viewH)
        contentW = s * pAspect
        contentH = s
        contentLeft = (viewW - contentW) / 2
        contentTop = (viewH - contentH) / 2
        if (frameAspect >= pAspect) { bandW = 1f; bandH = pAspect / frameAspect }
        else { bandW = frameAspect / pAspect; bandH = 1f }
    }

    fun x(u: Float): Float = contentLeft + (0.5f + (u / frameW - 0.5f) * bandW) * contentW
    fun y(v: Float): Float = contentTop + (0.5f + (v / frameH - 0.5f) * bandH) * contentH
}
