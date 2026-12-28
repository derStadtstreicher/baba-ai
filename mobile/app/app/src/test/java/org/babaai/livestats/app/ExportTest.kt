package org.babaai.livestats.app

import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.double
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.long
import org.babaai.livestats.app.game.ExportBundle
import org.babaai.livestats.app.game.GameRepo
import org.babaai.livestats.app.game.GameSetup
import org.babaai.livestats.app.game.LiveGame
import org.babaai.livestats.app.game.Player
import org.babaai.livestats.app.game.SetupJson
import org.babaai.livestats.app.game.TeamSetup
import org.babaai.livestats.app.video.SessionMeta
import org.babaai.livestats.app.video.SessionRecord
import org.babaai.livestats.app.video.VideoTimeline
import org.babaai.livestats.io.EventsJsonl
import org.babaai.livestats.model.EventKind
import org.babaai.livestats.model.ShotType
import org.babaai.livestats.model.TeamSide
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.nio.file.Files

/** A filmed game from setup to the exported files. */
class ExportTest {
    private fun ns(s: Double) = (s * 1e9).toLong()
    private val wall0 = 1_766_000_000_000L

    private fun setup(id: String = "2026-12-26_Freibeuter_Oldenburg") = GameSetup(
        id = id, title = "Freibeuter – Oldenburg", date = "2026-12-26",
        home = TeamSetup("Freibeuter", 0xFF1E88E5, listOf(Player(4, "Anna"), Player(7, "Ben"), Player(12))),
        away = TeamSetup("Oldenburg", 0xFFF4511E, listOf(Player(5), Player(9, "Cem"))),
        quarterMinutes = 10, createdMs = wall0,
    )

    private fun lines(text: String) = text.lines().filter { it.isNotBlank() }.map { EventsJsonl.json.parseToJsonElement(it).jsonObject }

    /** Films two segments with a pause and enters four events; returns the game and the session record. */
    private fun filmedGame(repo: GameRepo): Pair<LiveGame, SessionRecord> {
        val g = repo.create(setup())
        val t = VideoTimeline()
        val fps = 30
        g.clock = g.clock.start(wall0)

        t.segmentStarted("s01.mp4", ns(100.0), wall0)
        t.status(ns(160.0), ns(60.0))
        // 2P made by #7 of the home team 72.5 s into the video, 72.5 s into Q1
        g.add(TeamSide.A, EventKind.MAKE, ShotType.P2, 7, t.positionAt(ns(172.5)), fps, wall0 + 72_500)
        // timeout: clock and filming paused
        g.clock = g.clock.stop(wall0 + 80_000)
        t.paused(ns(180.0), wall0 + 80_000)
        // a free throw entered during the timeout (late entry): stamped where the video resumes
        g.add(TeamSide.B, EventKind.MISS, ShotType.FT, 9, t.positionAt(ns(200.0)), fps, wall0 + 100_000)
        t.resumed(ns(240.0), wall0 + 140_000)
        g.clock = g.clock.start(wall0 + 140_000)
        t.segmentFinished(ns(760.0), ns(600.0), wall0 + 660_000, "split", "content://media/1", nextFollows = true)
        t.segmentStarted("s02.mp4", ns(760.4), wall0 + 660_400)
        // 3P made by an unknown away player, 20 s into the second file
        g.add(TeamSide.B, EventKind.MAKE, ShotType.P3, null, t.positionAt(ns(780.4)), fps, wall0 + 680_400)
        g.add(TeamSide.A, EventKind.MAKE, ShotType.P2, 4, t.positionAt(ns(790.4)), fps, wall0 + 690_400)
        t.segmentFinished(ns(800.4), ns(40.0), wall0 + 700_400, "stopped", nextFollows = false)
        val rec = SessionRecord(SessionMeta(g.setup.id, fps, fps, 1920, 1080, segmentMinutes = 10,
            relativePath = "Movies/BABA.AI/${g.setup.id}/", startedWallMs = wall0), t.segments)
        repo.saveSession(g.setup.id, rec)
        repo.save(g)
        return g to rec
    }

