package org.babaai.livestats.app.ui

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.ListAlt
import androidx.compose.material.icons.automirrored.filled.Undo
import androidx.compose.material.icons.filled.AddCircle
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.FiberManualRecord
import androidx.compose.material.icons.filled.Leaderboard
import androidx.compose.material.icons.filled.SaveAlt
import androidx.compose.material.icons.filled.Sensors
import androidx.compose.material.icons.filled.Videocam
import androidx.compose.material.icons.filled.Tune
import androidx.compose.material.icons.filled.Share
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.babaai.livestats.app.R
import org.babaai.livestats.app.game.ExportBundle
import org.babaai.livestats.app.game.ClockStage
import org.babaai.livestats.app.game.GameClock
import org.babaai.livestats.model.TeamSide
import org.babaai.livestats.model.formatClock
import org.babaai.livestats.ui.common.ActionLogList
import org.babaai.livestats.ui.common.BoxScoreTable
import org.babaai.livestats.ui.common.EditSheet
import org.babaai.livestats.ui.common.JerseyGlyph

/** A game outside filming: score, action log, box score, corrections, export. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun GameScreen(vm: AppViewModel, onShare: () -> Unit) {
    val g = vm.game ?: return
    @Suppress("UNUSED_VARIABLE") val v = vm.version // recompose on every change
    val s = g.session
    val events = s.events
    val box = s.boxScore()
    val canUndo = s.canUndo()
    var tab by rememberSaveable { mutableIntStateOf(0) }
    val filmState by vm.filming.state.collectAsState()
    var editing by remember { mutableStateOf<String?>(null) }
    var showAdd by rememberSaveable { mutableStateOf(false) }
    val host = remember { SnackbarHostState() }
    MessageHost(vm, host)
    val save = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/octet-stream")) { uri ->
        uri?.let(vm::writeEventsTo)
    }
    val record = remember(v) { vm.sessionRecord() }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text(g.setup.title, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                navigationIcon = { IconButton(onClick = { vm.go(Screen.HOME) }) { Icon(Icons.AutoMirrored.Filled.ArrowBack, stringResource(R.string.back)) } },
                actions = {
                    IconButton(onClick = onShare, modifier = Modifier.size(48.dp)) { Icon(Icons.Default.Share, stringResource(R.string.export_share)) }
                },
            )
        },
        snackbarHost = { SnackbarHost(host) },
        bottomBar = {
            Surface(color = MaterialTheme.colorScheme.surfaceContainer, modifier = Modifier.navigationBarsPadding()) {
                Column(Modifier.fillMaxWidth().padding(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (showAdd) QuickAdd(g.setup, narrow = false, onAdd = { t, k, st, p -> vm.add(t, k, st, p) })
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                        GlyphButton(Icons.AutoMirrored.Filled.Undo, stringResource(R.string.undo), onClick = { vm.undo() }, enabled = canUndo,
                            big = true, container = MaterialTheme.colorScheme.secondaryContainer, content = MaterialTheme.colorScheme.onSecondaryContainer)
                        GlyphButton(if (showAdd) Icons.Default.Close else Icons.Default.AddCircle,
                            stringResource(if (showAdd) R.string.hide_add else R.string.show_add), onClick = { showAdd = !showAdd }, big = true)
                        GlyphButton(Icons.Default.Tune, stringResource(R.string.setup_short), onClick = { vm.editSetup() }, big = true)
                        GlyphButton(Icons.Default.SaveAlt, stringResource(R.string.save_file_short), onClick = { save.launch(ExportBundle.eventsName(g.setup.id)) },
                            big = true)
                    }
                    // one way in; picture and recording are switched on the live screen
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        @Composable
                        fun liveButton(icon: ImageVector, label: Int) =
                            Button(onClick = { vm.goLive() }, modifier = Modifier.weight(1f).height(64.dp), shape = RoundedCornerShape(16.dp),
                                contentPadding = PaddingValues(horizontal = 8.dp),
                                colors = ButtonDefaults.buttonColors()) {
                                Icon(icon, null, modifier = Modifier.size(28.dp), tint = if (filmState.recording) Baba.Orange else Baba.Navy)
                                Spacer(Modifier.width(6.dp))
                                Text(stringResource(label), fontSize = 16.sp, fontWeight = FontWeight.Bold, maxLines = 2, lineHeight = 17.sp)
                            }
                        if (filmState.recording) liveButton(Icons.Default.FiberManualRecord, R.string.back_to_filming_short)
                        else liveButton(Icons.Default.Sensors, R.string.go_live)
                    }
                }
            }
        },
    ) { pad ->
        Column(Modifier.fillMaxSize().padding(pad)) {
            Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 6.dp)
                .background(MaterialTheme.colorScheme.surfaceContainer, RoundedCornerShape(20.dp)).padding(vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically) {
                TeamScore(g.setup.home.name, box.score(TeamSide.A), Color(g.setup.home.color), Modifier.weight(1f))
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(GameClock.format(g.clock.remainingAt(System.currentTimeMillis())), fontSize = 22.sp, fontWeight = FontWeight.Bold,
                        color = Baba.Orange)
                    Text(if (g.clock.stage == ClockStage.GAME_OVER) stringResource(R.string.game_over) else g.clock.periodLabel(), style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    record?.let {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Default.Videocam, null, tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(14.dp))
                            Text(" " + stringResource(R.string.video_summary, formatClock(it.totalS), it.segments.size),
                                style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                }
                TeamScore(g.setup.away.name, box.score(TeamSide.B), Color(g.setup.away.color), Modifier.weight(1f))
            }
            TabRow(selectedTabIndex = tab, containerColor = MaterialTheme.colorScheme.surface) {
                Tab(tab == 0, { tab = 0 }, text = { Text(stringResource(R.string.tab_log, events.count { !it.deleted })) },
                    icon = { Icon(Icons.AutoMirrored.Filled.ListAlt, null) })
                Tab(tab == 1, { tab = 1 }, text = { Text(stringResource(R.string.tab_box)) },
                    icon = { Icon(Icons.Default.Leaderboard, null) })
            }
            when (tab) {
                0 -> ActionLogList(s, events, onTap = { editing = it }, onConfirm = vm::confirm)
                else -> BoxScoreTable(s, box)
            }
        }
    }

    editing?.let { id ->
        val le = s.find(id)
        if (le == null) editing = null else EditSheet(
            s, le,
            onDismiss = { editing = null },
            onSave = { vm.edit(id, it); editing = null },
            onDelete = { vm.delete(id); editing = null },
            onConfirm = { vm.confirm(id); editing = null },
            playerLabels = { side -> g.setup.team(side).labels },
            order = eventOrder(vm, id),
        )
    }
}

@Composable
fun TeamScore(name: String, score: Int, color: Color, modifier: Modifier) {
    Column(modifier, horizontalAlignment = Alignment.CenterHorizontally) {
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(horizontal = 4.dp)) {
            JerseyGlyph("", color, 18.dp)
            Text(" $name", fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis, fontSize = 14.sp)
        }
        Text("$score", fontSize = 52.sp, fontFamily = BabaFonts.Headline, fontWeight = FontWeight.Black, lineHeight = 52.sp)
    }
}
