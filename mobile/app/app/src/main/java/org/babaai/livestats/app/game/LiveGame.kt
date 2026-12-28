package org.babaai.livestats.app.game

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.babaai.livestats.app.video.SegmentRecord
import org.babaai.livestats.app.video.SessionRecord
import org.babaai.livestats.app.video.VideoPosition
import org.babaai.livestats.app.video.VideoTimeline
import org.babaai.livestats.io.EventsJsonl
import org.babaai.livestats.model.EventKind
import org.babaai.livestats.model.GameEvent
import org.babaai.livestats.model.GameSession
import org.babaai.livestats.model.ShotType
import org.babaai.livestats.model.TeamSide

/**
 * Fields an event entered while filming carries in addition to the pipeline schema:
 *  - video_state      recording / paused / between_segments / off (see [org.babaai.livestats.app.video.VideoState])
 *  - video_segment    index of the segment file (session.json), null if not filmed
 *  - video_segment_s  position inside that file
 *  - quarter          1..4, 5 = first overtime ...
 *  - game_clock_s     remaining time of the quarter on the operator's game clock
 *  - game_clock_running  whether that clock was running
 *  - wall_ms          phone time of the tap (ms since 1970)
 *  - scene_ms         phone time of the scene: the tap, or the moment shown in the replay; the
 *                     order of the events in a game kept live
 * `time_s` is the session time (position in the concatenated segment files), `frame` the
 * frame number at the session's nominal fps (null when not filmed).
 */
object EventStamp {
    fun extra(pos: VideoPosition, clock: GameClock, nowMs: Long, sceneMs: Double = nowMs.toDouble()): JsonObject = buildJsonObject {
        put("video_state", pos.state.json)
        put("video_segment", pos.segment)
        put("video_segment_s", pos.segmentS?.let(SessionRecord::round3))
        put("quarter", clock.period)
        put("game_clock_s", Math.round(clock.remainingAt(sceneMs.toLong()).coerceAtMost(clock.lengthMs) / 100.0) / 10.0)
        put("game_clock_running", clock.running)
        put("wall_ms", nowMs)
        put("scene_ms", sceneMs)
    }

    /** The event at a corrected time: frame and segment position follow the new time. */
    fun retime(e: GameEvent, segments: List<SegmentRecord>, fps: Int, beforeS: Double = e.timeS): GameEvent {
        if (!e.extra.containsKey("video_segment")) return e
        val loc = VideoTimeline.locate(segments, e.timeS)
        // the place in the order follows the new time: through the video where there is one (over pauses)
        val scene = VideoTimeline.wallAt(segments, e.timeS)?.takeIf { it > 0 } ?: e.sceneMs?.let { it + (e.timeS - beforeS) * 1000 }
        val extra = JsonObject(e.extra + (if (e.sceneMs == null || scene == null) emptyMap() else mapOf("scene_ms" to JsonPrimitive(scene))) + mapOf(
            "video_segment" to JsonPrimitive(loc?.first),
            "video_segment_s" to JsonPrimitive(loc?.second?.let(SessionRecord::round3)),
        ))
        return e.copy(frame = loc?.let { VideoPosition.frameAt(e.timeS, fps) }, extra = extra)
    }
}

/**
 * A game in the store app: its setup, the action log (core [GameSession]) and the game
 * clock. Pure Kotlin; the view model keeps one and saves it after every change.
 */
class LiveGame(var setup: GameSetup, val session: GameSession, var clock: GameClock) {

    /**
     * Adds an event at the video position [pos] (time_s = session time, frame at [fps]).
     * [sceneMs]: the moment it belongs to, earlier than [nowMs] when entered from the replay.
     */
    fun add(team: TeamSide?, kind: EventKind, shot: ShotType?, player: Int?, pos: VideoPosition, fps: Int, nowMs: Long,
            sceneMs: Long = nowMs): GameEvent {
        clock = clock.settle(nowMs)
        if (pos.sessionS > session.clockS) session.advanceTo(pos.sessionS)
        return session.add(kind, team, shot, player, timeS = pos.sessionS, frame = pos.frame(fps),
            extra = EventStamp.extra(pos, clock, nowMs, freeScene(sceneMs)))
    }

    /** Applies a correction from the sheet; a changed time moves frame and segment position too. */
    fun edit(id: String, after: GameEvent, segments: List<SegmentRecord>, fps: Int): Boolean {
        val before = session.find(id)?.event ?: return false
        val fixed = if (after.timeS != before.timeS) EventStamp.retime(after, segments, fps, before.timeS) else after
        return session.edit(id) { fixed }
    }

    /** Two events of the same scene (a basket and its foul) keep the order they were entered in and can still be swapped. */
    private fun freeScene(sceneMs: Long): Double {
        val taken = session.events.mapNotNullTo(HashSet()) { it.event.sceneMs }
        var s = sceneMs.toDouble()
        while (s in taken) s += 1.0
        return s
    }

    /** Place of an event without video time in the order of the game: index and number of events; null if it has a video time. */
    fun orderOf(id: String): Pair<Int, Int>? {
        val list = session.events.filter { !it.deleted }
        if (session.events.any { it.event.sceneMs == null }) return null
        val i = list.indexOfFirst { it.event.id == id }
        return if (i < 0 || !list[i].event.isUnfilmed) null else i to list.size
    }

    /** Moves an event without video time one place earlier ([dir] -1) or later (+1); an edit in the log, so undo works. */
    fun move(id: String, dir: Int): Boolean {
        val (i, n) = orderOf(id) ?: return false
        if (i + dir !in 0 until n) return false
        val list = session.events.filter { !it.deleted }.map { it.event }
        val pass = list[i + dir]
        val beyond = list.getOrNull(i + 2 * dir)
        val scene = if (beyond != null) (pass.sceneMs!! + beyond.sceneMs!!) / 2 else pass.sceneMs!! + dir * 1000
        return session.edit(id) {
            it.copy(timeS = pass.timeS, extra = JsonObject(it.extra + mapOf("scene_ms" to JsonPrimitive(scene))))
        }
    }

    /** Ids of the events touched last (added or corrected), newest first. */
    fun recentIds(n: Int): List<String> {
        val live = session.events.filter { !it.deleted }.associateBy { it.event.id }
        val skip = org.babaai.livestats.model.LogFold.undone(session.entries)
        return session.entries.asReversed().asSequence()
            .filter { it.seq !in skip }
            .mapNotNull { it.targetId }.distinct().filter { it in live }.take(n).toList()
    }

    fun score(side: TeamSide): Int = session.boxScore().score(side)
}

/** The files shared after a game. */
object ExportBundle {
    fun eventsName(id: String) = "${id}_events_corrected.jsonl"
    fun logName(id: String) = "${id}_actionlog.jsonl"
    fun sessionName(id: String) = "${id}_session.json"
    fun setupName(id: String) = "${id}_setup.json"

    /**
     * name -> content: the corrected events (pipeline schema), the action log, the setup
     * (teams, rosters with names) and, for a filmed game, the session JSON.
     */
    fun files(game: LiveGame, sessionRecord: SessionRecord?): Map<String, String> {
        val id = game.setup.id
        val out = LinkedHashMap<String, String>()
        out[eventsName(id)] = EventsJsonl.export(game.session.events)
        out[logName(id)] = EventsJsonl.encodeLog(game.session.entries)
        out[setupName(id)] = SetupJson.encode(game.setup)
        if (sessionRecord != null && sessionRecord.segments.isNotEmpty()) out[sessionName(id)] = sessionRecord.encode()
        return out
    }
}
