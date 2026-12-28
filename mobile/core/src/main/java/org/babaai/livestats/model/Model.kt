package org.babaai.livestats.model

import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * Event kinds of the action log. The JSON value is the pipeline's `kind`
 * (docs/pipeline_contracts.md: make / miss / shot). Rebound, assist and turnover are
 * reserved for later; the model and the files already carry them, the UI does not yet.
 */
enum class EventKind(val json: String, val isShot: Boolean, val label: String) {
    MAKE("make", true, "made"),
    MISS("miss", true, "missed"),
    SHOT("shot", true, "shot"), // attempt with unknown result
    REBOUND("rebound", false, "rebound"),
    ASSIST("assist", false, "assist"),
    TURNOVER("turnover", false, "turnover");

    companion object {
        fun fromJson(s: String?): EventKind? = entries.firstOrNull { it.json == s }
    }
}

/** Shot values of the pipeline: FT, 2P, 3P. */
enum class ShotType(val json: String, val points: Int) {
    FT("FT", 1),
    P2("2P", 2),
    P3("3P", 3);

    companion object {
        fun fromJson(s: String?): ShotType? = entries.firstOrNull { it.json == s }
    }
}

/** Team letter as on the scoresheet. An event with team == null is "unknown". */
enum class TeamSide(val json: String) {
    A("A"),
    B("B");

    fun other() = if (this == A) B else A

    companion object {
        fun fromJson(s: String?): TeamSide? = entries.firstOrNull { it.json == s }
    }
}

const val SOURCE_MANUAL = "manual"

/**
 * One event. Field names follow the pipeline's `<game>_events.jsonl`; [extra] keeps all other
 * pipeline fields (shooter_xy, release_s, player_conf, ...) unchanged for the export.
 */
data class GameEvent(
    val id: String,
    val timeS: Double,
    val kind: EventKind,
    val team: TeamSide?,
    val shot: ShotType? = null,
    val player: Int? = null,
    val frame: Int? = null,
    val conf: Double? = null,
    val source: String = SOURCE_MANUAL,
    /** team value as written by the pipeline (team1 / team2 / A / B / referee / unknown) */
    val teamRaw: String? = null,
    val review: JsonElement? = null,
    val extra: JsonObject = JsonObject(emptyMap()),
) {
    val points: Int get() = if (kind == EventKind.MAKE) shot?.points ?: 0 else 0
    val isManual: Boolean get() = source == SOURCE_MANUAL

    /** Phone time (ms) of the scene, for the order of events that have no video time; null for pipeline events. */
    val sceneMs: Double? get() = (extra["scene_ms"] as? JsonPrimitive)?.content?.toDoubleOrNull()

    /** Entered live while nothing was recorded: there is no video time, [timeLabel] shows the game clock. */
    val isUnfilmed: Boolean get() = frame == null && sceneMs != null

    /** The time shown in lists: video time, or quarter and game clock ("Q2 4:31") when not filmed. */
    fun timeLabel(): String {
        val q = (extra["quarter"] as? JsonPrimitive)?.content?.toIntOrNull()
        val left = (extra["game_clock_s"] as? JsonPrimitive)?.content?.toDoubleOrNull()
        if (!isUnfilmed || q == null || left == null) return formatClock(timeS)
        return (if (q > 4) "OT${q - 4}" else "Q$q") + " " + formatClock(left).removePrefix("0")
    }

    /** Uncertain events are shown flagged so the operator confirms them with one tap. */
    fun isUncertain(confThreshold: Double = UNCERTAIN_CONF): Boolean =
        !isManual && (team == null || (kind.isShot && shot == null) || player == null ||
            (conf != null && conf < confThreshold))

    companion object {
        const val UNCERTAIN_CONF = 0.25
    }
}

/** A team with its name and the jersey numbers of its roster. */
data class Team(val side: TeamSide, val name: String, val numbers: List<Int>) {
    companion object {
        /** "4, 5 8;10" -> [4, 5, 8, 10] (sorted, distinct, 0..99). */
        fun parseNumbers(text: String): List<Int> =
            text.split(Regex("[^0-9]+")).filter { it.isNotEmpty() }
                .mapNotNull { it.toIntOrNull() }.filter { it in 0..99 }.distinct().sorted()
    }
}

/** Maps the pipeline's team values onto scoresheet letters. A and B always map to themselves. */
data class TeamMap(val map: Map<String, TeamSide>) {
    fun resolve(raw: String?): TeamSide? = raw?.let { map[it] ?: TeamSide.fromJson(it) }

    companion object {
        val IDENTITY = TeamMap(emptyMap())
        fun parse(spec: String): TeamMap = TeamMap(
            spec.split(",").mapNotNull { kv ->
                val p = kv.split("=").map { it.trim() }
                if (p.size == 2) TeamSide.fromJson(p[1])?.let { p[0] to it } else null
            }.toMap()
        )
    }
}

fun formatClock(seconds: Double): String {
    val s = seconds.coerceAtLeast(0.0).toLong()
    val h = s / 3600
    val m = (s % 3600) / 60
    val sec = s % 60
    return if (h > 0) String.format(java.util.Locale.ROOT, "%d:%02d:%02d", h, m, sec)
    else String.format(java.util.Locale.ROOT, "%02d:%02d", m, sec)
}

fun GameEvent.describe(): String = buildString {
    if (kind.isShot) {
        append(shot?.json ?: "?")
        append(if (kind == EventKind.MAKE) " made" else if (kind == EventKind.MISS) " missed" else " shot")
    } else append(kind.label)
}
