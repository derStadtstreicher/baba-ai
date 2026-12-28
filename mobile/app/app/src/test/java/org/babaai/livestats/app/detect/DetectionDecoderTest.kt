package org.babaai.livestats.app.detect

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DetectionDecoderTest {
    private val eps = 1e-3f

    @Test fun letterbox16by9IntoModelInput() {
        val lb = Letterbox(640, 360, 640, 384)
        assertEquals(640, lb.newW)
        assertEquals(360, lb.newH)
        assertEquals(0, lb.padX)
        assertEquals(12, lb.padY)
        assertEquals(100f, lb.toSourceY(112f), eps)
        // the padding clamps to the frame
        assertEquals(0f, lb.toSourceY(3f), eps)
        assertEquals(360f, lb.toSourceY(383f), eps)
    }

    @Test fun letterbox4by3IsPillarboxed() {
        val lb = Letterbox(640, 480, 640, 384)
        assertEquals(512, lb.newW)
        assertEquals(384, lb.newH)
        assertEquals(64, lb.padX)
        assertEquals(0, lb.padY)
        assertEquals(320f, lb.toSourceX(320f), eps) // centre stays the centre
        assertEquals(0f, lb.toSourceX(64f), eps)
    }

    /** Rows as the shipped model gives them for the test frame of a real game (PC run, LiteRT). */
    @Test fun end2EndRowsOfTheRealModel() {
        val out = floatArrayOf(
            52.920982f, 175.12283f, 90.220276f, 242.96323f, 0.8953926f, 2f, // player
            445.1122f, 186.76332f, 454.14932f, 199.70457f, 0.58459413f, 1f, // ball
            148.31316f, 132.93484f, 166.10512f, 145.12846f, 0.870112f, 0f, // hoop
            10f, 10f, 20f, 20f, 0.1f, 2f, // below the threshold
            0f, 0f, 0f, 0f, 0f, 0f, // empty row
        )
        val lb = Letterbox(1920, 1080, 640, 384) // the 1080p frame, scale 1/3, 12 px top
        val boxes = DetectionDecoder.decodeEnd2End(out, 5, lb, 0.25f, 3)
        assertEquals(listOf(2, 0, 1), boxes.map { it.cls }) // by confidence
        val ball = boxes.last()
        assertEquals(445.1122f * 3, ball.left, 0.01f)
        assertEquals((186.76332f - 12) * 3, ball.top, 0.01f)
        assertEquals(454.14932f * 3, ball.right, 0.01f)
        assertEquals((199.70457f - 12) * 3, ball.bottom, 0.01f)
        assertEquals(0.5846f, ball.conf, eps)
    }

    @Test fun end2EndDropsUnknownClassesNaNAndBoxesInThePadding() {
        val out = floatArrayOf(
            10f, 20f, 30f, 40f, 0.9f, 7f, // class 7 does not exist
            10f, 20f, 30f, 40f, Float.NaN, 1f,
            10f, 0f, 30f, 11f, 0.9f, 1f, // entirely in the top padding
            30f, 40f, 10f, 20f, 0.5f, 1f, // corners swapped: still a box
        )
        val boxes = DetectionDecoder.decodeEnd2End(out, 4, Letterbox(640, 360, 640, 384), 0.25f, 3)
        assertEquals(1, boxes.size)
        assertEquals(10f, boxes[0].left, eps)
        assertEquals(8f, boxes[0].top, eps)
        assertEquals(30f, boxes[0].right, eps)
        assertEquals(28f, boxes[0].bottom, eps)
    }

    /** raw layout: [4 + nc][anchors], normalised boxes; NMS within a class only */
    @Test fun rawWithNms() {
        val nc = 3
        val anchors = 4
        val lb = Letterbox(640, 384, 640, 384) // no padding: frame = input
        val out = FloatArray((4 + nc) * anchors)
        fun anchor(a: Int, cx: Float, cy: Float, w: Float, h: Float, scores: FloatArray) {
            out[a] = cx / 640; out[anchors + a] = cy / 384; out[2 * anchors + a] = w / 640; out[3 * anchors + a] = h / 384
            scores.forEachIndexed { c, s -> out[(4 + c) * anchors + a] = s }
        }
        anchor(0, 100f, 100f, 40f, 80f, floatArrayOf(0f, 0f, 0.9f)) // player
        anchor(1, 102f, 101f, 40f, 80f, floatArrayOf(0f, 0f, 0.8f)) // same player again: suppressed
        anchor(2, 101f, 100f, 40f, 80f, floatArrayOf(0f, 0.6f, 0.1f)) // ball on the player: other class, kept
        anchor(3, 300f, 200f, 10f, 10f, floatArrayOf(0.1f, 0.2f, 0.05f)) // below the threshold
        val boxes = DetectionDecoder.decodeRaw(out, anchors, nc, lb, 0.25f, iouThreshold = 0.7f)
        assertEquals(2, boxes.size)
        assertEquals(2, boxes[0].cls)
        assertEquals(0.9f, boxes[0].conf, eps)
        assertEquals(80f, boxes[0].left, 0.01f)
        assertEquals(60f, boxes[0].top, 0.01f)
        assertEquals(120f, boxes[0].right, 0.01f)
        assertEquals(140f, boxes[0].bottom, 0.01f)
        assertEquals(1, boxes[1].cls)
    }

    @Test fun iouAndNmsLimits() {
        val a = DetBox(0, 0.9f, 0f, 0f, 10f, 10f)
        val b = DetBox(0, 0.8f, 5f, 0f, 15f, 10f)
        assertEquals(50f / 150f, DetectionDecoder.iou(a, b), eps)
        assertEquals(0f, DetectionDecoder.iou(a, DetBox(0, 0.5f, 20f, 20f, 30f, 30f)), eps)
        // iou 1/3 is below 0.5: both stay; with 0.3 the weaker goes
        assertEquals(2, DetectionDecoder.nms(listOf(b, a), 0.5f).size)
        assertEquals(listOf(a), DetectionDecoder.nms(listOf(b, a), 0.3f))
        val many = (0 until 10).map { DetBox(1, it / 10f, it * 20f, 0f, it * 20f + 10f, 10f) }
        val kept = DetectionDecoder.nms(many, 0.5f, maxDet = 3)
        assertEquals(3, kept.size)
        assertTrue(kept[0].conf > kept[1].conf && kept[1].conf > kept[2].conf)
    }
}
