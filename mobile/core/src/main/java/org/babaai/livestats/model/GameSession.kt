package org.babaai.livestats.model

import kotlinx.serialization.json.JsonObject

data class GameInfo(
    val id: String,
    val name: String,
    val teamA: Team,
    val teamB: Team,
    val teamMap: TeamMap = TeamMap.IDENTITY,
    val createdMs: Long = 0L,
) {
    fun team(side: TeamSide): Team = if (side == TeamSide.A) teamA else teamB
}

/**
 * A running game: the pipeline events still to arrive ([feed]), the action log and the video
 * clock. [advanceTo] replays the feed as if the events arrived live; all operator actions
 * append log entries. Pure Kotlin, no Android, so the unit tests drive it directly.
 */
class GameSession(
    val info: GameInfo,
    feed: List<GameEvent>,
    entries: List<LogEntry> = emptyList(),
    clockS: Double = 0.0,
    private val now: () -> Long = System::currentTimeMillis,
    var operator: String = "operator",
) {
    val feed: List<GameEvent> = feed.sortedBy { it.timeS }
    private val log = ArrayList(entries)
    val entries: List<LogEntry> get() = log
    var clockS: Double = clockS
        private set
    private var folded: List<LiveEvent>? = null

    /** end of the feed (or the clock, for a game without a feed) */
    val durationS: Double get() = maxOf(feed.lastOrNull()?.timeS ?: 0.0, clockS)

    val events: List<LiveEvent>
        get() = folded ?: LogFold.fold(log).also { folded = it }

    private fun nextSeq() = (log.lastOrNull()?.seq ?: 0) + 1

    private fun append(e: LogEntry): LogEntry {
        log.add(e)
        folded = null
        return e
    }

    /** Moves the clock forward and logs every feed event up to [t]. Returns the new arrivals. */
    fun advanceTo(t: Double): List<GameEvent> {
        if (t > clockS) clockS = t
        val seen = log.mapNotNullTo(HashSet()) { (it as? LogEntry.Detected)?.event?.id }
        val due = feed.filter { it.timeS <= clockS && it.id !in seen }
        due.forEach { append(LogEntry.Detected(nextSeq(), now(), it)) }
        return due
    }

    fun find(id: String): LiveEvent? = events.firstOrNull { it.event.id == id }

    /**
     * Adds an event by hand at [timeS] (default: the current clock). [frame] and [extra] (more
     * fields for the export, e.g. the video position of a filmed game) are optional.
     */
    fun add(
        kind: EventKind, team: TeamSide?, shot: ShotType?, player: Int?, timeS: Double = clockS,
        frame: Int? = null, extra: JsonObject = JsonObject(emptyMap()),
    ): GameEvent {
        val seq = nextSeq()
        val e = GameEvent(id = "m$seq", timeS = timeS, kind = kind, team = team,
            shot = if (kind.isShot) shot else null, player = player, frame = frame, source = SOURCE_MANUAL,
            teamRaw = team?.json, extra = extra)
        append(LogEntry.Added(seq, now(), operator, e))
        return e
    }

    /** Changes an event; returns false if it does not exist, is deleted or nothing changed. */
    fun edit(id: String, change: (GameEvent) -> GameEvent): Boolean {
        val cur = find(id) ?: return false
        if (cur.deleted) return false
        val after = change(cur.event).let {
            it.copy(id = cur.event.id, teamRaw = if (it.team != cur.event.team) it.team?.json else it.teamRaw,
                shot = if (it.kind.isShot) it.shot else null)
        }
        if (after == cur.event) return false
        append(LogEntry.Edited(nextSeq(), now(), operator, cur.event, after))
        return true
    }

    fun delete(id: String): Boolean {
        val cur = find(id) ?: return false
        if (cur.deleted) return false
        append(LogEntry.Deleted(nextSeq(), now(), operator, cur.event))
        return true
    }

    fun confirm(id: String): Boolean {
        val cur = find(id) ?: return false
        if (cur.deleted || cur.confirmed) return false
        append(LogEntry.Confirmed(nextSeq(), now(), operator, id))
        return true
    }

    /** Takes back the newest correction that is not undone yet. Returns it, or null. */
    fun undo(): LogEntry? {
        val target = LogFold.undoTarget(log) ?: return null
        append(LogEntry.Undone(nextSeq(), now(), operator, target.seq))
        return target
    }

    fun canUndo(): Boolean = LogFold.undoTarget(log) != null

    fun boxScore(): BoxScore = BoxScore.of(events, info.teamA.numbers, info.teamB.numbers)
}
