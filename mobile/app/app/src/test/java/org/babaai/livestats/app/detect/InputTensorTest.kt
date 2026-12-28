package org.babaai.livestats.app.detect

import org.junit.Assert.assertEquals
import org.junit.Test

class InputTensorTest {
    private val pad = 114

    /** RGBA buffer, R = x, G = y, B = 200, rows padded to [rowStride] bytes */
    private fun frame(w: Int, h: Int, rowStride: Int) = ByteArray(rowStride * h).also { b ->
        for (y in 0 until h) for (x in 0 until w) {
            val p = y * rowStride + x * 4
            b[p] = x.toByte(); b[p + 1] = y.toByte(); b[p + 2] = 200.toByte(); b[p + 3] = 255.toByte()
        }
    }

    /** the input pixel as 0..255 values, rounded (the tensor holds value / 255) */
    private fun InputTensor.rgb(x: Int, y: Int): List<Int> = (0 until 3).map { Math.round(data[(y * inW + x) * 3 + it] * 255f) }

    @Test fun letterboxedWithPaddingAndRowStride() {
        val t = InputTensor(8, 8)
        val lb = t.fill(frame(4, 2, rowStride = 20), 4, 2, 20, 0)
        assertEquals(2, lb.padY)
        assertEquals(listOf(pad, pad, pad), t.rgb(0, 0))
        assertEquals(listOf(pad, pad, pad), t.rgb(7, 7))
        // scale 2: input (x, y) shows frame pixel (x / 2, (y - 2) / 2)
        assertEquals(listOf(0, 0, 200), t.rgb(0, 2))
        assertEquals(listOf(3, 1, 200), t.rgb(7, 5))
        assertEquals(listOf(1, 0, 200), t.rgb(3, 3))
    }

    @Test fun rotatedFrameIsUpright() {
        // buffer 4 x 2, turned 90 degrees clockwise: upright 2 x 4, fills a 4 x 8 input exactly at scale 2
        val t = InputTensor(4, 8)
        val lb = t.fill(frame(4, 2, rowStride = 16), 4, 2, 16, 90)
        assertEquals(2, lb.srcW)
        assertEquals(4, lb.srcH)
        assertEquals(0, lb.padX)
        assertEquals(0, lb.padY)
        // upright (0, 0) is the buffer's bottom-left pixel (0, 1); upright (1, 3) is buffer (3, 0)
        assertEquals(listOf(0, 1), t.rgb(0, 0).take(2))
        assertEquals(listOf(3, 0), t.rgb(3, 7).take(2))
    }
}
