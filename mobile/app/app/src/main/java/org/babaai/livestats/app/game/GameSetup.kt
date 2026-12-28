package org.babaai.livestats.app.game

import org.babaai.livestats.model.Team
import org.babaai.livestats.model.TeamSide

/** A player on a roster: jersey number 0..99 and an optional name. */
data class Player(val number: Int, val name: String = "")

/** Team as set up before the game. Home is scoresheet team A, away is B. */
data class TeamSetup(val name: String, val color: Long, val players: List<Player> = emptyList()) {
    val numbers: List<Int> get() = players.map { it.number }.distinct().sorted()
    /** jersey number -> name, for the number buttons */
    val labels: Map<Int, String>
        get() = players.distinctBy { it.number }.filter { it.name.isNotBlank() }.associate { it.number to it.name }

    fun toTeam(side: TeamSide) = Team(side, name, numbers)
}

/** Filming settings of a game. */
data class VideoSettings(
    /** requested frame rate: 30, or 60 where the camera supports it */
    val fps: Int = 30,
    /** record sound (needs the microphone permission) */
    val audio: Boolean = false,
    /** a new video file every this many minutes of recorded video */
    val segmentMinutes: Int = 10,
) {
    companion object {
        val FPS_CHOICES = listOf(30, 60)
        val SEGMENT_CHOICES = listOf(5, 10, 15, 20)
    }
}

/** Everything set up for one game; saved as `setup.json` in the game's directory. */
data class GameSetup(
    val id: String,
    val title: String,
    /** yyyy-MM-dd */
    val date: String,
    val home: TeamSetup,
    val away: TeamSetup,
    val quarterMinutes: Int = 10,
    val quarters: Int = 4,
    val overtimeMinutes: Int = 5,
    val video: VideoSettings = VideoSettings(),
    val createdMs: Long = 0L,
) {
    fun team(side: TeamSide): TeamSetup = if (side == TeamSide.A) home else away

    fun withTeam(side: TeamSide, t: TeamSetup): GameSetup = if (side == TeamSide.A) copy(home = t) else copy(away = t)

    fun newClock(): GameClock = GameClock.start(quarterMinutes * 60, overtimeMinutes * 60, quarters)

    companion object {
        const val DEFAULT_QUARTER_MINUTES = 10

        /** Team colours offered in the setup (ARGB). */
        val COLORS: List<Long> = listOf(
            0xFF1E88E5, 0xFFF4511E, 0xFF43A047, 0xFFFDD835, 0xFF8E24AA,
            0xFFE53935, 0xFF212121, 0xFFFAFAFA, 0xFF00ACC1, 0xFF6D4C41,
        )
    }
}

/**
 * Roster editing in the setup: the operator picks up to [MAX_PLAYERS] jersey numbers
 * (0..99, the scoresheet's limit), each with an optional name. The result is always sorted
 * by number with every number once. Older setups (free-text rosters) can hold more than
 * [MAX_PLAYERS]; they are kept as they are, only adding is refused until the roster is
 * back at the limit.
 */
object Roster {
    const val MAX_PLAYERS = 12
    val NUMBERS: IntRange = 0..99

    /** Valid numbers only, each once (the first entry wins), sorted; names trimmed. */
    fun normalize(players: List<Player>): List<Player> =
        players.filter { it.number in NUMBERS }.distinctBy { it.number }
            .map { it.copy(name = it.name.trim()) }.sortedBy { it.number }

    fun contains(players: List<Player>, number: Int) = players.any { it.number == number }

    /** Another number can be added. */
    fun canAdd(players: List<Player>) = normalize(players).size < MAX_PLAYERS

    /** More players than allowed (an older setup). */
    fun overLimit(players: List<Player>) = normalize(players).size > MAX_PLAYERS

    /**
     * Tap on a number: removes it if selected, adds it (without a name) if there is room.
     * Out-of-range numbers and a full roster leave the roster unchanged.
     */
    fun toggle(players: List<Player>, number: Int): List<Player> {
        val p = normalize(players)
        return when {
            contains(p, number) -> p.filter { it.number != number }
            number !in NUMBERS || p.size >= MAX_PLAYERS -> p
            else -> (p + Player(number)).sortedBy { it.number }
        }
    }

    fun remove(players: List<Player>, number: Int): List<Player> = normalize(players).filter { it.number != number }

    /** Sets (or clears, with a blank [name]) the optional name of [number]; unknown numbers are ignored. */
    fun rename(players: List<Player>, number: Int, name: String): List<Player> =
        normalize(players).map { if (it.number == number) it.copy(name = name.trim()) else it }
}

/**
 * Roster as text, one player per line: the jersey number, then an optional name
 * ("4 Anna Müller", "#7", "12, Ben"). Several numbers on one line without names also work
 * ("4 5 7 9"). Lines without a valid number are ignored; a repeated number keeps the first.
 */
object RosterText {
    private val LEADING_NUMBER = Regex("""^#?\s*(\d{1,2})\b[\s,;:.\-–]*(.*)$""")

    fun parse(text: String): List<Player> {
        val out = LinkedHashMap<Int, Player>()
        for (raw in text.lines()) {
            val line = raw.trim()
            if (line.isEmpty()) continue
            if (Regex("""^[#\d\s,;]+$""").matches(line) && Regex("""\d+""").findAll(line).count() > 1) {
                // a list of bare numbers
                Regex("""\d+""").findAll(line).mapNotNull { it.value.toIntOrNull() }.filter { it in 0..99 }
                    .forEach { n -> out.putIfAbsent(n, Player(n)) }
                continue
            }
            val m = LEADING_NUMBER.find(line) ?: continue
            val n = m.groupValues[1].toInt()
            if (n !in 0..99) continue
            out.putIfAbsent(n, Player(n, m.groupValues[2].trim()))
        }
        return out.values.sortedBy { it.number }
    }

    fun format(players: List<Player>): String =
        players.sortedBy { it.number }.joinToString("\n") { if (it.name.isBlank()) "${it.number}" else "${it.number} ${it.name}" }
}

/** A roster saved with an earlier game, offered for reuse in the setup. */
data class SavedRoster(
    val teamName: String,
    val color: Long,
    val players: List<Player>,
    val fromGameId: String,
    val fromGameTitle: String,
    val createdMs: Long,
) {
    fun toTeamSetup() = TeamSetup(teamName, color, players)
}

object RosterLibrary {
    /**
     * The rosters of earlier games, newest first, one per team name (case and surrounding
     * blanks ignored). Teams without players are left out.
     */
    fun collect(games: List<GameSetup>): List<SavedRoster> {
        val seen = HashSet<String>()
        val out = ArrayList<SavedRoster>()
        for (g in games.sortedByDescending { it.createdMs }) {
            for (t in listOf(g.home, g.away)) {
                val key = t.name.trim().lowercase()
                if (key.isEmpty() || t.players.isEmpty() || !seen.add(key)) continue
                out.add(SavedRoster(t.name.trim(), t.color, t.players, g.id, g.title, g.createdMs))
            }
        }
        return out
    }

    /** The setup with [roster] as the home (A) or away (B) team: name, colour and players. */
    fun apply(setup: GameSetup, side: TeamSide, roster: SavedRoster): GameSetup =
        setup.withTeam(side, roster.toTeamSetup())
}
