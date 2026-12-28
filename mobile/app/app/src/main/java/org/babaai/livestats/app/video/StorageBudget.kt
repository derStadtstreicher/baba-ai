package org.babaai.livestats.app.video

/**
 * How long the free storage lasts. The recorder is asked for fixed bit rates
 * ([videoBitRate]); the estimate adds 10 % for container overhead and encoder overshoot.
 */
object StorageBudget {
    enum class Level { OK, LOW, CRITICAL }

    /** a full game with warm-up and breaks */
    const val GAME_SECONDS = 2 * 3600L
    /** below this the recording is stopped cleanly before the recorder runs out of space */
    const val STOP_BYTES = 300L * 1024 * 1024
    /** warn while filming when less than this much recording time is left */
    const val LOW_SECONDS = 20 * 60L

    fun videoBitRate(height: Int, fps: Int): Int = when {
        height >= 2160 -> if (fps > 30) 60_000_000 else 40_000_000
        height >= 1080 -> if (fps > 30) 24_000_000 else 16_000_000
        else -> if (fps > 30) 14_000_000 else 10_000_000
    }

    fun bytesPerSecond(height: Int, fps: Int, audio: Boolean): Long {
        val bits = videoBitRate(height, fps).toLong() + if (audio) 192_000 else 0
        return bits / 8 * 11 / 10
    }

    fun secondsLeft(freeBytes: Long, bytesPerSecond: Long): Long =
        ((freeBytes - STOP_BYTES).coerceAtLeast(0)) / bytesPerSecond.coerceAtLeast(1)

    fun level(freeBytes: Long, bytesPerSecond: Long): Level = when {
        freeBytes <= STOP_BYTES -> Level.CRITICAL
        secondsLeft(freeBytes, bytesPerSecond) < LOW_SECONDS -> Level.LOW
        else -> Level.OK
    }

    /** Enough space for a whole game ([GAME_SECONDS]) before filming starts? */
    fun enoughForGame(freeBytes: Long, bytesPerSecond: Long): Boolean =
        secondsLeft(freeBytes, bytesPerSecond) >= GAME_SECONDS
}
