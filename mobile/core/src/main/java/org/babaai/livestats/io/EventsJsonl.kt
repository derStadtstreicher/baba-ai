package org.babaai.livestats.io

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.babaai.livestats.model.EventKind
import org.babaai.livestats.model.GameEvent
import org.babaai.livestats.model.LiveEvent
import org.babaai.livestats.model.LogEntry
import org.babaai.livestats.model.ShotType
import org.babaai.livestats.model.TeamMap
import org.babaai.livestats.model.TeamSide

/** An imported event with the correction fields of an earlier app export (if present). */
data class ParsedEvent(
    val event: GameEvent,
    val origin: String = "detected",
    val deleted: Boolean = false,
    val confirmed: Boolean = false,
)

data class ParseResult(val events: List<ParsedEvent>, val skipped: Int)

/**
 * Reads and writes the pipeline's `<game>_events.jsonl` (docs/pipeline_contracts.md).
 *
 * Export = the pipeline schema (time_s, frame, kind, team, shot, player, conf, source, review
 * plus all other pipeline fields unchanged) with the correction fields:
 *  - event_id   stable id of the event in the app
 *  - origin     "detected" (from the pipeline) or "manual" (entered by hand)
 *  - deleted    true: the operator deleted it (kept as a negative training example)
 *  - confirmed  true: the operator checked an uncertain event
 *  - corrected  true: kind / team / shot / player / time were changed
 *  - orig       the values as first logged: {time_s, kind, team, shot, player} (only if corrected)
 *  - corrections list of {seq, wall_ms, by, action, changes: {field: [old, new]}}
 *  - team_raw   the pipeline's team value (team1 / team2 ...) when it differs from team
 * team is written as the scoresheet letter A / B once it is mapped.
 */
object EventsJsonl {
    val json = Json { prettyPrint = false }

    private val PIPELINE_KEYS = setOf("time_s", "frame", "kind", "team", "shot", "player", "conf", "source", "review")
    private val CORRECTION_KEYS = setOf("event_id", "origin", "deleted", "confirmed", "corrected", "orig", "corrections", "team_raw")

    fun parse(text: String, teamMap: TeamMap = TeamMap.IDENTITY, idPrefix: String = "d"): ParseResult {
        val out = ArrayList<ParsedEvent>()
        var skipped = 0
        text.lineSequence().map { it.trim() }.filter { it.isNotEmpty() }.forEachIndexed { i, line ->
            val obj = try { json.parseToJsonElement(line).jsonObject } catch (e: Exception) { null }
            val p = obj?.let { parseObject(it, teamMap, String.format(java.util.Locale.ROOT, "%s%04d", idPrefix, i + 1)) }
            if (p == null) skipped++ else out.add(p)
        }
        return ParseResult(out, skipped)
    }

    fun parseObject(obj: JsonObject, teamMap: TeamMap, defaultId: String): ParsedEvent? {
        val kind = EventKind.fromJson(obj.str("kind")) ?: return null
        val time = obj.num("time_s") ?: return null
        val teamRaw = if (obj.containsKey("team_raw")) obj.str("team_raw") else obj.str("team")
        val team = TeamSide.fromJson(obj.str("team")) ?: teamMap.resolve(teamRaw)
        val extra = JsonObject(obj.filterKeys { it !in PIPELINE_KEYS && it !in CORRECTION_KEYS })
        val ev = GameEvent(
            id = obj.str("event_id") ?: defaultId,
            timeS = time,
            kind = kind,
            team = team,
            shot = ShotType.fromJson(obj.str("shot")),
            player = obj.prim("player")?.intOrNull,
            frame = obj.prim("frame")?.intOrNull,
            conf = obj.num("conf"),
            source = obj.str("source") ?: "pipeline",
            teamRaw = teamRaw,
            review = obj["review"],
            extra = extra,
        )
        return ParsedEvent(
            ev,
            origin = obj.str("origin") ?: if (ev.isManual) "manual" else "detected",
            deleted = obj.prim("deleted")?.booleanOrNull ?: false,
            confirmed = obj.prim("confirmed")?.booleanOrNull ?: false,
        )
    }

    /** The pipeline fields of an event (no correction fields). */
    fun encodeEvent(e: GameEvent): JsonObject = buildJsonObject {
        put("time_s", e.timeS)
        e.frame?.let { put("frame", it) }
        put("kind", e.kind.json)
        put("team", e.team?.json ?: e.teamRaw ?: "unknown")
        if (e.shot != null || e.kind.isShot) put("shot", e.shot?.json)
        if (e.player != null || e.kind.isShot || e.extra.containsKey("player_conf")) put("player", e.player)
        e.conf?.let { put("conf", it) }
        put("source", e.source)
        e.review?.let { put("review", it) }
        e.extra.forEach { (k, v) -> put(k, v) }
    }

    /** Event as stored in the app: pipeline fields plus id and raw team. */
    fun encodeStored(e: GameEvent): JsonObject = JsonObject(encodeEvent(e) + buildJsonObject {
        put("event_id", e.id)
        put("team_raw", e.teamRaw)
    })

    fun decodeStored(obj: JsonObject): GameEvent =
        parseObject(obj, TeamMap.IDENTITY, obj.str("event_id") ?: "x")?.event
            ?: error("bad stored event: $obj")

