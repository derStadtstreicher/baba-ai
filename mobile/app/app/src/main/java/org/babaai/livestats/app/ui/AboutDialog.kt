package org.babaai.livestats.app.ui

import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.sp
import org.babaai.livestats.app.BuildConfig
import org.babaai.livestats.app.R

/** The launcher icon. Its drawing fills only the safe circle of the adaptive icon, so the empty margin is cut off. */
@Composable
fun AppIcon(size: Dp, modifier: Modifier = Modifier) {
    Box(modifier.size(size).clip(RoundedCornerShape(size * 0.22f)).background(Baba.Navy), contentAlignment = Alignment.Center) {
        Image(painterResource(R.drawable.ic_launcher_foreground), null, Modifier.requiredSize(size * 1.65f))
    }
}

/** Opened with the app icon on the home screen: app icon and club logo side by side, club, responsible organization, version, privacy policy, source code, font licences. */
@Composable
fun AboutDialog(onClose: () -> Unit) {
    var licences by remember { mutableStateOf(false) }
    if (licences) FontLicences(onClose = { licences = false })
    AlertDialog(
        onDismissRequest = onClose,
        icon = {
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.testTag("about_logos")) {
                AppIcon(72.dp)
                Spacer(Modifier.width(16.dp))
                Image(painterResource(R.drawable.freibeuter_logo), null, Modifier.size(72.dp))
            }
        },
        title = { Text(stringResource(R.string.app_name)) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(stringResource(R.string.about_by_club), color = Baba.Orange, fontFamily = BabaFonts.Name,
                    fontWeight = FontWeight.ExtraBold, fontSize = 15.sp, lineHeight = 19.sp,
                    textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth().testTag("about_club"))
                AboutLine(stringResource(R.string.about_responsible), stringResource(R.string.about_organization))
                AboutLine(stringResource(R.string.about_version), "${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})")
                PrivacyLink()
                SourceCode()
                Column {
                    Text(stringResource(R.string.about_fonts), style = MaterialTheme.typography.labelMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    TextButton(onClick = { licences = true }, contentPadding = PaddingValues(0.dp),
                        modifier = Modifier.testTag("font_licences")) { Text(stringResource(R.string.about_fonts_value)) }
                }
            }
        },
        confirmButton = { TextButton(onClick = onClose) { Text(stringResource(R.string.about_close)) } },
        modifier = Modifier.testTag("about_dialog"),
    )
}

@Composable
private fun AboutLine(label: String, value: String) {
    Column {
        Text(label, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(value, style = MaterialTheme.typography.bodyLarge, color = MaterialTheme.colorScheme.onSurface)
    }
}

/** Where the source code is published (AGPL-3.0 requires the offer to users of the app). */
@Composable
private fun SourceCode() {
    val ctx = LocalContext.current
    val url = stringResource(R.string.about_source_url)
    val noBrowser = stringResource(R.string.privacy_no_browser, url)
    Column {
        Text(stringResource(R.string.about_source), style = MaterialTheme.typography.labelMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
        TextButton(
            onClick = {
                try {
                    ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                } catch (e: ActivityNotFoundException) {
                    Toast.makeText(ctx, noBrowser, Toast.LENGTH_LONG).show()
                }
            },
            contentPadding = PaddingValues(0.dp), modifier = Modifier.testTag("source_link"),
        ) { Text(url.removePrefix("https://"), textDecoration = TextDecoration.Underline) }
    }
}

/** The licence texts of the fonts, from assets/licenses. */
@Composable
private fun FontLicences(onClose: () -> Unit) {
    val ctx = LocalContext.current
    val text = remember {
        listOf("archivo-OFL.txt", "ibm-plex-sans-OFL.txt").joinToString("\n\n――――――――\n\n") { f ->
            ctx.assets.open("licenses/$f").bufferedReader().use { it.readText().trim() }
        }
    }
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text(stringResource(R.string.about_fonts)) },
        text = { Text(text, style = MaterialTheme.typography.bodySmall, modifier = Modifier.verticalScroll(rememberScrollState())) },
        confirmButton = { TextButton(onClick = onClose) { Text(stringResource(R.string.about_close)) } },
        modifier = Modifier.testTag("font_licences_dialog"),
    )
}
