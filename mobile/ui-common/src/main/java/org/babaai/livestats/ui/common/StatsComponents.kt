package org.babaai.livestats.ui.common

import androidx.compose.ui.platform.testTag
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Done
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Icon
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Fill
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.babaai.livestats.model.BoxScore
import org.babaai.livestats.model.EventKind
import org.babaai.livestats.model.GameEvent
import org.babaai.livestats.model.GameSession
import org.babaai.livestats.model.LiveEvent
import org.babaai.livestats.model.ShootingLine
import org.babaai.livestats.model.ShotType
import org.babaai.livestats.model.TeamSide
import org.babaai.livestats.model.formatClock
import java.util.Locale

/*
 * Compose building blocks shared by the prototype (mobile/android) and the store app
 * (mobile/app): action log rows, box score table, jersey number grid and the correction
 * sheet. Texts and team colours come from composition locals; the defaults are the
 * prototype's English texts and blue / orange.
 */

val TEAM_A_COLOR = Color(0xFF1E88E5)
val TEAM_B_COLOR = Color(0xFFF4511E)
val UNKNOWN_COLOR = Color(0xFF9E9E9E)

data class TeamColors(val a: Color = TEAM_A_COLOR, val b: Color = TEAM_B_COLOR, val unknown: Color = UNKNOWN_COLOR) {
    fun of(t: TeamSide?): Color = when (t) {
        TeamSide.A -> a
        TeamSide.B -> b
        null -> unknown
    }
}

val LocalTeamColors = staticCompositionLocalOf { TeamColors() }

/** All texts of the shared components. The store app fills them from its string resources. */
data class StatsTexts(
    val made: String = "made",
    val missed: String = "missed",
    val shot: String = "shot",
    val rebound: String = "rebound",
    val assist: String = "assist",
    val turnover: String = "turnover",
    val noTeam: String = "no team",
    val noTeamHeader: String = "No team",
    val byHand: String = "by hand",
    val corrected: String = "corrected",
    val deleted: String = "deleted",
    val confirmed: String = "confirmed",
    val confFormat: String = "conf %.2f",
    val okChip: String = "OK?",
    val emptyLog: String = "No events yet. Press Play or add one below.",
    val unknown: String = "unknown",
    val team: String = "Team",
    val type: String = "Type",
    val player: String = "Player",
    val time: String = "Time",
    val delete: String = "Delete",
    val confirm: String = "Confirm",
    val save: String = "Save",
    /** %s = clock */
    val eventAtFormat: String = "Event at %s",
    val deletedSuffix: String = " (deleted)",
    val asLogged: String = "As logged",
    /** %d = number of corrections */
    val correctionsFormat: String = "%d correction(s)",
    val deletedHint: String = "Deleted events stay in the log. Undo restores it.",
    val colNumber: String = "#",
    val colPoints: String = "PTS",
    val teamTotal: String = "Team",
    val seconds: String = "s",
)

val LocalStatsTexts = staticCompositionLocalOf { StatsTexts() }

@Composable
fun teamColor(t: TeamSide?): Color = LocalTeamColors.current.of(t)

fun EventKind.label(tx: StatsTexts): String = when (this) {
    EventKind.MAKE -> tx.made
    EventKind.MISS -> tx.missed
    EventKind.SHOT -> tx.shot
    EventKind.REBOUND -> tx.rebound
    EventKind.ASSIST -> tx.assist
    EventKind.TURNOVER -> tx.turnover
}

/** "3P made", "FT missed", "rebound" */
fun GameEvent.describe(tx: StatsTexts): String =
    if (kind.isShot) "${shot?.json ?: "?"} ${kind.label(tx)}" else kind.label(tx)

private fun fmt(format: String, vararg args: Any?) = String.format(Locale.ROOT, format, *args)

@Composable
fun ActionLogList(
    s: GameSession, events: List<LiveEvent>, onTap: (String) -> Unit, onConfirm: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    // latest on top
    val rows = remember(events) { events.asReversed() }
    if (rows.isEmpty()) {
        Box(modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Text(LocalStatsTexts.current.emptyLog, style = MaterialTheme.typography.bodyMedium)
        }
        return
    }
    LazyColumn(modifier.fillMaxSize()) {
        items(rows, key = { it.event.id }) { le ->
            LogRow(s, le, onTap, onConfirm)
            HorizontalDivider()
        }
    }
}