    fun encodeExport(le: LiveEvent): JsonObject {
        val e = le.event
        return JsonObject(encodeEvent(e) + buildJsonObject {
            put("event_id", e.id)
            put("origin", if (le.manual) "manual" else "detected")
            put("deleted", le.deleted)
            put("confirmed", le.confirmed)
            put("corrected", le.corrected)
            if (e.teamRaw != null && e.teamRaw != e.team?.json) put("team_raw", e.teamRaw)
            if (le.corrected) put("orig", buildJsonObject {
                val o = le.original
                put("time_s", o.timeS)
                put("kind", o.kind.json)
                put("team", o.team?.json ?: o.teamRaw ?: "unknown")
                put("shot", o.shot?.json)
                put("player", o.player)
            })
            val corr = le.corrections.filter { it !is LogEntry.Added }
            if (corr.isNotEmpty()) put("corrections", buildJsonArray { corr.forEach { add(correctionJson(it)) } })
        })
    }

    private fun correctionJson(c: LogEntry): JsonObject = buildJsonObject {
        put("seq", c.seq)
        put("wall_ms", c.wallMs)
        put("by", c.by)
        when (c) {
            is LogEntry.Edited -> {
                put("action", "edit")
                put("changes", diff(c.before, c.after))
            }
            is LogEntry.Deleted -> put("action", "delete")
            is LogEntry.Confirmed -> put("action", "confirm")
            else -> put("action", c::class.simpleName?.lowercase())
        }
    }

    /** {field: [old, new]} for the fields an operator can change */
    fun diff(a: GameEvent, b: GameEvent): JsonObject = buildJsonObject {
        fun pair(k: String, x: JsonElement, y: JsonElement) { if (x != y) put(k, JsonArray(listOf(x, y))) }
        pair("time_s", JsonPrimitive(a.timeS), JsonPrimitive(b.timeS))
        pair("kind", JsonPrimitive(a.kind.json), JsonPrimitive(b.kind.json))
        pair("team", JsonPrimitive(a.team?.json), JsonPrimitive(b.team?.json))
        pair("shot", JsonPrimitive(a.shot?.json), JsonPrimitive(b.shot?.json))
        pair("player", JsonPrimitive(a.player), JsonPrimitive(b.player))
    }

    /** The corrected events file: every event of the log by time, deleted ones flagged. */
    fun export(events: List<LiveEvent>): String =
        events.joinToString("") { json.encodeToString(JsonObject.serializer(), encodeExport(it)) + "\n" }

    // ---- action log (persistence and the second export file) ----

    fun encodeEntry(le: LogEntry): JsonObject = buildJsonObject {
        put("seq", le.seq)
        put("wall_ms", le.wallMs)
        put("by", le.by)
        when (le) {
            is LogEntry.Detected -> { put("type", "detected"); put("event", encodeStored(le.event)) }
            is LogEntry.Added -> { put("type", "added"); put("event", encodeStored(le.event)) }
            is LogEntry.Edited -> {
                put("type", "edited"); put("before", encodeStored(le.before)); put("after", encodeStored(le.after))
            }
            is LogEntry.Deleted -> { put("type", "deleted"); put("before", encodeStored(le.before)) }
            is LogEntry.Confirmed -> { put("type", "confirmed"); put("event_id", le.eventId) }
            is LogEntry.Undone -> { put("type", "undone"); put("target_seq", le.targetSeq) }
        }
    }

    fun decodeEntry(o: JsonObject): LogEntry {
        val seq = o.prim("seq")!!.intOrNull!!
        val wall = o.prim("wall_ms")?.content?.toLongOrNull() ?: 0L
        val by = o.str("by") ?: ""
        fun ev(k: String) = decodeStored(o[k]!!.jsonObject)
        return when (o.str("type")) {
            "detected" -> LogEntry.Detected(seq, wall, ev("event"), by)
            "added" -> LogEntry.Added(seq, wall, by, ev("event"))
            "edited" -> LogEntry.Edited(seq, wall, by, ev("before"), ev("after"))
            "deleted" -> LogEntry.Deleted(seq, wall, by, ev("before"))
            "confirmed" -> LogEntry.Confirmed(seq, wall, by, o.str("event_id")!!)
            "undone" -> LogEntry.Undone(seq, wall, by, o.prim("target_seq")!!.intOrNull!!)
            else -> error("unknown log entry type in $o")
        }
    }

    fun encodeLog(entries: List<LogEntry>): String =
        entries.joinToString("") { json.encodeToString(JsonObject.serializer(), encodeEntry(it)) + "\n" }

    fun decodeLog(text: String): List<LogEntry> =
        text.lineSequence().filter { it.isNotBlank() }.map { decodeEntry(json.parseToJsonElement(it).jsonObject) }.toList()

    fun encodeEvents(events: List<GameEvent>): String =
        events.joinToString("") { json.encodeToString(JsonObject.serializer(), encodeStored(it)) + "\n" }

    fun decodeEvents(text: String): List<GameEvent> =
        text.lineSequence().filter { it.isNotBlank() }.map { decodeStored(json.parseToJsonElement(it).jsonObject) }.toList()

    private fun JsonObject.prim(k: String): JsonPrimitive? = (this[k] as? JsonPrimitive)?.takeIf { it !is JsonNull }
    private fun JsonObject.str(k: String): String? = prim(k)?.contentOrNull
    private fun JsonObject.num(k: String): Double? = prim(k)?.doubleOrNull
}
