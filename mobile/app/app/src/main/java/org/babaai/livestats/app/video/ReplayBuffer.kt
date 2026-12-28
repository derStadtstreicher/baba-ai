package org.babaai.livestats.app.video

/** A picture (JPEG) of the replay, taken at phone time [wallMs]. */
class ReplayFrame(val wallMs: Long, val jpeg: ByteArray)

/**
 * The last [windowMs] of the camera picture as single JPEGs, about ten a second, so a scene
 * can be looked at again although no video is saved. Lives in memory only: nothing is written
 * to the storage, old pictures are dropped as new ones arrive, and at [maxBytes] the window
 * gets shorter instead of the memory larger. Independent of the recorder, so it also works
 * while the game is recorded. Pure Kotlin; thread-safe.
 */
class ReplayBuffer(
    val windowMs: Long = WINDOW_MS, private val intervalMs: Long = 100, private val maxBytes: Long = 48L * 1024 * 1024,
) {
    private val frames = ArrayDeque<ReplayFrame>()
    private var bytes = 0L

    /** Is it time for the next picture? */
    @Synchronized
    fun wants(wallMs: Long): Boolean {
        val last = frames.lastOrNull() ?: return true
        // a little early is fine, otherwise a 30 fps camera gives 7.5 instead of 10 a second
        return wallMs - last.wallMs >= intervalMs - 10 || wallMs < last.wallMs
    }

    @Synchronized
    fun add(wallMs: Long, jpeg: ByteArray) {
        // the phone's clock was set back: the old pictures would be out of order
        if (frames.isNotEmpty() && wallMs < frames.last().wallMs) clear()
        frames.addLast(ReplayFrame(wallMs, jpeg))
        bytes += jpeg.size
        while (frames.size > 1 && (wallMs - frames.first().wallMs > windowMs || bytes > maxBytes)) bytes -= frames.removeFirst().jpeg.size
    }

    /** The pictures of now, oldest first, not older than [windowMs]. */
    @Synchronized
    fun snapshot(nowMs: Long): List<ReplayFrame> = frames.filter { nowMs - it.wallMs <= windowMs }

    @Synchronized
    fun clear() {
        frames.clear()
        bytes = 0
    }

    val size: Int @Synchronized get() = frames.size

    companion object {
        const val WINDOW_MS = 30_000L
    }
}
