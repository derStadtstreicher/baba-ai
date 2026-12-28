package org.babaai.livestats.app.video

import android.Manifest
import android.annotation.SuppressLint
import android.content.ContentValues
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Rect
import android.os.Build
import android.os.Environment
import android.os.StatFs
import android.os.SystemClock
import android.provider.MediaStore
import android.util.Log
import android.util.Range
import android.util.Size
import android.view.Surface
import androidx.camera.core.Camera
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.core.UseCase
import androidx.camera.core.resolutionselector.AspectRatioStrategy
import androidx.camera.core.resolutionselector.ResolutionSelector
import androidx.camera.core.resolutionselector.ResolutionStrategy
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.lifecycle.awaitInstance
import androidx.camera.video.FallbackStrategy
import androidx.camera.video.MediaStoreOutputOptions
import androidx.camera.video.Quality
import androidx.camera.video.QualitySelector
import androidx.camera.video.Recorder
import androidx.camera.video.Recording
import androidx.camera.video.VideoCapture
import androidx.camera.video.VideoRecordEvent
import androidx.core.content.ContextCompat
import androidx.lifecycle.LifecycleOwner
import kotlinx.coroutines.Job
import kotlinx.coroutines.MainScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.babaai.livestats.app.BuildConfig
import org.babaai.livestats.app.game.VideoSettings
import java.io.ByteArrayOutputStream
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/** What the camera is doing. */
enum class FilmPhase { CLOSED, OPENING, READY, RECORDING, PAUSED, SWITCHING, STOPPING, ERROR }

/** Things the operator must be told about (shown as a banner / snackbar). */
enum class FilmNotice {
    STORAGE_LOW, STORAGE_STOPPED, STORAGE_NOT_ENOUGH, CAMERA_ERROR, RECORDING_ERROR, FPS_FALLBACK, AUDIO_OFF,
}

data class FilmState(
    val phase: FilmPhase = FilmPhase.CLOSED,
    val gameId: String? = null,
    val segmentIndex: Int? = null,
    val segmentCount: Int = 0,
    val freeBytes: Long = 0L,
    val storageLevel: StorageBudget.Level = StorageBudget.Level.OK,
    val secondsLeft: Long = 0L,
    val zoom: Float = 1f,
    val minZoom: Float = 1f,
    val maxZoom: Float = 1f,
    val fps: Int = 30,
    val fps60Supported: Boolean = false,
    val width: Int? = null,
    val height: Int? = null,
    val audio: Boolean = false,
    val errorCode: Int? = null,
    /** the frame analysis use case is bound (the camera accepted it): live objects and the replay buffer work */
    val analysis: Boolean = false,
    /** upright width / height of the preview stream (the overlay maps detections onto it) */
    val previewAspect: Float? = null,
) {
    val recording: Boolean get() = phase == FilmPhase.RECORDING || phase == FilmPhase.PAUSED || phase == FilmPhase.SWITCHING
    val canRecord: Boolean get() = phase == FilmPhase.READY
}

/** What a recording needs to know about the game. */
data class FilmTarget(val gameId: String, val folder: String, val settings: VideoSettings, val previous: SessionRecord?)

/**
 * Owns the camera while the filming screen is open or a recording runs: binds preview,
 * video capture (and, later, frame analysis) to the lifecycle of [FilmingService], records
 * the game in segments of [VideoSettings.segmentMinutes] into MediaStore
 * (Movies/BABA.AI/<game>/), keeps the [VideoTimeline] and writes `session.json` via
 * [persist] after every recorder event. One instance per process (LiveStatsApp).
 */
class FilmingController(private val context: Context, private val persist: (String, SessionRecord) -> Unit) {
    private val scope = MainScope()
    private val main = ContextCompat.getMainExecutor(context)
    private val analysisExecutor by lazy { Executors.newSingleThreadExecutor() }
    /** the detector runs apart from the frame callback, so a slow model does not thin out the replay buffer */
    private val detectorExecutor by lazy { Executors.newSingleThreadExecutor() }
    private val detectorBusy = AtomicBoolean(false)
    private var detectorPixels = ByteArray(0)

