package com.ultron.phone

import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.security.MessageDigest
import kotlin.math.sqrt

/** The parts of "Hey Ultron" that need no phone, so WakeRulesTest can check them. */
internal object WakeRules {
    class Part(val name: String, val from: String, val size: Long, val sha256: String)

    // A 3.3M keyword model by pkufool (Apache 2.0), from its author, pinned to one published version.
    const val MODEL_URL = "https://www.modelscope.cn/models/pkufool/sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01/resolve/1fbfe6c5d370fa6c8d3b85b227133c1e16b19ff9/"
    val PARTS = listOf(
        Part("encoder.onnx", "encoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx", 4_807_159, "1e721676515bcd42a186979733981213c66c80db680e1cc582dfedf3be76e678"),
        Part("decoder.onnx", "decoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx", 277_985, "e40ff43297abe815e8898494c17e71bba2152d9d40fa3eb803f75d0f7533329a"),
        Part("joiner.onnx", "joiner-epoch-12-avg-2-chunk-16-left-64.int8.onnx", 163_380, "eae9da0c7e1e6c6a3f4cc42d167899c388f6c6701b94cb96320e4f55df79624c"),
        Part("tokens.txt", "tokens.txt", 5_006, "fd2ded4050a55d2b1578870ba8697d02371980217806b7558bd0a5cc60f3ba53"),
    )
    val SIZE = PARTS.sumOf { it.size }

    /** "Hey Ultron" in the model's own pieces of words, and the ways it hears that when someone says it fast. */
    val KEYWORDS = listOf(
        "▁HE Y ▁ UL T RO N @HEY_ULTRON",
        "▁HE Y ▁ UL T RA N @HEY_ULTRAN",
        "▁HE Y ▁A L T RO N @HEY_ALTRON",
        "▁HE Y ▁A L T RA N @HEY_ALTRAN",
        "▁HE Y ▁O L T RO N @HEY_OLTRON",
        "▁HE Y ▁ UL T RU N @HEY_ULTRUN",
    ).joinToString("\n", postfix = "\n")

    /** Copies one part, and throws unless it is exactly the file it should be. Never reads past its size. */
    fun copy(part: Part, from: InputStream, to: OutputStream, onBytes: (Int) -> Unit = {}) {
        val sha = MessageDigest.getInstance("SHA-256")
        val buf = ByteArray(1 shl 16)
        var got = 0L
        while (true) {
            val n = from.read(buf)
            if (n < 0) break
            got += n
            if (got > part.size) throw WrongFile()
            sha.update(buf, 0, n)
            to.write(buf, 0, n)
            onBytes(n)
        }
        if (got < part.size) throw IOException("cut off")
        if (sha.digest().joinToString("") { "%02x".format(it) } != part.sha256) throw WrongFile()
    }
    class WrongFile : IOException("not the published file")

    /** A call opens the microphone, so an old one (Android replays it from the recent apps) must not count. */
    fun fresh(calledAt: Long, now: Long) = calledAt in 1..now && now - calledAt < CALL_LASTS
    const val CALL_LASTS = 40_000L

    /** Tells speech from the hum of a room. It follows how loud the room is by itself. */
    class Gate {
        private var room = .002f
        private var left = 0

        fun loud(sound: FloatArray): Boolean {
            var sum = 0.0
            for (x in sound) sum += x * x
            val now = sqrt(sum / sound.size).toFloat()
            val loud = now > maxOf(LEAST, room * 1.7f)
            // Down at once, up slowly: a sentence must not count as the room.
            room = if (now < room) maxOf(now, LEAST / 4) else minOf(room * 1.015f, now)
            return loud
        }

        /** Loud now, or a moment ago. */
        fun open(sound: FloatArray): Boolean {
            if (loud(sound)) left = AFTER else if (left > 0) left--
            return left > 0
        }

        private companion object {
            const val LEAST = .0015f // quieter than someone talking across a room
            const val AFTER = 12 // blocks of a tenth of a second
        }
    }
}
