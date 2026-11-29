package com.camtrackvr.phonehmd

import android.os.SystemClock
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.atomic.AtomicInteger

/** Bounded latest-sample UDP sender for the CTHP v1 packet consumed by the PC relay. */
class UdpPoseClient(
    private val onStatus: (String) -> Unit,
) {
    // Use a monotonic 100 Hz time base so restarting this app does not make
    // its packets look older than the last packet already seen by SteamVR.
    private val sequence = AtomicInteger((SystemClock.elapsedRealtime() / 10L).toInt())
    private val latest = ArrayBlockingQueue<PoseSample>(1)
    @Volatile private var running = false
    private var worker: Thread? = null

    @Synchronized
    fun start(host: String, port: Int = 9004): Boolean {
        if (running) return true
        if (host.isBlank() || port !in 1..65535) return false
        running = true
        worker = Thread({ sendLoop(host.trim(), port) }, "CamTrackVR-PoseUDP").apply {
            isDaemon = true
            start()
        }
        return true
    }

    fun submit(sample: PoseSample) {
        if (!running) return
        if (!latest.offer(sample)) {
            latest.poll()
            latest.offer(sample)
        }
    }

    @Synchronized
    fun stop() {
        running = false
        worker?.interrupt()
        worker?.join(500)
        worker = null
        latest.clear()
        onStatus("Envio parado")
    }

    private fun sendLoop(host: String, port: Int) {
        try {
            val address = InetAddress.getByName(host)
            DatagramSocket().use { socket ->
                onStatus("Enviando pose para $host:$port")
                while (running) {
                    val sample = latest.take()
                    val payload = encode(sample)
                    socket.send(DatagramPacket(payload, payload.size, address, port))
                }
            }
        } catch (interrupted: InterruptedException) {
            Thread.currentThread().interrupt()
        } catch (error: Exception) {
            if (running) onStatus("Falha UDP: ${error.message ?: error.javaClass.simpleName}")
        } finally {
            running = false
        }
    }

    private fun encode(sample: PoseSample): ByteArray {
        val q = sample.quaternionWxyz
        require(q.size == 4 && q.all { it.isFinite() }) { "quaternion inválido" }
        val norm = kotlin.math.sqrt(q.sumOf { (it * it).toDouble() }).toFloat()
        require(kotlin.math.abs(norm - 1f) <= 0.02f) { "quaternion fora de escala" }
        val normalized = FloatArray(4) { q[it] / norm }
        val buffer = ByteBuffer.allocate(34).order(ByteOrder.BIG_ENDIAN)
        buffer.put(byteArrayOf('C'.code.toByte(), 'T'.code.toByte(), 'H'.code.toByte(), 'P'.code.toByte()))
        buffer.put(1.toByte()) // version
        buffer.put(1.toByte()) // connected flag
        buffer.putInt(sequence.getAndIncrement())
        buffer.putLong(sample.timestampNs)
        normalized.forEach { buffer.putFloat(it) }
        return buffer.array()
    }
}
