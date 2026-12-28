package org.babaai.livestats.app.game

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.put

/** `setup.json` and `clock.json` of a game. */
object SetupJson {
    private val json = kotlinx.serialization.json.Json { prettyPrint = true }

    private fun JsonObject.p(k: String) = (this[k] as? JsonPrimitive)?.takeIf { it !is JsonNull }
    private fun JsonObject.s(k: String) = p(k)?.contentOrNull
    private fun JsonObject.i(k: String) = p(k)?.intOrNull
    private fun JsonObject.l(k: String) = p(k)?.longOrNull

    fun colorHex(c: Long): String = String.format(java.util.Locale.ROOT, "#%08X", c and 0xFFFFFFFFL)
    fun parseColor(s: String?): Long? = s?.removePrefix("#")?.toLongOrNull(16)?.let { if (s.length <= 7) it or 0xFF000000 else it }

    fun teamJson(t: TeamSetup) = buildJsonObject {
        put("name", t.name)
        put("color", colorHex(t.color))
        put("players", buildJsonArray {
            t.players.forEach { pl -> add(buildJsonObject { put("number", pl.number); if (pl.name.isNotBlank()) put("name", pl.name) }) }
        })
    }

    fun parseTeam(o: JsonObject, fallbackColor: Long) = TeamSetup(
        name = o.s("name") ?: "",
        color = parseColor(o.s("color")) ?: fallbackColor,
        players = (o["players"] as? JsonArray ?: JsonArray(emptyList())).mapNotNull { e ->
            val po = e.jsonObject
            po.i("number")?.takeIf { it in 0..99 }?.let { Player(it, po.s("name") ?: "") }
        },
    )

    fun encode(g: GameSetup): String = json.encodeToString(JsonObject.serializer(), buildJsonObject {
        put("schema", "baba.setup.v1")
        put("id", g.id)
        put("title", g.title)
        put("date", g.date)
        put("created_ms", g.createdMs)
        put("home", teamJson(g.home))
        put("away", teamJson(g.away))
        put("quarter_minutes", g.quarterMinutes)
        put("quarters", g.quarters)
        put("overtime_minutes", g.overtimeMinutes)
        put("video", buildJsonObject {
            put("fps", g.video.fps)
            put("audio", g.video.audio)
            put("segment_minutes", g.video.segmentMinutes)
        })
    }) + "\n"

    fun decode(text: String): GameSetup {
        val o = json.parseToJsonElement(text).jsonObject
        val v = o["video"] as? JsonObject ?: JsonObject(emptyMap())
        return GameSetup(
            id = o.s("id") ?: "",
            title = o.s("title") ?: "",
            date = o.s("date") ?: "",
            home = parseTeam(o["home"]!!.jsonObject, GameSetup.COLORS[0]),
            away = parseTeam(o["away"]!!.jsonObject, GameSetup.COLORS[1]),
            quarterMinutes = o.i("quarter_minutes") ?: GameSetup.DEFAULT_QUARTER_MINUTES,
            quarters = o.i("quarters") ?: 4,
            overtimeMinutes = o.i("overtime_minutes") ?: 5,
            video = VideoSettings(
                fps = v.i("fps") ?: 30,
                audio = v.p("audio")?.booleanOrNull ?: false,
                segmentMinutes = v.i("segment_minutes") ?: 10,
            ),
            createdMs = o.l("created_ms") ?: 0L,
        )
    }

    fun encodeClock(c: GameClock): String = json.encodeToString(JsonObject.serializer(), buildJsonObject {
        put("period_length_s", c.periodLengthS)
        put("overtime_length_s", c.overtimeLengthS)
        put("regular_periods", c.regularPeriods)
        put("period", c.period)
        put("remaining_ms", c.remainingMs)
        put("running_since_ms", c.runningSinceMs)
        put("stage", c.stage.json)
    }) + "\n"

    fun decodeClock(text: String): GameClock {
        val o = json.parseToJsonElement(text).jsonObject
        val c = GameClock(
            periodLengthS = o.i("period_length_s") ?: 600,
            overtimeLengthS = o.i("overtime_length_s") ?: 300,
            regularPeriods = o.i("regular_periods") ?: 4,
            period = o.i("period") ?: 1,
            remainingMs = o.l("remaining_ms") ?: 600_000L,
            runningSinceMs = o.l("running_since_ms"),
        )
        // without a stage (app 0.9.1 and older) the constructor's guess stays
        val stage = o["stage"]?.jsonPrimitive?.contentOrNull
        return ClockStage.entries.find { it.json == stage }?.let { c.copy(stage = it) } ?: c
    }
}
