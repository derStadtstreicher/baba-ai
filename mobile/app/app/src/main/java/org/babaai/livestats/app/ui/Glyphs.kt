package org.babaai.livestats.app.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.babaai.livestats.model.EventKind
import org.babaai.livestats.model.ShotType
import org.babaai.livestats.ui.common.JerseyGlyph
import org.babaai.livestats.ui.common.ShotGlyph
import org.babaai.livestats.ui.common.contentColorOn

/** Readable text on a team colour. */
fun onColor(c: Color): Color = contentColorOn(c)

/**
 * An icon action with a short label underneath: at least 48 dp to touch (64 dp with
 * [big]). The label is also the content description.
 */
@Composable
fun GlyphButton(
    icon: ImageVector, label: String, onClick: () -> Unit, modifier: Modifier = Modifier,
    enabled: Boolean = true, container: Color = MaterialTheme.colorScheme.surfaceVariant,
    content: Color = MaterialTheme.colorScheme.onSurface, big: Boolean = false, showLabel: Boolean = true,
) {
    val alpha = if (enabled) 1f else 0.38f
    Surface(
        onClick = onClick, enabled = enabled, shape = RoundedCornerShape(16.dp),
        color = container.copy(alpha = container.alpha * if (enabled) 1f else 0.5f),
        modifier = modifier.defaultMinSize(minWidth = if (big) 72.dp else 56.dp, minHeight = if (big) 64.dp else 48.dp)
            .semantics { contentDescription = label; role = Role.Button },
    ) {
        Column(Modifier.padding(horizontal = 6.dp, vertical = if (showLabel) 6.dp else 10.dp),
            horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
            Icon(icon, null, tint = content.copy(alpha = alpha), modifier = Modifier.size(if (big) 30.dp else 24.dp))
            if (showLabel) Text(label, color = content.copy(alpha = alpha), fontSize = 11.sp, maxLines = 1,
                overflow = TextOverflow.Ellipsis, textAlign = TextAlign.Center, fontWeight = FontWeight.Medium)
        }
    }
}

/** A big tile for one shot type, made or missed (quick add); an empty [label] leaves only the glyph. */
@Composable
fun ShotTile(
    shot: ShotType, kind: EventKind, label: String, description: String, onClick: () -> Unit,
    modifier: Modifier = Modifier, height: Dp = 64.dp,
) {
    val made = kind == EventKind.MAKE
    Surface(
        onClick = onClick, shape = RoundedCornerShape(16.dp),
        color = if (made) Baba.NavyHighest else Baba.NavyHigh,
        border = BorderStroke(1.5.dp, if (made) Baba.Yellow.copy(alpha = 0.7f) else Baba.Pink.copy(alpha = 0.6f)),
        modifier = modifier.height(height).semantics { contentDescription = description; role = Role.Button },
    ) {
        Row(Modifier.padding(horizontal = 6.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.Center) {
            ShotGlyph(shot, kind, height * 0.62f)
            if (label.isNotEmpty()) {
                Spacer(Modifier.width(6.dp))
                Text(label, color = Baba.White, fontSize = 15.sp, fontWeight = FontWeight.Bold, maxLines = 1)
            }
        }
    }
}

/** A big team tile in the jersey colour: jersey glyph and name (quick add, step 1). */
@Composable
fun TeamTile(name: String, color: Color, onClick: () -> Unit, modifier: Modifier = Modifier, height: Dp = 64.dp) {
    val fg = onColor(color)
    Surface(
        onClick = onClick, shape = RoundedCornerShape(16.dp), color = color,
        border = BorderStroke(1.dp, Color.White.copy(alpha = 0.45f)),
        modifier = modifier.height(height).semantics { contentDescription = "+ $name"; role = Role.Button },
    ) {
        Row(Modifier.padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(height * 0.7f).background(fg.copy(alpha = 0.16f), CircleShape), contentAlignment = Alignment.Center) {
                Text("+", color = fg, fontSize = 26.sp, fontWeight = FontWeight.Black)
            }
            Spacer(Modifier.width(10.dp))
            Text(name, color = fg, fontSize = 19.sp, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f))
            JerseyGlyph("", fg.copy(alpha = 0.25f), height * 0.6f, outline = fg.copy(alpha = 0.5f))
        }
    }
}

/** Header of a setup section: icon in a lime disc and a title. */
@Composable
fun SectionTitle(icon: ImageVector, title: String, modifier: Modifier = Modifier, trailing: @Composable () -> Unit = {}) {
    Row(modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(32.dp).background(Baba.Yellow, CircleShape), contentAlignment = Alignment.Center) {
            Icon(icon, null, tint = Baba.Black, modifier = Modifier.size(20.dp))
        }
        Spacer(Modifier.width(10.dp))
        Text(title, style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
        trailing()
    }
}
