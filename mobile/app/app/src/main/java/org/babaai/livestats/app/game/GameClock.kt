package org.babaai.livestats.app.game

import java.util.Locale

/** Where the current period stands. */
enum class ClockStage(val json: String) {
    /** not started yet: "start quarter" */
    READY("ready"),
    /** started: running or paused */
    PLAYING("playing"),
    /** ended (by the operator or at 0:00): next quarter, overtime or end of the game */
    FINISHED("finished"),
    GAME_OVER("game_over"),
}

/**
 * The game clock as the operator runs it: quarters (FIBA: 4 x 10 min), overtimes, a
 * countdown that starts and stops with the referee's whistle. Immutable; every operation
 * returns a new clock. Times are wall-clock milliseconds (System.currentTimeMillis), so a
 * saved running clock keeps running across an app restart.
 *
 * [period] counts from 1; periods after [regularPeriods] are overtimes.
 */
data class GameClock(
    val periodLengthS: Int,
    val overtimeLengthS: Int,
    val regularPeriods: Int = 4,
    val period: Int = 1,
    /** remaining time of the period when the clock was last started or stopped */
    val remainingMs: Long,
    /** wall time the clock was started, or null while it is stopped */
    val runningSinceMs: Long? = null,
    val stage: ClockStage = inferStage(remainingMs, runningSinceMs, (if (period > regularPeriods) overtimeLengthS else periodLengthS) * 1000L),
) {
    val running: Boolean get() = runningSinceMs != null
    val isOvertime: Boolean get() = period > regularPeriods
    val lengthMs: Long get() = (if (isOvertime) overtimeLengthS else periodLengthS) * 1000L

    fun remainingAt(nowMs: Long): Long =
        runningSinceMs?.let { (remainingMs - (nowMs - it)).coerceAtLeast(0) } ?: remainingMs

    /** Played time of the current period. */
    fun elapsedAt(nowMs: Long): Long = lengthMs - remainingAt(nowMs)

    fun isExpiredAt(nowMs: Long): Boolean = remainingAt(nowMs) <= 0

    /** Starts the period or resumes it after a pause; a finished period stays finished. */
    fun start(nowMs: Long): GameClock =
        if (running || remainingMs <= 0 || stage == ClockStage.FINISHED || stage == ClockStage.GAME_OVER) this
        else copy(runningSinceMs = nowMs, stage = ClockStage.PLAYING)

    fun stop(nowMs: Long): GameClock =
        if (!running) this else copy(remainingMs = remainingAt(nowMs), runningSinceMs = null)

    fun toggle(nowMs: Long): GameClock = if (running) stop(nowMs) else start(nowMs)

    /** Corrects the remaining time by [deltaMs] (kept within 0..period length). */
    fun adjust(deltaMs: Long, nowMs: Long): GameClock {
        val r = (remainingAt(nowMs) + deltaMs).coerceIn(0, lengthMs)
        return copy(remainingMs = r, runningSinceMs = runningSinceMs?.let { nowMs })
    }

    /** A clock that ran out while running is stopped at 0:00, which finishes the period. */
    fun settle(nowMs: Long): GameClock = if (running && isExpiredAt(nowMs)) finishPeriod(nowMs) else this

    /** "Finish quarter": stops the clock; the remaining time is kept for [reopen]. */
    fun finishPeriod(nowMs: Long): GameClock =
        if (stage != ClockStage.PLAYING) this else stop(nowMs).copy(stage = ClockStage.FINISHED)

    /** There are only [regularPeriods] quarters; after the last one comes overtime or the end. */
    val canStartNextQuarter: Boolean get() = stage == ClockStage.FINISHED && period < regularPeriods

    /** "Start next quarter": the clock runs at once. */
    fun startNextQuarter(nowMs: Long): GameClock = if (canStartNextQuarter) nextPeriod().start(nowMs) else this

    /** "Start overtime": the clock runs at once. Quarters not played are skipped, so the first overtime is always OT1. */
    fun startOvertime(nowMs: Long): GameClock =
        if (stage != ClockStage.FINISHED) this
        else copy(period = maxOf(period, regularPeriods)).nextPeriod().start(nowMs)

    fun endGame(): GameClock = if (stage == ClockStage.FINISHED) copy(stage = ClockStage.GAME_OVER) else this

    /** Takes back "end game" (to the choice) or "finish quarter" (paused, with the time it had). */
    fun reopen(): GameClock = when (stage) {
        ClockStage.GAME_OVER -> copy(stage = ClockStage.FINISHED)
        ClockStage.FINISHED -> copy(stage = ClockStage.PLAYING)
        else -> this
    }

    /** Ends the current period: the next quarter (or overtime) with a full, stopped clock. */
    fun nextPeriod(): GameClock {
        val p = period + 1
        val len = if (p > regularPeriods) overtimeLengthS else periodLengthS
        return copy(period = p, remainingMs = len * 1000L, runningSinceMs = null, stage = ClockStage.READY)
    }

    /**
     * Back to the previous period, paused at 0:00 (corrects an accidental "end quarter";
     * the operator sets the time with [adjust]).
     */
    fun previousPeriod(): GameClock =
        if (period <= 1) this else copy(period = period - 1, remainingMs = 0, runningSinceMs = null, stage = ClockStage.PLAYING)

    /** "Q1".."Q4", "OT1", "OT2" ... */
    fun periodLabel(): String = if (isOvertime) "OT${period - regularPeriods}" else "Q$period"

    companion object {
        /** The stage of a clock saved without one (app 0.9.1 and older). */
        fun inferStage(remainingMs: Long, runningSinceMs: Long?, lengthMs: Long): ClockStage = when {
            runningSinceMs != null -> ClockStage.PLAYING
            remainingMs <= 0 -> ClockStage.FINISHED
            remainingMs < lengthMs -> ClockStage.PLAYING
            else -> ClockStage.READY
        }

        fun start(periodLengthS: Int, overtimeLengthS: Int, regularPeriods: Int = 4) =
            GameClock(periodLengthS, overtimeLengthS, regularPeriods, 1, periodLengthS * 1000L, null)

        /** "9:59" (whole seconds rounded up), tenths in the last minute ("0:42.3", cut off) as on a scoreboard. */
        fun format(remainingMs: Long): String {
            val ms = remainingMs.coerceAtLeast(0)
            return if (ms >= 60_000) {
                val s = (ms + 999) / 1000
                String.format(Locale.ROOT, "%d:%02d", s / 60, s % 60)
            } else {
                val tenths = ms / 100
                String.format(Locale.ROOT, "0:%02d.%d", tenths / 10, tenths % 10)
            }
        }
    }
}