@Composable
fun LogRow(s: GameSession, le: LiveEvent, onTap: (String) -> Unit, onConfirm: (String) -> Unit) {
    val tx = LocalStatsTexts.current
    val e = le.event
    val strike = if (le.deleted) TextDecoration.LineThrough else null
    val alpha = if (le.deleted) 0.45f else 1f
    Row(
        Modifier.fillMaxWidth().clickable { onTap(e.id) }.padding(horizontal = 12.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.width(5.dp).height(36.dp).background(teamColor(e.team).copy(alpha = alpha), RoundedCornerShape(2.dp)))
        Spacer(Modifier.width(10.dp))
        Text(e.timeLabel(), Modifier.width(64.dp), style = MaterialTheme.typography.bodyMedium)
        Box(Modifier.width(48.dp), contentAlignment = Alignment.CenterStart) {
            if (e.player == null) JerseyGlyph("?", UNKNOWN_COLOR, 36.dp, filled = false, dashed = true)
            else JerseyGlyph("${e.player}", teamColor(e.team).copy(alpha = alpha), 36.dp)
        }
        Column(Modifier.weight(1f)) {
            Text(e.describe(tx), textDecoration = strike, fontWeight = if (e.kind == EventKind.MAKE) FontWeight.SemiBold else FontWeight.Normal)
            val team = e.team?.let { s.info.team(it).name } ?: (e.teamRaw ?: tx.noTeam)
            val tags = buildList {
                add(team)
                if (le.manual) add(tx.byHand)
                if (le.corrected) add(tx.corrected)
                if (le.deleted) add(tx.deleted)
                if (le.confirmed) add(tx.confirmed)
                e.conf?.let { add(fmt(tx.confFormat, it)) }
            }
            Text(tags.joinToString(" · "), style = MaterialTheme.typography.labelSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        if (le.needsReview) AssistChip(onClick = { onConfirm(e.id) }, label = { Text(tx.okChip) })
    }
}

@Composable
fun BoxScoreTable(s: GameSession, box: BoxScore, modifier: Modifier = Modifier) {
    val tx = LocalStatsTexts.current
    val colors = LocalTeamColors.current
    LazyColumn(modifier.fillMaxSize().padding(horizontal = 8.dp)) {
        val sides: List<TeamSide?> = listOf(TeamSide.A, TeamSide.B, null)
        sides.forEach { side ->
            val players = box.playersOf(side)
            val total = box.teams[side]
            if (side == null && total == null) return@forEach
            item(key = "h$side") {
                Spacer(Modifier.height(8.dp))
                // jersey glyph in the team colour (outlined, so black or navy jerseys stay visible), name in the text colour
                Row(verticalAlignment = Alignment.CenterVertically) {
                    JerseyGlyph("", colors.of(side), 22.dp)
                    Spacer(Modifier.width(8.dp))
                    Text(side?.let { s.info.team(it).name } ?: tx.noTeamHeader, fontWeight = FontWeight.Bold)
                }
                BoxRow(tx.colNumber, tx.colPoints, "FT", "2P", "3P", header = true)
            }
            items(players, key = { "p$side${it.player}" }) { p ->
                BoxRow(p.player?.toString() ?: "?", "${p.line.points}", ma(p.line.ftm, p.line.fta),
                    ma(p.line.p2m, p.line.p2a), ma(p.line.p3m, p.line.p3a))
            }
            item(key = "t$side") {
                val t = total ?: ShootingLine()
                BoxRow(tx.teamTotal, "${t.points}", ma(t.ftm, t.fta), ma(t.p2m, t.p2a), ma(t.p3m, t.p3a), header = true)
                HorizontalDivider()
            }
        }
    }
}

private fun ma(m: Int, a: Int) = "$m/$a"

@Composable
private fun BoxRow(a: String, b: String, c: String, d: String, e: String, header: Boolean = false) {
    val w = if (header) FontWeight.Bold else FontWeight.Normal
    Row(Modifier.fillMaxWidth().padding(vertical = 3.dp)) {
        Text(a, Modifier.weight(1.2f), fontWeight = w)
        Text(b, Modifier.weight(1f), fontWeight = w)
        Text(c, Modifier.weight(1f), fontWeight = w)
        Text(d, Modifier.weight(1f), fontWeight = w)
        Text(e, Modifier.weight(1f), fontWeight = w)
    }
}

/** Readable text on a (team) colour: black on light colours, white on dark ones. */
fun contentColorOn(c: Color): Color = if (c.luminance() > 0.45f) Color(0xFF101B3B) else Color.White

/** Outline of a basketball tank top in a box of [size]: straps, neck and arm holes. */
fun jerseyPath(size: Size): Path {
    val w = size.width
    val h = size.height
    return Path().apply {
        moveTo(w * 0.20f, 0f)
        lineTo(w * 0.35f, 0f)
        quadraticTo(w * 0.50f, h * 0.30f, w * 0.65f, 0f)
        lineTo(w * 0.80f, 0f)
        quadraticTo(w * 0.80f, h * 0.24f, w, h * 0.30f)
        lineTo(w, h * 0.94f)
        quadraticTo(w, h, w * 0.94f, h)
        lineTo(w * 0.06f, h)
        quadraticTo(0f, h, 0f, h * 0.94f)
        lineTo(0f, h * 0.30f)
        quadraticTo(w * 0.20f, h * 0.24f, w * 0.20f, 0f)
        close()
    }
}

/**
 * A jersey with its number: filled in [color] ([filled]) or drawn as an outline. [label] is
 * the number, or "?" for an unknown player. Width = 0.9 x [height].
 */
@Composable
fun JerseyGlyph(
    label: String, color: Color, height: Dp, modifier: Modifier = Modifier, filled: Boolean = true,
    outline: Color = Color.White.copy(alpha = 0.55f), dashed: Boolean = false, textColor: Color? = null,
) {
    val fg = textColor ?: if (filled) contentColorOn(color) else color
    Box(modifier.size(height * 0.9f, height), contentAlignment = Alignment.Center) {
        Canvas(Modifier.matchParentSize()) {
            val p = jerseyPath(size)
            if (filled) drawPath(p, color, style = Fill)
            drawPath(p, if (filled) outline else color, style = Stroke(
                width = (if (filled) 1.2f else 2f) * density,
                pathEffect = if (dashed) PathEffect.dashPathEffect(floatArrayOf(6f * density, 4f * density)) else null,
            ))
        }
        val fs = (height.value * if (label.length > 2) 0.30f else 0.40f).sp
        Text(label, color = fg, fontSize = fs, fontWeight = FontWeight.Black, maxLines = 1,
            modifier = Modifier.padding(top = height * 0.16f))
    }
}

/**
 * Grid of jersey buttons (number big, optional name small) plus "?" (unknown player).
 * [cellHeight] in dp; 64 or more for the in-game panels.
 */
@Composable
fun PlayerGrid(
    numbers: List<Int>, selected: Int?, color: Color, onPick: (Int?) -> Unit, perRow: Int = 6,
    cellHeight: Int = 56, labels: Map<Int, String> = emptyMap(),
) {
    val all: List<Int?> = numbers + listOf(null)
    val tx = LocalStatsTexts.current
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        all.chunked(perRow).forEach { row ->
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth()) {
                row.forEach { n ->
                    val sel = n == selected
                    val name = n?.let { labels[it] }
                    Surface(
                        onClick = { onPick(n) },
                        shape = RoundedCornerShape(12.dp),
                        color = MaterialTheme.colorScheme.surfaceVariant,
                        border = if (sel) BorderStroke(3.dp, MaterialTheme.colorScheme.primary) else null,
                        modifier = Modifier.weight(1f).height(cellHeight.dp).semantics {
                            contentDescription = n?.let { "#$it" + (name?.let { nm -> " $nm" } ?: "") } ?: "#? ${tx.unknown}"
                        },
                    ) {
                        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
                            val glyphH = (cellHeight * if (name != null) 0.56f else 0.70f).dp
                            if (n == null) JerseyGlyph("?", MaterialTheme.colorScheme.onSurfaceVariant, glyphH, filled = false, dashed = true)
                            else JerseyGlyph("$n", color, glyphH)
                            if (name != null) Text(name, fontSize = 11.sp, color = MaterialTheme.colorScheme.onSurfaceVariant,
                                maxLines = 1, overflow = TextOverflow.Ellipsis, textAlign = TextAlign.Center,
                                modifier = Modifier.padding(horizontal = 2.dp))
                        }
                    }
                }
                repeat(perRow - row.size) { Spacer(Modifier.weight(1f)) }
            }
        }
    }
}