    /** the last seconds of the picture, in memory only */
    val replay = ReplayBuffer()
    @Volatile private var buffering = false

    /** Keeps the last seconds for the replay (stage "picture" and above). Off: what was kept is dropped at once. */
    fun setBuffering(on: Boolean) {
        buffering = on
        if (!on) replay.clear()
    }

    private val _state = MutableStateFlow(FilmState())
    val state: StateFlow<FilmState> = _state.asStateFlow()
    private val _notices = MutableSharedFlow<FilmNotice>(extraBufferCapacity = 8)
    val notices: SharedFlow<FilmNotice> = _notices

    private var target: FilmTarget? = null
    private var provider: ProcessCameraProvider? = null
    private var camera: Camera? = null
    private var preview: Preview? = null
    private var videoCapture: VideoCapture<Recorder>? = null
    private var surfaceProvider: Preview.SurfaceProvider? = null
    private var rotation: Int = Surface.ROTATION_90
    private var recording: Recording? = null
    private var stopRequested = false
    private var pauseRequested = false
    private var storageJob: Job? = null
    private var bindJob: Job? = null
    /** set by [bindUseCases]: the last binding includes frame analysis */
    private var analysisBound = false
    private var analysis: ImageAnalysis? = null

    private val lock = Any()
    private var timeline = VideoTimeline()
    private var meta: SessionMeta? = null

    /** The position of "now" in the game's video, for stamping an event. Thread-safe. */
    fun positionNow(): VideoPosition = synchronized(lock) { timeline.positionAt(SystemClock.elapsedRealtimeNanos()) }

    /** The position in the video of the moment [wallMs] (a scene seen again in the replay). Thread-safe. */
    fun positionAtWall(wallMs: Long): VideoPosition = synchronized(lock) {
        timeline.positionAtWall(wallMs, SystemClock.elapsedRealtimeNanos())
    }

    fun fps(): Int = meta?.fps ?: target?.settings?.fps ?: 30

    fun sessionRecord(): SessionRecord? = synchronized(lock) { meta?.let { SessionRecord(it, timeline.segments.toList()) } }

    /** The game the camera is prepared for (the filming screen calls this before starting the service). */
    fun prepare(t: FilmTarget) {
        if (_state.value.recording && target?.gameId != t.gameId) return // another game is being filmed
        if (!_state.value.recording) {
            target = t
            synchronized(lock) {
                val prev = t.previous?.let(SessionRecord::closeInterrupted)
                timeline = VideoTimeline(prev?.segments ?: emptyList())
                meta = prev?.meta
            }
            _state.update { it.copy(gameId = t.gameId, segmentCount = timeline.segments.size, audio = t.settings.audio) }
        }
    }

