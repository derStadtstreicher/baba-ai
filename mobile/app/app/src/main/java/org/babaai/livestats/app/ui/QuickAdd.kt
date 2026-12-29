package org.babaai.livestats.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.FilledTonalIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.babaai.livestats.app.R
import org.babaai.livestats.app.game.GameSetup
import org.babaai.livestats.model.EventKind
import org.babaai.livestats.model.ShotType
import org.babaai.livestats.model.TeamSide
import org.babaai.livestats.ui.common.JerseyGlyph
import org.babaai.livestats.ui.common.PlayerGrid
import org.babaai.livestats.ui.common.ShotGlyph

/** Short label of a shot type as in the log and box score: "FT", "2P", "3P". */
fun shotLabel(st: ShotType) = st.json

/**
 * Adds an event in three taps: team tile -> shot tile (1 / 2 / 3, made = pink disc,
 * missed = crossed yellow ring) -> jersey. [narrow]: the live screen, where the team was already
 * tapped ([startTeam]) and the panel only opens for the entry ([onClose]): glyphs without text,
 * 4 jerseys per row.
 */
@Composable
fun QuickAdd(
    setup: GameSetup,
    narrow: Boolean,
    onAdd: (TeamSide, EventKind, ShotType, Int?) -> Unit,
    modifier: Modifier = Modifier,
    startTeam: TeamSide? = null,
    onClose: () -> Unit = {},
) {
    var team by remember(startTeam) { mutableStateOf(startTeam) }
    var kind by remember { mutableStateOf(EventKind.MAKE) }
    var shot by remember(startTeam) { mutableStateOf<ShotType?>(null) }
    fun reset() { team = startTeam; shot = null; kind = EventKind.MAKE; onClose() }
    val big = 64.dp

    Column(if (narrow) modifier.width(if (shot == null) 204.dp else 284.dp) else modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        val t = team
        if (t == null) {
            @Composable
            fun teamTile(side: TeamSide, m: Modifier) =
                TeamTile(setup.team(side).name, Color(setup.team(side).color), onClick = { team = side },
                    modifier = m.testTag("quickadd_team_$side"), height = big)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                teamTile(TeamSide.A, Modifier.weight(1f))
                teamTile(TeamSide.B, Modifier.weight(1f))
            }
            return@Column
        }
        val c = Color(setup.team(t).color)
        Row(verticalAlignment = Alignment.CenterVertically) {
            JerseyGlyph("", c, 30.dp)
            Spacer(Modifier.width(8.dp))
            val sh = shot
            Column(Modifier.weight(1f)) {
                Text(setup.team(t).name, color = Baba.White, fontWeight = FontWeight.Bold, fontSize = 16.sp,
                    maxLines = 1, overflow = TextOverflow.Ellipsis)
                if (sh != null) Row(verticalAlignment = Alignment.CenterVertically) {
                    ShotGlyph(sh, kind, 18.dp)
                    Text("  " + stringResource(if (kind == EventKind.MAKE) R.string.who_made else R.string.who_missed, shotLabel(sh)),
                        color = Baba.Muted, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
            FilledTonalIconButton(onClick = { reset() }, modifier = Modifier.size(48.dp)) {
                Icon(Icons.Default.Close, stringResource(R.string.cancel))
            }
        }
        val sh = shot
        if (sh == null) {
            listOf(EventKind.MAKE, EventKind.MISS).forEach { k ->
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    ShotType.entries.forEach { st ->
                        val label = shotLabel(st)
                        val desc = stringResource(if (k == EventKind.MAKE) R.string.shot_made_desc else R.string.shot_missed_desc, label)
                        ShotTile(st, k, if (narrow) "" else label, desc, onClick = { kind = k; shot = st },
                            modifier = Modifier.weight(1f).testTag("quickadd_${k}_$st"), height = big)
                    }
                }
            }
        } else {
            val numbers = setup.team(t).numbers
            var other by remember(t) { mutableStateOf(false) }
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                PlayerGrid(numbers, null, c, perRow = if (narrow) 4 else 6, cellHeight = if (narrow) 66 else 64,
                    labels = setup.team(t).labels, onPick = { n -> onAdd(t, kind, sh, n); reset() })
                // a number not on the roster (or no roster at all, "Go Live"): it joins the roster
                if (numbers.isEmpty() || other) NumberPager(c, onClick = { n -> onAdd(t, kind, sh, n); reset() })
                else TextButton(onClick = { other = true }, modifier = Modifier.fillMaxWidth().height(48.dp)) {
                    Icon(Icons.Default.Add, null)
                    Text(" " + stringResource(R.string.other_number))
                }
            }
        }
    }
}
