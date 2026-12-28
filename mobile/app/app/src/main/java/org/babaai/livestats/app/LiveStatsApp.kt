package org.babaai.livestats.app

import android.app.Application
import org.babaai.livestats.app.game.GameRepo
import org.babaai.livestats.app.video.FilmingController
import java.io.File

/** Process-wide objects: the game files and the camera controller (shared by the UI and the service). */
class LiveStatsApp : Application() {
    val repo: GameRepo by lazy { GameRepo(File(filesDir, "games")) }
    val filming: FilmingController by lazy { FilmingController(this) { id, record -> repo.saveSession(id, record) } }
}
