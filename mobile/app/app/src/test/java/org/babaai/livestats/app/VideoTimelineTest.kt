package org.babaai.livestats.app

import org.babaai.livestats.app.video.SessionMeta
import org.babaai.livestats.app.video.SessionRecord
import org.babaai.livestats.app.video.StorageBudget
import org.babaai.livestats.app.video.VideoState
import org.babaai.livestats.app.video.VideoTimeline
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Video time of events across segment files and pauses. */
class VideoTimelineTest {
    private fun ns(s: Double) = (s * 1e9).toLong()
    private val eps = 1e-6

    /**
     * A recording of two segments: the first with a timeout pause, split at 600 s of
     * recorded video; the second stopped after 49.5 s. Elapsed (monotonic) clock in seconds.
     */
    private fun recordedGame(): VideoTimeline {
        val t = VideoTimeline()
        t.segmentStarted("g_s01.mp4", ns(1000.0), wallMs = 0)
        t.status(ns(1300.0), ns(300.0))
        t.paused(ns(1400.0), wallMs = 400_000)
        t.resumed(ns(1700.0), wallMs = 700_000)
        t.status(ns(1750.0), ns(450.0))
        t.segmentFinished(ns(1900.5), ns(600.0), wallMs = 900_500, reason = "split", uri = "content://v/1", nextFollows = true)
        t.segmentStarted("g_s02.mp4", ns(1901.0), wallMs = 901_000)
        t.segmentFinished(ns(1950.5), ns(49.5), wallMs = 950_500, reason = "stopped", nextFollows = false)
        return t
    }

    @Test fun noVideoYet() {
        val p = VideoTimeline().positionAt(ns(5.0))
        assertEquals(VideoState.OFF, p.state)
        assertEquals(0.0, p.sessionS, eps)
        assertNull(p.frame(30))
    }

    @Test fun extrapolatesBetweenStatusReports() {
        val t = VideoTimeline()
        t.segmentStarted("a.mp4", ns(100.0), 0)
        val p = t.positionAt(ns(105.25))
        assertEquals(VideoState.RECORDING, p.state)
        assertEquals(5.25, p.sessionS, eps)
        assertEquals(0, p.segment)
        assertEquals(157, p.frame(30)) // floor(5.25 * 30)
        assertEquals(315, p.frame(60))
        // a status report re-anchors on the recorder's own clock
        t.status(ns(110.0), ns(9.9))
        assertEquals(10.0, t.positionAt(ns(110.1)).sessionS, eps)
    }

    @Test fun eventsAcrossSegmentsAndPauses() {
        val t = VideoTimeline()
        t.segmentStarted("g_s01.mp4", ns(1000.0), 0)
        t.status(ns(1300.0), ns(300.0))
        // 50 s after the last report
        t.positionAt(ns(1350.0)).let {
            assertEquals(350.0, it.sessionS, eps)
            assertEquals(10500, it.frame(30))
            assertEquals(350.0, it.segmentS!!, eps)
        }
        // timeout: filming paused for 300 s, the video does not advance
        t.paused(ns(1400.0), 400_000)
        t.positionAt(ns(1500.0)).let {
            assertEquals(VideoState.PAUSED, it.state)
            assertEquals(400.0, it.sessionS, eps)
            assertEquals(12000, it.frame(30)) // where the video resumes
        }
        t.resumed(ns(1700.0), 700_000)
        assertEquals(410.0, t.positionAt(ns(1710.0)).sessionS, eps)
        t.status(ns(1750.0), ns(450.0))
        assertEquals(460.0, t.positionAt(ns(1760.0)).sessionS, eps)
        // segment length reached: the next file starts after a short gap
        t.segmentFinished(ns(1900.5), ns(600.0), 900_500, "split", "content://v/1", nextFollows = true)
        t.positionAt(ns(1900.7)).let {
            assertEquals(VideoState.BETWEEN_SEGMENTS, it.state)
            assertEquals(600.0, it.sessionS, eps)
        }
        t.segmentStarted("g_s02.mp4", ns(1901.0), 901_000)
        t.positionAt(ns(1911.0)).let {
            assertEquals(VideoState.RECORDING, it.state)
            assertEquals(610.0, it.sessionS, eps)
            assertEquals(1, it.segment)
            assertEquals(10.0, it.segmentS!!, eps)
            assertEquals(18300, it.frame(30))
        }
        t.segmentFinished(ns(1950.5), ns(49.5), 950_500, "stopped", nextFollows = false)
        t.positionAt(ns(2000.0)).let {
            assertEquals(VideoState.OFF, it.state)
            assertEquals(649.5, it.sessionS, eps)
            assertNull(it.frame(30))
        }
    }

