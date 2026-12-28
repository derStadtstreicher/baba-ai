package org.babaai.livestats.app.ui

import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextDecoration
import org.babaai.livestats.app.R

/**
 * Opens the privacy policy in the browser. Google Play requires the link in the app;
 * the browser loads the page, so the app itself still needs no INTERNET permission.
 */
@Composable
fun PrivacyLink(modifier: Modifier = Modifier) {
    val ctx = LocalContext.current
    val url = stringResource(R.string.privacy_url)
    val noBrowser = stringResource(R.string.privacy_no_browser, url)
    TextButton(
        onClick = {
            try {
                ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
            } catch (e: ActivityNotFoundException) {
                Toast.makeText(ctx, noBrowser, Toast.LENGTH_LONG).show()
            }
        },
        modifier = modifier.fillMaxWidth().testTag("privacy_link"),
    ) { Text(stringResource(R.string.privacy_policy), textDecoration = TextDecoration.Underline) }
}
