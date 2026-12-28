package org.babaai.livestats.app.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material.icons.filled.Event
import androidx.compose.material.icons.filled.History
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.Remove
import androidx.compose.material.icons.filled.Videocam
import androidx.compose.material.icons.outlined.Speed
import androidx.compose.material.icons.outlined.ContentCut
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledIconButton
import androidx.compose.material3.FilledTonalIconButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.rememberModalBottomSheetState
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
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.babaai.livestats.app.R
import org.babaai.livestats.app.game.GameSetup
import org.babaai.livestats.app.game.Player
import org.babaai.livestats.app.game.Roster
import org.babaai.livestats.app.game.SavedRoster
import org.babaai.livestats.app.game.TeamSetup
import org.babaai.livestats.app.game.VideoSettings
import org.babaai.livestats.model.TeamSide
import org.babaai.livestats.ui.common.JerseyGlyph

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SetupScreen(vm: AppViewModel) {
    val start = vm.draft ?: return
    var d by remember(start) { mutableStateOf(start) }
    var picking by remember(start) { mutableStateOf<TeamSide?>(null) }
    var naming by remember(start) { mutableStateOf<Pair<TeamSide, Int>?>(null) }
    var editing by remember(start) { mutableStateOf<TeamSide?>(null) }
    val library = remember { vm.rosterLibrary() }
    val fallbackTitle = "${d.home.name.ifBlank { stringResource(R.string.home) }} – ${d.away.name.ifBlank { stringResource(R.string.away) }}"
    val homeDefault = stringResource(R.string.home)
    val awayDefault = stringResource(R.string.away)

    fun result(): GameSetup = d.copy(
        home = d.home.copy(name = d.home.name.trim().ifBlank { homeDefault }, players = Roster.normalize(d.home.players)),
        away = d.away.copy(name = d.away.name.trim().ifBlank { awayDefault }, players = Roster.normalize(d.away.players)),
    )
    fun save() = vm.saveDraft(result(), fallbackTitle)

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text(stringResource(if (vm.draftForOpenGame) R.string.edit_setup else R.string.new_game)) },
                navigationIcon = { IconButton(onClick = { vm.back() }) { Icon(Icons.AutoMirrored.Filled.ArrowBack, stringResource(R.string.back)) } },
                actions = {
                    FilledIconButton(onClick = { save() }, modifier = Modifier.padding(end = 8.dp).size(48.dp)) {
                        Icon(Icons.Default.Check, stringResource(R.string.save_setup))
                    }
                },
            )
        },
    ) { pad ->
        Column(
            Modifier.fillMaxSize().padding(pad).imePadding().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            SetupCard {
                SectionTitle(Icons.Default.Event, stringResource(R.string.game_section))
                OutlinedTextField(d.title, { d = d.copy(title = it) }, label = { Text(stringResource(R.string.game_title)) },
                    placeholder = { Text(fallbackTitle, maxLines = 1, overflow = TextOverflow.Ellipsis) }, singleLine = true, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(d.date, { d = d.copy(date = it) }, label = { Text(stringResource(R.string.game_date)) },
                    singleLine = true, modifier = Modifier.fillMaxWidth())
            }

            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                TeamSide.entries.forEach { side ->
                    TeamTile(side, teamLabel(side), d.team(side), onClick = { editing = side }, modifier = Modifier.weight(1f))
                }
            }

            SetupCard {
                SectionTitle(Icons.Default.Videocam, stringResource(R.string.video))
                ChoiceRow(Icons.Outlined.Speed, stringResource(R.string.frame_rate)) {
                    VideoSettings.FPS_CHOICES.forEach { f ->
                        FilterChip(selected = d.video.fps == f, onClick = { d = d.copy(video = d.video.copy(fps = f)) },
                            label = { Text(stringResource(R.string.fps_value, f)) }, modifier = Modifier.height(40.dp))
                    }
                }
                Text(stringResource(R.string.fps_hint), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                ChoiceRow(Icons.Outlined.ContentCut, stringResource(R.string.segment_length)) {
                    VideoSettings.SEGMENT_CHOICES.forEach { m ->
                        FilterChip(selected = d.video.segmentMinutes == m, onClick = { d = d.copy(video = d.video.copy(segmentMinutes = m)) },
                            label = { Text(stringResource(R.string.minutes_value, m)) }, modifier = Modifier.height(40.dp))
                    }
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Default.Mic, null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
                    Spacer(Modifier.width(10.dp))
                    Column(Modifier.weight(1f)) {
                        Text(stringResource(R.string.record_audio), style = MaterialTheme.typography.labelLarge)
                        Text(stringResource(R.string.record_audio_hint), style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    Switch(d.video.audio, { d = d.copy(video = d.video.copy(audio = it)) })
                }
            }

            Button(onClick = { save() }, modifier = Modifier.fillMaxWidth().height(56.dp)) {
                Icon(Icons.Default.Check, null)
                Spacer(Modifier.width(8.dp))
                Text(stringResource(R.string.save_setup), fontSize = 17.sp)
            }
            Spacer(Modifier.height(24.dp))
        }
    }

    editing?.let { side ->
        TeamSheet(
            side, teamLabel(side), d.team(side), library,
            onTeam = { d = d.withTeam(side, it) },
            onReuse = { r -> d = d.withTeam(side, r.toTeamSetup()) },
            onPick = { picking = side },
            onName = { n -> naming = side to n },
            onDismiss = { editing = null },
        )
    }
    picking?.let { side ->
        RosterPicker(
            team = d.team(side),
            onChange = { players -> d = d.withTeam(side, d.team(side).copy(players = players)) },
            onDismiss = { picking = null },
        )
    }
    naming?.let { (side, number) ->
        val team = d.team(side)
        val p = team.players.firstOrNull { it.number == number }
        if (p == null) naming = null else PlayerNameDialog(
            player = p, color = Color(team.color),
            onSave = { name -> d = d.withTeam(side, team.copy(players = Roster.rename(team.players, number, name))); naming = null },
            onRemove = { d = d.withTeam(side, team.copy(players = Roster.remove(team.players, number))); naming = null },
            onDismiss = { naming = null },
        )
    }
}

@Composable
private fun teamLabel(side: TeamSide) = stringResource(if (side == TeamSide.A) R.string.home_team else R.string.away_team)

/** One team on the setup screen: colour, name and roster size; a tap opens [TeamSheet]. */
@Composable
private fun TeamTile(side: TeamSide, label: String, team: TeamSetup, onClick: () -> Unit, modifier: Modifier = Modifier) {
    val players = Roster.normalize(team.players)
    Surface(onClick = onClick, shape = RoundedCornerShape(20.dp), color = MaterialTheme.colorScheme.surfaceContainer,
        modifier = modifier.testTag("team_edit_$side")) {
        Column(Modifier.fillMaxWidth().padding(12.dp), horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(label, style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
            JerseyGlyph(if (side == TeamSide.A) "A" else "B", Color(team.color), 56.dp)
            Text(team.name.ifBlank { stringResource(R.string.team_name) }, fontWeight = FontWeight.Bold, fontSize = 16.sp,
                maxLines = 1, overflow = TextOverflow.Ellipsis,
                color = if (team.name.isBlank()) MaterialTheme.colorScheme.outline else MaterialTheme.colorScheme.onSurface)
            RosterCounter(players.size)
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Default.Edit, null, tint = Baba.Yellow, modifier = Modifier.size(16.dp))
                Text(" " + stringResource(R.string.tap_to_edit), color = Baba.Yellow, fontSize = 12.sp)
            }
        }
    }
}

/** The settings of one team (colour, name, roster) in a bottom sheet. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun TeamSheet(
    side: TeamSide, label: String, team: TeamSetup, library: List<SavedRoster>,
    onTeam: (TeamSetup) -> Unit, onReuse: (SavedRoster) -> Unit, onPick: () -> Unit, onName: (Int) -> Unit, onDismiss: () -> Unit,
) {
    val state = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = state, containerColor = MaterialTheme.colorScheme.surfaceContainerLow) {
        Column(Modifier.fillMaxWidth().imePadding().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)
            .padding(bottom = 24.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            TeamCard(side, label, team, library, onTeam, onReuse, onPick, onName)
            Button(onClick = onDismiss, modifier = Modifier.fillMaxWidth().height(52.dp)) {
                Icon(Icons.Default.Check, null)
                Spacer(Modifier.width(8.dp))
                Text(stringResource(R.string.done))
            }
        }
    }
}

@Composable
private fun SetupCard(content: @Composable () -> Unit) {
    Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(20.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainer)) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) { content() }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ChoiceRow(icon: androidx.compose.ui.graphics.vector.ImageVector, label: String, chips: @Composable () -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Icon(icon, null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
        Spacer(Modifier.width(10.dp))
        Text(label, style = MaterialTheme.typography.labelLarge)
    }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(start = 34.dp)) { chips() }
}

/** Counter "7/12": lime while there is room, orange when full, red above the limit. */
@Composable
fun RosterCounter(count: Int, modifier: Modifier = Modifier) {
    val bg = when {
        count > Roster.MAX_PLAYERS -> MaterialTheme.colorScheme.error
        count == Roster.MAX_PLAYERS -> Baba.Orange
        else -> Baba.Yellow
    }
    val desc = stringResource(R.string.roster_count_desc, count, Roster.MAX_PLAYERS)
    Text(stringResource(R.string.roster_count, count, Roster.MAX_PLAYERS), color = Baba.Black, fontWeight = FontWeight.Black,
        fontSize = 15.sp, modifier = modifier.background(bg, RoundedCornerShape(50)).padding(horizontal = 12.dp, vertical = 4.dp)
            .semantics { contentDescription = desc })
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun TeamCard(
    side: TeamSide, label: String, team: TeamSetup, library: List<SavedRoster>,
    onTeam: (TeamSetup) -> Unit, onReuse: (SavedRoster) -> Unit, onPick: () -> Unit, onName: (Int) -> Unit,
) {
    var menu by remember { mutableStateOf(false) }
    val color = Color(team.color)
    val players = Roster.normalize(team.players)
    SetupCard {
        Row(verticalAlignment = Alignment.CenterVertically) {
            JerseyGlyph(if (side == TeamSide.A) "A" else "B", color, 34.dp)
            Spacer(Modifier.width(10.dp))
            Text(label, style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
            Box {
                GlyphButton(Icons.Default.History, stringResource(R.string.reuse_short), onClick = { menu = true },
                    enabled = library.isNotEmpty(), container = MaterialTheme.colorScheme.surfaceContainerHigh)
                DropdownMenu(menu, { menu = false }) {
                    library.forEach { r ->
                        DropdownMenuItem(
                            text = {
                                Column {
                                    Text(r.teamName, fontWeight = FontWeight.SemiBold)
                                    Text(stringResource(R.string.roster_from, r.players.size, r.fromGameTitle),
                                        style = MaterialTheme.typography.labelSmall)
                                }
                            },
                            leadingIcon = { JerseyGlyph("", Color(r.color), 24.dp) },
                            onClick = { menu = false; onReuse(r) },
                        )
                    }
                }
            }
        }
        OutlinedTextField(team.name, { onTeam(team.copy(name = it)) }, label = { Text(stringResource(R.string.team_name)) },
            singleLine = true, modifier = Modifier.fillMaxWidth())
        Text(stringResource(R.string.team_color), style = MaterialTheme.typography.labelLarge)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            GameSetup.COLORS.forEach { c ->
                val sel = c == team.color
                val cc = Color(c)
                val cd = stringResource(R.string.team_color)
                Surface(
                    onClick = { onTeam(team.copy(color = c)) }, shape = CircleShape, color = cc,
                    border = BorderStroke(if (sel) 3.dp else 1.dp, if (sel) Baba.Yellow else Color.White.copy(alpha = 0.35f)),
                    modifier = Modifier.size(48.dp).semantics { contentDescription = cd; selected = sel },
                ) {
                    if (sel) Box(contentAlignment = Alignment.Center) { Icon(Icons.Default.Check, null, tint = onColor(cc)) }
                }
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(stringResource(R.string.roster), style = MaterialTheme.typography.labelLarge, modifier = Modifier.weight(1f))
            RosterCounter(players.size)
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            players.forEach { p -> RosterJersey(p, color, onClick = { onName(p.number) }) }
            // the number picker
            val pickDesc = stringResource(R.string.roster_pick_numbers)
            Surface(
                onClick = onPick, shape = RoundedCornerShape(12.dp), color = MaterialTheme.colorScheme.primaryContainer,
                modifier = Modifier.size(width = 62.dp, height = 72.dp).testTag("roster_edit_$side")
                    .semantics { contentDescription = pickDesc; role = Role.Button },
            ) {
                Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
                    Icon(if (players.isEmpty()) Icons.Default.Add else Icons.Default.Edit, null, tint = Baba.Yellow, modifier = Modifier.size(28.dp))
                    Text(stringResource(R.string.roster_numbers), color = Baba.Yellow, fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
                }
            }
        }
        when {
            Roster.overLimit(players) -> HintLine(stringResource(R.string.roster_over_hint, Roster.MAX_PLAYERS), MaterialTheme.colorScheme.error)
            players.isEmpty() -> HintLine(stringResource(R.string.roster_empty_hint, Roster.MAX_PLAYERS), MaterialTheme.colorScheme.onSurfaceVariant)
            else -> HintLine(stringResource(R.string.roster_names_hint), MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

/** A player on the roster: jersey with the number, the name (or "+ Name") underneath. */
@Composable
private fun RosterJersey(p: Player, color: Color, onClick: () -> Unit) {
    val desc = "#${p.number}" + if (p.name.isNotBlank()) " ${p.name}" else ""
    Surface(
        onClick = onClick, shape = RoundedCornerShape(12.dp), color = MaterialTheme.colorScheme.surfaceContainerHigh,
        modifier = Modifier.size(width = 62.dp, height = 72.dp).semantics { contentDescription = desc },
    ) {
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
            JerseyGlyph("${p.number}", color, 42.dp)
            Text(p.name.ifBlank { "+ " + stringResource(R.string.name_short) }, fontSize = 10.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                color = if (p.name.isBlank()) MaterialTheme.colorScheme.outline else MaterialTheme.colorScheme.onSurface,
                modifier = Modifier.padding(horizontal = 3.dp))
        }
    }
}

@Composable
private fun HintLine(text: String, color: Color) {
    Row(verticalAlignment = Alignment.Top) {
        Icon(Icons.Default.Info, null, tint = color, modifier = Modifier.size(16.dp).padding(top = 1.dp))
        Spacer(Modifier.width(6.dp))
        Text(text, style = MaterialTheme.typography.bodySmall, color = color)
    }
}

/**
 * The number picker of one team: chips 0..99, up to [Roster.MAX_PLAYERS] selected. When
 * the roster is full the other chips are disabled and a line says why.
 */
@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun RosterPicker(team: TeamSetup, onChange: (List<Player>) -> Unit, onDismiss: () -> Unit) {
    val state = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val color = Color(team.color)
    val players = Roster.normalize(team.players)
    val full = !Roster.canAdd(players)
    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = state, containerColor = MaterialTheme.colorScheme.surfaceContainer) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                JerseyGlyph("", color, 30.dp)
                Spacer(Modifier.width(10.dp))
                Column(Modifier.weight(1f)) {
                    Text(team.name.ifBlank { stringResource(R.string.roster) }, style = MaterialTheme.typography.titleMedium,
                        maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(stringResource(R.string.roster_pick_title), style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                RosterCounter(players.size)
                Spacer(Modifier.width(8.dp))
                FilledIconButton(onClick = onDismiss, modifier = Modifier.size(48.dp)) { Icon(Icons.Default.Check, stringResource(R.string.done)) }
            }
            // the selection, sorted
            if (players.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(4.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                players.forEach { p -> JerseyGlyph("${p.number}", color, 34.dp) }
            }
            when {
                Roster.overLimit(players) -> HintLine(stringResource(R.string.roster_over_hint, Roster.MAX_PLAYERS), MaterialTheme.colorScheme.error)
                full -> HintLine(stringResource(R.string.roster_full_hint, Roster.MAX_PLAYERS), Baba.Orange)
                else -> HintLine(stringResource(R.string.roster_pick_hint, Roster.MAX_PLAYERS), MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        NumberPager(color, onClick = { n -> onChange(Roster.toggle(players, n)) },
            modifier = Modifier.padding(horizontal = 16.dp).padding(top = 10.dp, bottom = 24.dp),
            selected = { Roster.contains(players, it) }, enabled = { !full })
    }
}

/** Optional name of a player; also takes the player off the roster. */
@Composable
private fun PlayerNameDialog(player: Player, color: Color, onSave: (String) -> Unit, onRemove: () -> Unit, onDismiss: () -> Unit) {
    var name by remember(player) { mutableStateOf(player.name) }
    AlertDialog(
        onDismissRequest = onDismiss,
        icon = { JerseyGlyph("${player.number}", color, 56.dp) },
        title = { Text(stringResource(R.string.player_number_title, player.number)) },
        text = {
            OutlinedTextField(name, { name = it }, label = { Text(stringResource(R.string.player_name)) }, singleLine = true,
                modifier = Modifier.fillMaxWidth())
        },
        confirmButton = {
            FilledIconButton(onClick = { onSave(name) }, modifier = Modifier.size(52.dp)) { Icon(Icons.Default.Check, stringResource(R.string.save)) }
        },
        dismissButton = {
            Row(verticalAlignment = Alignment.CenterVertically) {
                FilledTonalIconButton(onClick = onRemove, modifier = Modifier.size(52.dp)) {
                    Icon(Icons.Default.Delete, stringResource(R.string.remove_player), tint = MaterialTheme.colorScheme.error)
                }
                TextButton(onClick = onDismiss) { Text(stringResource(R.string.cancel)) }
            }
        },
    )
}
