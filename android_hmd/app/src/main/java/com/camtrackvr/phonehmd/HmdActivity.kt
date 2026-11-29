package com.camtrackvr.phonehmd

import android.app.Activity
import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.hardware.SensorManager
import android.net.wifi.WifiManager
import android.opengl.GLSurfaceView
import android.os.Build
import android.os.Bundle
import android.view.Gravity
import android.view.Surface
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import java.util.Locale

/**
 * Immersive phone-HMD mode.
 *
 * Starts pose streaming and the RTP/H.264 stereo receiver automatically, then
 * renders both eyes fullscreen with adjustable lens pre-distortion. A single
 * tap shows/hides the diagnostics and optics controls; the overlay hides
 * itself shortly after start so it does not disturb the view inside the G06.
 */
class HmdActivity : Activity() {

    private lateinit var glView: GLSurfaceView
    private lateinit var renderer: StereoRenderer
    private lateinit var statsView: TextView
    private lateinit var controls: LinearLayout
    private lateinit var opticsLabel: TextView
    private lateinit var root: FrameLayout

    private var poseSource: PoseSensorSource? = null
    private var poseClient: UdpPoseClient? = null
    private var receiver: RtpH264Receiver? = null
    private var videoSurface: Surface? = null
    private var wifiLock: WifiManager.WifiLock? = null

