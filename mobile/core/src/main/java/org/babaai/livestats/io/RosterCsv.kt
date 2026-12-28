package org.babaai.livestats.io

import org.babaai.livestats.model.Team
import org.babaai.livestats.model.TeamSide

/**
 * Rosters from a scoresheet CSV as in eval/games/ (`<game>_<a>-<b>.csv` or `_timed.csv`):
 * the jersey numbers of column `player` per `team` letter A / B, as `baba_stats.numbers
 * --roster` reads them. A plain roster file with columns team,player (and optional name)
 * works the same way.
 */
object RosterCsv {
    data class Rosters(val a: List<Int>, val b: List<Int>)

    fun parse(text: String): Rosters {
        val lines = text.lineSequence().map { it.trim() }.filter { it.isNotEmpty() }.toList()
        if (lines.isEmpty()) return Rosters(emptyList(), emptyList())
        val header = lines.first().split(",").map { it.trim().lowercase() }
        val ti = header.indexOf("team")
        val pi = header.indexOf("player").takeIf { it >= 0 } ?: header.indexOf("number")
        require(ti >= 0 && pi >= 0) { "roster CSV needs the columns team and player" }
        val nums = mapOf(TeamSide.A to sortedSetOf<Int>(), TeamSide.B to sortedSetOf())
        for (l in lines.drop(1)) {
            val c = l.split(",").map { it.trim() }
            val side = TeamSide.fromJson(c.getOrNull(ti)?.uppercase()) ?: continue
            val n = c.getOrNull(pi)?.toIntOrNull() ?: continue
            if (n in 0..99) nums.getValue(side).add(n)
        }
        return Rosters(nums.getValue(TeamSide.A).toList(), nums.getValue(TeamSide.B).toList())
    }

    /** "1118_freibeuter-oldenburg_timed.csv" -> ("Freibeuter", "Oldenburg") */
    fun teamNamesFromFileName(name: String): Pair<String, String>? {
        val base = name.substringAfterLast('/').removeSuffix(".csv").removeSuffix("_timed")
        val m = Regex("""^\d+_(.+)-(.+)$""").find(base) ?: return null
        fun nice(s: String) = s.split('_').joinToString(" ") { w -> w.replaceFirstChar { it.uppercase() } }
        return nice(m.groupValues[1]) to nice(m.groupValues[2])
    }

    fun teams(text: String, nameA: String, nameB: String): Pair<Team, Team> {
        val r = parse(text)
        return Team(TeamSide.A, nameA, r.a) to Team(TeamSide.B, nameB, r.b)
    }
}
