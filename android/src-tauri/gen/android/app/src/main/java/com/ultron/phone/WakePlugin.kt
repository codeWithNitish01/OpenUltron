package com.ultron.phone

import android.Manifest
import android.app.Activity
import android.app.ActivityManager
import android.app.KeyguardManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.provider.Settings
import android.util.Log
import android.webkit.WebView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import app.tauri.PermissionState
import app.tauri.annotation.Command
import app.tauri.annotation.InvokeArg
import app.tauri.annotation.Permission
import app.tauri.annotation.PermissionCallback
import app.tauri.annotation.TauriPlugin
import app.tauri.plugin.Channel
import app.tauri.plugin.Invoke
import app.tauri.plugin.JSObject
import app.tauri.plugin.Plugin
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

@InvokeArg
class TurnArgs {
    var on: Boolean = false
    var screenOff: Boolean = true
}

@InvokeArg
class BusyArgs {
    var busy: Boolean = false
}

@InvokeArg
class WatchArgs {
    lateinit var onCalled: Channel
}

private const val STILL = 45_000L // ms
private const val LONGEST = 12 * 60_000L // teaching a task may take ten minutes

/**
 * "Hey Ultron" for the HUD; WakeService does the listening. state: what the switch in
 * Settings shows. get / delete: its voice model, downloaded once and checked. turn: on or
 * off. front: Android's page that lets Ultron open by itself. watch: tells the HUD it was
 * called, and when you leave Ultron. busy: the HUD listens, talks or does a task, so
 * WakeService lets go of the microphone.
 */
