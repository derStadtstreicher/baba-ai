package org.babaai.livestats.app.ui

import android.app.Application
import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import androidx.annotation.StringRes
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.edit
import androidx.lifecycle.AndroidViewModel
import org.babaai.livestats.app.LiveStatsApp
import org.babaai.livestats.app.R
import org.babaai.livestats.app.detect.LiveDetector
import org.babaai.livestats.app.game.ExportBundle
import org.babaai.livestats.app.game.GameSetup
import org.babaai.livestats.app.game.LiveGame
import org.babaai.livestats.app.game.Player
import org.babaai.livestats.app.game.Roster
import org.babaai.livestats.app.game.RosterLibrary
import org.babaai.livestats.app.game.SavedRoster
import org.babaai.livestats.app.game.TeamSetup
import org.babaai.livestats.app.video.FilmTarget
import org.babaai.livestats.app.video.FilmingService
import org.babaai.livestats.app.video.FrameAnalysis
import org.babaai.livestats.app.video.SessionRecord
import org.babaai.livestats.app.video.VideoPosition
import org.babaai.livestats.app.video.VideoState
import org.babaai.livestats.data.GameFactory
import org.babaai.livestats.model.EventKind
import org.babaai.livestats.model.GameEvent
import org.babaai.livestats.model.ShotType
import org.babaai.livestats.model.TeamMap
import org.babaai.livestats.model.TeamSide
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

enum class Screen { HOME, SETUP, GAME, FILM, IMPORT }

/** A message for the snackbar: a string resource and its arguments. */
data class UiMessage(@param:StringRes val res: Int, val args: List<Any> = emptyList())

/** A file picked with the system file picker. */
data class PickedFile(val uri: Uri, val name: String, val text: String)

class AppViewModel(app: Application) : AndroidViewModel(app) {
    private val liveApp = app as LiveStatsApp
    val repo = liveApp.repo
    val filming = liveApp.filming

    var screen by mutableStateOf(Screen.HOME)
        private set
    var games by mutableStateOf(repo.list())
        private set
    var game by mutableStateOf<LiveGame?>(null)
        private set
    /** bumped on every change of the game so Compose recomputes derived values */
    var version by mutableIntStateOf(0)
        private set
    var message by mutableStateOf<UiMessage?>(null)
    /** the setup being edited (new game or existing one) */
    var draft by mutableStateOf<GameSetup?>(null)
    /** the setup screen edits the game that is open (true) or creates a new one */
    var draftForOpenGame by mutableStateOf(false)
        private set
    /** quick-add panel on the left (true) or on the right */
    var leftHanded by mutableStateOf(false)
    /** no camera permission (by choice or denied): the event log by hand, without objects and picture */
    var statsOnly by mutableStateOf(false)
    private val prefs = app.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
    /**
     * What the live screen shows when nothing is recorded: [LiveStage.LIVE] or [LiveStage.PICTURE]
     * (remembered). A recording never starts by itself, so it is not remembered.
     */
    var stage by mutableStateOf(if (prefs.getString(PREF_STAGE, null) == LiveStage.LIVE.name) LiveStage.LIVE else LiveStage.PICTURE)
        private set
    /** framing help over the camera picture: off unless switched on (remembered) */
    var showGuide by mutableStateOf(prefs.getBoolean(PREF_GUIDE, false))
        private set

    fun toggleGuide() {
        showGuide = !showGuide
        prefs.edit { putBoolean(PREF_GUIDE, showGuide) }
    }
    /** the last seconds are being looked at again; events entered meanwhile belong to that scene */
    var replay by mutableStateOf<Replay?>(null)
        private set

    init {
        // the model is loaded on the first analysed frame, on the detector's own thread
        if (FrameAnalysis.analyzer == null) FrameAnalysis.analyzer = LiveDetector(getApplication())
        // a recording still running in this process (the activity was closed): reopen it
        filming.state.value.gameId?.takeIf { filming.state.value.recording }?.let { id ->
            runCatching { repo.load(id) }.onSuccess { game = it; screen = Screen.FILM; stage = LiveStage.PICTURE }
        }
    }

