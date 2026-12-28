package org.babaai.livestats.model

/** Made / attempted per shot type. Attempts count make, miss and shot (unknown result). */
data class ShootingLine(
    val ftm: Int = 0, val fta: Int = 0,
    val p2m: Int = 0, val p2a: Int = 0,
    val p3m: Int = 0, val p3a: Int = 0,
    /** made baskets without a shot type (cannot be scored) */
    val unknownMade: Int = 0,
) {
    val points: Int get() = ftm + 2 * p2m + 3 * p3m
    val fgm: Int get() = p2m + p3m
    val fga: Int get() = p2a + p3a

    operator fun plus(e: GameEvent): ShootingLine {
        if (!e.kind.isShot) return this
        val made = if (e.kind == EventKind.MAKE) 1 else 0
        return when (e.shot) {
            ShotType.FT -> copy(ftm = ftm + made, fta = fta + 1)
            ShotType.P2 -> copy(p2m = p2m + made, p2a = p2a + 1)
            ShotType.P3 -> copy(p3m = p3m + made, p3a = p3a + 1)
            null -> copy(unknownMade = unknownMade + made)
        }
    }
}

/** player == null: shots of the team whose shooter is not known */
data class PlayerLine(val team: TeamSide?, val player: Int?, val line: ShootingLine)

data class BoxScore(val teams: Map<TeamSide?, ShootingLine>, val players: List<PlayerLine>) {
    fun score(side: TeamSide): Int = teams[side]?.points ?: 0
    fun playersOf(side: TeamSide?): List<PlayerLine> = players.filter { it.team == side }

    companion object {
        /** Box score of the current events; deleted events are left out. */
        fun of(events: List<LiveEvent>, rosterA: List<Int> = emptyList(), rosterB: List<Int> = emptyList()): BoxScore {
            val live = events.filter { !it.deleted }.map { it.event }
            val teams = LinkedHashMap<TeamSide?, ShootingLine>()
            val players = LinkedHashMap<Pair<TeamSide?, Int?>, ShootingLine>()
            // roster players appear with zero lines so the table shows everybody
            rosterA.forEach { players[TeamSide.A to it] = ShootingLine() }
            rosterB.forEach { players[TeamSide.B to it] = ShootingLine() }
            for (e in live) {
                if (!e.kind.isShot) continue
                teams[e.team] = (teams[e.team] ?: ShootingLine()) + e
                val k = e.team to e.player
                players[k] = (players[k] ?: ShootingLine()) + e
            }
            val sorted = players.entries.sortedWith(
                compareBy<Map.Entry<Pair<TeamSide?, Int?>, ShootingLine>>(
                    { it.key.first?.ordinal ?: 9 }, { it.key.second ?: 1000 })
            ).map { PlayerLine(it.key.first, it.key.second, it.value) }
            return BoxScore(teams, sorted)
        }
    }
}
