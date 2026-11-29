package com.camtrackvr.phonehmd

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Matrix
import android.graphics.ImageFormat
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.media.ImageReader
import android.os.Handler
import android.os.HandlerThread
import android.util.Size
import android.view.Surface
import android.view.TextureView
import java.util.Locale
import kotlin.math.atan
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.PI

data class CameraOption(
    val id: String,
    val label: String,
    val details: String,
    val sensorOrientation: Int,
    val previewSize: Size,
) {
    override fun toString(): String = label
}

/** Camera2 enumeration and low-latency preview, kept separate from pose/network code. */
class Camera2Preview(
    context: Context,
    private val textureView: TextureView,
    private val onStatus: (String) -> Unit,
) {
    private val cameraManager = context.getSystemService(Context.CAMERA_SERVICE) as CameraManager
    private val thread = HandlerThread("CamTrackVR-Camera2").apply { start() }
    private val handler = Handler(thread.looper)
    private var device: CameraDevice? = null
    private var session: CameraCaptureSession? = null
    private var previewSurface: Surface? = null
    private var activeOption: CameraOption? = null
    private var videoStreamer: H264RtpStreamer? = null
    private var videoImageReader: ImageReader? = null
    private var sessionGeneration = 0
    private var closed = false

    val isStreaming: Boolean
        get() = videoStreamer != null

    fun enumerate(): List<CameraOption> {
        val publicIds = cameraManager.cameraIdList.toSet()
        // Xiaomi/Qualcomm devices may expose auxiliary Camera2 IDs outside cameraIdList.
        // CamX uses the same bounded probe pattern for IDs 0..31.
        val candidateIds = (publicIds + (0..31).map { it.toString() })
            .sortedWith(compareBy<String> { it.toIntOrNull() ?: Int.MAX_VALUE }.thenBy { it })
        val found = candidateIds.mapNotNull { id ->
            try {
                id to cameraManager.getCameraCharacteristics(id)
            } catch (_: Exception) {
                null
            }
        }
        val mainBackFocal = found.firstOrNull { (id, chars) ->
            id == "0" && chars.get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_BACK
        }?.second?.get(CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS)?.firstOrNull()
        val probableUltraWideId = found.mapNotNull { (id, chars) ->
            val auxiliary = id !in setOf("0", "1")
            val facing = chars.get(CameraCharacteristics.LENS_FACING)
            val focal = chars.get(CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS)?.firstOrNull()
            val sensorSize = chars.get(CameraCharacteristics.SENSOR_INFO_PHYSICAL_SIZE)
            val horizontalFov = if (focal != null && focal > 0f && sensorSize != null) {
                2.0 * atan(sensorSize.width.toDouble() / (2.0 * focal)) * 180.0 / PI
            } else null
            if (auxiliary && facing == CameraCharacteristics.LENS_FACING_BACK && horizontalFov != null && horizontalFov >= 80.0) {
                id to horizontalFov
            } else null
        }.maxByOrNull { it.second }?.first

        return found.mapNotNull { (id, characteristics) ->
            val map = characteristics.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
            val sizes = map?.getOutputSizes(android.graphics.SurfaceTexture::class.java) ?: return@mapNotNull null
            if (sizes.isEmpty()) return@mapNotNull null

            val previewSize = choosePreviewSize(sizes)
            val facing = when (characteristics.get(CameraCharacteristics.LENS_FACING)) {
                CameraCharacteristics.LENS_FACING_FRONT -> "frontal"
                CameraCharacteristics.LENS_FACING_BACK -> "traseira"
                CameraCharacteristics.LENS_FACING_EXTERNAL -> "externa"
                else -> "desconhecida"
            }
            val auxiliary = id !in publicIds || id !in setOf("0", "1")
            val orientation = characteristics.get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 0
            val focalLengths = characteristics.get(CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS)
            val focusDistance = characteristics.get(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE)
            val sensorSize = characteristics.get(CameraCharacteristics.SENSOR_INFO_PHYSICAL_SIZE)
            val horizontalFov = if (sensorSize != null && focalLengths != null && focalLengths.isNotEmpty() && focalLengths[0] > 0f) {
                2.0 * atan(sensorSize.width.toDouble() / (2.0 * focalLengths[0])) * 180.0 / PI
            } else null
            val physicalIds = if (android.os.Build.VERSION.SDK_INT >= 28) {
                characteristics.physicalCameraIds.sorted().joinToString().ifEmpty { "nenhum" }
            } else {
                "API < 28"
            }
            val sizesText = sizes.sortedByDescending { it.width * it.height }
                .take(6).joinToString { "${it.width}×${it.height}" }
            val focalText = focalLengths?.joinToString { String.format(Locale.US, "%.2f mm", it) } ?: "n/d"
            val zoomRatio = if (mainBackFocal != null && mainBackFocal > 0f) {
                focalLengths?.firstOrNull()?.div(mainBackFocal)
            } else null
            val focusText = focusDistance?.let { if (it <= 0f) "fixo/sem foco próximo" else "até %.2f D".format(Locale.US, it) } ?: "n/d"
            val lensLabel = when {
                id == probableUltraWideId -> "AUX · ultra-wide"
                auxiliary -> "AUX · lente auxiliar"
                else -> facing
            }
            CameraOption(
                id = id,
                label = "ID $id · $lensLabel · ${previewSize.width}×${previewSize.height}",
                details = "Camera2 ID: $id (${if (id in publicIds) "público" else "auxiliar oculto"}) | lente: $facing | orientação: ${orientation}°\n" +
                    "distância focal: $focalText | sensor: ${sensorSize?.let { "%.2f×%.2f mm".format(Locale.US, it.width, it.height) } ?: "n/d"} | FOV horizontal aprox.: ${horizontalFov?.let { "%.0f°".format(Locale.US, it) } ?: "n/d"}\n" +
                    "razão focal vs principal: ${zoomRatio?.let { "%.2f×".format(Locale.US, it) } ?: "n/d"} | foco mínimo: $focusText\n" +
                    "saídas disponíveis: $sizesText\nIDs físicos associados: $physicalIds",
                sensorOrientation = orientation,
                previewSize = previewSize,
            )
        }
    }

    @SuppressLint("MissingPermission")
    fun open(option: CameraOption) {
        closeCamera()
        activeOption = option
        if (!textureView.isAvailable) {
            textureView.surfaceTextureListener = object : TextureView.SurfaceTextureListener {
                override fun onSurfaceTextureAvailable(surface: android.graphics.SurfaceTexture, width: Int, height: Int) {
                    textureView.surfaceTextureListener = null
                    open(option)
                }
                override fun onSurfaceTextureSizeChanged(surface: android.graphics.SurfaceTexture, width: Int, height: Int) {
                    configureTransform(option)
                }
                override fun onSurfaceTextureDestroyed(surface: android.graphics.SurfaceTexture): Boolean = true
                override fun onSurfaceTextureUpdated(surface: android.graphics.SurfaceTexture) = Unit
            }
            onStatus("Aguardando superfície de prévia…")
            return
        }

        try {
            cameraManager.openCamera(option.id, object : CameraDevice.StateCallback() {
                override fun onOpened(camera: CameraDevice) {
                    if (closed) {
                        camera.close()
                        return
                    }
                    device = camera
                    startPreview(camera, option)
                }

                override fun onDisconnected(camera: CameraDevice) {
                    camera.close()
                    if (device === camera) device = null
                    onStatus("Câmera ${option.id} desconectada")
                }

                override fun onError(camera: CameraDevice, error: Int) {
                    camera.close()
                    if (device === camera) device = null
                    onStatus("Falha ao abrir câmera ${option.id} (erro $error). Pode estar bloqueada pelo fabricante.")
                }
            }, handler)
            onStatus("Abrindo câmera ${option.id}…")
        } catch (error: Exception) {
            onStatus("Não foi possível abrir câmera ${option.id}: ${error.message}")
        }
    }

    private fun startPreview(camera: CameraDevice, option: CameraOption) {
        val texture = textureView.surfaceTexture ?: run {
            onStatus("Superfície de prévia indisponível")
            return
        }
        texture.setDefaultBufferSize(option.previewSize.width, option.previewSize.height)
        configureTransform(option)
        val surface = Surface(texture)
        previewSurface = surface
        configureCaptureSession(camera, option, emptyList())
    }

    private fun configureCaptureSession(camera: CameraDevice, option: CameraOption, extraSurfaces: List<Surface>) {
        val preview = previewSurface ?: run {
            onStatus("Superfície de prévia indisponível")
            return
        }
        session?.close()
        session = null
        val generation = ++sessionGeneration
        val outputs = listOf(preview) + extraSurfaces
        try {
            val request = camera.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply {
                outputs.forEach(::addTarget)
                set(CaptureRequest.CONTROL_MODE, CaptureRequest.CONTROL_MODE_AUTO)
                set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_VIDEO)
                set(CaptureRequest.CONTROL_AE_MODE, CaptureRequest.CONTROL_AE_MODE_ON)
            }
            camera.createCaptureSession(outputs, object : CameraCaptureSession.StateCallback() {
                override fun onConfigured(configured: CameraCaptureSession) {
                    if (closed || device !== camera || generation != sessionGeneration) {
                        configured.close()
                        return
                    }
                    session = configured
                    try {
                        configured.setRepeatingRequest(request.build(), null, handler)
                        if (videoStreamer != null) {
                            onStatus("Vídeo da câmera ${option.id} enviado por RTP/UDP ${H264RtpStreamer.DEFAULT_PORT}")
                        } else {
                            onStatus("Prévia ativa: câmera ${option.id}, ${option.previewSize.width}×${option.previewSize.height}")
                        }
                    } catch (error: Exception) {
                        onStatus("Erro ao iniciar prévia: ${error.message}")
                    }
                }

                override fun onConfigureFailed(configured: CameraCaptureSession) {
                    configured.close()
                    if (extraSurfaces.isNotEmpty()) {
                        videoStreamer?.stop()
                        videoStreamer = null
                        closeVideoImageReader()
                        onStatus("A câmera recusou prévia + encoder; vídeo parado, prévia local será mantida")
                        configureCaptureSession(camera, option, emptyList())
                    } else {
                        onStatus("A câmera ${option.id} recusou a configuração da prévia")
                    }
                }
            }, handler)
        } catch (error: Exception) {
            if (extraSurfaces.isNotEmpty()) {
                videoStreamer?.stop()
                videoStreamer = null
                closeVideoImageReader()
                onStatus("Falha ao configurar encoder: ${error.message}; mantendo prévia local")
                configureCaptureSession(camera, option, emptyList())
            } else {
                onStatus("Erro ao configurar prévia: ${error.message}")
            }
        }
    }

    fun startVideoStreaming(host: String, port: Int = H264RtpStreamer.DEFAULT_PORT): Boolean {
        if (videoStreamer != null) return true
        val camera = device
        val option = activeOption
        if (camera == null || option == null || previewSurface == null) {
            onStatus("Selecione uma câmera e aguarde a prévia antes de iniciar o envio")
            return false
        }
        return try {
            val streamer = H264RtpStreamer(
                option.previewSize.width,
                option.previewSize.height,
                host.trim(),
                port,
                onStatus,
            )
            val encoderSurface = streamer.start()
            videoStreamer = streamer
            val outputSurface = if (encoderSurface != null) {
                encoderSurface
            } else {
                val reader = ImageReader.newInstance(
                    option.previewSize.width,
                    option.previewSize.height,
                    ImageFormat.YUV_420_888,
                    2,
                )
                videoImageReader = reader
                reader.setOnImageAvailableListener({ source ->
                    val image = source.acquireLatestImage() ?: return@setOnImageAvailableListener
                    try {
                        videoStreamer?.submitImage(image)
                    } finally {
                        image.close()
                    }
                }, handler)
                reader.surface
            }
            configureCaptureSession(camera, option, listOf(outputSurface))
            true
        } catch (error: Exception) {
            videoStreamer?.stop()
            videoStreamer = null
            closeVideoImageReader()
            onStatus("Não foi possível iniciar o vídeo: ${error.message}")
            false
        }
    }

    fun stopVideoStreaming() {
        val streamer = videoStreamer ?: return
        videoStreamer = null
        session?.close()
        session = null
        sessionGeneration++
        closeVideoImageReader()
        streamer.stop()
        val camera = device
        val option = activeOption
        if (camera != null && option != null && previewSurface != null) {
            configureCaptureSession(camera, option, emptyList())
        }
    }

    private fun choosePreviewSize(sizes: Array<Size>): Size {
        val viewRatio = if (textureView.height > 0 && textureView.width > 0) {
            textureView.width.toDouble() / textureView.height
        } else {
            16.0 / 9.0
        }
        return sizes.minByOrNull { size ->
            val ratioError = abs(size.width.toDouble() / size.height - viewRatio)
            val resolutionPenalty = abs(size.width * size.height - 1280 * 720).toDouble() / (1280 * 720)
            ratioError * 5.0 + resolutionPenalty
        } ?: Size(640, 480)
    }

    private fun configureTransform(option: CameraOption) {
        val width = textureView.width.toFloat()
        val height = textureView.height.toFloat()
        if (width <= 0f || height <= 0f) return
        val displayRotation = textureView.display?.rotation ?: Surface.ROTATION_0
        val displayDegrees = displayRotation * 90
        val isFront = try {
            cameraManager.getCameraCharacteristics(option.id)
                .get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_FRONT
        } catch (_: Exception) {
            false
        }
        val sign = if (isFront) 1 else -1
        val relativeRotation = (option.sensorOrientation - displayDegrees * sign + 360) % 360
        val rotationRequired = relativeRotation % 180 != 0
        val previewWidth = option.previewSize.width.toFloat()
        val previewHeight = option.previewSize.height.toFloat()
        val scaleX: Float
        val scaleY: Float
        if (option.sensorOrientation == 0) {
            scaleX = if (!rotationRequired) width / previewHeight else width / previewWidth
            scaleY = if (!rotationRequired) height / previewWidth else height / previewHeight
        } else {
            scaleX = if (rotationRequired) width / previewHeight else width / previewWidth
            scaleY = if (rotationRequired) height / previewWidth else height / previewHeight
        }
        val fillScale = max(scaleX, scaleY)
        val matrix = Matrix()
        val centerX = width / 2f
        val centerY = height / 2f
        if (rotationRequired) {
            matrix.setScale(1f / scaleX * fillScale, 1f / scaleY * fillScale, centerX, centerY)
        } else {
            matrix.setScale(
                height / width / scaleY * fillScale,
                width / height / scaleX * fillScale,
                centerX,
                centerY,
            )
        }
        // TextureView already compensates for sensor orientation; this corrects display rotation.
        matrix.postRotate(-displayDegrees.toFloat(), centerX, centerY)
        textureView.setTransform(matrix)
    }

    fun closeCamera() {
        sessionGeneration++
        session?.close()
        session = null
        closeVideoImageReader()
        videoStreamer?.stop()
        videoStreamer = null
        device?.close()
        device = null
        previewSurface?.release()
        previewSurface = null
        activeOption = null
    }

    private fun releaseSurface(surface: Surface) {
        surface.release()
        if (previewSurface === surface) previewSurface = null
    }

    private fun closeVideoImageReader() {
        videoImageReader?.setOnImageAvailableListener(null, null)
        videoImageReader?.close()
        videoImageReader = null
    }

    fun shutdown() {
        closed = true
        closeCamera()
        thread.quitSafely()
    }

}
