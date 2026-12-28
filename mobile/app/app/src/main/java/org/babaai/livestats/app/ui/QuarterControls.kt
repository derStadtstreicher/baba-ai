package org.babaai.livestats.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Undo
import androidx.compose.material.icons.filled.AddCircleOutline
import androidx.compose.material.icons.filled.BarChart
import androidx.compose.material.icons.filled.Flag
import androidx.compose.material.icons.filled.MoreTime
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.RemoveCircleOutline
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material.icons.filled.SkipPrevious
import androidx.compose.material.icons.filled.SportsScore
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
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
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.babaai.livestats.app.R
import org.babaai.livestats.app.game.ClockStage
import org.babaai.livestats.app.game.GameClock

/** "Viertel 3" / "Verlängerung 1". */
@Composable
fun periodName(c: GameClock): String =
    if (c.isOvertime) stringResource(R.string.overtime_n, c.period - c.regularPeriods) else stringResource(R.string.quarter_n, c.period)

/** What the quarter controls do (the view model's clock functions). */
class QuarterActions(
    val start: () -> Unit, val pause: () -> Unit, val finish: () -> Unit,
    val nextQuarter: () -> Unit, val overtime: () -> Unit, val endGame: () -> Unit,
    val reopen: () -> Unit, val previous: () -> Unit, val adjust: (Long) -> Unit, val boxScore: () -> Unit,
)

/**
 * The game's course in the bar of the live screen: the countdown (a tap opens the corrections)
 * and next to it "start quarter", then "pause" / "resume" and "finish quarter", as glyphs.
 */
@Composable
fun QuarterControls(c: GameClock, now: Long, act: QuarterActions) {
    when (c.stage) {
        ClockStage.READY -> RailIcon(Icons.Default.PlayArrow,
            if (c.isOvertime) stringResource(R.string.overtime_start) else stringResource(R.string.quarter_start, c.period),
            act.start, Modifier.testTag("quarter_start"), container = Baba.Yellow, tint = Baba.Black)
        ClockStage.PLAYING -> {
            if (c.running) RailIcon(Icons.Default.Pause, stringResource(R.string.clock_pause), act.pause, Modifier.testTag("quarter_pause"), container = Color.Transparent)
            else RailIcon(Icons.Default.PlayArrow, stringResource(R.string.clock_resume), act.start, Modifier.testTag("quarter_resume"),
                container = Baba.Yellow, tint = Baba.Black, enabled = !c.isExpiredAt(now))
            RailIcon(Icons.Default.Flag, stringResource(if (c.isOvertime) R.string.overtime_finish else R.string.quarter_finish),
                act.finish, Modifier.testTag("quarter_finish"), container = Color.Transparent)
        }
        else -> Unit
    }
}

/** After a quarter was finished (also at 0:00): next quarter, overtime or end of the game. */
@Composable
fun QuarterChoice(c: GameClock, tied: Boolean, canLeave: Boolean, act: QuarterActions, modifier: Modifier = Modifier) {
    val over = c.stage == ClockStage.GAME_OVER
    Column(
        modifier.widthIn(max = 300.dp).fillMaxWidth()
            .background(Baba.Navy.copy(alpha = 0.94f), RoundedCornerShape(16.dp)).padding(horizontal = 10.dp, vertical = 8.dp),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Text(if (over) stringResource(R.string.game_over) else stringResource(R.string.period_finished, periodName(c)),
            color = Baba.White, fontSize = 15.sp, fontWeight = FontWeight.Bold)
        val wide = Modifier.fillMaxWidth()
        if (over) FlowButton(Icons.Default.BarChart, stringResource(R.string.to_box_score), "to_box_score", Baba.Yellow, wide,
            enabled = canLeave, onClick = act.boxScore)
        else {
            // the likely next step is highlighted: next quarter, then overtime on a tie, else the end
            val next = c.canStartNextQuarter
            FlowButton(Icons.Default.SkipNext, stringResource(R.string.next_quarter_start), "next_quarter",
                if (next) Baba.Yellow else Baba.NavyHighest, wide, enabled = next, onClick = act.nextQuarter)
            FlowButton(Icons.Default.MoreTime, stringResource(R.string.overtime_start), "overtime_start",
                if (!next && tied) Baba.Yellow else Baba.NavyHighest, wide, onClick = act.overtime)
            FlowButton(Icons.Default.SportsScore, stringResource(R.string.end_game), "end_game",
                if (!next && !tied) Baba.Yellow else Baba.NavyHighest, wide, onClick = act.endGame)
        }
        TextButton(onClick = act.reopen, modifier = Modifier.height(48.dp).testTag("quarter_reopen")) {
            Icon(Icons.AutoMirrored.Filled.Undo, null, tint = Baba.Muted, modifier = Modifier.size(18.dp))
            Text(" " + stringResource(if (over) R.string.game_continue else R.string.quarter_reopen), color = Baba.Muted, fontSize = 13.sp)
        }
    }
}

