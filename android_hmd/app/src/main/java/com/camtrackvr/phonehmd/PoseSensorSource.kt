package com.camtrackvr.phonehmd

import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Handler
import android.os.HandlerThread
import android.view.Surface
import kotlin.math.sqrt

data class PoseSample(
    val timestampNs: Long,
    val quaternionWxyz: FloatArray,
)

fun interface PoseListener {
    fun onPose(sample: PoseSample)
}

/** Reads Android's fused rotation-vector sensor and recenters into HMD space. */
class PoseSensorSource(
    private val sensorManager: SensorManager,
    private val listener: PoseListener,
) : SensorEventListener {
    private var thread: HandlerThread? = null
    private var handler: Handler? = null
    private var sensor: Sensor? = null
    private var latestAbsolute: FloatArray? = null
    private var reference: FloatArray? = null
    private var displayRotation = Surface.ROTATION_0
    private var active = false

    val sensorName: String
        get() = sensor?.name ?: "sem sensor de rotação"

    @Synchronized
    fun start(displayRotation: Int): Boolean {
        if (active) return true
        val selected = sensorManager.getDefaultSensor(Sensor.TYPE_GAME_ROTATION_VECTOR)
            ?: sensorManager.getDefaultSensor(Sensor.TYPE_ROTATION_VECTOR)
            ?: return false
        sensor = selected
        this.displayRotation = displayRotation
        val sensorThread = HandlerThread("CamTrackVR-PoseSensor").apply { start() }
        thread = sensorThread
        handler = Handler(sensorThread.looper)
        active = sensorManager.registerListener(
            this,
            selected,
            10_000, // request up to 100 Hz; the device may deliver less
            0,
            handler,
        )
        return active
    }

    @Synchronized
    fun recenter() {
        latestAbsolute?.let { reference = it.copyOf() }
    }

    @Synchronized
    fun stop() {
        if (active) sensorManager.unregisterListener(this)
        active = false
        sensor = null
        reference = null
        latestAbsolute = null
        handler = null
        thread?.quitSafely()
        thread = null
    }

    override fun onSensorChanged(event: SensorEvent) {
        if (event.sensor.type != Sensor.TYPE_GAME_ROTATION_VECTOR &&
            event.sensor.type != Sensor.TYPE_ROTATION_VECTOR) return

        val raw = FloatArray(9)
        SensorManager.getRotationMatrixFromVector(raw, event.values)
        val remapped = FloatArray(9)
        val axes = axesForDisplayRotation()
        if (!SensorManager.remapCoordinateSystem(raw, axes.first, axes.second, remapped)) return

        val absolute = matrixToQuaternionWxyz(remapped) ?: return
        val relative: FloatArray
        synchronized(this) {
            latestAbsolute = absolute
            if (reference == null) reference = absolute.copyOf()
            // The matrix was remapped to the landscape headset axes above, so
            // keep the delta in that same device frame when recentring.
            relative = multiply(inverse(reference!!), absolute)
        }
        listener.onPose(PoseSample(event.timestamp, relative))
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit

    /** Screen axes rotate with the phone; remap them into the landscape HMD view. */
    private fun axesForDisplayRotation(): Pair<Int, Int> = when (displayRotation) {
        Surface.ROTATION_90 -> SensorManager.AXIS_Y to SensorManager.AXIS_MINUS_X
        Surface.ROTATION_180 -> SensorManager.AXIS_MINUS_X to SensorManager.AXIS_MINUS_Y
        Surface.ROTATION_270 -> SensorManager.AXIS_MINUS_Y to SensorManager.AXIS_X
        else -> SensorManager.AXIS_X to SensorManager.AXIS_Y
    }

    private fun matrixToQuaternionWxyz(m: FloatArray): FloatArray? {
        val trace = m[0] + m[4] + m[8]
        val q = FloatArray(4)
        if (trace > 0f) {
            val s = sqrt(trace + 1f) * 2f
            q[0] = 0.25f * s
            q[1] = (m[7] - m[5]) / s
            q[2] = (m[2] - m[6]) / s
            q[3] = (m[3] - m[1]) / s
        } else if (m[0] > m[4] && m[0] > m[8]) {
            val s = sqrt(1f + m[0] - m[4] - m[8]) * 2f
            q[0] = (m[7] - m[5]) / s
            q[1] = 0.25f * s
            q[2] = (m[1] + m[3]) / s
            q[3] = (m[2] + m[6]) / s
        } else if (m[4] > m[8]) {
            val s = sqrt(1f + m[4] - m[0] - m[8]) * 2f
            q[0] = (m[2] - m[6]) / s
            q[1] = (m[1] + m[3]) / s
            q[2] = 0.25f * s
            q[3] = (m[5] + m[7]) / s
        } else {
            val s = sqrt(1f + m[8] - m[0] - m[4]) * 2f
            q[0] = (m[3] - m[1]) / s
            q[1] = (m[2] + m[6]) / s
            q[2] = (m[5] + m[7]) / s
            q[3] = 0.25f * s
        }
        val norm = sqrt(q.sumOf { (it * it).toDouble() }).toFloat()
        if (!norm.isFinite() || norm < 1e-6f) return null
        for (i in q.indices) q[i] /= norm
        if (q[0] < 0f) for (i in q.indices) q[i] = -q[i]
        return q
    }

    private fun inverse(q: FloatArray) = floatArrayOf(q[0], -q[1], -q[2], -q[3])

    private fun multiply(a: FloatArray, b: FloatArray): FloatArray {
        val w = a[0] * b[0] - a[1] * b[1] - a[2] * b[2] - a[3] * b[3]
        val x = a[0] * b[1] + a[1] * b[0] + a[2] * b[3] - a[3] * b[2]
        val y = a[0] * b[2] - a[1] * b[3] + a[2] * b[0] + a[3] * b[1]
        val z = a[0] * b[3] + a[1] * b[2] - a[2] * b[1] + a[3] * b[0]
        return floatArrayOf(w, x, y, z)
    }
}