    /** Called by [FilmingService] once it runs in the foreground: opens the camera on its lifecycle. */
    fun bind(owner: LifecycleOwner) {
        val t = target ?: return
        if (camera != null) return
        _state.update { it.copy(phase = FilmPhase.OPENING) }
        bindJob = scope.launch {
            try {
                val p = ProcessCameraProvider.awaitInstance(context)
                provider = p
                val selector = CameraSelector.DEFAULT_BACK_CAMERA
                val info = p.getCameraInfo(selector)
                val ranges = info.supportedFrameRateRanges
                val has60 = ranges.any { it.lower <= 60 && it.upper >= 60 }
                // 60 fps where the camera reports it; if the combination with preview and
                // 1080p is still refused at binding, fall back to 30
                val candidates = if (t.settings.fps >= 60 && has60) listOf(60, 30) else listOf(30)
                if (t.settings.fps >= 60 && !has60) _notices.tryEmit(FilmNotice.FPS_FALLBACK)
                var bound: Triple<Camera, Preview, VideoCapture<Recorder>>? = null
                var fps = 30
                var lastError: Exception? = null
                for (f in candidates) {
                    try {
                        bound = bindUseCases(p, owner, selector, f)
                        fps = f
                        break
                    } catch (e: IllegalArgumentException) {
                        Log.w(TAG, "binding at $f fps failed", e)
                        lastError = e
                        if (f == 60) _notices.tryEmit(FilmNotice.FPS_FALLBACK)
                    }
                }
                val (cam, pv, vc) = bound ?: throw (lastError ?: IllegalStateException("camera not bound"))
                camera = cam
                preview = pv
                videoCapture = vc
                val res = vc.resolutionInfo?.resolution
                val pAspect = pv.resolutionInfo?.let { ri ->
                    val r = ri.cropRect.takeIf { c -> !c.isEmpty } ?: Rect(0, 0, ri.resolution.width, ri.resolution.height)
                    if (ri.rotationDegrees % 180 == 0) r.width().toFloat() / r.height() else r.height().toFloat() / r.width()
                }
                _state.update {
                    it.copy(
                        phase = if (it.recording) it.phase else FilmPhase.READY,
                        fps = fps, fps60Supported = has60,
                        width = res?.let { r -> maxOf(r.width, r.height) }, height = res?.let { r -> minOf(r.width, r.height) },
                        analysis = analysisBound, previewAspect = pAspect,
                    )
                }
                // zoom range is known once the camera is open
                cam.cameraInfo.zoomState.observe(owner) { zs ->
                    _state.update { it.copy(minZoom = zs.minZoomRatio, maxZoom = zs.maxZoomRatio, zoom = zs.zoomRatio) }
                }
                cam.cameraControl.setZoomRatio(1f)
                checkStorage()
            } catch (e: Exception) {
                Log.e(TAG, "camera bind failed", e)
                _state.update { it.copy(phase = FilmPhase.ERROR) }
                _notices.tryEmit(FilmNotice.CAMERA_ERROR)
            }
        }
    }

    /** Preview + 1080p video at [fps] (+ frame analysis if enabled) on [owner]'s lifecycle. */
    private fun bindUseCases(
        p: ProcessCameraProvider, owner: LifecycleOwner, selector: CameraSelector, fps: Int,
    ): Triple<Camera, Preview, VideoCapture<Recorder>> {
        val recorder = Recorder.Builder()
            .setQualitySelector(QualitySelector.from(Quality.FHD, FallbackStrategy.lowerQualityOrHigherThan(Quality.FHD)))
            .setTargetVideoEncodingBitRate(StorageBudget.videoBitRate(1080, fps))
            .build()
        val vc = VideoCapture.Builder(recorder)
            .setTargetFrameRate(Range(fps, fps))
            .setTargetRotation(rotation)
            .build()
        val pv = Preview.Builder().setTargetRotation(rotation).build()
        surfaceProvider?.let { pv.surfaceProvider = it }
        val useCases = listOf<UseCase>(pv, vc)
        val analysis = if (FrameAnalysis.active) buildAnalysis() else null
        p.unbindAll()
        analysisBound = false
        this.analysis = null
        val cam = try {
            p.bindToLifecycle(owner, selector, *(useCases + listOfNotNull(analysis)).toTypedArray())
                .also { analysisBound = analysis != null; this.analysis = analysis }
        } catch (e: IllegalArgumentException) {
            if (analysis == null) throw e
            Log.w(TAG, "binding with frame analysis failed, preview and video only", e)
            p.unbindAll()
            p.bindToLifecycle(owner, selector, *useCases.toTypedArray())
        }
        return Triple(cam, pv, vc)
    }

    /**
     * Frames for [FrameAnalysis.analyzer]: RGBA, already turned upright by CameraX, 16:9 like
     * the video (so a detection is where it is in the recorded file), 1280 x 720: enough to
     * recognise a scene in the replay; the detector scales it down itself.
     */
    private fun buildAnalysis(): ImageAnalysis {
        val selector = ResolutionSelector.Builder()
            .setAspectRatioStrategy(AspectRatioStrategy.RATIO_16_9_FALLBACK_AUTO_STRATEGY)
            .setResolutionStrategy(ResolutionStrategy(Size(1280, 720), ResolutionStrategy.FALLBACK_RULE_CLOSEST_HIGHER_THEN_LOWER))
            .build()
        val a = ImageAnalysis.Builder()
            .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
            .setOutputImageFormat(ImageAnalysis.OUTPUT_IMAGE_FORMAT_RGBA_8888)
            .setOutputImageRotationEnabled(true)
            .setResolutionSelector(selector)
            .setTargetRotation(rotation)
            .build()
        a.setAnalyzer(analysisExecutor) { img ->
            try {
                onFrame(img)
            } catch (e: Exception) {
                Log.w(TAG, "frame not analysed", e)
            } catch (e: OutOfMemoryError) {
                Log.w(TAG, "replay buffer dropped", e)
                replay.clear()
            } finally {
                img.close()
            }
        }
        return a
    }

