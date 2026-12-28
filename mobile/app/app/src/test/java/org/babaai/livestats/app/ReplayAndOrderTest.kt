package org.babaai.livestats.app

import org.babaai.livestats.app.game.GameClock
import org.babaai.livestats.app.game.GameSetup
import org.babaai.livestats.app.game.LiveGame
import org.babaai.livestats.app.game.TeamSetup
import org.babaai.livestats.app.video.ReplayBuffer
import org.babaai.livestats.app.video.VideoPosition
import org.babaai.livestats.app.video.VideoState
import org.babaai.livestats.app.video.VideoTimeline
import org.babaai.livestats.io.EventsJsonl
import org.babaai.livestats.model.EventKind
import org.babaai.livestats.model.GameInfo
import org.babaai.livestats.model.GameSession
import org.babaai.livestats.model.ShotType
import org.babaai.livestats.model.Team
import org.babaai.livestats.model.TeamSide
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The replay buffer, the video position of an earlier scene, and the order of the events. */
class ReplayAndOrderTest {
    // ---- buffer ----

    @Test
    fun keepsOnlyTheLast30Seconds() {
        val b = ReplayBuffer()
        for (t in 0L..90_000L step 33) if (b.wants(t)) b.add(t, ByteArray(100))
        val s = b.snapshot(90_000)
        assertTrue(s.first().wallMs >= 60_000)
        assertTrue(s.last().wallMs > 89_800)
        assertTrue("about ten a second: ${s.size}", s.size in 280..340)
        assertTrue(b.size <= s.size + 1)
        // camera stopped for a while: what is older than 30 s is not shown
        assertEquals(0, b.snapshot(130_000).size)
        b.clear()
        assertEquals(0, b.size)
    }

    @Test
    fun memoryIsLimited() {
        val b = ReplayBuffer(maxBytes = 1000)
        for (i in 0..50) b.add(i * 100L, ByteArray(100))
        assertEquals(10, b.size)
        // clock set back: starts again instead of mixing up the order
        b.add(10, ByteArray(100))
        assertEquals(1, b.size)
    }

    // ---- video position of a scene ----

    private fun ns(ms: Long) = ms * 1_000_000

    @Test
    fun positionOfAnEarlierScene() {
        val t = VideoTimeline()
        assertEquals(VideoState.OFF, t.positionAtWall(500, ns(1000)).state)
        t.segmentStarted("a", ns(1_000), 1_000)
        t.paused(ns(11_000), 11_000)
        t.resumed(ns(31_000), 31_000)
        t.status(ns(41_000), ns(20_000))
        fun at(ms: Long) = t.positionAtWall(ms, ns(41_000))
        assertEquals(5.0, at(6_000).sessionS, 1e-6)
        assertEquals(10.0, at(20_000).sessionS, 1e-6)
        assertEquals(VideoState.PAUSED, at(20_000).state)
        assertEquals(15.0, at(36_000).sessionS, 1e-6)
        assertEquals(VideoState.OFF, at(900).state) // before the recording
        t.segmentFinished(ns(41_000), ns(20_000), 41_000, "stopped", nextFollows = false)
        t.segmentStarted("b", ns(60_000), 60_000)
        assertEquals(20.0, t.positionAtWall(50_000, ns(70_000)).sessionS, 1e-6)
        assertNull(t.positionAtWall(50_000, ns(70_000)).segment)
        assertEquals(24.0, t.positionAtWall(64_000, ns(70_000)).sessionS, 1e-6)
        // and back: over the pause
        assertEquals(36_000.0, VideoTimeline.wallAt(t.segments, 15.0)!!, 1e-6)
        assertEquals(6_000.0, VideoTimeline.wallAt(t.segments, 5.0)!!, 1e-6)
    }

    // ---- order ----

    private val setup = GameSetup(id = "g", title = "t", date = "2026-12-27", home = TeamSetup("H", 1), away = TeamSetup("G", 2), createdMs = 0)
    private fun game() = LiveGame(setup, GameSession(GameInfo("g", "t", Team(TeamSide.A, "H", listOf(1)), Team(TeamSide.B, "G", listOf(2))), emptyList()), GameClock(600, 300, remainingMs = 600_000).start(0))
    private fun LiveGame.tap(player: Int, now: Long, scene: Long = now, pos: VideoPosition = VideoPosition.NONE) =
        add(TeamSide.A, EventKind.MAKE, ShotType.P2, player, pos, 30, now, scene).id
    private fun LiveGame.players() = session.events.filter { !it.deleted }.map { it.event.player }

    @Test
    fun replayedSceneGoesToItsPlace() {
        val g = game()
        g.tap(1, 10_000)
        g.tap(2, 20_000)
        val late = g.tap(3, 25_000, scene = 15_000)
        assertEquals(listOf(1, 3, 2), g.players())
        assertEquals("Q1 9:45", g.session.find(late)!!.event.timeLabel())
        // the same frozen scene twice: in the order entered
        g.tap(4, 26_000, scene = 15_000)
        assertEquals(listOf(1, 3, 4, 2), g.players())
    }

    @Test
    fun orderHoldsAcrossTheStages() {
        val g = game()
        g.tap(1, 10_000) // live, no recording
        g.tap(2, 40_000, pos = VideoPosition(5.0, VideoState.RECORDING, 0, 5.0))
        g.tap(3, 60_000, pos = VideoPosition(20.0, VideoState.OFF, null, null)) // recording stopped
        g.tap(4, 90_000, scene = 65_000, pos = VideoPosition(20.0, VideoState.OFF, null, null))
        g.tap(5, 80_000, pos = VideoPosition(20.0, VideoState.OFF, null, null))
        assertEquals(listOf(1, 2, 3, 4, 5), g.players())
    }

    @Test
    fun moveEarlierLaterAndUndo() {
        val g = game()
        g.tap(1, 10_000); g.tap(2, 20_000); g.tap(3, 30_000)
        val id = g.tap(4, 40_000)
        assertFalse(g.move(id, 1)) // already last
        repeat(3) { assertTrue(g.move(id, -1)) }
        assertEquals(listOf(4, 1, 2, 3), g.players())
        assertFalse(g.move(id, -1))
        assertTrue(g.move(id, 1))
        assertEquals(listOf(1, 4, 2, 3), g.players())
        g.session.undo()
        assertEquals(listOf(4, 1, 2, 3), g.players())
        assertEquals(0 to 4, g.orderOf(id))
        // the exported file has the same order
        val out = EventsJsonl.parse(EventsJsonl.export(g.session.events)).events.map { it.event.player }
        assertEquals(listOf(4, 1, 2, 3), out)
    }

    @Test
    fun correctedVideoTimeMovesOverThePause() {
        val t = VideoTimeline()
        t.segmentStarted("a", ns(1_000), 1_000)
        t.paused(ns(11_000), 11_000)
        t.resumed(ns(611_000), 611_000)
        t.status(ns(631_000), ns(30_000))
        val g = game()
        g.tap(1, 10_000, pos = t.positionAtWall(10_000, ns(631_000)))
        g.tap(2, 300_000, pos = t.positionAtWall(300_000, ns(631_000))) // in the pause
        val id = g.tap(3, 616_000, pos = t.positionAtWall(616_000, ns(631_000)))
        assertNull(g.orderOf(id)) // filmed: corrected in seconds
        val e = g.session.find(id)!!.event
        assertEquals(15.0, e.timeS, 1e-6)
        assertTrue(g.edit(id, e.copy(timeS = 5.0), t.segments, 30))
        assertEquals(listOf(3, 1, 2), g.players())
    }
}
