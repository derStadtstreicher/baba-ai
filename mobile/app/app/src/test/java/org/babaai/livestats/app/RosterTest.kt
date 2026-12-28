package org.babaai.livestats.app

import org.babaai.livestats.app.game.GameRepo
import org.babaai.livestats.app.game.GameSetup
import org.babaai.livestats.app.game.Player
import org.babaai.livestats.app.game.Roster
import org.babaai.livestats.app.game.RosterLibrary
import org.babaai.livestats.app.game.RosterText
import org.babaai.livestats.app.game.SetupJson
import org.babaai.livestats.app.game.TeamSetup
import org.babaai.livestats.model.TeamSide
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.nio.file.Files

class RosterTest {
    @Test fun rosterTextOnePlayerPerLine() {
        val players = RosterText.parse(
            """
            4 Anna Müller
            #7 Ben
            12, Cem
            12 Duplicate
            100 too big
            no number
              23
            """.trimIndent()
        )
        assertEquals(listOf(Player(4, "Anna Müller"), Player(7, "Ben"), Player(12, "Cem"), Player(23)), players)
        assertEquals("4 Anna Müller\n7 Ben\n12 Cem\n23", RosterText.format(players))
        assertEquals(players, RosterText.parse(RosterText.format(players)))
    }

    @Test fun rosterTextBareNumbers() {
        assertEquals(listOf(4, 5, 8, 10, 14), RosterText.parse("10 4 5, 8; 14").map { it.number })
        assertTrue(RosterText.parse("").isEmpty())
    }

    @Test fun teamSetupNumbersAndLabels() {
        val t = TeamSetup("X", 0, listOf(Player(9, "Cem"), Player(5), Player(9, "dup")))
        assertEquals(listOf(5, 9), t.numbers)
        assertEquals(mapOf(9 to "Cem"), t.labels)
        assertEquals(listOf(5, 9), t.toTeam(TeamSide.B).numbers)
    }

    private fun game(id: String, created: Long, home: TeamSetup, away: TeamSetup) =
        GameSetup(id, id, "2026-12-0${created}", home, away, createdMs = created)

    @Test fun libraryKeepsTheNewestRosterPerTeam() {
        val oldF = TeamSetup("Freibeuter", 0xFF1E88E5, listOf(Player(4), Player(7)))
        val newF = TeamSetup("freibeuter ", 0xFF43A047, listOf(Player(4, "Anna"), Player(7), Player(11)))
        val old = TeamSetup("Oldenburg", 0xFFF4511E, listOf(Player(5)))
        val empty = TeamSetup("Nobody", 0xFF000000, emptyList())
        val lib = RosterLibrary.collect(listOf(
            game("g1", 1, oldF, old),
            game("g2", 2, newF, empty),
        ))
        assertEquals(listOf("freibeuter", "Oldenburg"), lib.map { it.teamName })
        assertEquals(listOf(4, 7, 11), lib[0].players.map { it.number })
        assertEquals("g2", lib[0].fromGameId)
        assertEquals(0xFF43A047, lib[0].color)
        assertEquals("g1", lib[1].fromGameId)
    }

    @Test fun reuseRosterFromAnEarlierGame() {
        val repo = GameRepo(Files.createTempDirectory("games").toFile())
        val home = TeamSetup("Freibeuter", 0xFF1E88E5, listOf(Player(4, "Anna"), Player(7, "Ben")))
        val away = TeamSetup("Oldenburg", 0xFFF4511E, listOf(Player(5), Player(9, "Cem")))
        repo.create(GameSetup("first", "First", "2026-12-01", home, away, quarterMinutes = 8, createdMs = 1))

        // a new game: the away team of the first game plays at home now
        val lib = RosterLibrary.collect(repo.allSetups())
        val oldenburg = lib.first { it.teamName == "Oldenburg" }
        val draft = GameSetup("second", "Second", "2026-12-08", TeamSetup("", GameSetup.COLORS[0]),
            TeamSetup("Gast", GameSetup.COLORS[1]), createdMs = 2)
        val setup = RosterLibrary.apply(draft, TeamSide.A, oldenburg)
        assertEquals(away, setup.home)
        assertEquals("Gast", setup.away.name)
        val g = repo.create(setup)
        assertEquals(listOf(5, 9), g.session.info.teamA.numbers)
        assertEquals("Oldenburg", g.session.info.teamA.name)
        // saved per game, the first game is unchanged
        assertEquals(home, repo.loadSetup("first").home)
        assertEquals(8, repo.loadSetup("first").quarterMinutes)
        assertEquals(away, repo.loadSetup("second").home)
        // the library now offers the Oldenburg roster from the newer game
        assertEquals("second", RosterLibrary.collect(repo.allSetups()).first { it.teamName == "Oldenburg" }.fromGameId)
    }

