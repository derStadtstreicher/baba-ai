package org.babaai.livestats.app.ui

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Bolt
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.DeleteOutline
import androidx.compose.material.icons.filled.Description
import androidx.compose.material.icons.filled.Event
import androidx.compose.material.icons.filled.FileOpen
import androidx.compose.material.icons.filled.Groups
import androidx.compose.material.icons.filled.SportsBasketball
import androidx.compose.material.icons.filled.Videocam
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.sp
import androidx.compose.ui.unit.dp
import org.babaai.livestats.app.R
import org.babaai.livestats.app.game.GameRepo
import org.babaai.livestats.io.RosterCsv
import org.babaai.livestats.model.TeamSide
import org.babaai.livestats.ui.common.JerseyGlyph

/** Shows [AppViewModel.message] in [host]. */
@Composable
fun MessageHost(vm: AppViewModel, host: SnackbarHostState) {
    val ctx = LocalContext.current
    val m = vm.message
    LaunchedEffect(m) {
        if (m != null) {
            host.showSnackbar(ctx.getString(m.res, *m.args.toTypedArray()))
            vm.message = null
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun HomeScreen(vm: AppViewModel) {
    val host = remember { SnackbarHostState() }
    MessageHost(vm, host)
    var confirmDelete by remember { mutableStateOf<GameRepo.Summary?>(null) }
    var showAbout by remember { mutableStateOf(false) }
    if (showAbout) AboutDialog(onClose = { showAbout = false })
    Scaffold(
        topBar = {
            TopAppBar(
                title = {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        val about = stringResource(R.string.about_open)
                        Surface(onClick = { showAbout = true }, color = Color.Transparent, shape = RoundedCornerShape(12.dp),
                            modifier = Modifier.semantics { contentDescription = about; role = Role.Button }.testTag("about")) { AppIcon(48.dp) }
                        Spacer(Modifier.width(10.dp))
                        Text(stringResource(R.string.tagline), fontFamily = BabaFonts.Name, fontWeight = FontWeight.ExtraBold,
                            fontSize = 13.sp, maxLines = 2, lineHeight = 16.sp, overflow = TextOverflow.Ellipsis)
                    }
                },
                actions = {
                    GlyphButton(Icons.Default.FileOpen, stringResource(R.string.import_short), onClick = { vm.go(Screen.IMPORT) },
                        container = Color.Transparent, modifier = Modifier.padding(end = 8.dp))
                },
            )
        },
        floatingActionButton = {
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                // straight to the camera with the live overlay: default teams, numbers are taken as they are tapped
                ExtendedFloatingActionButton(
                    onClick = { vm.goLiveNow() },
                    icon = { Icon(Icons.Default.Bolt, null, modifier = Modifier.size(28.dp)) },
                    text = { Text(stringResource(R.string.go_live), fontSize = 17.sp, fontWeight = FontWeight.Bold) },
                    containerColor = Baba.Pink, contentColor = Baba.Black,
                    modifier = Modifier.height(64.dp).testTag("go_live"),
                )
                ExtendedFloatingActionButton(
                    onClick = { vm.newGameDraft("", "") },
                    icon = { Icon(Icons.Default.Add, null, modifier = Modifier.size(28.dp)) },
                    text = { Text(stringResource(R.string.new_game), fontSize = 17.sp, fontWeight = FontWeight.Bold) },
                    containerColor = Baba.Yellow, contentColor = Baba.Black,
                    modifier = Modifier.height(64.dp),
                )
            }
        },
        snackbarHost = { SnackbarHost(host) },
    ) { pad ->
        if (vm.games.isEmpty()) {
            Column(Modifier.fillMaxSize().padding(pad).padding(32.dp), verticalArrangement = Arrangement.Center,
                horizontalAlignment = Alignment.CenterHorizontally) {
                Icon(Icons.Default.SportsBasketball, null, tint = Baba.Orange, modifier = Modifier.size(96.dp))
                Spacer(Modifier.height(16.dp))
                Text(stringResource(R.string.no_games), style = MaterialTheme.typography.bodyLarge, textAlign = TextAlign.Center,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        } else LazyColumn(Modifier.fillMaxSize().padding(pad), contentPadding = PaddingValues(horizontal = 12.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(vm.games, key = { it.setup.id }) { g -> GameCard(g, onOpen = { vm.openGame(g.setup.id) }, onDelete = { confirmDelete = g }) }
            item { Spacer(Modifier.height(88.dp)) }
        }
    }
    confirmDelete?.let { g ->
        AlertDialog(
            onDismissRequest = { confirmDelete = null },
            icon = { Icon(Icons.Default.Delete, null, tint = MaterialTheme.colorScheme.error) },
            title = { Text(stringResource(R.string.delete_game_q)) },
            text = { Text(stringResource(R.string.delete_game_text, g.setup.title)) },
            confirmButton = { TextButton(onClick = { vm.deleteGame(g.setup.id); confirmDelete = null }) { Text(stringResource(R.string.delete)) } },
            dismissButton = { TextButton(onClick = { confirmDelete = null }) { Text(stringResource(R.string.cancel)) } },
        )
    }
}

@Composable
private fun GameCard(g: GameRepo.Summary, onOpen: () -> Unit, onDelete: () -> Unit) {
    Surface(onClick = onOpen, shape = RoundedCornerShape(18.dp), color = MaterialTheme.colorScheme.surfaceContainer,
        modifier = Modifier.fillMaxWidth()) {
        Row(Modifier.padding(start = 14.dp, top = 10.dp, bottom = 10.dp, end = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(g.setup.title, fontWeight = FontWeight.Bold, fontSize = 17.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                listOf(g.setup.home, g.setup.away).forEach { t ->
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        JerseyGlyph("", Color(t.color), 18.dp)
                        Text("  " + t.name, style = MaterialTheme.typography.bodyMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Default.Event, null, tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(14.dp))
                    Text(" " + g.setup.date, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    if (g.filmed) {
                        Spacer(Modifier.width(10.dp))
                        Icon(Icons.Default.Videocam, null, tint = Baba.Orange, modifier = Modifier.size(16.dp))
                        Text(" " + stringResource(R.string.filmed), style = MaterialTheme.typography.labelMedium, color = Baba.Orange)
                    }
                }
            }
            IconButton(onClick = onDelete, modifier = Modifier.size(48.dp)) {
                Icon(Icons.Default.DeleteOutline, stringResource(R.string.delete), tint = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ImportScreen(vm: AppViewModel) {
    var events by remember { mutableStateOf<PickedFile?>(null) }
    var roster by remember { mutableStateOf<PickedFile?>(null) }
    var title by remember { mutableStateOf("") }
    var nameA by remember { mutableStateOf("") }
    var nameB by remember { mutableStateOf("") }
    var team1 by remember { mutableStateOf(TeamSide.A) }
    val host = remember { SnackbarHostState() }
    MessageHost(vm, host)
    val pickEvents = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        uri?.let(vm::readPicked)?.let { f ->
            events = f
            if (title.isBlank()) title = f.name.substringBefore("_events").substringBefore(".")
        }
    }
    val pickRoster = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        uri?.let(vm::readPicked)?.let { f ->
            roster = f
            RosterCsv.teamNamesFromFileName(f.name)?.let { (a, b) -> if (nameA.isBlank()) nameA = a; if (nameB.isBlank()) nameB = b }
        }
    }
    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text(stringResource(R.string.import_events)) },
                navigationIcon = { IconButton(onClick = { vm.back() }) { Icon(Icons.AutoMirrored.Filled.ArrowBack, stringResource(R.string.back)) } },
            )
        },
        snackbarHost = { SnackbarHost(host) },
    ) { pad ->
        Column(Modifier.fillMaxSize().padding(pad).padding(16.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text(stringResource(R.string.import_help), style = MaterialTheme.typography.bodyMedium)
            OutlinedButton(onClick = { pickEvents.launch(arrayOf("*/*")) }, modifier = Modifier.fillMaxWidth().height(56.dp)) {
                Icon(if (events != null) Icons.Default.CheckCircle else Icons.Default.Description, null)
                Spacer(Modifier.width(8.dp))
                Text(events?.name ?: stringResource(R.string.pick_events), maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            OutlinedButton(onClick = { pickRoster.launch(arrayOf("*/*")) }, modifier = Modifier.fillMaxWidth().height(56.dp)) {
                Icon(if (roster != null) Icons.Default.CheckCircle else Icons.Default.Groups, null)
                Spacer(Modifier.width(8.dp))
                Text(roster?.name ?: stringResource(R.string.pick_roster), maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            OutlinedTextField(title, { title = it }, label = { Text(stringResource(R.string.game_title)) }, singleLine = true, modifier = Modifier.fillMaxWidth())
            OutlinedTextField(nameA, { nameA = it }, label = { Text(stringResource(R.string.team_a_name)) }, singleLine = true, modifier = Modifier.fillMaxWidth())
            OutlinedTextField(nameB, { nameB = it }, label = { Text(stringResource(R.string.team_b_name)) }, singleLine = true, modifier = Modifier.fillMaxWidth())
            Text(stringResource(R.string.team1_is), style = MaterialTheme.typography.labelLarge)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TeamSide.entries.forEach { s ->
                    FilterChip(selected = team1 == s, onClick = { team1 = s },
                        label = { Text(if (s == TeamSide.A) nameA.ifBlank { "A" } else nameB.ifBlank { "B" }) })
                }
            }
            Spacer(Modifier.width(1.dp))
            Button(
                onClick = {
                    events?.let { vm.importFiles(title.ifBlank { it.name }, it, roster, nameA.ifBlank { "A" }, nameB.ifBlank { "B" }, team1) }
                },
                enabled = events != null,
                modifier = Modifier.fillMaxWidth().height(56.dp),
            ) { Icon(Icons.Default.Check, null); Spacer(Modifier.width(8.dp)); Text(stringResource(R.string.create_game)) }
        }
    }
}
