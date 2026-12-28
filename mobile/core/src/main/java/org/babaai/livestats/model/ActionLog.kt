package org.babaai.livestats.model

/**
 * The action log is append-only: a detected event, a hand-added event and every correction
 * (edit, delete, confirm, undo) is its own entry, so the original detection stays and each
 * correction can later serve as a training example. The current events are a fold over it.
 */
sealed class LogEntry {
    abstract val seq: Int
    abstract val wallMs: Long
    abstract val by: String

    /** event from the pipeline (live: arrived at its time_s) */
    data class Detected(override val seq: Int, override val wallMs: Long, val event: GameEvent,
                        override val by: String = "pipeline") : LogEntry()

    /** event entered by hand */
    data class Added(override val seq: Int, override val wallMs: Long, override val by: String,
                     val event: GameEvent) : LogEntry()

    /** full snapshots before and after; only kind, team, shot, player and time change */
    data class Edited(override val seq: Int, override val wallMs: Long, override val by: String,
                      val before: GameEvent, val after: GameEvent) : LogEntry()

    data class Deleted(override val seq: Int, override val wallMs: Long, override val by: String,
                       val before: GameEvent) : LogEntry()

    /** operator checked an uncertain event and found it right */
    data class Confirmed(override val seq: Int, override val wallMs: Long, override val by: String,
                         val eventId: String) : LogEntry()

    /** takes back the correction with sequence number [targetSeq] */
    data class Undone(override val seq: Int, override val wallMs: Long, override val by: String,
                      val targetSeq: Int) : LogEntry()

    /** the event this entry is about (null for an undo) */
    val targetId: String?
        get() = when (this) {
            is Detected -> event.id
            is Added -> event.id
            is Edited -> after.id
            is Deleted -> before.id
            is Confirmed -> eventId
            is Undone -> null
        }

    val isCorrection: Boolean get() = this is Added || this is Edited || this is Deleted || this is Confirmed
}

/** An event in the current state of the log. */
data class LiveEvent(
    val event: GameEvent,
    /** the event as first logged (detected or added) */
    val original: GameEvent,
    val manual: Boolean,
    val deleted: Boolean = false,
    val confirmed: Boolean = false,
    /** the correction entries that apply to this event, oldest first */
    val corrections: List<LogEntry> = emptyList(),
) {
    val corrected: Boolean get() = corrections.any { it is LogEntry.Edited || it is LogEntry.Deleted }
    val needsReview: Boolean get() = !deleted && !confirmed && !corrected && event.isUncertain()
}

object LogFold {
    /** Sequence numbers of corrections that were undone. */
    fun undone(entries: List<LogEntry>): Set<Int> =
        entries.filterIsInstance<LogEntry.Undone>().map { it.targetSeq }.toSet()

    /**
     * Order of the game: by the moment of the scene (`scene_ms`, phone time) when every event has
     * one, as in a game kept live, where parts without a recording have no video time to sort by.
     * Otherwise by video time. Equal keys keep the log order.
     */
    fun ordered(events: Collection<LiveEvent>): List<LiveEvent> {
        val scene = events.associate { it.event.id to it.event.sceneMs }
        return if (events.isNotEmpty() && scene.values.none { it == null }) events.sortedBy { scene[it.event.id]!! }
        else events.sortedBy { it.event.timeS }
    }

    /** Current events (deleted ones included, flagged), see [ordered]. */
    fun fold(entries: List<LogEntry>): List<LiveEvent> {
        val skip = undone(entries)
        val byId = LinkedHashMap<String, LiveEvent>()
        for (e in entries) {
            if (e.seq in skip) continue
            when (e) {
                is LogEntry.Detected -> byId[e.event.id] = LiveEvent(e.event, e.event, manual = false)
                is LogEntry.Added -> byId[e.event.id] = LiveEvent(e.event, e.event, manual = true, corrections = listOf(e))
                is LogEntry.Edited -> byId[e.after.id]?.let {
                    byId[e.after.id] = it.copy(event = e.after, corrections = it.corrections + e)
                }
                is LogEntry.Deleted -> byId[e.before.id]?.let {
                    byId[e.before.id] = it.copy(deleted = true, corrections = it.corrections + e)
                }
                is LogEntry.Confirmed -> byId[e.eventId]?.let {
                    byId[e.eventId] = it.copy(confirmed = true, corrections = it.corrections + e)
                }
                is LogEntry.Undone -> Unit
            }
        }
        return ordered(byId.values)
    }

    /** The latest correction that can still be undone (a stack: undo always takes the newest). */
    fun undoTarget(entries: List<LogEntry>): LogEntry? {
        val skip = undone(entries)
        return entries.lastOrNull { it.isCorrection && it.seq !in skip }
    }
}