    fun go(s: Screen) {
        if (s == Screen.HOME) {
            game?.let { repo.save(it) }
            if (!filming.state.value.recording) game = null
            games = repo.list()
        }
        screen = s
    }

    /** Opens the live screen in the stage used last (picture at most); it never records by itself. */
    fun goLive() {
        statsOnly = false
        go(Screen.FILM)
    }

    /** Live without or with the picture. Without it nothing of the picture is kept, also not the last seconds. */
    fun showStage(s: LiveStage) {
        stage = if (s == LiveStage.LIVE) LiveStage.LIVE else LiveStage.PICTURE
        prefs.edit { putString(PREF_STAGE, stage.name) }
        if (stage == LiveStage.LIVE) replay = null
        filming.setBuffering(stage == LiveStage.PICTURE)
    }

    fun openReplay() {
        val frames = filming.replay.snapshot(System.currentTimeMillis())
        if (frames.size < 2) message = UiMessage(R.string.replay_empty) else replay = Replay(frames)
    }

    fun closeReplay() { replay = null }

    fun back() {
        if (replay != null) { closeReplay(); return }
        when (screen) {
            Screen.FILM -> screen = Screen.GAME
            Screen.SETUP -> screen = if (draftForOpenGame && game != null) Screen.GAME else Screen.HOME
            else -> go(Screen.HOME)
        }
    }

    // ---- games ----

    fun openGame(id: String) {
        runCatching { repo.load(id) }
            .onSuccess { game = it; version++; screen = Screen.GAME }
            .onFailure { message = UiMessage(R.string.msg_open_failed, listOf(id)) }
    }

    fun deleteGame(id: String) {
        if (filming.state.value.recording && filming.state.value.gameId == id) return
        repo.delete(id)
        games = repo.list()
    }

    fun rosterLibrary(): List<SavedRoster> = RosterLibrary.collect(repo.allSetups())

    fun newGameDraft(homeName: String, awayName: String) {
        val date = SimpleDateFormat("yyyy-MM-dd", Locale.ROOT).format(Date())
        draft = GameSetup(
            id = "", title = "", date = date,
            home = TeamSetup(homeName, GameSetup.COLORS[0]),
            away = TeamSetup(awayName, GameSetup.COLORS[1]),
            createdMs = System.currentTimeMillis(),
        )
        draftForOpenGame = false
        screen = Screen.SETUP
    }

    /** "Go Live": a game with the default teams, opened at once on the live screen with the camera. */
    fun goLiveNow() {
        val now = Date()
        val date = SimpleDateFormat("yyyy-MM-dd", Locale.ROOT).format(now)
        val app = getApplication<Application>()
        val title = app.getString(R.string.live_game_title, SimpleDateFormat("dd.MM. HH:mm", Locale.ROOT).format(now))
        val setup = GameSetup(
            id = repo.newId(title, date), title = title, date = date,
            home = TeamSetup(app.getString(R.string.home), GameSetup.COLORS[0]),
            away = TeamSetup(app.getString(R.string.away), GameSetup.COLORS[1]),
            createdMs = System.currentTimeMillis(),
        )
        game = repo.create(setup)
        version++
        games = repo.list()
        goLive()
    }

    fun editSetup() {
        draft = game?.setup ?: return
        draftForOpenGame = true
        screen = Screen.SETUP
    }

    /** Saves the setup: a new game, or the changed setup of the open game. */
    fun saveDraft(d: GameSetup, titleFallback: String) {
        val title = d.title.ifBlank { titleFallback }
        val g = game
        if (draftForOpenGame && g != null) {
            game = repo.updateSetup(g, d.copy(title = title))
        } else {
            val setup = d.copy(id = repo.newId(title, d.date), title = title, createdMs = System.currentTimeMillis())
            game = repo.create(setup)
        }
        version++
        draft = null
        games = repo.list()
        screen = Screen.GAME
    }

