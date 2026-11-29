package com.camtrackvr.phonehmd

import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaCodecList
import android.media.MediaFormat
import android.media.Image
import android.view.Surface
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.nio.ByteBuffer
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.random.Random

/** Surface-input AVC encoder and RFC 6184 RTP packet sender for the POV stream. */
class H264RtpStreamer(
    private val width: Int,
    private val height: Int,
    private val host: String,
    private val port: Int = DEFAULT_PORT,
    private val onStatus: (String) -> Unit,
) {
    private val running = AtomicBoolean(false)
    private var codec: MediaCodec? = null
    private var inputSurface: Surface? = null
    private var inputColorFormat: Int? = null
    private var socket: DatagramSocket? = null
    private var destination: InetAddress? = null
    private var worker: Thread? = null
    private var sequence = Random.nextInt(0x10000)
    private val ssrc = Random.nextInt()
    private var timestampOffset = Random.nextLong(0x1_0000_0000L)

    val usesSurfaceInput: Boolean
        get() = inputSurface != null

    fun start(): Surface? {
        require(width > 0 && height > 0 && width % 2 == 0 && height % 2 == 0) {
            "H.264 size must be positive and even"
        }
        require(port in 1..65535) { "Invalid UDP port" }
        destination = InetAddress.getByName(host)
        socket = DatagramSocket().apply { sendBufferSize = 1 shl 20 }

        val encoderInfos = MediaCodecList(MediaCodecList.ALL_CODECS).codecInfos.filter { info ->
            info.isEncoder && info.supportedTypes.any { it.equals(MediaFormat.MIMETYPE_VIDEO_AVC, ignoreCase = true) }
        }
        val surfaceEncoders = encoderInfos.filter { info ->
            try {
                info.getCapabilitiesForType(MediaFormat.MIMETYPE_VIDEO_AVC).colorFormats
                    .contains(MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface)
            } catch (_: Exception) {
                false
            }
        }
        val failures = mutableListOf<String>()
        for (info in surfaceEncoders) {
            var candidate: MediaCodec? = null
            try {
                candidate = MediaCodec.createByCodecName(info.name)
                val format = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, width, height).apply {
                    setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface)
                    setInteger(MediaFormat.KEY_BIT_RATE, TARGET_BITRATE)
                    setInteger(MediaFormat.KEY_FRAME_RATE, TARGET_FPS)
                    setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, KEYFRAME_INTERVAL_SECONDS)
                }
                candidate.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
                inputSurface = candidate.createInputSurface()
                candidate.start()
                codec = candidate
                break
            } catch (error: Exception) {
                failures += "${info.name}: ${error.message ?: error.javaClass.simpleName}"
                try { candidate?.reset() } catch (_: Exception) {}
                try { candidate?.release() } catch (_: Exception) {}
            }
        }

        if (codec == null) {
            val byteBufferFormats = listOf(
                MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420Planar,
                MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420SemiPlanar,
                MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420Flexible,
            )
            for (info in encoderInfos) {
                val supported = try {
                    info.getCapabilitiesForType(MediaFormat.MIMETYPE_VIDEO_AVC).colorFormats.toSet()
                } catch (_: Exception) {
                    emptySet()
                }
                val formatCode = byteBufferFormats.firstOrNull { it in supported } ?: continue
                var candidate: MediaCodec? = null
                try {
                    candidate = MediaCodec.createByCodecName(info.name)
                    val format = createVideoFormat(formatCode)
                    candidate.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
                    candidate.start()
                    codec = candidate
                    inputColorFormat = formatCode
                    onStatus("Encoder ${info.name} usando entrada YUV (modo compatível)")
                    break
                } catch (error: Exception) {
                    failures += "${info.name}/0x${formatCode.toString(16)}: ${error.message ?: error.javaClass.simpleName}"
                    try { candidate?.reset() } catch (_: Exception) {}
                    try { candidate?.release() } catch (_: Exception) {}
                }
            }
        }
        if (codec == null) {
            cleanup()
            val formats = encoderInfos.joinToString("; ") { info ->
                val supported = try {
                    info.getCapabilitiesForType(MediaFormat.MIMETYPE_VIDEO_AVC).colorFormats
                        .joinToString(prefix = "[", postfix = "]") { "0x${it.toString(16)}" }
                } catch (_: Exception) {
                    "[capabilities unavailable]"
                }
                "${info.name} $supported"
            }
            throw IllegalStateException(
                "Nenhum encoder AVC compatível com superfície nem YUV por buffer. Surface candidates: ${surfaceEncoders.map { it.name }}; " +
                    "attempts: ${failures.joinToString()}; advertised encoders: $formats"
            )
        }

        running.set(true)
        worker = Thread(::drainOutput, "CamTrackVR-H264-RTP").apply {
            isDaemon = true
            start()
        }
        val inputMode = if (usesSurfaceInput) "superfície" else "YUV"
        onStatus("Encoder H.264 ativo ($inputMode): ${width}×${height}, ${TARGET_FPS} FPS → UDP $port")
        return inputSurface
    }

    private fun createVideoFormat(colorFormat: Int): MediaFormat =
        MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, width, height).apply {
            setInteger(MediaFormat.KEY_COLOR_FORMAT, colorFormat)
            setInteger(MediaFormat.KEY_BIT_RATE, TARGET_BITRATE)
            setInteger(MediaFormat.KEY_FRAME_RATE, TARGET_FPS)
            setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, KEYFRAME_INTERVAL_SECONDS)
        }

    /** Feed Camera2 YUV_420_888 frames into an encoder that lacks Surface input. */
    fun submitImage(image: Image) {
        val colorFormat = inputColorFormat ?: return
        val activeCodec = codec ?: return
        if (image.width != width || image.height != height) return
        try {
            val inputIndex = activeCodec.dequeueInputBuffer(0)
            if (inputIndex < 0) return // Drop stale camera frames instead of building latency.
            val timestampUs = image.timestamp / 1_000L
            if (colorFormat == MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420Flexible) {
                val inputImage = activeCodec.getInputImage(inputIndex)
                if (inputImage == null) {
                    activeCodec.queueInputBuffer(inputIndex, 0, 0, timestampUs, 0)
                    return
                }
                copyYuvImage(image, inputImage)
                activeCodec.queueInputBuffer(inputIndex, 0, width * height * 3 / 2, timestampUs, 0)
            } else {
                val inputBuffer = activeCodec.getInputBuffer(inputIndex) ?: return
                inputBuffer.clear()
                writeYuvBuffer(image, inputBuffer, colorFormat)
                val size = inputBuffer.position()
                inputBuffer.flip()
                activeCodec.queueInputBuffer(inputIndex, 0, size, timestampUs, 0)
            }
        } catch (error: Exception) {
            onStatus("Falha ao entregar quadro YUV ao encoder: ${error.message ?: error.javaClass.simpleName}")
        }
    }

    private fun writeYuvBuffer(image: Image, output: ByteBuffer, colorFormat: Int) {
        val yPlane = image.planes[0]
        val uPlane = image.planes[1]
        val vPlane = image.planes[2]
        for (row in 0 until height) for (column in 0 until width) {
            output.put(sample(yPlane, column, row))
        }
        val chromaWidth = width / 2
        val chromaHeight = height / 2
        when (colorFormat) {
            MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420Planar -> {
                for (row in 0 until chromaHeight) for (column in 0 until chromaWidth) output.put(sample(uPlane, column, row))
                for (row in 0 until chromaHeight) for (column in 0 until chromaWidth) output.put(sample(vPlane, column, row))
            }
            MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420SemiPlanar -> {
                for (row in 0 until chromaHeight) for (column in 0 until chromaWidth) {
                    output.put(sample(uPlane, column, row))
                    output.put(sample(vPlane, column, row))
                }
            }
        }
    }

    private fun copyYuvImage(source: Image, destination: Image) {
        for (planeIndex in 0..2) {
            val sourcePlane = source.planes[planeIndex]
            val destinationPlane = destination.planes[planeIndex]
            val planeWidth = if (planeIndex == 0) width else width / 2
            val planeHeight = if (planeIndex == 0) height else height / 2
            val sourceBuffer = sourcePlane.buffer
            val destinationBuffer = destinationPlane.buffer
            val sourceStart = sourceBuffer.position()
            val destinationStart = destinationBuffer.position()
            for (row in 0 until planeHeight) for (column in 0 until planeWidth) {
                val src = sourceStart + row * sourcePlane.rowStride + column * sourcePlane.pixelStride
                val dst = destinationStart + row * destinationPlane.rowStride + column * destinationPlane.pixelStride
                destinationBuffer.put(dst, sourceBuffer.get(src))
            }
        }
    }

    private fun sample(plane: Image.Plane, x: Int, y: Int): Byte {
        val buffer = plane.buffer
        return buffer.get(buffer.position() + y * plane.rowStride + x * plane.pixelStride)
    }

    private fun drainOutput() {
        val info = MediaCodec.BufferInfo()
        var lastReportMs = System.currentTimeMillis()
        var frames = 0
        var bytes = 0L
        try {
            while (running.get()) {
                val activeCodec = codec ?: break
                val index = activeCodec.dequeueOutputBuffer(info, OUTPUT_TIMEOUT_US)
                when {
                    index == MediaCodec.INFO_TRY_AGAIN_LATER -> Unit
                    index == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED -> {
                        val outputFormat = activeCodec.outputFormat
                        for (key in listOf("csd-0", "csd-1")) {
                            outputFormat.getByteBuffer(key)?.let { csd ->
                                val data = csd.toByteArray()
                                if (data.isNotEmpty()) bytes += packetize(data, timestampOffset, true)
                            }
                        }
                    }
                    index >= 0 -> {
                        val output = activeCodec.getOutputBuffer(index)
                        if (output != null && info.size > 0) {
                            val data = output.toByteArray(info.offset, info.size)
                            val codecConfig = info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG != 0
                            val timestamp = if (info.presentationTimeUs >= 0) {
                                (info.presentationTimeUs * RTP_CLOCK_RATE / 1_000_000L + timestampOffset) and RTP_TIMESTAMP_MASK
                            } else timestampOffset
                            bytes += packetize(data, timestamp, true)
                            if (!codecConfig) frames++
                        }
                        val eos = info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0
                        activeCodec.releaseOutputBuffer(index, false)
                        if (eos) break
                    }
                }
                val now = System.currentTimeMillis()
                if (now - lastReportMs >= STATUS_INTERVAL_MS) {
                    val elapsedSeconds = (now - lastReportMs) / 1000.0
                    val fps = (frames / elapsedSeconds).toInt()
                    val kbps = (bytes * 8 / elapsedSeconds / 1000).toInt()
                    onStatus("Vídeo POV: $fps FPS · $kbps kbit/s · UDP $port")
                    frames = 0
                    bytes = 0
                    lastReportMs = now
                }
            }
        } catch (error: Exception) {
            if (running.get()) onStatus("Falha no envio H.264: ${error.message}")
        }
    }

    /** Returns transmitted RTP bytes for simple bitrate diagnostics. */
    private fun packetize(accessUnit: ByteArray, timestamp: Long, markLastNal: Boolean): Long {
        val nals = splitNals(accessUnit)
        var sent = 0L
        nals.forEachIndexed { index, nal ->
            if (nal.isNotEmpty()) {
                sent += sendNal(nal, timestamp, markLastNal && index == nals.lastIndex)
            }
        }
        return sent
    }

    private fun sendNal(nal: ByteArray, timestamp: Long, markLast: Boolean): Long {
        if (nal.size <= MAX_RTP_PAYLOAD) {
            sendRtp(nal, timestamp, markLast)
            return RTP_HEADER_SIZE.toLong() + nal.size
        }
        if (nal.isEmpty()) return 0
        val nalHeader = nal[0].toInt() and 0xff
        val fuIndicator = (nalHeader and 0xe0) or FU_A_TYPE
        val nalType = nalHeader and 0x1f
        var offset = 1
        var total = 0L
        while (offset < nal.size) {
            val chunkSize = minOf(MAX_RTP_PAYLOAD - FU_HEADER_SIZE, nal.size - offset)
            val first = offset == 1
            val last = offset + chunkSize == nal.size
            val payload = ByteArray(FU_HEADER_SIZE + chunkSize)
            payload[0] = fuIndicator.toByte()
            payload[1] = (nalType or (if (first) FU_START else 0) or (if (last) FU_END else 0)).toByte()
            nal.copyInto(payload, FU_HEADER_SIZE, offset, offset + chunkSize)
            sendRtp(payload, timestamp, markLast && last)
            total += RTP_HEADER_SIZE + payload.size
            offset += chunkSize
        }
        return total
    }

    private fun sendRtp(payload: ByteArray, timestamp: Long, marker: Boolean) {
        val packet = ByteArray(RTP_HEADER_SIZE + payload.size)
        packet[0] = 0x80.toByte() // RTP v2, no CSRC/extension
        packet[1] = ((if (marker) 0x80 else 0) or H264_PAYLOAD_TYPE).toByte()
        packet[2] = (sequence ushr 8).toByte()
        packet[3] = sequence.toByte()
        sequence = (sequence + 1) and 0xffff
        packet[4] = (timestamp ushr 24).toByte()
        packet[5] = (timestamp ushr 16).toByte()
        packet[6] = (timestamp ushr 8).toByte()
        packet[7] = timestamp.toByte()
        packet[8] = (ssrc ushr 24).toByte()
        packet[9] = (ssrc ushr 16).toByte()
        packet[10] = (ssrc ushr 8).toByte()
        packet[11] = ssrc.toByte()
        payload.copyInto(packet, RTP_HEADER_SIZE)
        val target = destination ?: return
        socket?.send(DatagramPacket(packet, packet.size, target, port))
    }

    private fun splitNals(data: ByteArray): List<ByteArray> {
        val starts = mutableListOf<Pair<Int, Int>>()
        var index = 0
        while (index + 3 <= data.size) {
            when {
                index + 4 <= data.size && data[index] == 0.toByte() && data[index + 1] == 0.toByte() &&
                    data[index + 2] == 0.toByte() && data[index + 3] == 1.toByte() -> {
                    starts += index to 4
                    index += 4
                }
                data[index] == 0.toByte() && data[index + 1] == 0.toByte() && data[index + 2] == 1.toByte() -> {
                    starts += index to 3
                    index += 3
                }
                else -> index++
            }
        }
        if (starts.isNotEmpty()) {
            return starts.mapIndexedNotNull { i, (position, prefixSize) ->
                val from = position + prefixSize
                val end = if (i + 1 < starts.size) starts[i + 1].first else data.size
                var trimmedEnd = end
                while (trimmedEnd > from && data[trimmedEnd - 1] == 0.toByte()) trimmedEnd--
                if (trimmedEnd > from) data.copyOfRange(from, trimmedEnd) else null
            }
        }
        val lengthPrefixed = parseLengthPrefixed(data)
        return lengthPrefixed ?: listOf(data)
    }

    private fun parseLengthPrefixed(data: ByteArray): List<ByteArray>? {
        val nals = mutableListOf<ByteArray>()
        var offset = 0
        while (offset + 4 <= data.size) {
            val length = ((data[offset].toInt() and 0xff) shl 24) or
                ((data[offset + 1].toInt() and 0xff) shl 16) or
                ((data[offset + 2].toInt() and 0xff) shl 8) or
                (data[offset + 3].toInt() and 0xff)
            offset += 4
            if (length <= 0 || length > data.size - offset) return null
            nals += data.copyOfRange(offset, offset + length)
            offset += length
        }
        return nals.takeIf { it.isNotEmpty() && offset == data.size }
    }

    fun stop() {
        if (!running.getAndSet(false) && codec == null) return
        try {
            codec?.signalEndOfInputStream()
        } catch (_: Exception) {
        }
        worker?.join(STOP_JOIN_MS)
        worker = null
        cleanup()
        onStatus("Envio de vídeo parado")
    }

    private fun cleanup() {
        try { codec?.stop() } catch (_: Exception) {}
        try { codec?.release() } catch (_: Exception) {}
        codec = null
        inputSurface?.release()
        inputSurface = null
        inputColorFormat = null
        socket?.close()
        socket = null
        destination = null
    }

    private fun ByteBuffer.toByteArray(offset: Int = position(), length: Int = remaining()): ByteArray {
        val copy = duplicate()
        copy.position(offset)
        copy.limit(offset + length)
        return ByteArray(length).also(copy::get)
    }

    companion object {
        const val DEFAULT_PORT = 9005
        private const val TARGET_BITRATE = 1_200_000
        private const val TARGET_FPS = 20
        private const val KEYFRAME_INTERVAL_SECONDS = 1
        private const val RTP_CLOCK_RATE = 90_000L
        private const val RTP_TIMESTAMP_MASK = 0xffff_ffffL
        private const val H264_PAYLOAD_TYPE = 96
        private const val RTP_HEADER_SIZE = 12
        private const val MAX_RTP_PAYLOAD = 1188
        private const val FU_HEADER_SIZE = 2
        private const val FU_A_TYPE = 28
        private const val FU_START = 0x80
        private const val FU_END = 0x40
        private const val OUTPUT_TIMEOUT_US = 10_000L
        private const val STATUS_INTERVAL_MS = 1000L
        private const val STOP_JOIN_MS = 400L
    }
}