    @Test fun eventsCarryVideoTimeAndGameClock() {
        val repo = GameRepo(Files.createTempDirectory("games").toFile())
        val (g, _) = filmedGame(repo)
        val ev = g.session.events.map { it.event }
        assertEquals(4, ev.size)
        val (a, b, c, d) = ev
        assertEquals(72.5, a.timeS, 1e-6)
        assertEquals(2175, a.frame)
        assertEquals(80.0, b.timeS, 1e-6) // paused: where the video resumes
        assertEquals("paused", b.extra["video_state"]!!.jsonPrimitive.content)
        assertEquals(620.0, c.timeS, 1e-6) // 600 s of the first file + 20 s
        assertEquals(18600, c.frame)
        assertEquals(1, c.extra["video_segment"]!!.jsonPrimitive.int)
        assertEquals(20.0, c.extra["video_segment_s"]!!.jsonPrimitive.double, 1e-6)
        assertEquals(630.0, d.timeS, 1e-6)
        // game clock: Q1, 72.5 s played -> 527.5 s left
        assertEquals(1, a.extra["quarter"]!!.jsonPrimitive.int)
        assertEquals(527.5, a.extra["game_clock_s"]!!.jsonPrimitive.double, 1e-6)
        assertTrue(a.extra["game_clock_running"]!!.jsonPrimitive.boolean)
        assertFalse(b.extra["game_clock_running"]!!.jsonPrimitive.boolean)
        assertEquals(520.0, b.extra["game_clock_s"]!!.jsonPrimitive.double, 1e-6)
        assertEquals(wall0 + 72_500, a.extra["wall_ms"]!!.jsonPrimitive.long)
        // box score
        assertEquals(4, g.score(TeamSide.A))
        assertEquals(3, g.score(TeamSide.B))
    }

    @Test fun correctedTimeMovesFrameAndSegment() {
        val repo = GameRepo(Files.createTempDirectory("games").toFile())
        val (g, rec) = filmedGame(repo)
        val a = g.session.events.first().event
        // the operator moves the first basket 530 s later: into the second file
        assertTrue(g.edit(a.id, a.copy(timeS = a.timeS + 530.0), rec.segments, 30))
        val e = g.session.find(a.id)!!.event
        assertEquals(602.5, e.timeS, 1e-6)
        assertEquals(18075, e.frame)
        assertEquals(1, e.extra["video_segment"]!!.jsonPrimitive.int)
        assertEquals(2.5, e.extra["video_segment_s"]!!.jsonPrimitive.double, 1e-6)
        // only player changed: frame stays
        val c = g.session.events.last().event
        assertTrue(g.edit(c.id, c.copy(player = 12), rec.segments, 30))
        assertEquals(c.frame, g.session.find(c.id)!!.event.frame)
    }

