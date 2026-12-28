package org.babaai.livestats.app.game

import org.babaai.livestats.app.video.SessionRecord
import org.babaai.livestats.data.GameStore
import org.babaai.livestats.model.GameInfo
import org.babaai.livestats.model.GameSession
import org.babaai.livestats.model.TeamMap
import org.babaai.livestats.model.TeamSide
import java.io.File

/**
 * Games on the phone, one directory each under [root] (the app's private storage):
 *  game.json, feed.jsonl, log.jsonl   as in the prototype (core [GameStore])
 *  setup.json                         teams, colours, rosters with names, quarter length, video settings
 *  clock.json                         the game clock
 *  session.json                       the video files and their times (written by the recorder)
 */
class GameRepo(val root: File) {
    val store = GameStore(root)

    data class Summary(val setup: GameSetup, val filmed: Boolean)

    fun dir(id: String): File = store.dir(id)
    fun sessionFile(id: String) = File(dir(id), "session.json")

    fun list(): List<Summary> = store.list().mapNotNull { s ->
        runCatching { Summary(loadSetup(s.id), sessionFile(s.id).isFile) }.getOrNull()
    }.sortedByDescending { it.setup.createdMs }

    fun newId(title: String, date: String): String = store.newId("${date}_$title".take(60))

    /** Creates the directories and files of a new game. */
    fun create(setup: GameSetup): LiveGame {
        val info = GameInfo(setup.id, setup.title, setup.home.toTeam(TeamSide.A), setup.away.toTeam(TeamSide.B),
            TeamMap.IDENTITY, setup.createdMs)
        val game = LiveGame(setup, GameSession(info, emptyList()), setup.newClock())
        save(game)
        return game
    }

    /** A game made from imported pipeline events (all events are logged at once). */
    fun createImported(setup: GameSetup, session: GameSession): LiveGame {
        session.advanceTo(session.durationS)
        val game = LiveGame(setup, session, setup.newClock())
        save(game)
        return game
    }

    fun save(g: LiveGame) {
        store.save(g.session)
        val d = dir(g.setup.id)
        writeAtomic(File(d, "setup.json"), SetupJson.encode(g.setup))
        writeAtomic(File(d, "clock.json"), SetupJson.encodeClock(g.clock))
    }

    /** New setup of an existing game: team names and rosters go into the game info too. */
    fun updateSetup(g: LiveGame, setup: GameSetup): LiveGame {
        val info = g.session.info.copy(name = setup.title, teamA = setup.home.toTeam(TeamSide.A), teamB = setup.away.toTeam(TeamSide.B))
        val s = GameSession(info, g.session.feed, g.session.entries, g.session.clockS)
        val clock = if (setup.quarterMinutes != g.setup.quarterMinutes && g.clock.period == 1 && !g.clock.running &&
            g.clock.remainingMs == g.clock.lengthMs) setup.newClock() else g.clock
        return LiveGame(setup, s, clock).also { save(it) }
    }

    fun loadSetup(id: String): GameSetup {
        val f = File(dir(id), "setup.json")
        if (f.isFile) return SetupJson.decode(f.readText()).copy(id = id)
        // a game without setup.json (e.g. copied from the prototype): derived from game.json
        val s = store.load(id)
        return GameSetup(id, s.info.name, "", TeamSetup(s.info.teamA.name, GameSetup.COLORS[0], s.info.teamA.numbers.map { Player(it) }),
            TeamSetup(s.info.teamB.name, GameSetup.COLORS[1], s.info.teamB.numbers.map { Player(it) }), createdMs = s.info.createdMs)
    }

    fun load(id: String): LiveGame {
        val setup = loadSetup(id)
        val session = store.load(id)
        val clockFile = File(dir(id), "clock.json")
        val clock = if (clockFile.isFile) SetupJson.decodeClock(clockFile.readText()) else setup.newClock()
        return LiveGame(setup, session, clock)
    }

    fun loadSession(id: String): SessionRecord? =
        sessionFile(id).takeIf { it.isFile }?.let { runCatching { SessionRecord.decode(it.readText()) }.getOrNull() }

    fun saveSession(id: String, r: SessionRecord) {
        dir(id).mkdirs()
        writeAtomic(sessionFile(id), r.encode())
    }

    fun delete(id: String) = store.delete(id)

    /** Setups of all games, for the roster library. */
    fun allSetups(): List<GameSetup> = list().map { it.setup }

    companion object {
        fun writeAtomic(f: File, text: String) {
            val tmp = File(f.parentFile, f.name + ".tmp")
            tmp.writeText(text)
            if (!tmp.renameTo(f)) {
                f.delete()
                tmp.renameTo(f)
            }
        }
    }
}
