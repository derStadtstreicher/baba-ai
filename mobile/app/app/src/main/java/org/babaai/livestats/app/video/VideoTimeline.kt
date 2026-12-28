package org.babaai.livestats.app.video

import kotlin.math.floor

/** What the camera was doing at a moment of the game. */
enum class VideoState(val json: String) {
    /** a segment is being recorded: the moment is in the video */
    RECORDING("recording"),
    /** filming is paused (timeout, halftime): the moment is not in the video; the position is where the video resumes */
    PAUSED("paused"),
    /** the short gap between two segment files; the position is the boundary */
    BETWEEN_SEGMENTS("between_segments"),
    /** not filming (not started yet or stopped); the position is the end of the video so far */
    OFF("off"),
}

/**
 * Position in the video of a session. [sessionS] is the time in the concatenation of all
 * segment files in order (paused stretches are not in the files, so they take no time);
 * this is the `time_s` of an event. [segment] / [segmentS] give the same position inside
 * one file.
 */
data class VideoPosition(val sessionS: Double, val state: VideoState, val segment: Int?, val segmentS: Double?) {
    /** Frame number at [fps] (nominal: phones may record a variable frame rate), null if not filmed. */
    fun frame(fps: Int): Int? = if (segment == null) null else frameAt(sessionS, fps)

    companion object {
        val NONE = VideoPosition(0.0, VideoState.OFF, null, null)
        fun frameAt(timeS: Double, fps: Int): Int = floor(timeS * fps + 1e-6).toInt()
    }
}

/** A pause inside a segment. */
data class PauseRecord(
    /** position in the segment file where the pause happened (and where the video resumes) */
    val segmentS: Double,
    /** the same position in session time */
    val sessionS: Double,
    val wallStartMs: Long,
    val wallEndMs: Long? = null,
)

/** One video file of a session. */
data class SegmentRecord(
    val index: Int,
    val fileName: String,
    /** session time where this file begins: the sum of the durations of the files before */
    val startS: Double,
    /** recorded duration (pauses excluded); final once [endReason] is set */
    val durationS: Double,
    val wallStartMs: Long,
    val wallEndMs: Long? = null,
    val uri: String? = null,
    val pauses: List<PauseRecord> = emptyList(),
    /** "split" (segment length reached), "stopped", "error:<code>"; null while recording */
    val endReason: String? = null,
) {
    val endS: Double get() = startS + durationS
}

/**
 * Bookkeeping of the video time of a filming session that consists of several segment
 * files, each of which may contain pauses. The camera reports the recorded duration of the
 * current file now and then ([status]); between reports the position is extrapolated with
 * the monotonic clock (elapsedRealtimeNanos). Pure Kotlin, driven by the recorder's events,
 * so the unit tests can replay a whole game.
 */
class VideoTimeline(segments: List<SegmentRecord> = emptyList()) {
    private val segs = ArrayList(segments)
    val segments: List<SegmentRecord> get() = segs

    /** a segment is recording (or paused inside it) */
    var active = false
        private set
    var paused = false
        private set
    /** a segment ended and the next one is about to start */
    var switching = false
        private set

    private var anchorNs = 0L
    private var anchorRecordedNs = 0L

    /** Session time covered by finished segments. */
    private fun finishedS(): Double = segs.filter { it.endReason != null }.sumOf { it.durationS }

    private fun recordedNsAt(elapsedNs: Long): Long =
        if (paused) anchorRecordedNs else anchorRecordedNs + (elapsedNs - anchorNs).coerceAtLeast(0)

    /** Total recorded time (all segments, including the running one). */
    fun totalS(elapsedNs: Long): Double = finishedS() + if (active) recordedNsAt(elapsedNs) / 1e9 else 0.0

    fun segmentStarted(fileName: String, elapsedNs: Long, wallMs: Long): SegmentRecord {
        if (active) segmentFinished(elapsedNs, null, wallMs, "error:not_finalized", nextFollows = false)
        val seg = SegmentRecord(segs.size, fileName, finishedS(), 0.0, wallMs)
        segs.add(seg)
        active = true
        paused = false
        switching = false
        anchorNs = elapsedNs
        anchorRecordedNs = 0
        return seg
    }

    /** The recorder's report: [recordedNs] of the current file recorded at [elapsedNs]. */
    fun status(elapsedNs: Long, recordedNs: Long) {
        if (!active) return
        anchorNs = elapsedNs
        anchorRecordedNs = recordedNs
        updateCurrent { it.copy(durationS = recordedNs / 1e9) }
    }

    fun paused(elapsedNs: Long, wallMs: Long) {
        if (!active || paused) return
        val r = recordedNsAt(elapsedNs)
        anchorRecordedNs = r
        anchorNs = elapsedNs
        paused = true
        updateCurrent {
            it.copy(durationS = r / 1e9, pauses = it.pauses + PauseRecord(r / 1e9, it.startS + r / 1e9, wallMs))
        }
    }