/**
 * The shot glyph: a circle with the points (1 / 2 / 3). Made: filled disc in the primary
 * colour (lime in the store app). Missed: ring in the secondary colour (pink), crossed out.
 */
@Composable
fun ShotGlyph(shot: ShotType, kind: EventKind, size: Dp, modifier: Modifier = Modifier) {
    val made = kind == EventKind.MAKE
    val cs = MaterialTheme.colorScheme
    Box(modifier.size(size), contentAlignment = Alignment.Center) {
        Canvas(Modifier.matchParentSize()) {
            val r = this.size.minDimension / 2f
            val sw = r * 0.14f
            if (made) drawCircle(cs.primary, r)
            else {
                drawCircle(cs.secondary, r - sw / 2, style = Stroke(sw))
                drawLine(cs.secondary, Offset(center.x - r * 0.62f, center.y + r * 0.62f), Offset(center.x + r * 0.62f, center.y - r * 0.62f),
                    strokeWidth = sw, cap = StrokeCap.Round)
            }
        }
        Text("${shot.points}", color = if (made) cs.onPrimary else cs.onSurface, fontSize = (size.value * 0.5f).sp,
            fontWeight = FontWeight.Black)
    }
}

/** A tile of the correction sheet; the primary colour frames the selected one. */
@Composable
private fun ChoiceTile(
    selected: Boolean, description: String, onClick: () -> Unit, modifier: Modifier = Modifier,
    height: Dp = 64.dp, content: @Composable () -> Unit,
) {
    Surface(
        onClick = onClick, shape = RoundedCornerShape(12.dp), color = MaterialTheme.colorScheme.surfaceVariant,
        border = if (selected) BorderStroke(3.dp, MaterialTheme.colorScheme.primary) else null,
        modifier = modifier.height(height).semantics { contentDescription = description; this.selected = selected },
    ) {
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) { content() }
    }
}