    @Test fun exportIsPipelineSchemaPlusSession() {
        val repo = GameRepo(Files.createTempDirectory("games").toFile())
        val (g, rec) = filmedGame(repo)
        val second = g.session.events[1].event
        g.session.delete(second.id)
        val files = ExportBundle.files(g, rec)
        val id = g.setup.id
        assertEquals(listOf("${id}_events_corrected.jsonl", "${id}_actionlog.jsonl", "${id}_setup.json", "${id}_session.json"),
            files.keys.toList())

        val ev = lines(files.getValue("${id}_events_corrected.jsonl"))
        assertEquals(4, ev.size) // deleted ones stay, flagged
        val first = ev[0]
        // pipeline fields (docs/pipeline_contracts.md)
        assertEquals(72.5, first["time_s"]!!.jsonPrimitive.double, 1e-9)
        assertEquals(2175, first["frame"]!!.jsonPrimitive.int)
        assertEquals("make", first["kind"]!!.jsonPrimitive.content)
        assertEquals("A", first["team"]!!.jsonPrimitive.content)
        assertEquals("2P", first["shot"]!!.jsonPrimitive.content)
        assertEquals(7, first["player"]!!.jsonPrimitive.int)
        assertEquals("manual", first["source"]!!.jsonPrimitive.content)
        assertEquals("manual", first["origin"]!!.jsonPrimitive.content)
        assertEquals(0, first["video_segment"]!!.jsonPrimitive.int)
        assertTrue(ev[1]["deleted"]!!.jsonPrimitive.boolean)
        assertEquals(JsonNull, ev[2]["player"])
        // the pipeline's own reader takes the file back
        val parsed = EventsJsonl.parse(files.getValue("${id}_events_corrected.jsonl"))
        assertEquals(0, parsed.skipped)
        assertEquals(listOf(72.5, 80.0, 620.0, 630.0), parsed.events.map { it.event.timeS })

        // session JSON: segment files and where they start in session time
        val s = EventsJsonl.json.parseToJsonElement(files.getValue("${id}_session.json")).jsonObject
        assertEquals("baba.session.v1", s["schema"]!!.jsonPrimitive.content)
        assertEquals(30, s["fps"]!!.jsonPrimitive.int)
        assertEquals(1920, s["width"]!!.jsonPrimitive.int)
        assertEquals(640.0, s["total_s"]!!.jsonPrimitive.double, 1e-9)
        val segs = s["segments"]!!.jsonArray.map { it as JsonObject }
        assertEquals(listOf("s01.mp4", "s02.mp4"), segs.map { it["file"]!!.jsonPrimitive.content })
        assertEquals(listOf(0.0, 600.0), segs.map { it["start_s"]!!.jsonPrimitive.double })
        assertEquals(80.0, segs[0]["pauses"]!!.jsonArray[0].jsonObject["segment_s"]!!.jsonPrimitive.double, 1e-9)
        assertEquals(60.0, segs[0]["pauses"]!!.jsonArray[0].jsonObject["wall_s"]!!.jsonPrimitive.double, 1e-9)
        assertEquals(rec, SessionRecord.decode(files.getValue("${id}_session.json")).copy(meta = rec.meta))

        // setup with rosters and names
        val setup = SetupJson.decode(files.getValue("${id}_setup.json"))
        assertEquals(g.setup, setup)

        // action log: 4 added + 1 deleted
        assertEquals(5, files.getValue("${id}_actionlog.jsonl").lines().count { it.isNotBlank() })
    }

    @Test fun gameWithoutVideoHasNoSessionFile() {
        val repo = GameRepo(Files.createTempDirectory("games").toFile())
        val g = repo.create(setup("nofilm"))
        g.add(TeamSide.A, EventKind.MAKE, ShotType.FT, 4, org.babaai.livestats.app.video.VideoPosition.NONE, 30, wall0)
        val files = ExportBundle.files(g, repo.loadSession("nofilm"))
        assertEquals(3, files.size)
        val e = lines(files.getValue("nofilm_events_corrected.jsonl")).single()
        assertFalse(e.containsKey("frame"))
        assertEquals("off", e["video_state"]!!.jsonPrimitive.content)
        assertEquals(JsonNull, e["video_segment"])
    }

    @Test fun gameSurvivesSaveAndLoad() {
        val repo = GameRepo(Files.createTempDirectory("games").toFile())
        val (g, rec) = filmedGame(repo)
        g.session.undo() // takes back the last added event
        repo.save(g)
        val back = repo.load(g.setup.id)
        assertEquals(g.setup, back.setup)
        assertEquals(g.clock, back.clock)
        assertEquals(3, back.session.events.size)
        assertEquals(g.session.events.map { it.event }, back.session.events.map { it.event })
        assertEquals(listOf("Anna", "Ben"), back.setup.home.labels.values.toList())
        assertNotNull(repo.loadSession(g.setup.id))
        assertEquals(rec.segments, repo.loadSession(g.setup.id)!!.segments)
        assertTrue(repo.list().single().filmed)
        assertNull(repo.loadSession("missing"))
    }

    @Test fun recentActionsAreTheLastTouched() {
        val repo = GameRepo(Files.createTempDirectory("games").toFile())
        val (g, _) = filmedGame(repo)
        val ids = g.session.events.map { it.event.id }
        assertEquals(listOf(ids[3], ids[2], ids[1]), g.recentIds(3))
        g.session.edit(ids[0]) { it.copy(player = 12) }
        assertEquals(listOf(ids[0], ids[3], ids[2]), g.recentIds(3))
        g.session.undo() // the edit
        g.session.undo() // the last added event
        assertEquals(listOf(ids[2], ids[1], ids[0]), g.recentIds(3))
    }
}
