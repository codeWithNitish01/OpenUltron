package com.ultron.phone

import java.io.ByteArrayOutputStream
import java.io.IOException
import kotlin.math.PI
import kotlin.math.sin
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class WakeRulesTest {
    // "abc" and its published SHA-256
    private val abc = WakeRules.Part("abc", "abc", 3, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
    private fun copy(text: String, to: ByteArrayOutputStream = ByteArrayOutputStream()) = WakeRules.copy(abc, text.byteInputStream(), to)

    @Test fun takesOnlyTheExactFile() {
        val to = ByteArrayOutputStream()
        copy("abc", to)
        assertArrayEquals("abc".toByteArray(), to.toByteArray())
        assertThrows(WakeRules.WrongFile::class.java) { copy("abd") }
    }

    @Test fun stopsAtTheSizeItWasPromised() {
        val to = ByteArrayOutputStream()
        assertThrows(WakeRules.WrongFile::class.java) { copy("abc".repeat(100_000), to) }
        assertEquals(0, to.size())
        val short = assertThrows(IOException::class.java) { copy("ab") }
        assertFalse(short is WakeRules.WrongFile) // try again, it isn't a wrong file
    }

    @Test fun theModelIsPinnedAndComesOverHttps() {
        assertTrue(Regex("https://[^ ]+/resolve/[0-9a-f]{40}/").matches(WakeRules.MODEL_URL))
        assertEquals(5_253_530L, WakeRules.SIZE)
        for (p in WakeRules.PARTS) assertTrue(p.name, Regex("[0-9a-f]{64}").matches(p.sha256))
        for (k in WakeRules.KEYWORDS.trim().lines()) assertTrue(k, Regex("▁HE Y .+ @HEY_[A-Z]+").matches(k))
    }

    @Test fun anOldCallDoesNotOpenTheMicrophone() {
        assertTrue(WakeRules.fresh(100_000, 101_000))
        assertFalse(WakeRules.fresh(100_000, 100_000 + WakeRules.CALL_LASTS))
        assertFalse(WakeRules.fresh(100_000, 5_000)) // from before a restart
        assertFalse(WakeRules.fresh(0, 1_000)) // no time in it
    }

    private fun tone(loud: Float) = FloatArray(1_600) { loud * sin(2 * PI * 200 * it / 16_000).toFloat() }

    @Test fun quietAndHumStayShutSpeechOpens() {
        val gate = WakeRules.Gate()
        repeat(50) { assertFalse(gate.open(tone(.0005f))) }
        assertTrue(gate.open(tone(.05f)))
        repeat(11) { assertTrue(gate.open(tone(.0005f))) } // the end of a word is quiet
        assertFalse(gate.open(tone(.0005f)))
        // A fan that goes on: it gets used to it, and still hears someone over it.
        repeat(400) { gate.open(tone(.02f)) }
        assertFalse(gate.open(tone(.02f)))
        assertTrue(gate.open(tone(.08f)))
    }
}
