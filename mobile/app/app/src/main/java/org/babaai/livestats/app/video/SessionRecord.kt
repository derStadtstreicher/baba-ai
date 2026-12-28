package org.babaai.livestats.app.video

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.put
import org.babaai.livestats.io.EventsJsonl

/** How a game was filmed; the head of `session.json`. */
data class SessionMeta(
    val gameId: String,
    /** nominal frame rate of the frame numbers (the requested rate if the camera accepted it) */
    val fps: Int,
    val fpsRequested: Int,
    val width: Int? = null,
    val height: Int? = null,
    val audio: Boolean = false,
    val zoom: Double = 1.0,
    val segmentMinutes: Int = 10,
    /** MediaStore folder of the files, e.g. "Movies/BABA.AI/<game>/" */
    val relativePath: String = "",
    val device: String = "",
    val androidSdk: Int = 0,
    val appVersion: String = "",
    val startedWallMs: Long = 0L,
)

/**
 * `session.json`: the video files of a game and how session time maps onto them. Written by
 * the app after every recorder event and exported with the events, so the offline pipeline
 * can concatenate the segments (or address one file) and match events by `time_s`.
 */
data class SessionRecord(val meta: SessionMeta, val segments: List<SegmentRecord>) {
    val totalS: Double get() = segments.sumOf { it.durationS }

    fun toJson(): JsonObject = buildJsonObject {
        put("schema", SCHEMA)
        put("game_id", meta.gameId)
        put("time_base", TIME_BASE)
        put("fps", meta.fps)
        put("fps_requested", meta.fpsRequested)
        put("width", meta.width)
        put("height", meta.height)
        put("audio", meta.audio)
        put("zoom", meta.zoom)
        put("segment_minutes", meta.segmentMinutes)
        put("relative_path", meta.relativePath)
        put("device", meta.device)
        put("android_sdk", meta.androidSdk)
        put("app_version", meta.appVersion)
        put("started_wall_ms", meta.startedWallMs)
        put("total_s", round3(totalS))
        put("segments", buildJsonArray {
            segments.forEach { s ->
                add(buildJsonObject {
                    put("index", s.index)
                    put("file", s.fileName)
                    put("uri", s.uri)
                    put("start_s", round3(s.startS))
                    put("duration_s", round3(s.durationS))
                    put("end_s", round3(s.endS))
                    put("wall_start_ms", s.wallStartMs)
                    put("wall_end_ms", s.wallEndMs)
                    put("end_reason", s.endReason)
                    put("pauses", buildJsonArray {
                        s.pauses.forEach { p ->
                            add(buildJsonObject {
                                put("segment_s", round3(p.segmentS))
                                put("session_s", round3(p.sessionS))
                                put("wall_start_ms", p.wallStartMs)
                                put("wall_end_ms", p.wallEndMs)
                                p.wallEndMs?.let { put("wall_s", round3((it - p.wallStartMs) / 1000.0)) }
                            })
                        }
                    })
                })
            }
        })
    }

    fun encode(): String = PRETTY.encodeToString(JsonObject.serializer(), toJson()) + "\n"

    companion object {
        const val SCHEMA = "baba.session.v1"
        const val TIME_BASE = "time_s = position in the concatenation of the segment files in index order; " +
            "paused stretches are not in the files; segment i covers start_s .. end_s"
        private val PRETTY = kotlinx.serialization.json.Json { prettyPrint = true }

        fun round3(x: Double) = Math.round(x * 1000.0) / 1000.0

        fun decode(text: String): SessionRecord {
            val o = EventsJsonl.json.parseToJsonElement(text).jsonObject
            fun JsonObject.s(k: String) = (this[k] as? JsonPrimitive)?.takeIf { it !is JsonNull }?.contentOrNull
            fun JsonObject.i(k: String) = (this[k] as? JsonPrimitive)?.intOrNull
            fun JsonObject.l(k: String) = (this[k] as? JsonPrimitive)?.longOrNull
            fun JsonObject.d(k: String) = (this[k] as? JsonPrimitive)?.doubleOrNull
            val meta = SessionMeta(
                gameId = o.s("game_id") ?: "",
                fps = o.i("fps") ?: 30,
                fpsRequested = o.i("fps_requested") ?: o.i("fps") ?: 30,
                width = o.i("width"), height = o.i("height"),
                audio = o.s("audio") == "true",
                zoom = o.d("zoom") ?: 1.0,
                segmentMinutes = o.i("segment_minutes") ?: 10,
                relativePath = o.s("relative_path") ?: "",
                device = o.s("device") ?: "",
                androidSdk = o.i("android_sdk") ?: 0,
                appVersion = o.s("app_version") ?: "",
                startedWallMs = o.l("started_wall_ms") ?: 0L,
            )
            val segs = (o["segments"] as? JsonArray ?: JsonArray(emptyList())).map { e ->
                val s = e.jsonObject
                SegmentRecord(
                    index = s.i("index") ?: 0,
                    fileName = s.s("file") ?: "",
                    startS = s.d("start_s") ?: 0.0,
                    durationS = s.d("duration_s") ?: 0.0,
                    wallStartMs = s.l("wall_start_ms") ?: 0L,
                    wallEndMs = s.l("wall_end_ms"),
                    uri = s.s("uri"),
                    pauses = (s["pauses"]?.jsonArray ?: JsonArray(emptyList())).map { pe ->
                        val p = pe.jsonObject
                        PauseRecord(p.d("segment_s") ?: 0.0, p.d("session_s") ?: 0.0, p.l("wall_start_ms") ?: 0L, p.l("wall_end_ms"))
                    },
                    endReason = s.s("end_reason"),
                )
            }
            return SessionRecord(meta, segs)
        }

        /**
         * A session saved while a segment was still recording (the app was killed): that segment
         * is marked "interrupted" with the duration last written. Its file may be unreadable.
         */
        fun closeInterrupted(r: SessionRecord): SessionRecord =
            r.copy(segments = r.segments.map { if (it.endReason == null) it.copy(endReason = "interrupted") else it })
    }
}
