package org.babaai.livestats.app.detect

/**
 * Fills the model input (NHWC float, RGB 0..1, `[1, inH, inW, 3]`) from an RGBA_8888 camera
 * buffer: rotation to upright, letterbox (nearest neighbour; padding grey 114 as in
 * Ultralytics). Plain Kotlin, unit-tested; per frame about inW x inH lookups.
 */
class InputTensor(val inW: Int, val inH: Int) {
    val data = FloatArray(inW * inH * 3)
    private var colU = IntArray(0)
    private var rowV = IntArray(0)
    private var cached: Letterbox? = null

    /**
     * [rgba] holds [w] x [h] pixels, [rowStride] bytes per row, 4 bytes per pixel; the frame
     * is turned by [rotationDegrees] clockwise first. Returns the letterbox for decoding.
     */
    fun fill(rgba: ByteArray, w: Int, h: Int, rowStride: Int, rotationDegrees: Int): Letterbox {
        val uw = FrameGeometry.uprightWidth(w, h, rotationDegrees)
        val uh = FrameGeometry.uprightHeight(w, h, rotationDegrees)
        val lb = cached?.takeIf { it.srcW == uw && it.srcH == uh } ?: Letterbox(uw, uh, inW, inH).also { prepare(it) }
        val pad = 114f / 255f
        var o = 0
        for (iy in 0 until inH) {
            val v = if (iy < lb.padY || iy >= lb.padY + lb.newH) -1 else rowV[iy - lb.padY]
            for (ix in 0 until inW) {
                val u = if (v < 0 || ix < lb.padX || ix >= lb.padX + lb.newW) -1 else colU[ix - lb.padX]
                if (u < 0) {
                    data[o] = pad; data[o + 1] = pad; data[o + 2] = pad
                } else {
                    val bx = FrameGeometry.bufferX(u, v, w, h, rotationDegrees)
                    val by = FrameGeometry.bufferY(u, v, w, h, rotationDegrees)
                    val p = by * rowStride + bx * 4
                    data[o] = (rgba[p].toInt() and 0xFF) * INV255
                    data[o + 1] = (rgba[p + 1].toInt() and 0xFF) * INV255
                    data[o + 2] = (rgba[p + 2].toInt() and 0xFF) * INV255
                }
                o += 3
            }
        }
        return lb
    }

    /** nearest source column / row for every column / row of the scaled frame */
    private fun prepare(lb: Letterbox) {
        colU = IntArray(lb.newW) { ((it + 0.5f) / lb.scaleX).toInt().coerceIn(0, lb.srcW - 1) }
        rowV = IntArray(lb.newH) { ((it + 0.5f) / lb.scaleY).toInt().coerceIn(0, lb.srcH - 1) }
        cached = lb
    }

    private companion object {
        const val INV255 = 1f / 255f
    }
}