/** The small countdown; a tap opens the corrections. */
@Composable
fun CornerTimer(c: GameClock, now: Long, act: QuarterActions) {
    var menu by remember { mutableStateOf(false) }
    val fg = if (c.running) Baba.Yellow else Baba.White
    Box {
        Row(
            Modifier.heightIn(min = 48.dp).clip(RoundedCornerShape(14.dp))
                .clickable(onClickLabel = stringResource(R.string.clock_menu)) { menu = true }
                .padding(horizontal = 6.dp).testTag("corner_timer"),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(c.periodLabel(), color = Baba.Muted, fontSize = 13.sp, fontWeight = FontWeight.Bold)
            Spacer(Modifier.width(5.dp))
            Text(GameClock.format(c.remainingAt(now)), color = fg, fontSize = 24.sp, fontFamily = BabaFonts.Headline,
                fontWeight = FontWeight.Black, maxLines = 1)
        }
        DropdownMenu(menu, { menu = false }) {
            if (c.stage == ClockStage.READY || c.stage == ClockStage.PLAYING) listOf(-10_000L, -1_000L, 1_000L, 10_000L).forEach { d ->
                DropdownMenuItem(text = { Text(stringResource(R.string.clock_adjust, (if (d > 0) "+" else "") + d / 1000)) },
                    onClick = { act.adjust(d) },
                    leadingIcon = { Icon(if (d > 0) Icons.Default.AddCircleOutline else Icons.Default.RemoveCircleOutline, null) })
            }
            if (c.stage == ClockStage.FINISHED || c.stage == ClockStage.GAME_OVER) DropdownMenuItem(
                text = { Text(stringResource(if (c.stage == ClockStage.GAME_OVER) R.string.game_continue else R.string.quarter_reopen)) },
                onClick = { menu = false; act.reopen() }, leadingIcon = { Icon(Icons.AutoMirrored.Filled.Undo, null) })
            else DropdownMenuItem(text = { Text(stringResource(R.string.clock_previous_period)) }, enabled = c.period > 1,
                onClick = { menu = false; act.previous() }, leadingIcon = { Icon(Icons.Default.SkipPrevious, null) })
        }
    }
}

@Composable
private fun FlowButton(
    icon: ImageVector, label: String, tag: String, container: Color = Baba.NavyHighest,
    modifier: Modifier = Modifier, enabled: Boolean = true, onClick: () -> Unit,
) {
    val content = if (container == Baba.Yellow) Baba.Black else Baba.White
    Button(onClick = onClick, enabled = enabled, shape = RoundedCornerShape(14.dp),
        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
        colors = ButtonDefaults.buttonColors(containerColor = container, contentColor = content,
            disabledContainerColor = Baba.NavyHigh, disabledContentColor = Baba.Muted.copy(alpha = 0.6f)),
        modifier = modifier.defaultMinSize(minHeight = 48.dp).testTag(tag)) {
        Icon(icon, null, modifier = Modifier.size(22.dp))
        Spacer(Modifier.width(6.dp))
        Text(label, fontSize = 15.sp, lineHeight = 20.sp,
            fontWeight = FontWeight.Bold, textAlign = TextAlign.Center)
    }
}