    /** One analysis frame: a copy to the detector if it is free, and ten a second into the replay buffer. */
    private fun onFrame(img: ImageProxy) {
        val analyzer = FrameAnalysis.analyzer
        if (FrameAnalysis.enabled && analyzer != null && detectorBusy.compareAndSet(false, true)) {
            var handed = false
            try {
                val plane = img.planes[0]
                val buf = plane.buffer.apply { rewind() }
                val n = buf.remaining()
                if (detectorPixels.size < n) detectorPixels = ByteArray(n)
                buf.get(detectorPixels, 0, n)
                buf.rewind()
                val frame = RgbaFrame(detectorPixels, img.width, img.height, plane.rowStride, img.imageInfo.rotationDegrees)
                val pos = positionNow()
                detectorExecutor.execute {
                    try {
                        analyzer.analyze(frame, pos)
                    } catch (e: Exception) {
                        Log.w(TAG, "frame analyzer failed", e)
                    } finally {
                        detectorBusy.set(false)
                    }
                }
                handed = true
            } finally {
                if (!handed) detectorBusy.set(false)
            }
        }
        val now = System.currentTimeMillis()
        if (buffering && replay.wants(now)) {
            val bmp = img.toBitmap()
            val out = ByteArrayOutputStream(128 * 1024)
            bmp.compress(Bitmap.CompressFormat.JPEG, 70, out)
            bmp.recycle()
            replay.add(now, out.toByteArray())
            if (!buffering) replay.clear() // switched off meanwhile
        }
    }

    /** Called by [FilmingService.onDestroy]. */
    fun unbind() {
        bindJob?.cancel()
        provider?.unbindAll()
        analysisBound = false
        analysis = null
        replay.clear()
        FrameAnalysis.analyzer?.reset()
        camera = null
        preview = null
        videoCapture = null
        storageJob?.cancel()
        if (recording != null) {
            // the service went away while recording (should not happen): close the file
            stopRequested = true
            recording?.stop()
            recording = null
        }
        _state.update { it.copy(phase = FilmPhase.CLOSED, analysis = false) }
    }

    fun setSurfaceProvider(sp: Preview.SurfaceProvider?) {
        surfaceProvider = sp
        preview?.surfaceProvider = sp
    }

    /** Display rotation of the filming screen (landscape: 90 or 270). Fixed per segment file. */
    fun setRotation(r: Int) {
        rotation = r
        preview?.targetRotation = r
        // upright frames for the detector also after the phone was turned round (90 <-> 270)
        analysis?.targetRotation = r
        if (recording == null) videoCapture?.targetRotation = r
    }

    fun setZoom(ratio: Float) {
        val s = _state.value
        val r = ratio.coerceIn(s.minZoom, s.maxZoom)
        camera?.cameraControl?.setZoomRatio(r)
        _state.update { it.copy(zoom = r) }
    }

    fun freeBytes(): Long {
        val dir = context.getExternalFilesDir(null) ?: Environment.getExternalStorageDirectory() ?: context.filesDir
        return runCatching { StatFs(dir.path).availableBytes }.getOrDefault(0L)
    }

    private fun bytesPerSecond(): Long = StorageBudget.bytesPerSecond(_state.value.height ?: 1080, fps(), _state.value.audio)

