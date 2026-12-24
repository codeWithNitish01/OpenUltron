package com.ultron.phone

import android.content.Context
import java.io.File
import org.json.JSONArray
import org.json.JSONObject

/**
 * One thing you showed Ultron. cmd: open (an app), click, type, press (back or enter).
 * label = the control's words, code = the name its app gives it. title = the first line of a row ("Battery", then "98%").
 * on = how a switch stood afterwards.
 */
data class Act(val cmd: String, val pkg: String, val label: String = "", val code: String = "", val text: String = "", val on: Boolean? = null, val title: String = "")

/** A control on the screen now, as Lessons.find compares it. */
class Spot(val pkg: String, val label: String, val code: String, val editable: Boolean, val title: String = "")

/** Tasks you taught Ultron: plain functions with no Android in them, so LessonsTest checks them on any PC. */
object Lessons {
    const val STEPS = 60

    /** Typing sends one event per letter: only the last text in a field counts. */
    fun add(steps: MutableList<Act>, a: Act) {
        val last = steps.lastOrNull()
        if (a.cmd == "type" && last?.cmd == "type" && last.pkg == a.pkg && last.label == a.label && last.code == a.code) steps.removeAt(steps.size - 1)
        steps.add(a)
    }

    private fun words(label: String) = label.trim().lowercase()
    private fun noDigits(label: String) = words(label).replace(Regex("""\d+"""), "0")

    /**
     * Which control the step means: its place, or why not. Never a guess: two that fit is as bad as none.
     * A counter may change ("Chats, 3 unread"), if the app still calls the control the same.
     */
    fun find(spots: List<Spot>, a: Act): Pair<Int?, String> {
        val here = spots.indices.filter { spots[it].pkg == a.pkg && (a.cmd != "type" || spots[it].editable) }
        val ways = listOf<(Spot) -> Boolean>(
            { a.label.isNotBlank() && words(it.label) == words(a.label) && it.code == a.code },
            { a.label.isBlank() && a.code.isNotBlank() && it.code == a.code },
            { a.label.isNotBlank() && a.code.isNotBlank() && it.code == a.code && noDigits(it.label) == noDigits(a.label) },
            { a.label.isNotBlank() && words(it.label) == words(a.label) }, // the app renamed it inside
            { a.title.any(Char::isLetter) && a.title.length > 1 && words(it.title) == words(a.title) && it.code == a.code }, // a row whose second line changed
            { a.cmd == "type" && a.label.isBlank() && a.code.isBlank() },
        )
        for (way in ways) {
            val hits = here.filter { way(spots[it]) }
            if (hits.size == 1) return hits[0] to ""
            if (hits.size > 1) return null to "there are ${hits.size} called \"${name(a)}\""
        }
        return null to "I can't find \"${name(a)}\""
    }

    /** Can it be found again later? A button with no words and no name can't. */
    fun findable(a: Act) = a.cmd == "type" || a.label.isNotBlank() || a.code.isNotBlank()

    /** Card numbers, codes and passwords are never learned. */
    fun secret(label: String, code: String, text: String) = !PilotRules.typable(text) || PilotRules.secretField(label, code) || PilotRules.redact(text) != text

    fun name(a: Act) = a.title.ifBlank { a.label }.ifBlank { a.code.replace('_', ' ') }.ifBlank { "the text box" }.take(60)

    /** The step in your words. app = the app's name, for "open". */
    fun say(a: Act, app: String = a.pkg) = when (a.cmd) {
        "open" -> "Open $app"
        "type" -> "Type \"${a.text.take(40)}\""
        "press" -> if (a.text == "back") "Go back" else "Press Enter"
        else -> if (a.on == null) "Tap \"${name(a)}\"" else "Switch \"${name(a)}\" ${if (a.on) "on" else "off"}"
    }
}

/** The tasks, in a file only this app can read. Android never backs it up: it holds what you typed. */
class LessonStore(context: Context) {
    private val file = File(context.noBackupFilesDir, "lessons.json")

    @Synchronized
    fun all(): Map<String, List<Act>> = try {
        val all = JSONObject(file.readText())
        all.keys().asSequence().associateWith { name ->
            val steps = all.getJSONArray(name)
            (0 until steps.length()).map { i -> steps.getJSONObject(i).run { Act(getString("cmd"), getString("pkg"), optString("label"), optString("code"), optString("text"), if (has("on")) getBoolean("on") else null, optString("title")) } }
        }
    } catch (_: Exception) { emptyMap() } // none yet

    fun put(name: String, steps: List<Act>) = save(all() + (name to steps))
    fun remove(name: String) = save(all() - name)

    @Synchronized
    private fun save(all: Map<String, List<Act>>) {
        val out = JSONObject()
        for ((name, steps) in all) out.put(name, JSONArray().apply {
            for (a in steps) put(JSONObject().put("cmd", a.cmd).put("pkg", a.pkg).put("label", a.label).put("code", a.code).put("text", a.text).put("title", a.title).apply { a.on?.let { put("on", it) } })
        })
        val next = File(file.path + ".new")
        next.writeText(out.toString())
        if (!next.renameTo(file)) throw java.io.IOException("not saved") // whole or not at all
    }
}