/** Moves an event without video time one place in the order of the game (texts ready to show). */
class EventOrder(
    val title: String, val earlier: String, val later: String,
    val canEarlier: Boolean, val canLater: Boolean, val onMove: (Int) -> Unit,
)

/** Bottom sheet to correct one event: team, type, made/missed, player, time, delete, confirm. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun EditSheet(
    s: GameSession, le: LiveEvent,
    onDismiss: () -> Unit, onSave: (GameEvent) -> Unit, onDelete: () -> Unit, onConfirm: () -> Unit,
    playerLabels: (TeamSide) -> Map<Int, String> = { emptyMap() },
    order: EventOrder? = null,
) {
    val tx = LocalStatsTexts.current
    var draft by remember(le.event.id) { mutableStateOf(le.event) }
    // moved in the order while the sheet is open: take the new place, keep the other changes
    LaunchedEffect(le.event) { draft = draft.copy(timeS = le.event.timeS, frame = le.event.frame, extra = le.event.extra) }
    val state = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = state) {
        Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp).padding(bottom = 24.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text(fmt(tx.eventAtFormat, le.event.timeLabel()) + if (le.deleted) tx.deletedSuffix else "",
                style = MaterialTheme.typography.titleMedium)
            val o = le.original
            Text("${tx.asLogged}: ${o.describe(tx)} #${o.player ?: "?"} ${o.team?.let { s.info.team(it).name } ?: o.teamRaw ?: tx.noTeam}" +
                (o.conf?.let { " · " + fmt(tx.confFormat, it) } ?: "") + " · ${o.source}" +
                if (le.corrections.isNotEmpty()) " · " + fmt(tx.correctionsFormat, le.corrections.size) else "",
                style = MaterialTheme.typography.bodySmall)

            Text(tx.team, style = MaterialTheme.typography.labelLarge)
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth()) {
                (TeamSide.entries + listOf(null)).forEach { side ->
                    val name = side?.let { s.info.team(it).name } ?: tx.unknown
                    ChoiceTile(draft.team == side, name, onClick = { draft = draft.copy(team = side) },
                        modifier = Modifier.weight(if (side == null) 0.6f else 1f), height = 76.dp) {
                        if (side == null) JerseyGlyph("?", MaterialTheme.colorScheme.onSurfaceVariant, 44.dp, filled = false, dashed = true)
                        else {
                            JerseyGlyph(side.json, teamColor(side), 44.dp)
                            Text(name, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1,
                                overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(horizontal = 4.dp))
                        }
                    }
                }
            }
            Text(tx.type, style = MaterialTheme.typography.labelLarge)
            listOf(EventKind.MAKE, EventKind.MISS).forEach { k ->
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth()) {
                    ShotType.entries.forEach { st ->
                        ChoiceTile(draft.shot == st && draft.kind == k, "${st.json} ${k.label(tx)}",
                            onClick = { draft = draft.copy(shot = st, kind = k) }, modifier = Modifier.weight(1f), height = 60.dp) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                ShotGlyph(st, k, 38.dp)
                                Spacer(Modifier.width(6.dp))
                                Text(st.json, fontWeight = FontWeight.Bold)
                            }
                        }
                    }
                }
            }
            Text(tx.player, style = MaterialTheme.typography.labelLarge)
            val roster = draft.team?.let { s.info.team(it).numbers } ?: (s.info.teamA.numbers + s.info.teamB.numbers).distinct().sorted()
            val nums = (roster + listOfNotNull(draft.player)).distinct().sorted()
            PlayerGrid(nums, draft.player, teamColor(draft.team), onPick = { draft = draft.copy(player = it) },
                labels = draft.team?.let(playerLabels) ?: emptyMap())
            // not filmed: there are no seconds to correct, only the place in the order
            if (order != null) {
                Text(order.title, style = MaterialTheme.typography.labelLarge)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = { order.onMove(-1) }, enabled = order.canEarlier, modifier = Modifier.height(52.dp).testTag("order_earlier")) { Text(order.earlier) }
                    OutlinedButton(onClick = { order.onMove(1) }, enabled = order.canLater, modifier = Modifier.height(52.dp).testTag("order_later")) { Text(order.later) }
                }
            } else Text(tx.time, style = MaterialTheme.typography.labelLarge)
            if (order == null) Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                listOf(-5.0, -1.0).forEach { d ->
                    OutlinedButton(onClick = { draft = draft.copy(timeS = (draft.timeS + d).coerceAtLeast(0.0)) }) { Text("${d.toInt()} ${tx.seconds}") }
                }
                Text(formatClock(draft.timeS), fontWeight = FontWeight.Bold)
                listOf(1.0, 5.0).forEach { d ->
                    OutlinedButton(onClick = { draft = draft.copy(timeS = draft.timeS + d) }) { Text("+${d.toInt()} ${tx.seconds}") }
                }
            }
            HorizontalDivider()
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (!le.deleted) OutlinedButton(onClick = onDelete, modifier = Modifier.height(52.dp),
                    colors = ButtonDefaults.outlinedButtonColors(contentColor = MaterialTheme.colorScheme.error)) {
                    Icon(Icons.Default.Delete, null); Spacer(Modifier.width(6.dp)); Text(tx.delete)
                }
                if (le.needsReview) OutlinedButton(onClick = onConfirm, modifier = Modifier.height(52.dp)) {
                    Icon(Icons.Default.Done, null); Spacer(Modifier.width(6.dp)); Text(tx.confirm)
                }
                Spacer(Modifier.weight(1f))
                Button(onClick = { onSave(draft) }, enabled = !le.deleted && draft != le.event, modifier = Modifier.height(52.dp)) {
                    Icon(Icons.Default.Check, null); Spacer(Modifier.width(6.dp)); Text(tx.save)
                }
            }
            if (le.deleted) Text(tx.deletedHint, style = MaterialTheme.typography.bodySmall)
        }
    }
}