    @Test fun segmentRecords() {
        val segs = recordedGame().segments
        assertEquals(2, segs.size)
        val (a, b) = segs
        assertEquals(0.0, a.startS, eps)
        assertEquals(600.0, a.durationS, eps)
        assertEquals("split", a.endReason)
        assertEquals("content://v/1", a.uri)
        assertEquals(1, a.pauses.size)
        assertEquals(400.0, a.pauses[0].segmentS, eps)
        assertEquals(400_000L, a.pauses[0].wallStartMs)
        assertEquals(700_000L, a.pauses[0].wallEndMs)
        assertEquals(600.0, b.startS, eps)
        assertEquals(649.5, b.endS, eps)
        assertEquals("stopped", b.endReason)
    }

    @Test fun locateMapsSessionTimeToFiles() {
        val segs = recordedGame().segments
        assertEquals(0 to 0.0, VideoTimeline.locate(segs, 0.0))
        assertEquals(0, VideoTimeline.locate(segs, 599.9)!!.first)
        assertEquals(1, VideoTimeline.locate(segs, 605.0)!!.first)
        assertEquals(5.0, VideoTimeline.locate(segs, 605.0)!!.second, eps)
        assertEquals(1 to 49.5, VideoTimeline.locate(segs, 649.5))
        assertNull(VideoTimeline.locate(segs, 700.0))
        assertNull(VideoTimeline.locate(emptyList(), 1.0))
    }

    @Test fun recordingAgainContinuesTheSessionTime() {
        // the operator stopped at halftime and starts a new recording (also after an app restart)
        val t = VideoTimeline(recordedGame().segments)
        assertEquals(649.5, t.positionAt(ns(5.0)).sessionS, eps)
        t.segmentStarted("g_s03.mp4", ns(3000.0), 2_000_000)
        assertEquals(2, t.segments.last().index)
        assertEquals(649.5, t.segments.last().startS, eps)
        assertEquals(659.5, t.positionAt(ns(3010.0)).sessionS, eps)
    }

    @Test fun sessionJsonRoundTrip() {
        val meta = SessionMeta("2026-12-26_Test", fps = 60, fpsRequested = 60, width = 1920, height = 1080,
            segmentMinutes = 10, relativePath = "Movies/BABA.AI/2026-12-26_Test/", startedWallMs = 123)
        val rec = SessionRecord(meta, recordedGame().segments)
        val text = rec.encode()
        assertTrue(text.contains("\"schema\": \"baba.session.v1\""))
        assertTrue(text.contains("\"start_s\": 600.0"))
        val back = SessionRecord.decode(text)
        assertEquals(meta, back.meta)
        assertEquals(rec.segments, back.segments)
        assertEquals(649.5, back.totalS, eps)
    }

    @Test fun interruptedSegmentIsClosedOnLoad() {
        val t = VideoTimeline()
        t.segmentStarted("x.mp4", ns(0.0), 0)
        t.status(ns(30.0), ns(30.0))
        val saved = SessionRecord(SessionMeta("g", 30, 30), t.segments) // the app died here
        val loaded = SessionRecord.closeInterrupted(SessionRecord.decode(saved.encode()))
        assertEquals("interrupted", loaded.segments.single().endReason)
        assertEquals(30.0, VideoTimeline(loaded.segments).positionAt(ns(99.0)).sessionS, eps)
    }

    @Test fun storageBudget() {
        val bps = StorageBudget.bytesPerSecond(1080, 30, audio = false) // 16 Mbit/s + 10 %
        assertEquals(2_200_000L, bps)
        val gb = 1024L * 1024 * 1024
        assertFalse(StorageBudget.enoughForGame(10 * gb, bps)) // ~1.3 h
        assertTrue(StorageBudget.enoughForGame(20 * gb, bps))
        assertEquals(StorageBudget.Level.CRITICAL, StorageBudget.level(100L * 1024 * 1024, bps))
        assertEquals(StorageBudget.Level.LOW, StorageBudget.level(2 * gb, bps))
        assertEquals(StorageBudget.Level.OK, StorageBudget.level(20 * gb, bps))
        assertTrue(StorageBudget.bytesPerSecond(1080, 60, true) > bps)
    }
}