    @Test fun setupJsonRoundTripAndDefaults() {
        val s = GameSetup("id1", "T", "2026-12-26",
            TeamSetup("H", 0xFFFAFAFA, listOf(Player(0, "Zero"))), TeamSetup("A", 0xFF212121),
            quarterMinutes = 12, overtimeMinutes = 4,
            video = org.babaai.livestats.app.game.VideoSettings(fps = 60, audio = true, segmentMinutes = 15), createdMs = 99)
        assertEquals(s, SetupJson.decode(SetupJson.encode(s)))
        val minimal = SetupJson.decode("""{"home":{"name":"H"},"away":{"name":"A","color":"#00FF00"}}""")
        assertEquals(10, minimal.quarterMinutes)
        assertEquals(30, minimal.video.fps)
        assertEquals(0xFF00FF00, minimal.away.color)
        assertEquals(GameSetup.COLORS[0], minimal.home.color)
    }

    @Test fun editingTheSetupUpdatesTheRosterOfTheGame() {
        val repo = GameRepo(Files.createTempDirectory("games").toFile())
        val g = repo.create(GameSetup("g", "G", "2026-12-26", TeamSetup("H", 1, listOf(Player(4))), TeamSetup("A", 2), createdMs = 1))
        val g2 = repo.updateSetup(g, g.setup.copy(home = g.setup.home.copy(players = listOf(Player(4), Player(8))), quarterMinutes = 8))
        assertEquals(listOf(4, 8), g2.session.info.teamA.numbers)
        assertEquals(480_000L, g2.clock.remainingMs) // clock not started yet: new quarter length applies
        assertEquals(listOf(4, 8), repo.load("g").session.info.teamA.numbers)
    }

    // ---- number picker of the setup (Roster) ----

    @Test fun pickerAddsSortedAndRemovesOnSecondTap() {
        var r = emptyList<Player>()
        listOf(23, 4, 0, 99, 11).forEach { r = Roster.toggle(r, it) }
        assertEquals(listOf(0, 4, 11, 23, 99), r.map { it.number })
        assertTrue(r.all { it.name.isEmpty() }) // names are optional
        r = Roster.toggle(r, 11)
        assertEquals(listOf(0, 4, 23, 99), r.map { it.number })
        // out of range: unchanged
        assertEquals(r, Roster.toggle(r, 100))
        assertEquals(r, Roster.toggle(r, -1))
    }

    @Test fun pickerStopsAtTwelvePlayers() {
        var r = emptyList<Player>()
        (1..12).forEach { r = Roster.toggle(r, it * 3) }
        assertEquals(Roster.MAX_PLAYERS, r.size)
        assertFalse(Roster.canAdd(r))
        assertEquals(r, Roster.toggle(r, 50)) // 13th refused
        r = Roster.toggle(r, 3) // deselect one
        assertTrue(Roster.canAdd(r))
        r = Roster.toggle(r, 50)
        assertEquals(12, r.size)
        assertTrue(Roster.contains(r, 50))
    }

    @Test fun pickerNamesAreOptionalAndKeptOnReorder() {
        var r = listOf(Player(7), Player(4))
        r = Roster.rename(r, 7, "  Ben ")
        assertEquals(listOf(Player(4), Player(7, "Ben")), r)
        r = Roster.toggle(r, 5)
        assertEquals(listOf(Player(4), Player(5), Player(7, "Ben")), r)
        r = Roster.rename(r, 7, " ")
        assertEquals(Player(7), r.last())
        assertEquals(r, Roster.rename(r, 42, "nobody")) // not on the roster: ignored
        assertEquals(listOf(4, 7), Roster.remove(r, 5).map { it.number })
        assertEquals(mapOf(4 to "Anna"), TeamSetup("X", 0, Roster.rename(r, 4, "Anna")).labels)
    }

    @Test fun olderSetupsWithLongRostersStayIntact() {
        // a setup saved by the old free-text roster: 14 players, unsorted, a duplicate
        val text = (listOf("33 Luca", "4 Jonas", "4 dup") + (5..16).map { "$it" }).joinToString("\n")
        val old = TeamSetup("Freibeuter", 0xFF212121, RosterText.parse(text))
        val g = GameSetup("old", "Old", "2026-11-01", old, TeamSetup("B", 1), createdMs = 1)
        val back = SetupJson.decode(SetupJson.encode(g))
        assertEquals(14, back.home.players.size)
        assertTrue(Roster.overLimit(back.home.players))
        assertFalse(Roster.canAdd(back.home.players))
        // nothing is dropped; a new number is refused, removing works
        assertEquals(Roster.normalize(back.home.players), Roster.toggle(back.home.players, 50))
        var r = Roster.toggle(back.home.players, 5)
        r = Roster.toggle(r, 6)
        assertEquals(12, r.size)
        assertFalse(Roster.overLimit(r))
        assertEquals("Jonas", r.first().name)
        // the old JSON form ({"number", "name"} objects) still reads; reuse from the library works
        val lib = RosterLibrary.collect(listOf(back))
        assertEquals(back.home.players, lib.first().players)
        val minimal = SetupJson.decode("""{"home":{"name":"H","players":[{"number":12},{"number":4,"name":"Anna"},{"number":120}]},"away":{"name":"A"}}""")
        assertEquals(listOf(Player(4, "Anna"), Player(12)), Roster.normalize(minimal.home.players))
    }
}
