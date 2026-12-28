package org.babaai.livestats.app.ui

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.graphics.Color
import androidx.core.content.FileProvider
import org.babaai.livestats.app.R
import org.babaai.livestats.ui.common.LocalStatsTexts
import org.babaai.livestats.ui.common.LocalTeamColors
import org.babaai.livestats.ui.common.TeamColors
import java.io.File

class MainActivity : ComponentActivity() {
    private val vm: AppViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // the app is always dark (logo colours): light status and navigation bar icons
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
        )
        setContent { AppContent(vm, onShare = { share(vm.exportFiles()) }) }
    }

    private fun share(files: List<File>) {
        if (files.isEmpty()) return
        val uris = ArrayList(files.map { FileProvider.getUriForFile(this, "$packageName.files", it) })
        val send = Intent(Intent.ACTION_SEND_MULTIPLE).apply {
            type = "application/octet-stream"
            putParcelableArrayListExtra(Intent.EXTRA_STREAM, uris)
            putExtra(Intent.EXTRA_SUBJECT, files.first().nameWithoutExtension.substringBefore("_events"))
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        startActivity(Intent.createChooser(send, getString(R.string.export_title)))
    }
}

/** The whole UI: theme, shared texts and colours, and the current screen (also rendered by the screenshot tests). */
@Composable
fun AppContent(vm: AppViewModel, onShare: () -> Unit) {
    AppTheme {
        val g = vm.game
        val colors = if (g != null) TeamColors(Color(g.setup.home.color), Color(g.setup.away.color)) else TeamColors()
        CompositionLocalProvider(LocalStatsTexts provides statsTexts(), LocalTeamColors provides colors) {
            BackHandler(enabled = vm.screen != Screen.HOME) { vm.back() }
            when (vm.screen) {
                Screen.HOME -> HomeScreen(vm)
                Screen.SETUP -> SetupScreen(vm)
                Screen.IMPORT -> ImportScreen(vm)
                Screen.GAME -> GameScreen(vm, onShare = onShare)
                Screen.FILM -> FilmScreen(vm)
            }
        }
    }
}