    private fun checkStorage(): StorageBudget.Level {
        val free = freeBytes()
        val bps = bytesPerSecond()
        val level = StorageBudget.level(free, bps)
        _state.update { it.copy(freeBytes = free, storageLevel = level, secondsLeft = StorageBudget.secondsLeft(free, bps)) }
        return level
    }

    /** Space for a whole game? The screen asks before the first recording if not. */
    fun enoughForGame(): Boolean = StorageBudget.enoughForGame(freeBytes(), bytesPerSecond())

    private fun hasAudioPermission() =
        ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    fun startRecording() {
        val t = target ?: return
        if (videoCapture == null || recording != null || _state.value.phase != FilmPhase.READY) return
        if (checkStorage() == StorageBudget.Level.CRITICAL) {
            _notices.tryEmit(FilmNotice.STORAGE_STOPPED)
            return
        }
        stopRequested = false
        pauseRequested = false
        synchronized(lock) {
            if (meta == null) {
                val s = _state.value
                meta = SessionMeta(
                    gameId = t.gameId, fps = fps(), fpsRequested = t.settings.fps, width = s.width, height = s.height,
                    audio = t.settings.audio && hasAudioPermission(), zoom = s.zoom.toDouble(),
                    segmentMinutes = t.settings.segmentMinutes, relativePath = relativePath(t.folder),
                    device = "${Build.MANUFACTURER} ${Build.MODEL}", androidSdk = Build.VERSION.SDK_INT,
                    appVersion = BuildConfig.VERSION_NAME, startedWallMs = System.currentTimeMillis(),
                )
            } else meta = meta?.copy(zoom = _state.value.zoom.toDouble())
        }
        startSegment()
        startStorageWatch()
    }