    fun resumed(elapsedNs: Long, wallMs: Long) {
        if (!active || !paused) return
        paused = false
        anchorNs = elapsedNs
        updateCurrent { closePause(it, wallMs) }
    }

    /**
     * The current file is complete. [recordedNs] is the final recorded duration if the recorder
     * reported one. [nextFollows]: a new segment starts right away (split), so events until
     * then are put at the boundary.
     */
    fun segmentFinished(elapsedNs: Long, recordedNs: Long?, wallMs: Long, reason: String, uri: String? = null, nextFollows: Boolean) {
        if (!active) return
        val r = recordedNs ?: recordedNsAt(elapsedNs)
        updateCurrent { closePause(it, wallMs).copy(durationS = r / 1e9, wallEndMs = wallMs, endReason = reason, uri = uri ?: it.uri) }
        active = false
        paused = false
        switching = nextFollows
    }

    /** The next segment did not start after a split (error); the session is off. */
    fun switchFailed() {
        switching = false
    }

    fun setUri(index: Int, uri: String) {
        if (index in segs.indices) segs[index] = segs[index].copy(uri = uri)
    }

    fun positionAt(elapsedNs: Long): VideoPosition {
        if (active) {
            val cur = segs.last()
            val segS = recordedNsAt(elapsedNs) / 1e9
            return VideoPosition(cur.startS + segS, if (paused) VideoState.PAUSED else VideoState.RECORDING, cur.index, segS)
        }
        val end = finishedS()
        val last = segs.lastOrNull() ?: return VideoPosition.NONE
        return if (switching) VideoPosition(end, VideoState.BETWEEN_SEGMENTS, last.index, last.durationS)
        else VideoPosition(end, VideoState.OFF, null, null)
    }

    /**
     * The position of an earlier moment [wallMs] (phone time), e.g. of a scene in the replay:
     * pauses and the time between two recordings take no video time. [elapsedNs] is now.
     */
    fun positionAtWall(wallMs: Long, elapsedNs: Long): VideoPosition {
        var before: SegmentRecord? = null
        for (s in segs) {
            if (wallMs < s.wallStartMs) return gapBefore(s, before)
            val end = s.wallEndMs
            if (end == null || wallMs <= end) {
                var ms = wallMs - s.wallStartMs
                for (p in s.pauses) {
                    if (wallMs < p.wallStartMs) break
                    val pEnd = p.wallEndMs
                    if (pEnd == null || wallMs < pEnd) return VideoPosition(p.sessionS, VideoState.PAUSED, s.index, p.segmentS)
                    ms -= pEnd - p.wallStartMs
                }
                val limit = if (s.endReason != null) s.durationS else recordedNsAt(elapsedNs) / 1e9
                val segS = (ms / 1000.0).coerceIn(0.0, limit)
                return VideoPosition(s.startS + segS, VideoState.RECORDING, s.index, segS)
            }
            before = s
        }
        return positionAt(elapsedNs)
    }

    private fun gapBefore(next: SegmentRecord, prev: SegmentRecord?): VideoPosition =
        if (prev?.endReason == "split") VideoPosition(prev.endS, VideoState.BETWEEN_SEGMENTS, prev.index, prev.durationS)
        else VideoPosition(next.startS, VideoState.OFF, null, null)

    private fun closePause(s: SegmentRecord, wallMs: Long): SegmentRecord {
        val p = s.pauses.lastOrNull() ?: return s
        if (p.wallEndMs != null) return s
        return s.copy(pauses = s.pauses.dropLast(1) + p.copy(wallEndMs = wallMs))
    }

    private fun updateCurrent(f: (SegmentRecord) -> SegmentRecord) {
        if (segs.isNotEmpty()) segs[segs.size - 1] = f(segs.last())
    }

    companion object {
        /** The phone time at which session time [timeS] was filmed; null if there is no video at that time. */
        fun wallAt(segments: List<SegmentRecord>, timeS: Double): Double? {
            val (index, segS) = locate(segments, timeS) ?: return null
            val s = segments.first { it.index == index }
            val paused = s.pauses.filter { it.segmentS < segS }.sumOf { p -> p.wallEndMs?.let { it - p.wallStartMs } ?: 0L }
            return s.wallStartMs + segS * 1000 + paused
        }

        /**
         * The segment and the position in it of session time [timeS], e.g. after an event's
         * time was corrected. Null if there is no video at that time.
         */
        fun locate(segments: List<SegmentRecord>, timeS: Double): Pair<Int, Double>? {
            if (segments.isEmpty() || timeS < 0) return null
            for (s in segments) if (timeS < s.endS) return s.index to (timeS - s.startS)
            val last = segments.last()
            return if (timeS <= last.endS + 1e-6) last.index to last.durationS else null
        }
    }
}
