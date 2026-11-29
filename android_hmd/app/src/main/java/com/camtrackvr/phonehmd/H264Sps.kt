package com.camtrackvr.phonehmd

/**
 * Minimal H.264 SPS parser used to size the MediaCodec decoder before the
 * first frame arrives. Only the fields needed for width/height are read.
 */
internal object H264Sps {

    data class Size(val width: Int, val height: Int)

    fun parseDimensions(nal: ByteArray): Size? {
        if (nal.size < 4) return null
        return try {
            val rbsp = unescape(nal)
            if (rbsp.isEmpty() || (rbsp[0].toInt() and 0x1f) != 7) return null
            val reader = BitReader(rbsp)
            reader.skipBits(8) // NAL header
            val profileIdc = reader.readBits(8)
            reader.skipBits(8) // constraint flags + reserved bits
            reader.skipBits(8) // level_idc
            reader.readUe() // seq_parameter_set_id

            var chromaFormatIdc = 1
            var separateColourPlane = false
            if (profileIdc in HIGH_PROFILES) {
                chromaFormatIdc = reader.readUe()
                if (chromaFormatIdc == 3) separateColourPlane = reader.readBit() == 1
                reader.readUe() // bit_depth_luma_minus8
                reader.readUe() // bit_depth_chroma_minus8
                reader.skipBits(1) // qpprime_y_zero_transform_bypass_flag
                if (reader.readBit() == 1) {
                    val listCount = if (chromaFormatIdc != 3) 8 else 12
                    for (index in 0 until listCount) {
                        if (reader.readBit() == 1) {
                            skipScalingList(reader, if (index < 6) 16 else 64)
                        }
                    }
                }
            }

            reader.readUe() // log2_max_frame_num_minus4
            when (reader.readUe()) {
                0 -> reader.readUe() // log2_max_pic_order_cnt_lsb_minus4
                1 -> {
                    reader.skipBits(1) // delta_pic_order_always_zero_flag
                    reader.readSe() // offset_for_non_ref_pic
                    reader.readSe() // offset_for_top_to_bottom_field
                    val cycle = reader.readUe()
                    for (index in 0 until cycle) reader.readSe()
                }
            }
            reader.readUe() // max_num_ref_frames
            reader.skipBits(1) // gaps_in_frame_num_value_allowed_flag

            val picWidthInMbsMinus1 = reader.readUe()
            val picHeightInMapUnitsMinus1 = reader.readUe()
            val frameMbsOnlyFlag = reader.readBit()
            if (frameMbsOnlyFlag == 0) reader.skipBits(1) // mb_adaptive_frame_field_flag
            reader.skipBits(1) // direct_8x8_inference_flag

            var cropLeft = 0
            var cropRight = 0
            var cropTop = 0
            var cropBottom = 0
            if (reader.readBit() == 1) {
                cropLeft = reader.readUe()
                cropRight = reader.readUe()
                cropTop = reader.readUe()
                cropBottom = reader.readUe()
            }

            val chromaArrayType = if (separateColourPlane) 0 else chromaFormatIdc
            val subWidthC = if (chromaArrayType == 1 || chromaArrayType == 2) 2 else 1
            val subHeightC = if (chromaArrayType == 1) 2 else 1
            val width = (picWidthInMbsMinus1 + 1) * 16 -
                (cropLeft + cropRight) * subWidthC
            val height = (2 - frameMbsOnlyFlag) * (picHeightInMapUnitsMinus1 + 1) * 16 -
                (cropTop + cropBottom) * subHeightC
            if (width !in 16..8192 || height !in 16..8192) null
            else Size(width, height)
        } catch (_: Exception) {
            null
        }
    }

    private fun skipScalingList(reader: BitReader, size: Int) {
        var lastScale = 8
        var nextScale = 8
        for (index in 0 until size) {
            if (nextScale != 0) {
                val deltaScale = reader.readSe()
                nextScale = (lastScale + deltaScale + 256) % 256
            }
            lastScale = if (nextScale == 0) lastScale else nextScale
        }
    }

    /** Remove emulation-prevention bytes (0x00 0x00 0x03 -> 0x00 0x00). */
    private fun unescape(nal: ByteArray): ByteArray {
        val output = ByteArray(nal.size)
        var length = 0
        var zeros = 0
        for (byte in nal) {
            val value = byte.toInt() and 0xff
            if (zeros >= 2 && value == 0x03) {
                zeros = 0
                continue
            }
            output[length++] = byte
            zeros = if (value == 0) zeros + 1 else 0
        }
        return output.copyOf(length)
    }

    private class BitReader(private val data: ByteArray) {
        private var bitPosition = 0

        fun readBit(): Int {
            if (bitPosition >= data.size * 8) throw IndexOutOfBoundsException()
            val byte = data[bitPosition ushr 3].toInt() and 0xff
            val bit = (byte ushr (7 - (bitPosition and 7))) and 1
            bitPosition++
            return bit
        }

        fun readBits(count: Int): Int {
            var value = 0
            repeat(count) { value = (value shl 1) or readBit() }
            return value
        }

        fun skipBits(count: Int) {
            repeat(count) { readBit() }
        }

        fun readUe(): Int {
            var leadingZeros = 0
            while (readBit() == 0) {
                leadingZeros++
                if (leadingZeros > 24) throw IllegalStateException("invalid exp-golomb code")
            }
            if (leadingZeros == 0) return 0
            return ((1 shl leadingZeros) - 1) + readBits(leadingZeros)
        }

        fun readSe(): Int {
            val value = readUe()
            return if (value and 1 == 1) (value + 1) / 2 else -(value / 2)
        }
    }

    private val HIGH_PROFILES = setOf(
        100, 110, 122, 244, 44, 83, 86, 118, 128, 138, 139, 134, 135,
    )
}