    fun importFiles(title: String, events: PickedFile, roster: PickedFile?, nameA: String, nameB: String, team1: TeamSide) {
        val map = TeamMap(mapOf("team1" to team1, "team2" to team1.other()))
        val date = SimpleDateFormat("yyyy-MM-dd", Locale.ROOT).format(Date())
        runCatching {
            val id = repo.newId(title, date)
            val r = GameFactory.import(id, title, events.text, roster?.text, nameA, nameB, map)
            val info = r.session.info
            val setup = GameSetup(id, title, date,
                TeamSetup(nameA, GameSetup.COLORS[0], info.teamA.numbers.map { Player(it) }),
                TeamSetup(nameB, GameSetup.COLORS[1], info.teamB.numbers.map { Player(it) }),
                createdMs = System.currentTimeMillis())
            repo.createImported(setup, r.session) to r
        }.onSuccess { (g, r) ->
            game = g
            version++
            games = repo.list()
            message = UiMessage(R.string.msg_imported, listOf(r.events, r.skipped))
            screen = Screen.GAME
        }.onFailure { message = UiMessage(R.string.msg_import_failed, listOf(it.message ?: "")) }
    }

    fun readPicked(uri: Uri): PickedFile? = runCatching {
        val cr = getApplication<Application>().contentResolver
        val name = cr.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
            if (c.moveToFirst()) c.getString(0) else null
        } ?: uri.lastPathSegment ?: "file"
        val text = cr.openInputStream(uri)!!.bufferedReader().use { it.readText() }
        PickedFile(uri, name, text)
    }.onFailure { message = UiMessage(R.string.msg_read_failed, listOf(it.message ?: "")) }.getOrNull()

    // ---- events ----

    private fun mutate(f: (LiveGame) -> Unit) {
        val g = game ?: return
        f(g)
        version++
        repo.save(g)
    }

    private fun filmingThisGame(g: LiveGame) = filming.state.value.gameId == g.setup.id

    /** Session record of the open game: live from the recorder, or as saved. */
    fun sessionRecord(): SessionRecord? {
        val g = game ?: return null
        return if (filmingThisGame(g)) filming.sessionRecord() else repo.loadSession(g.setup.id)
    }

    /** Where "now" is in the video of the open game. */
    fun positionNow(): VideoPosition {
        val g = game ?: return VideoPosition.NONE
        if (filmingThisGame(g)) return filming.positionNow()
        val total = repo.loadSession(g.setup.id)?.totalS ?: g.session.clockS
        return VideoPosition(total, VideoState.OFF, null, null)
    }

    private fun fps(g: LiveGame): Int =
        if (filmingThisGame(g)) filming.fps() else repo.loadSession(g.setup.id)?.meta?.fps ?: g.setup.video.fps

    fun add(team: TeamSide?, kind: EventKind, shot: ShotType?, player: Int?) {
        val now = System.currentTimeMillis()
        // entered from the replay: the event belongs to the scene shown, not to the tap
        val scene = replay?.sceneMs
        mutate { g ->
            val pos = if (scene != null && filmingThisGame(g)) filming.positionAtWall(scene) else positionNow()
            g.add(team, kind, shot, player, pos, fps(g), now, scene ?: now)
        }
        closeReplay()
        if (team != null && player != null) addToRoster(team, player)
    }

    /** A number tapped that is not on the roster yet joins it (best effort: while the roster has room). */
    private fun addToRoster(side: TeamSide, number: Int) {
        val g = game ?: return
        val t = g.setup.team(side)
        if (Roster.contains(t.players, number) || !Roster.canAdd(t.players)) return
        game = repo.updateSetup(g, g.setup.withTeam(side, t.copy(players = Roster.toggle(t.players, number))))
        version++
    }

    fun edit(id: String, after: GameEvent) = mutate { g ->
        g.edit(id, after, sessionRecord()?.segments ?: emptyList(), fps(g))
    }

    /** One place earlier or later in the order of the game (events without video time). */
    fun move(id: String, dir: Int) = mutate { it.move(id, dir) }

    fun delete(id: String) = mutate { it.session.delete(id) }
    fun confirm(id: String) = mutate { it.session.confirm(id) }
    fun undo() = mutate { g ->
        if (g.session.undo() == null) message = UiMessage(R.string.msg_nothing_to_undo)
    }

    // ---- game clock ----

    fun toggleClock() = mutate { it.clock = it.clock.settle(now()).toggle(now()) }
    fun adjustClock(deltaMs: Long) = mutate { it.clock = it.clock.adjust(deltaMs, now()) }
    fun finishPeriod() = mutate { it.clock = it.clock.settle(now()).finishPeriod(now()) }
    fun startNextQuarter() = mutate { it.clock = it.clock.startNextQuarter(now()) }
    fun startOvertime() = mutate { it.clock = it.clock.startOvertime(now()) }
    fun endGame() = mutate { it.clock = it.clock.endGame() }
    /** Takes back "finish quarter" or "end game". */
    fun reopenClock() = mutate { it.clock = it.clock.reopen() }
    fun previousPeriod() = mutate { it.clock = it.clock.previousPeriod() }

    /** Finishes a quarter whose clock ran out (called by the screen's ticker). */
    fun settleClock() {
        val g = game ?: return
        val s = g.clock.settle(now())
        if (s != g.clock) mutate { it.clock = s }
    }

    private fun now() = System.currentTimeMillis()

    // ---- filming ----

    /** Prepares the camera for the open game and starts the foreground service (screen visible, permissions granted). */
    fun startCamera() {
        val g = game ?: return
        val st = filming.state.value
        if (st.recording && st.gameId != g.setup.id) {
            message = UiMessage(R.string.msg_other_game_recording)
            return
        }
        filming.prepare(FilmTarget(g.setup.id, folderName(g.setup), g.setup.video, repo.loadSession(g.setup.id)))
        filming.onStopped = null
        filming.setBuffering(stage == LiveStage.PICTURE)
        FilmingService.start(getApplication(), g.setup.video.audio)
    }

    /** The filming screen went away (left or app in background): release the camera unless recording. */
    fun releaseCameraIfIdle() {
        replay = null
        if (!filming.state.value.recording) FilmingService.stop(getApplication())
        else filming.onStopped = { FilmingService.stop(getApplication()) }
    }

    fun folderName(s: GameSetup) = s.id.replace(Regex("[^A-Za-z0-9_-]"), "_")

    // ---- export ----

    /** Writes the export files into the cache (shared through the FileProvider). */
    fun exportFiles(): List<File> {
        val g = game ?: return emptyList()
        repo.save(g)
        val dir = File(getApplication<Application>().cacheDir, "exports").apply { deleteRecursively(); mkdirs() }
        return ExportBundle.files(g, sessionRecord()).map { (name, text) -> File(dir, name).apply { writeText(text) } }
    }

    fun writeEventsTo(uri: Uri) {
        val g = game ?: return
        runCatching {
            getApplication<Application>().contentResolver.openOutputStream(uri, "wt")!!.bufferedWriter().use {
                it.write(org.babaai.livestats.io.EventsJsonl.export(g.session.events))
            }
        }.onSuccess { message = UiMessage(R.string.msg_saved) }
            .onFailure { message = UiMessage(R.string.msg_save_failed, listOf(it.message ?: "")) }
    }

    override fun onCleared() {
        game?.let { repo.save(it) }
        super.onCleared()
    }

    private companion object {
        const val PREFS = "settings"
        const val PREF_STAGE = "stage"
        const val PREF_GUIDE = "framing_guide"
    }
}
