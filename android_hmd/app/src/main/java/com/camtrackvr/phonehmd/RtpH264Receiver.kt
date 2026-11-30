package com.camtrackvr.phonehmd

import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaCodecList
import android.media.MediaFormat
import android.os.Build
import android.os.SystemClock
import android.util.Log
import android.view.Surface
import java.io.ByteArrayOutputStream
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.SocketTimeoutException
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Receives RFC 6184 single-NAL/STAP-A/FU-A RTP packets and decodes the
 * side-by-side AVC stream directly to a Surface.
 *
 * Designed for wireless VR: bounded state, stale access units are dropped
 * instead of queued, packet loss triggers a wait for the next keyframe, and
 * the socket stays open across sender restarts. The caller owns [surface].
 */
class RtpH264Receiver(
    private val host: String,
    private val port: Int = DEFAULT_PORT,
    private val surface: Surface,
    private val onStatus: (String) -> Unit = {},
    private val onStats: (Stats) -> Unit = {},
    private val onVideoSize: (Int, Int) -> Unit = { _, _ -> },
) {
    data class Stats(
        val fps: Int,
        val kbps: Int,
        val packetsPerSecond: Int,
        val lostPackets: Long,
        val width: Int,
        val height: Int,
        val waitingForKeyframe: Boolean,
        val lastFrameAgeMs: Long,
        val decoderName: String?,
    )

    private val running = AtomicBoolean(false)
    @Volatile
    private var socket: DatagramSocket? = null
    private var worker: Thread? = null

    @Volatile
    private var codec: MediaCodec? = null

    @Volatile
    private var decoderName: String? = null

    private var sps: ByteArray? = null
    private var pps: ByteArray? = null
    private var videoWidth = 0
    private var videoHeight = 0

    @Volatile
    private var waitingForKeyframe = true

    @Volatile
    private var lastFrameAt = 0L

    private var lastSequence: Int? = null
    private var streamSsrc = -1L
    private var lostPackets = 0L

    private var windowStart = 0L
    private var windowPackets = 0L
    private var windowBytes = 0L
    private var windowFrames = 0L

    fun start() {
        require(port in 1..65535) { "invalid UDP port" }
        val udpPort = port
        socket = DatagramSocket(null).apply {
            reuseAddress = true
            bind(InetSocketAddress(InetAddress.getByName(host), udpPort))
            soTimeout = SOCKET_TIMEOUT_MS
            receiveBufferSize = RECEIVE_BUFFER_BYTES
        }
        running.set(true)
        waitingForKeyframe = true
        windowStart = SystemClock.elapsedRealtime()
        worker = Thread(::receiveLoop, "CamTrackVR-Stereo-RTP").apply {
            isDaemon = true
            start()
        }
        onStatus("Aguardando H.264/RTP em $host:$port")
    }

    fun stop() {
        if (!running.getAndSet(false)) return
        socket?.close()
        socket = null
        worker?.join(STOP_JOIN_MS)
        worker = null
        releaseCodec()
        onStatus("Recepção estéreo parada")
    }

    private fun receiveLoop() {
        val buffer = ByteArray(MAX_PACKET_SIZE)
        val packet = DatagramPacket(buffer, buffer.size)
        var currentTimestamp = -1L
        val accessUnit = ByteArrayOutputStream()
        val fragment = ByteArrayOutputStream()
        var discardAccessUnit = false

        try {
            while (running.get()) {
                packet.length = buffer.size
                try {
                    socket?.receive(packet) ?: break
                } catch (_: SocketTimeoutException) {
                    drainDecoder()
                    reportStats()
                    continue
                }

                val length = packet.length
                if (length < RTP_HEADER_BYTES) continue
                val first = buffer[0].toInt() and 0xff
                if (first ushr 6 != 2) continue // RTP version 2
                val csrcCount = first and 0x0f
                val hasExtension = first and 0x10 != 0
                val hasPadding = first and 0x20 != 0
                val second = buffer[1].toInt() and 0xff
                val marker = second and 0x80 != 0
                val payloadType = second and 0x7f
                if (payloadType != H264_PAYLOAD_TYPE) continue

                val sequence = ((buffer[2].toInt() and 0xff) shl 8) or
                    (buffer[3].toInt() and 0xff)
                val timestamp = readUint32(buffer, 4)
                val packetSsrc = readUint32(buffer, 8)

                var offset = RTP_HEADER_BYTES + csrcCount * 4
                if (hasExtension) {
                    if (length < offset + 4) continue
                    val extensionWords = ((buffer[offset + 2].toInt() and 0xff) shl 8) or
                        (buffer[offset + 3].toInt() and 0xff)
                    offset += 4 + extensionWords * 4
                }
                var end = length
                if (hasPadding && end > offset) {
                    end -= buffer[end - 1].toInt() and 0xff
                }
                if (offset >= end) continue

                windowPackets++
                windowBytes += (end - offset).toLong()

                if (streamSsrc == -1L) {
                    streamSsrc = packetSsrc
                } else if (packetSsrc != streamSsrc) {
                    // Sender restarted: reset timing and wait for a clean IDR.
                    streamSsrc = packetSsrc
                    lastSequence = null
                    currentTimestamp = -1L
                    accessUnit.reset()
                    fragment.reset()
                    discardAccessUnit = true
                    waitingForKeyframe = true
                }

                val previous = lastSequence
                if (previous != null) {
                    val gap = (sequence - previous) and 0xffff
                    if (gap == 0) continue // duplicate packet
                    if (gap > 1) {
                        lostPackets += (gap - 1).toLong()
                        accessUnit.reset()
                        fragment.reset()
                        discardAccessUnit = true
                        waitingForKeyframe = true
                    }
                }
                lastSequence = sequence

                if (currentTimestamp != -1L &&
                    timestamp != currentTimestamp &&
                    (accessUnit.size() > 0 || fragment.size() > 0)
                ) {
                    // A new timestamp with pending data means the previous
                    // access unit was incomplete.
                    accessUnit.reset()
                    fragment.reset()
                    discardAccessUnit = true
                }
                currentTimestamp = timestamp

                val nalType = buffer[offset].toInt() and 0x1f
                when {
                    nalType in 1..23 -> appendNal(accessUnit, buffer, offset, end)
                    nalType == STAP_A_TYPE -> appendStapA(accessUnit, buffer, offset, end)
                    nalType == FU_A_TYPE && end - offset >= 3 -> {
                        val fuHeader = buffer[offset + 1].toInt() and 0xff
                        val start = fuHeader and FU_START != 0
                        val last = fuHeader and FU_END != 0
                        if (start) {
                            fragment.reset()
                            fragment.write((buffer[offset].toInt() and 0xe0) or (fuHeader and 0x1f))
                        }
                        if (fragment.size() > 0) {
                            fragment.write(buffer, offset + 2, end - offset - 2)
                            if (last) {
                                appendNal(accessUnit, fragment.toByteArray())
                                fragment.reset()
                            }
                        }
                    }
                }

                if (marker && accessUnit.size() > 0) {
                    if (!discardAccessUnit) {
                        processAccessUnit(accessUnit.toByteArray(), timestamp)
                    }
                    accessUnit.reset()
                    fragment.reset()
                    discardAccessUnit = false
                    currentTimestamp = -1L
                }

                drainDecoder()
                reportStats()
            }
        } catch (error: Exception) {
            if (running.get()) {
                Log.e(TAG, "RTP/MediaCodec receive loop failed", error)
                onStatus("Falha no receptor H.264: ${error.javaClass.simpleName}: ${error.message}")
            }
        } finally {
            releaseCodec()
        }
    }

    private fun appendNal(output: ByteArrayOutputStream, data: ByteArray, offset: Int, end: Int) {
        output.write(ANNEX_B_START_CODE)
        output.write(data, offset, end - offset)
    }

    private fun appendNal(output: ByteArrayOutputStream, nal: ByteArray) {
        output.write(ANNEX_B_START_CODE)
        output.write(nal)
    }

    private fun appendStapA(
        output: ByteArrayOutputStream,
        data: ByteArray,
        offset: Int,
        end: Int,
    ) {
        var position = offset + 1
        while (position + 2 <= end) {
            val size = ((data[position].toInt() and 0xff) shl 8) or
                (data[position + 1].toInt() and 0xff)
            position += 2
            if (size <= 0 || position + size > end) return
            appendNal(output, data, position, position + size)
            position += size
        }
    }

    private fun processAccessUnit(annexB: ByteArray, rtpTimestamp: Long) {
        val nals = splitAnnexB(annexB)
        if (nals.isEmpty()) return

        var idr = false
        var newSps: ByteArray? = null
        var newPps: ByteArray? = null
        for (nal in nals) {
            if (nal.isEmpty()) continue
            when (nal[0].toInt() and 0x1f) {
                7 -> newSps = nal
                8 -> newPps = nal
                5 -> idr = true
            }
        }

        if (newSps != null && !newSps.contentEquals(sps)) {
            sps = newSps
            H264Sps.parseDimensions(newSps)?.let { size ->
                videoWidth = size.width
                videoHeight = size.height
                onVideoSize(size.width, size.height)
            }
            releaseCodec()
            waitingForKeyframe = true
        }
        if (newPps != null && !newPps.contentEquals(pps)) {
            pps = newPps
            releaseCodec()
            waitingForKeyframe = true
        }

        if (waitingForKeyframe && !idr) return

        if (codec == null) {
            val activeSps = sps ?: return
            val activePps = pps ?: return
            if (!createDecoder(activeSps, activePps)) return
        }

        val payload = ByteArrayOutputStream()
        for (nal in nals) {
            if (nal.isEmpty()) continue
            when (nal[0].toInt() and 0x1f) {
                7, 8, 9 -> continue // SPS/PPS/AUD are sent as codec config
            }
            payload.write(ANNEX_B_START_CODE)
            payload.write(nal)
        }
        val accessUnit = payload.toByteArray()
        if (accessUnit.isEmpty()) return

        val activeCodec = codec ?: return
        val inputIndex = try {
            activeCodec.dequeueInputBuffer(INPUT_TIMEOUT_US)
        } catch (error: IllegalStateException) {
            Log.w(TAG, "decoder input failed", error)
            releaseCodec()
            waitingForKeyframe = true
            return
        }
        if (inputIndex < 0) return // drop instead of building latency

        val input = activeCodec.getInputBuffer(inputIndex)
        if (input == null) {
            activeCodec.queueInputBuffer(inputIndex, 0, 0, 0, 0)
            return
        }
        input.clear()
        if (accessUnit.size > input.remaining()) {
            activeCodec.queueInputBuffer(inputIndex, 0, 0, 0, 0)
            return
        }
        input.put(accessUnit)
        val presentationUs = rtpTimestamp * 1_000_000L / RTP_CLOCK_RATE
        activeCodec.queueInputBuffer(inputIndex, 0, accessUnit.size, presentationUs, 0)
        if (idr) waitingForKeyframe = false
    }

    private fun createDecoder(sps: ByteArray, pps: ByteArray): Boolean {
        val width = if (videoWidth > 0) videoWidth else DEFAULT_WIDTH
        val height = if (videoHeight > 0) videoHeight else DEFAULT_HEIGHT
        val format = MediaFormat.createVideoFormat(
            MediaFormat.MIMETYPE_VIDEO_AVC,
            width,
            height,
        ).apply {
            setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, maxOf(width * height, 1 shl 20))
            if (Build.VERSION.SDK_INT >= 23) {
                // Realtime priority and an unbounded operating rate keep the
                // decoder from buffering frames for smooth playback.
                setInteger(MediaFormat.KEY_PRIORITY, 0)
                setInteger(MediaFormat.KEY_OPERATING_RATE, Short.MAX_VALUE.toInt())
            }
            if (Build.VERSION.SDK_INT >= 30) {
                setInteger(MediaFormat.KEY_LOW_LATENCY, 1)
            }
        }

        val candidates = MediaCodecList(MediaCodecList.ALL_CODECS).codecInfos
            .filter { info ->
                !info.isEncoder && info.supportedTypes.any {
                    it.equals(MediaFormat.MIMETYPE_VIDEO_AVC, ignoreCase = true)
                }
            }
            .sortedBy { info -> if (isSoftwareDecoder(info.name)) 1 else 0 }

        val failures = mutableListOf<String>()
        for (info in candidates) {
            var candidate: MediaCodec? = null
            try {
                candidate = MediaCodec.createByCodecName(info.name)
                candidate.configure(format, surface, null, 0)
                candidate.start()

                val config = ANNEX_B_START_CODE + sps + ANNEX_B_START_CODE + pps
                val configIndex = candidate.dequeueInputBuffer(CONFIG_TIMEOUT_US)
                check(configIndex >= 0) { "decoder did not provide a config buffer" }
                val configBuffer = candidate.getInputBuffer(configIndex)
                    ?: error("decoder config buffer unavailable")
                configBuffer.clear()
                check(config.size <= configBuffer.remaining()) { "SPS/PPS exceed input buffer" }
                configBuffer.put(config)
                candidate.queueInputBuffer(
                    configIndex,
                    0,
                    config.size,
                    0L,
                    MediaCodec.BUFFER_FLAG_CODEC_CONFIG,
                )

                codec = candidate
                decoderName = info.name
                onStatus("Decoder H.264 ${info.name} (${width}x$height)")
                return true
            } catch (error: Exception) {
                failures += "${info.name}: ${error.message ?: error.javaClass.simpleName}"
                try { candidate?.stop() } catch (_: Exception) {}
                try { candidate?.release() } catch (_: Exception) {}
            }
        }
        onStatus("Nenhum decoder AVC iniciou: ${failures.joinToString("; ")}")
        return false
    }

    private fun drainDecoder() {
        val activeCodec = codec ?: return
        val info = MediaCodec.BufferInfo()
        while (true) {
            val index = try {
                activeCodec.dequeueOutputBuffer(info, 0)
            } catch (error: IllegalStateException) {
                Log.w(TAG, "decoder output failed", error)
                releaseCodec()
                waitingForKeyframe = true
                return
            }
            when {
                index == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED -> {
                    val output = activeCodec.outputFormat
                    val codedWidth = output.getInteger(MediaFormat.KEY_WIDTH, videoWidth)
                    val codedHeight = output.getInteger(MediaFormat.KEY_HEIGHT, videoHeight)
                    val width = if (output.containsKey("crop-right") && output.containsKey("crop-left")) {
                        output.getInteger("crop-right") - output.getInteger("crop-left") + 1
                    } else {
                        codedWidth
                    }
                    val height = if (output.containsKey("crop-bottom") && output.containsKey("crop-top")) {
                        output.getInteger("crop-bottom") - output.getInteger("crop-top") + 1
                    } else {
                        codedHeight
                    }
                    if (width > 0 && height > 0 && (width != videoWidth || height != videoHeight)) {
                        videoWidth = width
                        videoHeight = height
                        onVideoSize(width, height)
                    }
                }
                index == MediaCodec.INFO_TRY_AGAIN_LATER -> return
                index == MediaCodec.INFO_OUTPUT_BUFFERS_CHANGED -> Unit
                index >= 0 -> {
                    activeCodec.releaseOutputBuffer(index, true)
                    if (info.size > 0) {
                        windowFrames++
                        lastFrameAt = SystemClock.elapsedRealtime()
                    }
                }
                else -> return
            }
        }
    }

    private fun reportStats() {
        val now = SystemClock.elapsedRealtime()
        val elapsed = now - windowStart
        if (elapsed < STATS_INTERVAL_MS) return
        val fps = (windowFrames * 1000L / elapsed).toInt()
        val kbps = (windowBytes * 8L / elapsed).toInt()
        val packetsPerSecond = (windowPackets * 1000L / elapsed).toInt()
        val age = if (lastFrameAt > 0) now - lastFrameAt else -1L
        onStats(
            Stats(
                fps = fps,
                kbps = kbps,
                packetsPerSecond = packetsPerSecond,
                lostPackets = lostPackets,
                width = videoWidth,
                height = videoHeight,
                waitingForKeyframe = waitingForKeyframe,
                lastFrameAgeMs = age,
                decoderName = decoderName,
            ),
        )
        windowStart = now
        windowPackets = 0
        windowBytes = 0
        windowFrames = 0
    }

    private fun releaseCodec() {
        val active = codec
        codec = null
        decoderName = null
        try { active?.stop() } catch (_: Exception) {}
        try { active?.release() } catch (_: Exception) {}
    }

    private fun isSoftwareDecoder(name: String): Boolean {
        val lower = name.lowercase()
        return lower.contains("google") || lower.contains("c2.android") || lower.contains("sw")
    }

    private fun splitAnnexB(data: ByteArray): List<ByteArray> {
        val starts = mutableListOf<Pair<Int, Int>>()
        var index = 0
        while (index + 3 <= data.size) {
            if (index + 4 <= data.size && data[index] == 0.toByte() &&
                data[index + 1] == 0.toByte() && data[index + 2] == 0.toByte() &&
                data[index + 3] == 1.toByte()
            ) {
                starts += index to 4
                index += 4
            } else if (data[index] == 0.toByte() && data[index + 1] == 0.toByte() &&
                data[index + 2] == 1.toByte()
            ) {
                starts += index to 3
                index += 3
            } else {
                index++
            }
        }
        return starts.mapIndexedNotNull { position, (start, prefix) ->
            val from = start + prefix
            val to = if (position + 1 < starts.size) starts[position + 1].first else data.size
            if (to > from) data.copyOfRange(from, to) else null
        }
    }

    private fun readUint32(bytes: ByteArray, offset: Int): Long =
        ((bytes[offset].toLong() and 0xff) shl 24) or
            ((bytes[offset + 1].toLong() and 0xff) shl 16) or
            ((bytes[offset + 2].toLong() and 0xff) shl 8) or
            (bytes[offset + 3].toLong() and 0xff)

    companion object {
        private const val TAG = "CamTrackVR-RTP"
        const val DEFAULT_PORT = 9006
        private const val DEFAULT_WIDTH = 1920
        private const val DEFAULT_HEIGHT = 900
        private const val H264_PAYLOAD_TYPE = 96
        private const val MAX_PACKET_SIZE = 2048
        private const val RTP_HEADER_BYTES = 12
        private const val STAP_A_TYPE = 24
        private const val FU_A_TYPE = 28
        private const val FU_START = 0x80
        private const val FU_END = 0x40
        private const val INPUT_TIMEOUT_US = 1_000L
        private const val CONFIG_TIMEOUT_US = 100_000L
        private const val SOCKET_TIMEOUT_MS = 200
        private const val STOP_JOIN_MS = 500L
        private const val STATS_INTERVAL_MS = 1_000L
        private const val RECEIVE_BUFFER_BYTES = 2 shl 20
        private const val RTP_CLOCK_RATE = 90_000L
        private val ANNEX_B_START_CODE = byteArrayOf(0, 0, 0, 1)
    }
}
