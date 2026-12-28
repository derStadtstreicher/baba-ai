package org.babaai.livestats.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.babaai.livestats.io.EventsJsonl
import org.babaai.livestats.model.GameInfo
import org.babaai.livestats.model.GameSession
import org.babaai.livestats.model.Team
import org.babaai.livestats.model.TeamMap
import org.babaai.livestats.model.TeamSide
import java.io.File

/**
 * Plain files, one directory per game under [root]:
 *  game.json   name, teams with rosters, team map, clock
 *  feed.jsonl  the imported pipeline events (still to arrive in the replay)
 *  log.jsonl   the action log, one entry per line
 */
class GameStore(private val root: File) {
    data class Summary(val id: String, val name: String, val createdMs: Long, val clockS: Double)

    /** The directory of game [id] (apps keep their own extra files next to these). */
    fun dir(id: String) = File(root, id)

    fun list(): List<Summary> =
        (root.listFiles() ?: emptyArray()).filter { File(it, "game.json").isFile }.mapNotNull { d ->
            runCatching {
                val (info, clock) = readInfo(d.name)
                Summary(info.id, info.name, info.createdMs, clock)
            }.getOrNull()
        }.sortedByDescending { it.createdMs }

    fun save(s: GameSession) {
        val d = dir(s.info.id).apply { mkdirs() }
        writeAtomic(File(d, "game.json"), EventsJsonl.json.encodeToString(JsonObject.serializer(), infoJson(s.info, s.clockS)))
        val feed = File(d, "feed.jsonl")
        if (!feed.exists()) writeAtomic(feed, EventsJsonl.encodeEvents(s.feed))
        writeAtomic(File(d, "log.jsonl"), EventsJsonl.encodeLog(s.entries))
    }

    fun load(id: String): GameSession {
        val d = dir(id)
        val (info, clock) = readInfo(id)
        val feed = File(d, "feed.jsonl").takeIf { it.exists() }?.readText()?.let(EventsJsonl::decodeEvents) ?: emptyList()
        val log = File(d, "log.jsonl").takeIf { it.exists() }?.readText()?.let(EventsJsonl::decodeLog) ?: emptyList()
        return GameSession(info, feed, log, clock)
    }

    fun delete(id: String) {
        dir(id).deleteRecursively()
    }

    fun newId(prefix: String): String {
        val base = prefix.replace(Regex("[^A-Za-z0-9_-]"), "_").ifEmpty { "game" }
        var i = 1
        var id = base
        while (dir(id).exists()) id = "${base}_${++i}"
        return id
    }

    private fun readInfo(id: String): Pair<GameInfo, Double> {
        val o = EventsJsonl.json.parseToJsonElement(File(dir(id), "game.json").readText()).jsonObject
        fun team(k: String, side: TeamSide): Team {
            val t = o[k]!!.jsonObject
            return Team(side, t["name"]!!.jsonPrimitive.content, t["numbers"]!!.jsonArray.map { it.jsonPrimitive.int })
        }
        val map = o["team_map"]?.jsonObject?.mapNotNull { (k, v) -> TeamSide.fromJson(v.jsonPrimitive.content)?.let { k to it } }?.toMap()
        val info = GameInfo(
            id = id,
            name = o["name"]!!.jsonPrimitive.content,
            teamA = team("team_a", TeamSide.A),
            teamB = team("team_b", TeamSide.B),
            teamMap = TeamMap(map ?: emptyMap()),
            createdMs = o["created_ms"]?.jsonPrimitive?.content?.toLongOrNull() ?: 0L,
        )
        return info to (o["clock_s"]?.jsonPrimitive?.content?.toDoubleOrNull() ?: 0.0)
    }

    private fun infoJson(info: GameInfo, clock: Double) = buildJsonObject {
        put("name", info.name)
        fun team(t: Team) = buildJsonObject {
            put("name", t.name)
            put("numbers", JsonArray(t.numbers.map { JsonPrimitive(it) }))
        }
        put("team_a", team(info.teamA))
        put("team_b", team(info.teamB))
        put("team_map", JsonObject(info.teamMap.map.mapValues { JsonPrimitive(it.value.json) }))
        put("created_ms", info.createdMs)
        put("clock_s", clock)
    }

    private fun writeAtomic(f: File, text: String) {
        val tmp = File(f.parentFile, f.name + ".tmp")
        tmp.writeText(text)
        if (!tmp.renameTo(f)) {
            f.delete()
            tmp.renameTo(f)
        }
    }
}