    private var pcHost = ""
    private var videoPort = VIDEO_PORT_DEFAULT
    private var posePort = POSE_PORT_DEFAULT
    private var resumed = false
    private var overlayVisible = true
    private var statusMessage = ""
    private var lastStats: RtpH264Receiver.Stats? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        pcHost = intent.getStringExtra(EXTRA_HOST)
            ?: getSharedPreferences(PREFS, MODE_PRIVATE).getString(KEY_HOST, "")
            ?: ""
        videoPort = intent.getIntExtra(EXTRA_VIDEO_PORT, VIDEO_PORT_DEFAULT)
        posePort = intent.getIntExtra(EXTRA_POSE_PORT, POSE_PORT_DEFAULT)

        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        window.attributes = window.attributes.apply { screenBrightness = 1f }
        buildUi()
        enterImmersive()
        statusMessage = if (pcHost.isBlank()) {
            "IP do PC não configurado; pose desligada. Vídeo em UDP $videoPort."
        } else {
            "Aguardando vídeo do PC $pcHost em UDP $videoPort"
        }
        renderStats()
        hideOverlayLater()
    }

    private fun buildUi() {
        root = FrameLayout(this).apply {
            setBackgroundColor(Color.BLACK)
            setOnClickListener { setOverlayVisible(!overlayVisible) }
        }

        glView = GLSurfaceView(this).apply {
            setEGLContextClientVersion(2)
            renderer = StereoRenderer { surfaceTexture ->
                runOnUiThread { onSurfaceReady(surfaceTexture) }
            }
            setRenderer(renderer)
            renderMode = GLSurfaceView.RENDERMODE_CONTINUOUSLY
        }
        root.addView(glView, FrameLayout.LayoutParams(-1, -1))

        statsView = TextView(this).apply {
            setTextColor(Color.WHITE)
            textSize = 12f
            typeface = Typeface.MONOSPACE
            setPadding(20, 14, 20, 14)
            setBackgroundColor(0x99000000.toInt())
        }
        root.addView(
            statsView,
            FrameLayout.LayoutParams(-2, -2, Gravity.TOP or Gravity.START),
        )

        controls = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(12, 8, 12, 10)
            setBackgroundColor(0xAA000000.toInt())
        }
        val opticsRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        opticsRow.addView(adjustButton("Sep −") { renderer.adjustSeparation(-0.005f); renderStats() })
        opticsRow.addView(adjustButton("Sep +") { renderer.adjustSeparation(0.005f); renderStats() })
        opticsRow.addView(adjustButton("Dist −") { renderer.adjustDistortion(-0.05f); renderStats() })
        opticsRow.addView(adjustButton("Dist +") { renderer.adjustDistortion(0.05f); renderStats() })
        opticsRow.addView(adjustButton("Zoom −") { renderer.adjustZoom(-0.05f); renderStats() })
        opticsRow.addView(adjustButton("Zoom +") { renderer.adjustZoom(0.05f); renderStats() })
        controls.addView(opticsRow)

        val actionRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        actionRow.addView(adjustButton("Recentralizar") {
            poseSource?.recenter()
            statusMessage = "Orientação recentralizada"
            renderStats()
        })
        actionRow.addView(adjustButton("Óptica padrão") {
            renderer.resetOptics()
            renderStats()
        })
        actionRow.addView(adjustButton("Sair") { finish() })
        controls.addView(actionRow)

        opticsLabel = TextView(this).apply {
            setTextColor(0xFFB0BEC5.toInt())
            textSize = 11f
            gravity = Gravity.CENTER
        }
        controls.addView(opticsLabel)

        root.addView(
            controls,
            FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM),
        )
        setContentView(root)
    }

    private fun adjustButton(label: String, action: () -> Unit) = Button(this).apply {
        text = label
        textSize = 11f
        setPadding(8, 0, 8, 0)
        setOnClickListener { action() }
    }

    private fun setOverlayVisible(visible: Boolean) {
        overlayVisible = visible
        statsView.visibility = if (visible) View.VISIBLE else View.GONE
        controls.visibility = if (visible) View.VISIBLE else View.GONE
    }

    private fun hideOverlayLater() {
        root.postDelayed({ if (overlayVisible) setOverlayVisible(false) }, OVERLAY_AUTO_HIDE_MS)
    }

    private fun onSurfaceReady(texture: android.graphics.SurfaceTexture) {
        if (resumed) startReceiver()
    }

    override fun onResume() {
        super.onResume()
        resumed = true
        enterImmersive()
        acquireWifiLock()
        if (::glView.isInitialized) glView.onResume()
        startPose()
        if (renderer.surfaceTexture != null) startReceiver()
    }

    override fun onPause() {
        resumed = false
        stopReceiver()
        stopPose()
        if (::glView.isInitialized) glView.onPause()
        releaseWifiLock()
        super.onPause()
    }

    override fun onDestroy() {
        stopReceiver()
        stopPose()
        releaseWifiLock()
        super.onDestroy()
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) enterImmersive()
    }

    private fun startPose() {
        if (poseSource != null || pcHost.isBlank()) return
        val sensorManager = getSystemService(SENSOR_SERVICE) as SensorManager
        val client = UdpPoseClient { message ->
            runOnUiThread {
                statusMessage = message
                renderStats()
            }
        }
        val source = PoseSensorSource(sensorManager) { client.submit(it) }
        if (!source.start(currentDisplayRotation())) {
            statusMessage = "Este aparelho não expõe sensor de rotação"
            renderStats()
            return
        }
        if (!client.start(pcHost, posePort)) {
            source.stop()
            statusMessage = "Falha ao iniciar pose para $pcHost:$posePort"
            renderStats()
            return
        }
        poseSource = source
        poseClient = client
        statusMessage = "Pose: ${source.sensorName} → $pcHost:$posePort"
        renderStats()
    }

    private fun stopPose() {
        poseSource?.stop()
        poseSource = null
        poseClient?.stop()
        poseClient = null
    }

    private fun startReceiver() {
        val texture = renderer.surfaceTexture ?: return
        stopReceiver()
        val surface = Surface(texture)
        videoSurface = surface
        val stream = RtpH264Receiver(
            host = "0.0.0.0",
            port = videoPort,
            surface = surface,
            onStatus = { message ->
                runOnUiThread {
                    statusMessage = message
                    renderStats()
                }
            },
            onStats = { stats ->
                runOnUiThread {
                    lastStats = stats
                    renderStats()
                }
            },
            onVideoSize = { width, height -> renderer.setVideoSize(width, height) },
        )
        receiver = stream
        renderer.setVideoMode(true)
        stream.start()
    }

    private fun stopReceiver() {
        receiver?.stop()
        receiver = null
        videoSurface?.release()
        videoSurface = null
        renderer.setVideoMode(false)
        lastStats = null
    }

    private fun renderStats() {
        if (!::statsView.isInitialized) return
        val stats = lastStats
        val builder = StringBuilder()
        builder.append("PC ").append(if (pcHost.isBlank()) "—" else pcHost)
            .append(" · vídeo ").append(videoPort)
            .append(" · pose ").append(posePort)
        if (statusMessage.isNotBlank()) builder.append('\n').append(statusMessage)
        if (stats != null) {
            builder.append('\n')
                .append(stats.width).append('x').append(stats.height)
                .append(" · ").append(stats.fps).append(" FPS")
                .append(" · ").append(stats.kbps).append(" kbit/s")
                .append(" · ").append(stats.packetsPerSecond).append(" pkt/s")
            if (stats.lostPackets > 0) builder.append(" · perda ").append(stats.lostPackets)
            if (stats.waitingForKeyframe) builder.append(" · aguardando keyframe")
            if (stats.lastFrameAgeMs >= 0) builder.append(" · frame ").append(stats.lastFrameAgeMs).append(" ms")
        }
        statsView.text = builder.toString()
        opticsLabel.text = String.format(
            Locale.US,
            "separação %.1f%%  ·  distorção k1 %.2f  ·  zoom %.2fx",
            renderer.separation * 100f,
            renderer.distortionK1,
            renderer.zoom,
        )
    }

    private fun enterImmersive() {
        if (Build.VERSION.SDK_INT >= 30) {
            window.setDecorFitsSystemWindows(false)
            window.insetsController?.let { controller ->
                controller.hide(WindowInsets.Type.systemBars())
                controller.systemBarsBehavior =
                    WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            }
        } else {
            @Suppress("DEPRECATION")
            window.decorView.systemUiVisibility = (
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or
                    View.SYSTEM_UI_FLAG_FULLSCREEN or
                    View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or
                    View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN or
                    View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION or
                    View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                )
        }
    }

    private fun acquireWifiLock() {
        if (wifiLock != null) return
        val wifi = applicationContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
            ?: return
        val mode = if (Build.VERSION.SDK_INT >= 29) {
            WifiManager.WIFI_MODE_FULL_LOW_LATENCY
        } else {
            @Suppress("DEPRECATION")
            WifiManager.WIFI_MODE_FULL_HIGH_PERF
        }
        @Suppress("DEPRECATION")
        wifiLock = wifi.createWifiLock(mode, "CamTrackVR:HMD").apply {
            setReferenceCounted(false)
            acquire()
        }
    }

    private fun releaseWifiLock() {
        try { wifiLock?.release() } catch (_: Exception) {}
        wifiLock = null
    }

    @Suppress("DEPRECATION")
    private fun currentDisplayRotation(): Int {
        return if (Build.VERSION.SDK_INT >= 30) {
            display?.rotation ?: Surface.ROTATION_0
        } else {
            windowManager.defaultDisplay.rotation
        }
    }

    companion object {
        const val PREFS = "camtrackvr"
        const val KEY_HOST = "pc_host"
        const val EXTRA_HOST = "host"
        const val EXTRA_VIDEO_PORT = "video_port"
        const val EXTRA_POSE_PORT = "pose_port"
        const val VIDEO_PORT_DEFAULT = 9006
        const val POSE_PORT_DEFAULT = 9004
        private const val OVERLAY_AUTO_HIDE_MS = 6_000L
    }
}
