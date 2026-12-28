package org.babaai.livestats.app.detect

import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * One detected object in **upright frame pixels** (the analysis frame after rotation, the
 * way the preview shows it): left/top/right/bottom, class index of the model ([DetectorModel.labels])
 * and confidence 0..1.
 */
data class DetBox(val cls: Int, val conf: Float, val left: Float, val top: Float, val right: Float, val bottom: Float) {
    val width: Float get() = right - left
    val height: Float get() = bottom - top
}

/**
 * Ultralytics-style letterbox of a [srcW] x [srcH] frame into the model input [inW] x [inH]:
 * scaled by the same factor in x and y to fit, centred, the rest padded (grey 114).
 * [toSourceX] / [toSourceY] map model input pixels back to frame pixels.
 */
class Letterbox(val srcW: Int, val srcH: Int, val inW: Int, val inH: Int) {
    /** size of the scaled frame inside the input */
    val newW: Int
    val newH: Int
    /** left / top padding in input pixels */
    val padX: Int
    val padY: Int
    /** input pixels per frame pixel (x and y differ only by rounding of [newW] / [newH]) */
    val scaleX: Float
    val scaleY: Float

    init {
        require(srcW > 0 && srcH > 0 && inW > 0 && inH > 0) { "empty size" }
        val r = min(inW.toFloat() / srcW, inH.toFloat() / srcH)
        newW = (srcW * r).roundToInt().coerceIn(1, inW)
        newH = (srcH * r).roundToInt().coerceIn(1, inH)
        padX = (inW - newW) / 2
        padY = (inH - newH) / 2
        scaleX = newW.toFloat() / srcW
        scaleY = newH.toFloat() / srcH
    }

    fun toSourceX(x: Float): Float = ((x - padX) / scaleX).coerceIn(0f, srcW.toFloat())
    fun toSourceY(y: Float): Float = ((y - padY) / scaleY).coerceIn(0f, srcH.toFloat())
}

/**
 * Turns the raw model output into [DetBox]es (plain Kotlin, unit-tested). Two layouts:
 *
 *  - **end-to-end** (YOLO26 one-to-one head, what the app ships): `[1, N, 6]`, one row per
 *    candidate `x1, y1, x2, y2, score, class` in model input pixels, already free of
 *    duplicates (no NMS in the model or here); rows below the threshold are skipped.
 *  - **raw** (one-to-many head, `[1, 4 + nc, A]`, channel-major): per anchor `cx, cy, w, h`
 *    (normalised 0..1 by the input size in the LiteRT export, or input pixels) and one score per
 *    class; the best class per anchor above the threshold, then class-wise [nms].
 */
object DetectionDecoder {
    const val MAX_DET = 300

    /** End-to-end rows ([rows] x 6 floats from [out]); result sorted by confidence, highest first. */
    fun decodeEnd2End(out: FloatArray, rows: Int, lb: Letterbox, minConf: Float, numClasses: Int): List<DetBox> {
        val res = ArrayList<DetBox>()
        for (i in 0 until min(rows, out.size / 6)) {
            val o = i * 6
            val conf = out[o + 4]
            if (!(conf >= minConf)) continue // also drops NaN
            val cls = out[o + 5].roundToInt()
            if (cls !in 0 until numClasses) continue
            res += box(cls, conf, out[o], out[o + 1], out[o + 2], out[o + 3], lb) ?: continue
        }
        res.sortByDescending { it.conf }
        return res
    }

    /**
     * Raw rows: [out] is `[(4 + numClasses) x anchors]`, channel-major. [normalized] = box
     * channels divided by the input size (LiteRT export of Ultralytics).
     */
    fun decodeRaw(
        out: FloatArray, anchors: Int, numClasses: Int, lb: Letterbox, minConf: Float,
        iouThreshold: Float = 0.7f, normalized: Boolean = true,
    ): List<DetBox> {
        require(out.size >= (4 + numClasses) * anchors) { "output too small" }
        val sx = if (normalized) lb.inW.toFloat() else 1f
        val sy = if (normalized) lb.inH.toFloat() else 1f
        val cand = ArrayList<DetBox>()
        for (a in 0 until anchors) {
            var best = -1
            var bestScore = minConf
            for (c in 0 until numClasses) {
                val s = out[(4 + c) * anchors + a]
                if (s >= bestScore) { bestScore = s; best = c }
            }
            if (best < 0) continue
            val cx = out[a] * sx
            val cy = out[anchors + a] * sy
            val w = out[2 * anchors + a] * sx
            val h = out[3 * anchors + a] * sy
            cand += box(best, bestScore, cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2, lb) ?: continue
        }
        return nms(cand, iouThreshold)
    }

    /** Greedy non-maximum suppression within each class; sorted by confidence, at most [maxDet]. */
    fun nms(boxes: List<DetBox>, iouThreshold: Float, maxDet: Int = MAX_DET): List<DetBox> {
        val sorted = boxes.sortedByDescending { it.conf }
        val kept = ArrayList<DetBox>()
        for (b in sorted) {
            if (kept.size >= maxDet) break
            if (kept.none { it.cls == b.cls && iou(it, b) > iouThreshold }) kept += b
        }
        return kept
    }

    fun iou(a: DetBox, b: DetBox): Float {
        val w = min(a.right, b.right) - max(a.left, b.left)
        val h = min(a.bottom, b.bottom) - max(a.top, b.top)
        if (w <= 0f || h <= 0f) return 0f
        val inter = w * h
        val union = a.width * a.height + b.width * b.height - inter
        return if (union <= 0f) 0f else inter / union
    }

    private fun box(cls: Int, conf: Float, x1: Float, y1: Float, x2: Float, y2: Float, lb: Letterbox): DetBox? {
        val l = lb.toSourceX(min(x1, x2))
        val r = lb.toSourceX(max(x1, x2))
        val t = lb.toSourceY(min(y1, y2))
        val b = lb.toSourceY(max(y1, y2))
        // entirely in the padding: nothing left after clamping
        if (r - l < 0.5f || b - t < 0.5f) return null
        return DetBox(cls, conf, l, t, r, b)
    }
}
