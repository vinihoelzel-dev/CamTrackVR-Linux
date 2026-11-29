package com.camtrackvr.phonehmd

import android.Manifest
import android.app.Activity
import android.content.pm.PackageManager
import android.hardware.SensorManager
import android.os.Bundle
import android.view.Gravity
import android.view.Surface
import android.view.TextureView
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.TextView

class MainActivity : Activity() {
    private lateinit var status: TextView
    private lateinit var cameraStatus: TextView
    private lateinit var cameraDetails: TextView
    private lateinit var host: EditText
    private lateinit var startButton: Button
    private lateinit var videoButton: Button
    private lateinit var cameraPicker: Spinner
    private lateinit var cameraPreviewView: TextureView
    private lateinit var sensorSource: PoseSensorSource
    private lateinit var sender: UdpPoseClient
    private lateinit var cameraPreview: Camera2Preview
    private var cameras: List<CameraOption> = emptyList()
    private var senderIsRunning = false
    private var updatingCameraPicker = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val sensorManager = getSystemService(SENSOR_SERVICE) as SensorManager
        sender = UdpPoseClient { message -> runOnUiThread { status.text = message } }
        sensorSource = PoseSensorSource(sensorManager) { sender.submit(it) }
        buildScreen()
        cameraPreview = Camera2Preview(this, cameraPreviewView) { message ->
            runOnUiThread {
                cameraStatus.text = message
                if (::videoButton.isInitialized && !cameraPreview.isStreaming &&
                    (message.contains("vídeo parado") || message.startsWith("Falha") || message.startsWith("Não foi possível iniciar o vídeo"))) {
                    videoButton.text = "Enviar vídeo ao PC (UDP 9005)"
                }
            }
        }
    }

    private fun buildScreen() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(20, 16, 20, 16)
        }
        val controls = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(8, 0, 16, 0)
        }
        status = TextView(this).apply { text = "CamTrackVR: pose 3DOF"; textSize = 20f }
        host = EditText(this).apply {
            hint = "IP do PC (mesma rede Wi-Fi)"
            setSingleLine(true)
            inputType = android.text.InputType.TYPE_CLASS_TEXT or
                android.text.InputType.TYPE_TEXT_VARIATION_URI
            setText(
                getSharedPreferences(HmdActivity.PREFS, MODE_PRIVATE)
                    .getString(HmdActivity.KEY_HOST, ""),
            )
        }
        startButton = Button(this).apply {
            text = "Iniciar envio de pose"
            setOnClickListener { toggleSender() }
        }
        val recenter = Button(this).apply {
            text = "Recentralizar orientação"
            setOnClickListener {
                sensorSource.recenter()
                status.text = "Orientação recentralizada"
            }
        }
        val cameraTitle = TextView(this).apply {
            text = "Câmera Camera2"
            textSize = 18f
            setPadding(0, 10, 0, 0)
        }
        val stereoTest = Button(this).apply {
            text = "Abrir teste estéreo do Shinecon"
            setOnClickListener {
                startActivity(android.content.Intent(this@MainActivity, StereoTestActivity::class.java))
            }
        }
        val hmdMode = Button(this).apply {
            text = "Entrar no modo VR (HMD)"
            setOnClickListener { enterHmdMode() }
        }
        cameraPicker = Spinner(this)
        val refreshCameras = Button(this).apply {
            text = "Buscar câmeras / atualizar"
            setOnClickListener { requestCameraAccessAndEnumerate() }
        }
        videoButton = Button(this).apply {
            text = "Enviar vídeo ao PC (UDP 9005)"
            setOnClickListener { toggleVideoStream() }
        }
        cameraDetails = TextView(this).apply {
            text = "Toque em buscar para listar as câmeras acessíveis pelo Android."
            textSize = 12f
            setPadding(0, 4, 0, 4)
        }
        cameraStatus = TextView(this).apply {
            text = "Prévia desligada"
            textSize = 12f
        }
        controls.addView(status)
        controls.addView(host)
        controls.addView(startButton)
        controls.addView(recenter)
        controls.addView(stereoTest)
        controls.addView(hmdMode)
        controls.addView(cameraTitle)
        controls.addView(cameraPicker)
        controls.addView(refreshCameras)
        controls.addView(videoButton)
        val detailsScroll = ScrollView(this).apply {
            addView(cameraDetails)
        }
        controls.addView(detailsScroll, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f
        ))
        controls.addView(cameraStatus)
        root.addView(controls, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.MATCH_PARENT, 0.85f))

        cameraPreviewView = TextureView(this)
        root.addView(cameraPreviewView, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.MATCH_PARENT, 1.15f))
        setContentView(root)

        cameraPicker.onItemSelectedListener = object : android.widget.AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: android.widget.AdapterView<*>?, view: android.view.View?, position: Int, id: Long) {
                if (updatingCameraPicker || position !in cameras.indices) return
                val selected = cameras[position]
                cameraDetails.text = selected.details
                if (hasCameraPermission()) {
                    videoButton.text = "Enviar vídeo ao PC (UDP 9005)"
                    cameraPreview.open(selected)
                }
            }

            override fun onNothingSelected(parent: android.widget.AdapterView<*>?) = Unit
        }
    }

    private fun requestCameraAccessAndEnumerate() {
        if (!hasCameraPermission()) {
            requestPermissions(arrayOf(Manifest.permission.CAMERA), REQUEST_CAMERA)
            return
        }
        enumerateCameras()
    }

    private fun hasCameraPermission(): Boolean =
        checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED

    private fun enumerateCameras() {
        try {
            cameras = cameraPreview.enumerate()
            updatingCameraPicker = true
            cameraPicker.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item, cameras)
            updatingCameraPicker = false
            if (cameras.isEmpty()) {
                cameraDetails.text = "Nenhum ID de câmera Camera2 foi exposto pelo aparelho."
                cameraStatus.text = "Nenhuma câmera Camera2 disponível"
            } else {
                val preferredIndex = cameras.indexOfFirst { it.label.contains("ultra-wide") }.coerceAtLeast(0)
                cameraPicker.setSelection(preferredIndex)
                cameraDetails.text = "${cameras.size} câmera(s) encontrada(s).\n\n${cameras[preferredIndex].details}"
                cameraPreview.open(cameras[preferredIndex])
            }
        } catch (error: Exception) {
            updatingCameraPicker = false
            cameraStatus.text = "Falha ao enumerar câmeras: ${error.message}"
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQUEST_CAMERA) {
            if (grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED) enumerateCameras()
            else cameraStatus.text = "Permissão da câmera negada; a pose continua disponível."
        }
    }

    private fun toggleSender() {
        if (senderIsRunning) {
            sensorSource.stop()
            sender.stop()
            senderIsRunning = false
            startButton.text = "Iniciar envio de pose"
            return
        }
        if (!sensorSource.start(currentDisplayRotation())) {
            status.text = "Este aparelho não expõe um sensor de rotação compatível"
            return
        }
        if (!sender.start(host.text.toString(), 9004)) {
            sensorSource.stop()
            status.text = "Informe o IP do PC e confirme a porta 9004"
            return
        }
        senderIsRunning = true
        startButton.text = "Parar envio de pose"
        status.text = "Sensor: ${sensorSource.sensorName}"
        saveHost(host.text.toString())
    }

    private fun enterHmdMode() {
        val target = host.text.toString().trim()
        if (target.isBlank()) {
            status.text = "Informe o IP do PC para entrar no modo VR"
            return
        }
        saveHost(target)
        // Only one pose stream may reach the driver: stop the preview sender
        // before HmdActivity starts its own.
        if (senderIsRunning) {
            sensorSource.stop()
            sender.stop()
            senderIsRunning = false
            startButton.text = "Iniciar envio de pose"
        }
        startActivity(
            android.content.Intent(this, HmdActivity::class.java)
                .putExtra(HmdActivity.EXTRA_HOST, target),
        )
    }

    private fun saveHost(value: String) {
        getSharedPreferences(HmdActivity.PREFS, MODE_PRIVATE).edit()
            .putString(HmdActivity.KEY_HOST, value.trim())
            .apply()
    }

    private fun toggleVideoStream() {
        if (cameraPreview.isStreaming) {
            cameraPreview.stopVideoStreaming()
            videoButton.text = "Enviar vídeo ao PC (UDP 9005)"
            return
        }
        if (cameraPreview.startVideoStreaming(host.text.toString(), 9005)) {
            videoButton.text = "Parar vídeo para o PC"
            saveHost(host.text.toString())
        }
    }

    @Suppress("DEPRECATION")
    private fun currentDisplayRotation(): Int {
        return if (android.os.Build.VERSION.SDK_INT >= 30) {
            display?.rotation ?: Surface.ROTATION_0
        } else {
            windowManager.defaultDisplay.rotation
        }
    }

    override fun onResume() {
        super.onResume()
        if (::cameraPreview.isInitialized && hasCameraPermission() && cameras.isNotEmpty()) {
            val selected = cameraPicker.selectedItemPosition.coerceIn(cameras.indices)
            cameraPreview.open(cameras[selected])
        }
    }

    override fun onPause() {
        if (::cameraPreview.isInitialized) cameraPreview.closeCamera()
        if (::videoButton.isInitialized) videoButton.text = "Enviar vídeo ao PC (UDP 9005)"
        super.onPause()
    }

    override fun onDestroy() {
        if (::sensorSource.isInitialized) sensorSource.stop()
        if (::sender.isInitialized) sender.stop()
        if (::cameraPreview.isInitialized) cameraPreview.shutdown()
        super.onDestroy()
    }

    companion object {
        private const val REQUEST_CAMERA = 42
    }
}
