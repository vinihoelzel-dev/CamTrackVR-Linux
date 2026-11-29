package com.camtrackvr.phonehmd

import android.app.Activity
import android.graphics.Color
import android.opengl.GLSurfaceView
import android.os.Bundle
import android.view.Gravity
import android.view.Surface
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import java.util.Locale

/**
 * Fullscreen side-by-side stereo/lens test screen for the Shinecon G06.
 *
 * This screen is a diagnostic tool: it renders the local test pattern or the
 * H.264/RTP stream sent by the PC test sender. The immersive day-to-day mode
 * is [HmdActivity].
 */
class StereoTestActivity : Activity() {
    private lateinit var renderer: StereoRenderer
    private lateinit var readout: TextView
    private lateinit var controls: LinearLayout
    private var receiver: RtpH264Receiver? = null
    private var decoderSurface: Surface? = null
    private lateinit var streamButton: Button

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        window.decorView.systemUiVisibility = (
            View.SYSTEM_UI_FLAG_FULLSCREEN or
                View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or
                View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN or
                View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION or
                View.SYSTEM_UI_FLAG_LAYOUT_STABLE
            )

        val glView = GLSurfaceView(this).apply {
            setEGLContextClientVersion(2)
            renderer = StereoRenderer { surfaceTexture ->
                runOnUiThread { onSurfaceReady(surfaceTexture) }
            }
            setRenderer(renderer)
            renderMode = GLSurfaceView.RENDERMODE_CONTINUOUSLY
        }
        readout = TextView(this).apply {
            setTextColor(Color.WHITE)
            textSize = 15f
            setPadding(18, 12, 18, 12)
            setBackgroundColor(0x99000000.toInt())
            text = "ESQ. vermelho  |  DIR. azul\nSeparação: 4.5%  ·  correção: 0.15"
        }
        controls = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            setPadding(8, 4, 8, 4)
            setBackgroundColor(0x99000000.toInt())
        }
        controls.addView(adjustButton("Sep −") { renderer.adjustSeparation(-0.005f); updateReadout() })
        controls.addView(adjustButton("Sep +") { renderer.adjustSeparation(0.005f); updateReadout() })
        controls.addView(adjustButton("Dist −") { renderer.adjustDistortion(-0.05f); updateReadout() })
        controls.addView(adjustButton("Dist +") { renderer.adjustDistortion(0.05f); updateReadout() })
        controls.addView(adjustButton("Zoom −") { renderer.adjustZoom(-0.05f); updateReadout() })
        controls.addView(adjustButton("Zoom +") { renderer.adjustZoom(0.05f); updateReadout() })
        streamButton = adjustButton("Receber PC") { toggleReceiver() }
        controls.addView(streamButton)
        controls.addView(adjustButton("Sair") { finish() })
        val root = FrameLayout(this).apply {
            addView(glView, FrameLayout.LayoutParams(-1, -1))
            addView(readout, FrameLayout.LayoutParams(-2, -2, Gravity.TOP or Gravity.CENTER_HORIZONTAL))
            addView(controls, FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM))
            setOnClickListener { toggleControls() }
        }
        setContentView(root)
    }

    private fun adjustButton(label: String, action: () -> Unit) = Button(this).apply {
        text = label
        textSize = 11f
        setPadding(6, 0, 6, 0)
        setOnClickListener { action() }
    }

    private fun toggleControls() {
        val visible = controls.visibility != View.VISIBLE
        controls.visibility = if (visible) View.VISIBLE else View.GONE
        readout.visibility = if (visible) View.VISIBLE else View.GONE
    }

    private fun updateReadout() {
        readout.text = String.format(
            Locale.US,
            "ESQ. vermelho  |  DIR. azul\nSeparação: %.1f%%  ·  k1: %.2f  ·  zoom: %.2fx",
            renderer.separation * 100f,
            renderer.distortionK1,
            renderer.zoom,
        )
    }

    private fun onSurfaceReady(texture: android.graphics.SurfaceTexture) {
        // A GL context loss recreates the SurfaceTexture; restart the receiver
        // on the new one instead of keeping a dead Surface.
        if (receiver != null) {
            stopReceiver()
            startReceiver()
        }
    }

    private fun toggleReceiver() {
        if (receiver != null) {
            stopReceiver()
            return
        }
        startReceiver()
    }

    private fun startReceiver() {
        val texture = renderer.surfaceTexture
        if (texture == null) {
            readout.text = "Inicializando OpenGL… tente novamente em um instante."
            return
        }
        val surface = Surface(texture)
        decoderSurface = surface
        try {
            val stream = RtpH264Receiver(
                host = "0.0.0.0",
                port = RtpH264Receiver.DEFAULT_PORT,
                surface = surface,
                onStatus = { message -> runOnUiThread { readout.text = message } },
                onStats = { stats -> runOnUiThread { showStats(stats) } },
                onVideoSize = { width, height -> renderer.setVideoSize(width, height) },
            )
            receiver = stream
            renderer.setVideoMode(true)
            stream.start()
            streamButton.text = "Parar PC"
            readout.text = "Aguardando vídeo H.264 do PC em UDP ${RtpH264Receiver.DEFAULT_PORT}"
        } catch (error: Exception) {
            decoderSurface?.release()
            decoderSurface = null
            receiver = null
            renderer.setVideoMode(false)
            streamButton.text = "Receber PC"
            readout.text = "Falha ao abrir UDP ${RtpH264Receiver.DEFAULT_PORT}: ${error.message}"
        }
    }

    private fun stopReceiver() {
        receiver?.stop()
        receiver = null
        decoderSurface?.release()
        decoderSurface = null
        renderer.setVideoMode(false)
        streamButton.text = "Receber PC"
        readout.text = "Recepção estéreo parada"
    }

    private fun showStats(stats: RtpH264Receiver.Stats) {
        val loss = if (stats.lostPackets > 0) " · perda ${stats.lostPackets}" else ""
        val keyframe = if (stats.waitingForKeyframe) " · keyframe…" else ""
        val age = if (stats.lastFrameAgeMs >= 0) " · frame ${stats.lastFrameAgeMs} ms" else ""
        readout.text = "${stats.width}x${stats.height} · ${stats.fps} FPS · " +
            "${stats.kbps} kbit/s · ${stats.packetsPerSecond} pkt/s$loss$keyframe$age"
    }

    override fun onPause() {
        if (receiver != null) stopReceiver()
        super.onPause()
    }
}
