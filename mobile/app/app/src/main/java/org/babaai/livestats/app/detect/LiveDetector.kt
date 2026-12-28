package org.babaai.livestats.app.detect

import android.content.Context
import android.os.SystemClock
import android.util.Log
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import org.babaai.livestats.app.video.FrameAnalyzer
import org.babaai.livestats.app.video.RgbaFrame
import org.babaai.livestats.app.video.VideoPosition
import org.tensorflow.lite.Interpreter
import org.tensorflow.lite.gpu.CompatibilityList
import org.tensorflow.lite.gpu.GpuDelegate
import java.io.FileInputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.MappedByteBuffer
import java.nio.channels.FileChannel

/**
 * The detector that ships in the app: `assets/detect/baba_detect_384x640.tflite`, exported from
 * `weights/HBP_active.pt` (the PC pipeline's detector, Ultralytics YOLO26n) with
 * `mobile/app/tools/export_detector.py`: LiteRT float32, input `[1, 384, 640, 3]` RGB 0..1
 * (16:9 frames letterboxed to 640 x 360 + 12 px top and bottom), output `[1, 300, 6]`
 * end-to-end (no NMS). Class names from the model's `names`.
 */
object DetectorModel {
    const val ASSET = "detect/baba_detect_384x640.tflite"
    val labels = listOf("Hoop", "Ball", "Player")
    const val HOOP = 0
    const val BALL = 1
    const val PLAYER = 2

    /** shown on the overlay; lower than the pipeline's thresholds on purpose (a live view, not events) */
    const val MIN_CONF = 0.25f
}

/** The latest detections of one analysis frame, for the overlay (upright frame pixels). */
data class DetectionFrame(
    val boxes: List<DetBox>,
    val frameW: Int,
    val frameH: Int,
    /** interpreter time of this frame */
    val inferenceMs: Float,
    /** analysis frames per second (moving average) */
    val fps: Float,
    /** "GPU" or "CPU" */
    val backend: String,
)

/** What the overlay draws; only state, no log events (those go through `FrameAnalysis.sink` later). */
object LiveDetections {
    private val _frame = MutableStateFlow<DetectionFrame?>(null)
    val frame: StateFlow<DetectionFrame?> = _frame.asStateFlow()
    private val _failed = MutableStateFlow(false)
    /** the model could not be loaded (the camera keeps running without boxes) */
    val failed: StateFlow<Boolean> = _failed.asStateFlow()

    fun publish(f: DetectionFrame) { _frame.value = f }
    fun fail() { _failed.value = true }
    fun clear() { _frame.value = null }
}

/**
 * [FrameAnalyzer] running [DetectorModel] with LiteRT on the controller's detector
 * thread (one frame at a time; the frames that arrive meanwhile are left out). The interpreter is
 * created on the first frame, on that thread (the GPU delegate is bound to the thread that
 * creates it): GPU delegate where LiteRT's compatibility list allows it, otherwise (or if it
 * fails) the CPU with 4 threads (XNNPACK). It stays loaded for the life of the process.
 *
 * Detections only update [LiveDetections]; making events of them (a make at the hoop) is the
 * next step and will use `FrameAnalysis.sink`.
 */
class LiveDetector(private val context: Context) : FrameAnalyzer {
    private var interpreter: Interpreter? = null
    private var gpu: GpuDelegate? = null
    private var failed = false
    private var backend = "CPU"
    private lateinit var tensor: InputTensor
    private lateinit var inBuf: ByteBuffer
    private lateinit var outBuf: ByteBuffer
    private lateinit var out: FloatArray
    private var outRows = 0
    private var outCols = 0
    private var raw = false
    private var lastFrameNs = 0L
    private var fps = 0f

    override fun reset() = LiveDetections.clear()

    override fun analyze(frame: RgbaFrame, position: VideoPosition) {
        val itp = interpreter ?: open() ?: return
        val w = frame.width
        val h = frame.height
        val rot = frame.rotationDegrees
        val lb = tensor.fill(frame.pixels, w, h, frame.rowStride, rot)
        inBuf.rewind()
        inBuf.asFloatBuffer().put(tensor.data)
        outBuf.rewind()
        val t0 = SystemClock.elapsedRealtimeNanos()
        itp.run(inBuf, outBuf)
        val t1 = SystemClock.elapsedRealtimeNanos()
        outBuf.rewind()
        outBuf.asFloatBuffer().get(out)
        val boxes = if (raw) DetectionDecoder.decodeRaw(out, outCols, DetectorModel.labels.size, lb, DetectorModel.MIN_CONF)
        else DetectionDecoder.decodeEnd2End(out, outRows, lb, DetectorModel.MIN_CONF, DetectorModel.labels.size)
        if (lastFrameNs > 0) {
            val inst = 1e9f / (t1 - lastFrameNs).coerceAtLeast(1)
            fps = if (fps == 0f) inst else fps * 0.8f + inst * 0.2f
        }
        lastFrameNs = t1
        LiveDetections.publish(
            DetectionFrame(
                boxes, FrameGeometry.uprightWidth(w, h, rot), FrameGeometry.uprightHeight(w, h, rot),
                (t1 - t0) / 1e6f, fps, backend,
            )
        )
    }

    private fun open(): Interpreter? {
        if (failed) return null
        return try {
            val model = loadModel()
            val itp = openGpu(model) ?: Interpreter(model, Interpreter.Options().setNumThreads(4)).also { backend = "CPU" }
            val inShape = itp.getInputTensor(0).shape() // [1, H, W, 3]
            val outShape = itp.getOutputTensor(0).shape() // [1, 300, 6] or [1, 4 + nc, A]
            tensor = InputTensor(inShape[2], inShape[1])
            inBuf = ByteBuffer.allocateDirect(4 * tensor.data.size).order(ByteOrder.nativeOrder())
            outRows = outShape[1]
            outCols = outShape[2]
            raw = outCols != 6
            out = FloatArray(outRows * outCols)
            outBuf = ByteBuffer.allocateDirect(4 * out.size).order(ByteOrder.nativeOrder())
            Log.i(TAG, "detector on $backend, input ${inShape.contentToString()}, output ${outShape.contentToString()}")
            interpreter = itp
            itp
        } catch (t: Throwable) {
            // no model, a LiteRT that cannot load it, ...: the camera keeps running without boxes
            Log.e(TAG, "detector not available", t)
            failed = true
            LiveDetections.fail()
            null
        }
    }

    private fun openGpu(model: MappedByteBuffer): Interpreter? {
        var d: GpuDelegate? = null
        return try {
            val compat = CompatibilityList()
            if (!compat.isDelegateSupportedOnThisDevice) return null
            d = GpuDelegate(compat.bestOptionsForThisDevice)
            Interpreter(model, Interpreter.Options().addDelegate(d)).also { gpu = d; backend = "GPU" }
        } catch (t: Throwable) {
            Log.w(TAG, "GPU delegate failed, using the CPU", t)
            runCatching { d?.close() }
            null
        }
    }

    private fun loadModel(): MappedByteBuffer = context.assets.openFd(DetectorModel.ASSET).use { fd ->
        FileInputStream(fd.fileDescriptor).use { s ->
            s.channel.map(FileChannel.MapMode.READ_ONLY, fd.startOffset, fd.declaredLength)
        }
    }

    private companion object {
        const val TAG = "LiveDetector"
    }
}
