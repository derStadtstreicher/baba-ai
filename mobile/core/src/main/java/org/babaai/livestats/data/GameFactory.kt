package org.babaai.livestats.data

import org.babaai.livestats.io.EventsJsonl
import org.babaai.livestats.io.RosterCsv
import org.babaai.livestats.model.GameInfo
import org.babaai.livestats.model.GameSession
import org.babaai.livestats.model.Team
import org.babaai.livestats.model.TeamMap
import org.babaai.livestats.model.TeamSide

object GameFactory {
    data class Imported(val session: GameSession, val events: Int, val skipped: Int, val deletedLeftOut: Int)

    /**
     * A game from a pipeline events file and an optional scoresheet / roster CSV. Events that an
     * earlier app export marked deleted are left out of the feed. Without a roster CSV the
     * jersey numbers seen in the events form the rosters.
     */
    fun import(
        id: String, name: String, eventsText: String, rosterText: String?,
        nameA: String, nameB: String, teamMap: TeamMap, createdMs: Long = System.currentTimeMillis(),
    ): Imported {
        val parsed = EventsJsonl.parse(eventsText, teamMap)
        val feed = parsed.events.filter { !it.deleted }.map { it.event }
        val (a, b) = if (rosterText != null) RosterCsv.teams(rosterText, nameA, nameB) else {
            fun seen(s: TeamSide) = feed.filter { it.team == s }.mapNotNull { it.player }.distinct().sorted()
            Team(TeamSide.A, nameA, seen(TeamSide.A)) to Team(TeamSide.B, nameB, seen(TeamSide.B))
        }
        val info = GameInfo(id, name, a, b, teamMap, createdMs)
        return Imported(GameSession(info, feed), feed.size, parsed.skipped, parsed.events.size - feed.size)
    }

    /** An empty game for live entry by hand. */
    fun empty(id: String, name: String, teamA: Team, teamB: Team, createdMs: Long = System.currentTimeMillis()) =
        GameSession(GameInfo(id, name, teamA, teamB, TeamMap.IDENTITY, createdMs), emptyList())
}
