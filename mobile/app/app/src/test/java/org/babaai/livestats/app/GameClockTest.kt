package org.babaai.livestats.app

import org.babaai.livestats.app.game.ClockStage
import org.babaai.livestats.app.game.GameClock
import org.babaai.livestats.app.game.SetupJson
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class GameClockTest {
    private val start = GameClock.start(periodLengthS = 600, overtimeLengthS = 300)

    @Test fun startStopCountsDown() {
        assertEquals(600_000L, start.remainingAt(0))
        assertFalse(start.running)
        val c = start.start(1_000)
        assertTrue(c.running)
        assertEquals(539_000L, c.remainingAt(62_000))
        val stopped = c.stop(101_000)
        assertFalse(stopped.running)
        assertEquals(500_000L, stopped.remainingAt(999_999)) // a stopped clock does not move
        assertEquals(100_000L, stopped.elapsedAt(0))
        // start twice / stop twice change nothing
        assertSame(c, c.start(5_000))
        assertSame(stopped, stopped.stop(7_000))
        assertEquals(stopped.start(10), stopped.toggle(10))
    }

    @Test fun adjustKeepsWithinThePeriod() {
        val c = start.start(0).stop(10_000) // 590 s left
        assertEquals(591_000L, c.adjust(1_000, 20_000).remainingAt(20_000))
        assertEquals(600_000L, c.adjust(60_000, 20_000).remainingAt(0))
        assertEquals(0L, c.adjust(-700_000, 0).remainingAt(0))
        // adjusting a running clock re-anchors it at "now"
        val r = start.start(0).adjust(-10_000, 30_000) // 570 - 10 = 560 s at 30 s
        assertTrue(r.running)
        assertEquals(550_000L, r.remainingAt(40_000))
    }

    @Test fun expiresAndStopsAtZero() {
        val c = start.start(0)
        assertFalse(c.isExpiredAt(599_999))
        assertTrue(c.isExpiredAt(600_000))
        assertEquals(0L, c.remainingAt(700_000))
        val settled = c.settle(700_000)
        assertFalse(settled.running)
        assertEquals(0L, settled.remainingMs)
        assertSame(settled, settled.start(800_000)) // no start at 0:00
        assertSame(start, start.settle(5)) // a stopped clock is left alone
    }

    @Test fun quartersAndOvertime() {
        var c = start
        assertEquals("Q1", c.periodLabel())
        c = c.start(0).nextPeriod()
        assertEquals(2, c.period)
        assertFalse(c.running)
        assertEquals(600_000L, c.remainingMs)
        c = c.nextPeriod().nextPeriod()
        assertEquals("Q4", c.periodLabel())
        assertFalse(c.isOvertime)
        c = c.nextPeriod()
        assertEquals("OT1", c.periodLabel())
        assertTrue(c.isOvertime)
        assertEquals(300_000L, c.remainingMs)
        assertEquals(300_000L, c.lengthMs)
        assertEquals("OT2", c.nextPeriod().periodLabel())
        // undo an accidental "end quarter"
        val back = c.previousPeriod()
        assertEquals("Q4", back.periodLabel())
        assertEquals(0L, back.remainingMs)
        assertSame(start, start.previousPeriod())
    }

    @Test fun quarterFlow() {
        assertEquals(ClockStage.READY, start.stage)
        assertSame(start, start.finishPeriod(0)) // nothing to finish or choose before the start
        assertSame(start, start.startNextQuarter(0))
        assertSame(start, start.startOvertime(0))
        assertSame(start, start.endGame())
        val paused = start.start(0).stop(60_000)
        assertEquals(ClockStage.PLAYING, paused.stage)
        assertTrue(paused.start(90_000).running) // resume
        val done = paused.start(90_000).finishPeriod(100_000)
        assertEquals(ClockStage.FINISHED, done.stage)
        assertFalse(done.running)
        assertEquals(530_000L, done.remainingMs)
        assertSame(done, done.start(110_000)) // finished: only the three choices
        // finished by mistake: back into the quarter, paused, with its time
        val back = done.reopen()
        assertEquals(ClockStage.PLAYING, back.stage)
        assertEquals(530_000L, back.remainingAt(200_000))
        // next quarter runs at once with the full time
        val q2 = done.startNextQuarter(200_000)
        assertEquals("Q2", q2.periodLabel())
        assertEquals(599_000L, q2.remainingAt(201_000))
    }

    @Test fun clockAtZeroFinishesTheQuarter() {
        val c = start.start(0).settle(600_000)
        assertEquals(ClockStage.FINISHED, c.stage)
        assertEquals(0L, c.remainingMs)
        assertTrue(c.canStartNextQuarter)
    }

    @Test fun afterTheLastQuarterOvertimeOrEnd() {
        var c = start.start(0).finishPeriod(1)
        repeat(3) { c = c.startNextQuarter(10).finishPeriod(20) }
        assertEquals("Q4", c.periodLabel())
        assertFalse(c.canStartNextQuarter) // no fifth quarter
        assertSame(c, c.startNextQuarter(30))
        val ot = c.startOvertime(30)
        assertEquals("OT1", ot.periodLabel())
        assertEquals(300_000L, ot.remainingAt(30))
        assertTrue(ot.running)
        assertEquals("OT2", ot.finishPeriod(40).startOvertime(50).periodLabel())
        val end = c.endGame()
        assertEquals(ClockStage.GAME_OVER, end.stage)
        assertSame(end, end.start(60))
        assertSame(end, end.startOvertime(60))
        assertEquals(c, end.reopen())
        // overtime after fewer quarters is still the first overtime
        assertEquals("OT1", start.start(0).finishPeriod(1).startOvertime(2).periodLabel())
    }

    @Test fun stageSurvivesSaveAndLoad() {
        val done = start.start(0).finishPeriod(5_000)
        for (c in listOf(start, start.start(0), start.start(0).stop(5), done, done.endGame()))
            assertEquals(c, SetupJson.decodeClock(SetupJson.encodeClock(c)))
    }

    @Test fun clocksOfOlderVersionsGetAStage() {
        fun old(remaining: Long, since: String = "null") = SetupJson.decodeClock(
            """{"period_length_s":600,"overtime_length_s":300,"regular_periods":4,"period":2,"remaining_ms":$remaining,"running_since_ms":$since}""").stage
        assertEquals(ClockStage.READY, old(600_000))
        assertEquals(ClockStage.PLAYING, old(400_000))
        assertEquals(ClockStage.PLAYING, old(600_000, "1000"))
        assertEquals(ClockStage.FINISHED, old(0))
    }

    @Test fun eightMinuteQuarters() {
        val c = GameClock.start(480, 300)
        assertEquals(480_000L, c.remainingMs)
        assertEquals(480_000L, c.nextPeriod().remainingMs)
    }

    @Test fun scoreboardFormat() {
        assertEquals("10:00", GameClock.format(600_000))
        assertEquals("9:59", GameClock.format(599_000))
        assertEquals("10:00", GameClock.format(599_001)) // whole seconds round up
        assertEquals("1:00", GameClock.format(60_000))
        assertEquals("0:59.9", GameClock.format(59_950))
        assertEquals("0:05.0", GameClock.format(5_000))
        assertEquals("0:00.0", GameClock.format(-3))
    }

    @Test fun runningClockSurvivesSaveAndLoad() {
        val c = start.start(1_700_000_000_000).nextPeriod().start(1_700_000_100_000)
        val back = SetupJson.decodeClock(SetupJson.encodeClock(c))
        assertEquals(c, back)
        assertEquals(c.remainingAt(1_700_000_160_000), back.remainingAt(1_700_000_160_000))
    }
}
