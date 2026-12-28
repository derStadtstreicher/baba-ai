package org.babaai.livestats.app.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsHoveredAsState
import androidx.compose.foundation.hoverable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.material3.ripple
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay

/** Behind the glyphs on the picture: dark enough for a bright hall, the picture still shows through. */
internal val RAIL = Baba.Navy.copy(alpha = 0.78f)

/** The name of the button that was just used, held or pointed at; shown at the bottom centre of the live screen. */
class ButtonHint {
    var text by mutableStateOf<String?>(null)
        private set
    var count by mutableIntStateOf(0)
        private set
    fun show(s: String) { text = s; count++ }
    fun clear() { text = null }
}

val LocalButtonHint = staticCompositionLocalOf { ButtonHint() }

/** Shows the [hint] for a moment. */
@Composable
fun BoxScope.ButtonHintLine(hint: ButtonHint) {
    LaunchedEffect(hint.count) { delay(1800); hint.clear() }
    hint.text?.let {
        Text(it, color = Baba.Yellow, fontSize = 15.sp, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis,
            modifier = Modifier.align(Alignment.BottomCenter).padding(bottom = 10.dp)
                .background(Baba.Navy, RoundedCornerShape(16.dp)).padding(horizontal = 16.dp, vertical = 6.dp).testTag("button_hint"))
    }
}

/**
 * A button of the live screen: only a glyph, no text. A tap does it and names it; holding it
 * (or pointing at it with a mouse) only names it. [label] is also read out by TalkBack.
 * [selected]: one of several to choose from (null: a plain button).
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun RailButton(
    label: String, onClick: () -> Unit, modifier: Modifier = Modifier, size: Dp = 48.dp, shape: Shape = CircleShape,
    container: Color = RAIL, border: BorderStroke? = null, enabled: Boolean = true, selected: Boolean? = null,
    content: @Composable BoxScope.() -> Unit,
) {
    val hint = LocalButtonHint.current
    val source = remember { MutableInteractionSource() }
    val hovered by source.collectIsHoveredAsState()
    LaunchedEffect(hovered) { if (hovered) hint.show(label) }
    Box(
        modifier.size(size).clip(shape).background(container).then(if (border != null) Modifier.border(border, shape) else Modifier)
            .hoverable(source)
            .combinedClickable(interactionSource = source, indication = ripple(), enabled = enabled, onLongClick = { hint.show(label) }) {
                hint.show(label)
                onClick()
            }
            .semantics {
                contentDescription = label
                role = if (selected == null) Role.Button else Role.RadioButton
                if (selected != null) this.selected = selected
            }
            .alpha(if (enabled) 1f else 0.38f),
        contentAlignment = Alignment.Center, content = content,
    )
}

@Composable
fun RailIcon(
    icon: ImageVector, label: String, onClick: () -> Unit, modifier: Modifier = Modifier, size: Dp = 48.dp,
    container: Color = RAIL, tint: Color = Baba.White, enabled: Boolean = true, selected: Boolean? = null,
) = RailButton(label, onClick, modifier, size, container = container, enabled = enabled, selected = selected) {
    Icon(icon, null, tint = tint, modifier = Modifier.size(25.dp))
}
