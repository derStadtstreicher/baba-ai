package org.babaai.livestats.app.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.gestures.snapping.rememberSnapFlingBehavior
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.babaai.livestats.app.R
import org.babaai.livestats.app.game.Roster

/**
 * Jersey numbers 0..99 in rows of [cols], [rows] rows in view; scrolling snaps to the next or
 * previous row. Used by the roster picker and by the quick add when a number is not on the roster.
 */
@Composable
fun NumberPager(
    color: Color, onClick: (Int) -> Unit, modifier: Modifier = Modifier,
    selected: (Int) -> Boolean = { false }, enabled: (Int) -> Boolean = { true },
    cols: Int = 5, rows: Int = 3, cellHeight: Dp = 52.dp,
) {
    val gap = 6.dp
    val state = rememberLazyListState()
    LazyColumn(
        modifier.fillMaxWidth().height(cellHeight * rows + gap * (rows - 1)).testTag("number_pager"),
        state = state, flingBehavior = rememberSnapFlingBehavior(state), verticalArrangement = Arrangement.spacedBy(gap),
    ) {
        items(Roster.NUMBERS.chunked(cols), key = { it.first() }) { row ->
            Row(horizontalArrangement = Arrangement.spacedBy(gap)) {
                row.forEach { n ->
                    val sel = selected(n)
                    NumberChip(n, sel, enabled = sel || enabled(n), color = color, onClick = { onClick(n) },
                        modifier = Modifier.weight(1f), height = cellHeight)
                }
                repeat(cols - row.size) { Spacer(Modifier.weight(1f)) }
            }
        }
    }
}

@Composable
private fun NumberChip(n: Int, selected: Boolean, enabled: Boolean, color: Color, onClick: () -> Unit, modifier: Modifier, height: Dp) {
    val stateText = stringResource(if (selected) R.string.state_selected else R.string.state_not_selected)
    Surface(
        onClick = onClick, enabled = enabled, shape = RoundedCornerShape(12.dp),
        color = if (selected) color else MaterialTheme.colorScheme.surfaceContainerHighest.copy(alpha = if (enabled) 1f else 0.35f),
        border = if (selected) BorderStroke(2.dp, Baba.Yellow) else null,
        modifier = modifier.height(height).semantics { stateDescription = stateText; this.selected = selected },
    ) {
        Box(contentAlignment = Alignment.Center) {
            Text("$n", fontSize = 19.sp, fontWeight = FontWeight.Bold, textAlign = TextAlign.Center,
                color = when {
                    selected -> onColor(color)
                    enabled -> MaterialTheme.colorScheme.onSurface
                    else -> MaterialTheme.colorScheme.onSurface.copy(alpha = 0.3f)
                })
        }
    }
}