@TauriPlugin(
    permissions = [
        Permission(strings = [Manifest.permission.RECORD_AUDIO], alias = "microphone"),
        Permission(strings = [Manifest.permission.POST_NOTIFICATIONS], alias = "notifications"),
    ]
)
class WakePlugin(private val activity: Activity) : Plugin(activity) {
    private var front = activity // Android may make a new one, for a new font size for example; the plugin stays
    private val main = Handler(Looper.getMainLooper())
    private val work = Executors.newSingleThreadExecutor()
    @Volatile private var got = -1L // bytes downloaded so far; -1: no download now
    @Volatile private var hears = "waiting" // what WakeService said last
    private var hud: Channel? = null
    private var called = false // before the HUD was there to be told
    private var busyUntil = 0L
    private val news = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) { hears = intent.getStringExtra("state") ?: hears }
    }

    override fun load(webView: WebView) {
        ContextCompat.registerReceiver(activity, news, IntentFilter(WakeService.STATE), ContextCompat.RECEIVER_NOT_EXPORTED)
        answer(activity.intent)
        start()
    }

    /** Android lets it use the microphone only when it starts from the open app. */
    override fun onResume(activity: AppCompatActivity) { front = activity; start() }
    override fun onNewIntent(intent: Intent) = answer(intent)
    /** Left for another app, or the screen went off. A question from Android on top of Ultron only pauses it. */
    override fun onStop(activity: AppCompatActivity) {
        if (!activity.isChangingConfigurations) hud?.send(JSObject().apply { put("left", true) })
    }

    private fun running() = (activity.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager).let { m ->
        @Suppress("DEPRECATION") // still right for an app's own services
        m.getRunningServices(Int.MAX_VALUE).any { it.service.className == WakeService::class.java.name }
    }
    private fun send(action: String?, busy: Boolean = false) {
        if (Build.VERSION.SDK_INT < 29) return
        runCatching { activity.startService(Intent(activity, WakeService::class.java).setAction(action).putExtra("busy", busy)) }
            .onFailure { Log.w("Ultron", "wake", it) }
    }
    private fun start() { if (WakeService.wanted(activity) && !running()) send(null) }

    // ---------------------------------------------------------------- called
    private fun answer(intent: Intent?) {
        val at = intent?.takeIf { it.component?.className == "com.ultron.phone.Called" }?.getLongExtra(WakeService.CALLED_AT, 0) ?: return
        front.intent = Intent() // once
        if (intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY == 0) unlock(at)
    }

    /** On a locked phone, whoever called has to unlock it first. Then Ultron listens. */
    private fun unlock(at: Long) {
        if (!WakeRules.fresh(at, SystemClock.elapsedRealtime())) return
        val lock = activity.getSystemService(Context.KEYGUARD_SERVICE) as KeyguardManager
        if (Build.VERSION.SDK_INT < 26 || !lock.isKeyguardLocked) return tell()
        lock.requestDismissKeyguard(front, object : KeyguardManager.KeyguardDismissCallback() {
            override fun onDismissSucceeded() = tell()
            // Android refuses until Ultron's screen is there, and it isn't yet when the call started the app.
            override fun onDismissError() { main.postDelayed({ unlock(at) }, 400) }
        })
    }

    @Synchronized
    private fun tell() {
        val to = hud
        if (to == null) called = true else to.send(JSObject().apply { put("called", true) })
    }

    @Command
    @Synchronized
    fun watch(invoke: Invoke) {
        hud = invoke.parseArgs(WatchArgs::class.java).onCalled
        main.removeCallbacks(still) // a new page isn't busy yet
        invoke.resolve()
        if (called) tell()
        called = false
    }

    @Command
    fun busy(invoke: Invoke) {
        val busy = invoke.parseArgs(BusyArgs::class.java).busy
        main.removeCallbacks(still)
        busyUntil = SystemClock.elapsedRealtime() + LONGEST
        if (busy) main.postDelayed(still, STILL)
        sayBusy(busy)
        invoke.resolve()
    }

    /**
     * Again and again, because WakeService forgets it after two minutes. Not from the HUD: a page in the
     * background may be frozen. Then it can't say either that it is done, so this ends by itself.
     */
    private val still = object : Runnable {
        override fun run() {
            if (SystemClock.elapsedRealtime() > busyUntil) return
            sayBusy(true)
            main.postDelayed(this, STILL)
        }
    }
    private fun sayBusy(busy: Boolean) { if (WakeService.wanted(activity) && running()) send(WakeService.BUSY, busy) }

    // -------------------------------------------------------------- settings
    @Command
    fun state(invoke: Invoke) {
        val on = WakeService.switch(activity).exists()
        val out = JSObject()
        out.put("size", WakeRules.SIZE)
        out.put("done", maxOf(got, 0).toDouble() / WakeRules.SIZE)
        out.put("screenOff", WakeService.screenOff(activity))
        out.put("opens", Settings.canDrawOverlays(activity))
        out.put("maker", Build.MANUFACTURER.lowercase())
        out.put("on", on)
        out.put("notice", Build.VERSION.SDK_INT < 29 || WakeService.noticed(activity))
        out.put("model", when {
            Build.VERSION.SDK_INT < 29 -> "old"
            got >= 0 -> "loading"
            WakeService.hasModel(activity) -> "ready"
            else -> "none"
        })
        out.put("hears", if (on && running()) { send(WakeService.ASK); hears } else "off")
        invoke.resolve(out)
    }

    @Command
    fun get(invoke: Invoke) {
        if (Build.VERSION.SDK_INT < 29) return invoke.reject("“Hey Ultron” needs Android 10 or newer.")
        if (got >= 0) return invoke.reject("It is downloading already.")
        got = 0
        work.execute {
            val part = File(activity.filesDir, "wake.part")
            try {
                part.deleteRecursively()
                part.mkdirs()
                for (p in WakeRules.PARTS) {
                    val c = URL(WakeRules.MODEL_URL + p.from).openConnection() as HttpURLConnection
                    c.connectTimeout = 15_000
                    c.readTimeout = 30_000
                    try {
                        if (c.responseCode != 200 || c.url.protocol != "https") throw IOException("${c.responseCode}")
                        c.inputStream.use { from -> File(part, p.name).outputStream().use { WakeRules.copy(p, from, it) { n -> got += n } } }
                    } finally {
                        c.disconnect()
                    }
                }
                val home = WakeService.model(activity)
                home.deleteRecursively()
                if (!part.renameTo(home)) throw IOException("storage")
                got = -1
                invoke.resolve()
            } catch (e: Exception) {
                Log.w("Ultron", "voice model", e)
                got = -1
                invoke.reject(if (e is WakeRules.WrongFile) "That wasn’t the file I expected, so I deleted it. Nothing was switched on." else "The download didn’t finish. Check your internet and try again.")
            } finally {
                part.deleteRecursively()
            }
        }
    }

    @Command
    fun turn(invoke: Invoke) {
        val args = invoke.parseArgs(TurnArgs::class.java)
        if (!args.on) {
            WakeService.switch(activity).delete()
            if (Build.VERSION.SDK_INT >= 29) activity.stopService(Intent(activity, WakeService::class.java))
            return invoke.resolve()
        }
        if (Build.VERSION.SDK_INT < 29) return invoke.reject("“Hey Ultron” needs Android 10 or newer.")
        if (!WakeService.hasModel(activity)) return invoke.reject("The voice model is missing. Download it first.")
        if (getPermissionState("microphone") != PermissionState.GRANTED) return requestPermissionForAlias("microphone", invoke, "micAnswered")
        noteThenOn(invoke)
    }

    @PermissionCallback
    private fun micAnswered(invoke: Invoke) {
        if (getPermissionState("microphone") == PermissionState.GRANTED) noteThenOn(invoke)
        else invoke.reject("Ultron can’t hear its name without the microphone. Allow it in Android’s settings for Ultron.")
    }

    /** It never listens without its notice in sight. */
    private fun noteThenOn(invoke: Invoke) {
        if (Build.VERSION.SDK_INT >= 33 && getPermissionState("notifications") != PermissionState.GRANTED)
            return requestPermissionForAlias("notifications", invoke, "notesAnswered")
        notesAnswered(invoke)
    }

    @PermissionCallback
    private fun notesAnswered(invoke: Invoke) {
        if (Build.VERSION.SDK_INT < 29 || !WakeService.noticed(activity))
            return invoke.reject("Allow Ultron’s notifications first, so you can always see when it listens.")
        val bright = WakeService.brightOnly(activity)
        if (invoke.parseArgs(TurnArgs::class.java).screenOff) bright.delete() else bright.writeText("")
        WakeService.switch(activity).writeText("")
        send(null)
        invoke.resolve()
    }

    @Command
    fun delete(invoke: Invoke) {
        if (WakeService.switch(activity).exists()) return invoke.reject("Switch “Hey Ultron” off first.")
        work.execute {
            WakeService.model(activity).deleteRecursively()
            invoke.resolve()
        }
    }

    /** Android's own page "Display over other apps": only the user can allow it there. */
    @Command
    fun front(invoke: Invoke) {
        front.startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:${activity.packageName}")))
        invoke.resolve()
    }

    override fun onDestroy() {
        main.removeCallbacks(still)
        runCatching { activity.unregisterReceiver(news) }
        super.onDestroy()
    }
}
