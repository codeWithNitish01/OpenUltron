package com.ultron.phone

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class LessonsTest {
    private val tube = "com.example.tube"
    private fun spot(label: String, code: String = "", editable: Boolean = false, pkg: String = tube) = Spot(pkg, label, code, editable)
    private fun tap(label: String, code: String = "", on: Boolean? = null) = Act("click", tube, label, code, on = on)

    @Test fun lettersBecomeOneStep() {
        val steps = ArrayList<Act>()
        for (t in listOf("l", "lo", "lonely")) Lessons.add(steps, Act("type", tube, "Search", "box", t))
        Lessons.add(steps, tap("5"))
        Lessons.add(steps, tap("5")) // 55 on a calculator: both count
        assertEquals(listOf("lonely", "", ""), steps.map { it.text })
    }

    @Test fun findsTheSameControl() {
        val spots = listOf(spot("Home", "tab"), spot("Search", "tab"), spot("Search", "box", editable = true))
        assertEquals(1, Lessons.find(spots, tap("search", "tab")).first)
        assertEquals(2, Lessons.find(spots, Act("type", tube, "Search", "box", "x")).first)
        assertEquals(0, Lessons.find(spots, tap("Home", "renamed_tab")).first)
        assertEquals(0, Lessons.find(listOf(spot("Chats, 12 unread", "chats")), tap("Chats, 3 unread", "chats")).first)
        assertEquals(1, Lessons.find(listOf(spot("", "x"), spot("", "menu")), tap("", "menu")).first)
    }

    @Test fun aRowGoesByItsTitle() {
        val battery = Act("click", tube, "Battery, 100%", title = "Battery")
        assertEquals(0, Lessons.find(listOf(Spot(tube, "Battery, 42% - charging", "", false, "Battery"), spot("Storage")), battery).first)
        // One text of its own, "Kumar, Asha", has no title: Ravi is somebody else.
        assertEquals(null, Lessons.find(listOf(spot("Kumar, Ravi")), tap("Kumar, Asha")).first)
        assertEquals("Tap \"Battery\"", Lessons.say(battery))
    }

    @Test fun neverGuesses() {
        assertEquals("there are 2 called \"Like\"", Lessons.find(listOf(spot("Like", "like"), spot("Like", "like")), tap("Like", "like")).second)
        // The same row on the screen, but another person in it.
        assertEquals(null, Lessons.find(listOf(spot("Bob", "chat_row")), tap("Asha", "chat_row")).first)
        assertEquals(null, Lessons.find(listOf(spot("Asha", pkg = "com.example.other")), tap("Asha")).first)
        assertEquals(null, Lessons.find(listOf(spot("Order 7")), tap("Order 5")).first)
        assertEquals(null, Lessons.find(listOf(spot("Search")), Act("type", tube, "Search", text = "x")).first)
    }

    @Test fun leavesSecretsAlone() {
        assertTrue(Lessons.secret("Card", "", "4111 1111 1111 1111"))
        assertTrue(Lessons.secret("Enter OTP", "", "123456"))
        assertTrue(Lessons.secret("", "pin_entry", "1234"))
        assertTrue(Lessons.secret("Message", "", "my password is 48213"))
        assertFalse(Lessons.secret("Search", "search_box", "lonely by akon"))
        assertFalse(Lessons.findable(tap("")))
    }

    @Test fun saysTheSteps() {
        assertEquals("Open Tube", Lessons.say(Act("open", tube), "Tube"))
        assertEquals("Tap \"more options\"", Lessons.say(tap("", "more_options")))
        assertEquals("Switch \"Wi-Fi\" on", Lessons.say(tap("Wi-Fi", on = true)))
        assertEquals("Press Enter", Lessons.say(Act("press", tube, text = "enter")))
    }
}