    @SuppressLint("MissingPermission") // audio only after the permission check
    private fun startSegment() {
        val t = target ?: return
        val vc = videoCapture ?: run { failSwitch(); return }
        val index = timeline.segments.size
        val stamp = SimpleDateFormat("yyyyMMdd-HHmmss", Locale.ROOT).format(Date())
        val name = "${t.folder}_${stamp}_s%02d".format(Locale.ROOT, index + 1)
        val cv = ContentValues().apply {
            put(MediaStore.Video.Media.DISPLAY_NAME, name)
            put(MediaStore.Video.Media.MIME_TYPE, "video/mp4")
            if (Build.VERSION.SDK_INT >= 29) {
                put(MediaStore.Video.Media.RELATIVE_PATH, relativePath(t.folder))
            } else {
                @Suppress("DEPRECATION")
                val dir = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_MOVIES), "$APP_FOLDER/${t.folder}")
                dir.mkdirs()
                @Suppress("DEPRECATION")
                put(MediaStore.Video.Media.DATA, File(dir, "$name.mp4").absolutePath)
            }
        }
        val opts = MediaStoreOutputOptions.Builder(context.contentResolver, MediaStore.Video.Media.EXTERNAL_CONTENT_URI)
            .setContentValues(cv)
            .setDurationLimitMillis(t.settings.segmentMinutes * 60_000L)
            .build()
        vc.targetRotation = rotation
        var pending = vc.output.prepareRecording(context, opts)
        val withAudio = t.settings.audio && hasAudioPermission()
        if (t.settings.audio && !withAudio) _notices.tryEmit(FilmNotice.AUDIO_OFF)
        if (withAudio) pending = pending.withAudioEnabled()
        try {
            recording = pending.start(main) { ev -> onRecordEvent("$name.mp4", ev) }
        } catch (e: Exception) {
            Log.e(TAG, "could not start segment", e)
            _notices.tryEmit(FilmNotice.RECORDING_ERROR)
            failSwitch()
        }
    }

    private fun failSwitch() {
        synchronized(lock) { timeline.switchFailed() }
        recording = null
        _state.update { it.copy(phase = if (camera != null) FilmPhase.READY else FilmPhase.CLOSED) }
        save()
    }

    private fun onRecordEvent(fileName: String, ev: VideoRecordEvent) {
        val now = SystemClock.elapsedRealtimeNanos()
        val wall = System.currentTimeMillis()
        when (ev) {
            is VideoRecordEvent.Start -> {
                val seg = synchronized(lock) { timeline.segmentStarted(fileName, now, wall) }
                _state.update { it.copy(phase = FilmPhase.RECORDING, segmentIndex = seg.index, segmentCount = timeline.segments.size) }
                save()
                if (pauseRequested) recording?.pause()
            }
            is VideoRecordEvent.Status -> synchronized(lock) { timeline.status(now, ev.recordingStats.recordedDurationNanos) }
            is VideoRecordEvent.Pause -> {
                synchronized(lock) { timeline.paused(now, wall) }
                _state.update { it.copy(phase = FilmPhase.PAUSED) }
                save()
            }
            is VideoRecordEvent.Resume -> {
                synchronized(lock) { timeline.resumed(now, wall) }
                _state.update { it.copy(phase = FilmPhase.RECORDING) }
                save()
            }
            is VideoRecordEvent.Finalize -> {
                val err = ev.error
                val split = err == VideoRecordEvent.Finalize.ERROR_DURATION_LIMIT_REACHED && !stopRequested
                val reason = when {
                    split -> "split"
                    err == VideoRecordEvent.Finalize.ERROR_NONE || stopRequested -> "stopped"
                    else -> "error:$err"
                }
                val uri = ev.outputResults.outputUri.takeIf { it.toString().isNotEmpty() }?.toString()
                synchronized(lock) {
                    timeline.segmentFinished(now, ev.recordingStats.recordedDurationNanos, wall, reason, uri, nextFollows = split)
                }
                recording = null
                when {
                    split -> {
                        _state.update { it.copy(phase = FilmPhase.SWITCHING) }
                        save()
                        startSegment()
                    }
                    else -> {
                        if (reason.startsWith("error")) {
                            Log.w(TAG, "segment ended with error $err", ev.cause)
                            _notices.tryEmit(
                                if (err == VideoRecordEvent.Finalize.ERROR_INSUFFICIENT_STORAGE) FilmNotice.STORAGE_STOPPED
                                else FilmNotice.RECORDING_ERROR
                            )
                            _state.update { it.copy(errorCode = err) }
                        }
                        storageJob?.cancel()
                        _state.update { it.copy(phase = if (camera != null) FilmPhase.READY else FilmPhase.CLOSED, segmentIndex = null) }
                        save()
                        onStopped?.invoke()
                    }
                }
            }
        }
    }

    /** Called when a recording has ended for good (service may stop if the screen is gone). */
    var onStopped: (() -> Unit)? = null

    fun pauseRecording() {
        if (_state.value.phase == FilmPhase.SWITCHING) pauseRequested = true
        recording?.pause()
    }

    fun resumeRecording() {
        pauseRequested = false
        recording?.resume()
    }

    fun stopRecording() {
        stopRequested = true
        if (recording == null) {
            // between two segments: the next one has not started yet
            if (_state.value.phase == FilmPhase.SWITCHING) failSwitch()
            return
        }
        _state.update { it.copy(phase = FilmPhase.STOPPING) }
        recording?.stop()
    }

    private fun startStorageWatch() {
        storageJob?.cancel()
        storageJob = scope.launch {
            var warned = false
            while (isActive) {
                delay(15_000)
                when (checkStorage()) {
                    StorageBudget.Level.CRITICAL -> {
                        _notices.tryEmit(FilmNotice.STORAGE_STOPPED)
                        stopRecording()
                        break
                    }
                    StorageBudget.Level.LOW -> if (!warned) { warned = true; _notices.tryEmit(FilmNotice.STORAGE_LOW) }
                    StorageBudget.Level.OK -> warned = false
                }
            }
        }
    }

    private fun save() {
        val r = sessionRecord() ?: return
        runCatching { persist(r.meta.gameId, r) }.onFailure { Log.e(TAG, "session.json not written", it) }
    }

    companion object {
        private const val TAG = "Filming"
        const val APP_FOLDER = "BABA.AI"
        fun relativePath(folder: String) = "${Environment.DIRECTORY_MOVIES}/$APP_FOLDER/$folder/"
    }
}
