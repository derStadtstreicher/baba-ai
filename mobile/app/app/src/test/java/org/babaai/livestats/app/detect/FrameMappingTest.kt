package org.babaai.livestats.app.detect

import org.junit.Assert.assertEquals
import org.junit.Test

class FrameMappingTest {
    private val eps = 1e-2f

    /** Turns a w x h buffer of ints by [deg] clockwise, the obvious way, as a reference. */
    private fun rotate(buf: Array<IntArray>, deg: Int): Array<IntArray> {
        var b = buf
        repeat(deg / 90) {
            val h = b.size
            val w = b[0].size
            // clockwise: new[y][x] = old[h - 1 - x][y], new size h x w
            b = Array(w) { y -> IntArray(h) { x -> b[h - 1 - x][y] } }
        }
        return b
    }

    @Test fun uprightPixelsMatchARotatedBuffer() {
        val w = 4
        val h = 3
        val buf = Array(h) { y -> IntArray(w) { x -> y * 10 + x } } // buf[y][x]
        for (deg in listOf(0, 90, 180, 270)) {
            val up = rotate(buf, deg)
            assertEquals(FrameGeometry.uprightWidth(w, h, deg), up[0].size)
            assertEquals(FrameGeometry.uprightHeight(w, h, deg), up.size)
            for (v in up.indices) for (u in up[0].indices) {
                val bx = FrameGeometry.bufferX(u, v, w, h, deg)
                val by = FrameGeometry.bufferY(u, v, w, h, deg)
                assertEquals("deg $deg at ($u, $v)", up[v][u], buf[by][bx])
            }
        }
        assertEquals(270, FrameGeometry.norm(-90))
    }

    @Test fun sameAspectPillarboxedView() {
        // 16:9 frame and preview on a 20:9 phone: bars left and right
        val m = PreviewMapping(640, 360, null, 2400f, 1080f)
        assertEquals(1920f, m.contentW, eps)
        assertEquals(240f, m.contentLeft, eps)
        assertEquals(240f, m.x(0f), eps)
        assertEquals(0f, m.y(0f), eps)
        assertEquals(2160f, m.x(640f), eps)
        assertEquals(1080f, m.y(360f), eps)
        assertEquals(1200f, m.x(320f), eps)
    }

    @Test fun wideAnalysisOn4by3Preview() {
        // CameraX' default 4:3 preview: the 16:9 analysis frame is its centred band of 3/4 height
        val m = PreviewMapping(640, 360, 4f / 3f, 2400f, 1080f)
        assertEquals(1440f, m.contentW, eps)
        assertEquals(480f, m.contentLeft, eps)
        assertEquals(480f, m.x(0f), eps)
        assertEquals(135f, m.y(0f), eps)
        assertEquals(1920f, m.x(640f), eps)
        assertEquals(945f, m.y(360f), eps)
        assertEquals(540f, m.y(180f), eps)
    }

    @Test fun narrowAnalysisOnWidePreviewInATallView() {
        // 4:3 analysis on a 16:9 preview, view taller than 16:9: bars top and bottom
        val m = PreviewMapping(640, 480, 16f / 9f, 1600f, 1200f)
        assertEquals(1600f, m.contentW, eps)
        assertEquals(900f, m.contentH, eps)
        assertEquals(150f, m.contentTop, eps)
        // the 4:3 frame covers the full height and the centred 3/4 of the width
        assertEquals(200f, m.x(0f), eps)
        assertEquals(1400f, m.x(640f), eps)
        assertEquals(150f, m.y(0f), eps)
        assertEquals(1050f, m.y(480f), eps)
    }
}
