package com.ultron.phone

import android.Manifest
import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioRecordingConfiguration
import android.media.MediaRecorder
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.provider.Settings
import android.util.Log
import androidx.annotation.RequiresApi
import com.k2fsa.sherpa.onnx.FeatureConfig
import com.k2fsa.sherpa.onnx.KeywordSpotter
import com.k2fsa.sherpa.onnx.KeywordSpotterConfig
import com.k2fsa.sherpa.onnx.OnlineModelConfig
import com.k2fsa.sherpa.onnx.OnlineTransducerModelConfig
import java.io.File

/**
 * Hears "Hey Ultron" while Ultron is closed. The sound is looked at on the phone, a tenth
 * of a second at a time, and then forgotten: nothing is kept or sent. A notification shows
 * for as long as this runs, and it ends when that is blocked. It lets go of the microphone
 * during calls, while another app records, and while Ultron itself listens or talks.
 *
 * It runs in a process of its own (AndroidManifest.xml): closing Ultron doesn't end it, and
 * Ultron's screen doesn't have to stay in memory for it. So the two talk only by intents:
 * WakePlugin sends TURN_OFF, BUSY and ASK; this sends STATE, and starts ".Called".
 */
@RequiresApi(29)
class WakeService : Service() {
    private val audio by lazy { getSystemService(AudioManager::class.java) }
    private val power by lazy { getSystemService(PowerManager::class.java) }
    private val notes by lazy { getSystemService(NotificationManager::class.java) }
    private val awake by lazy { power.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "ultron:wake").apply { setReferenceCounted(false) } }
    private val main = Handler(Looper.getMainLooper())
    private val bell = Object()
    private var ear: Thread? = null
    @Volatile private var running = false
    @Volatile private var session = 0 // of our own recording
    @Volatile private var others = false // another app uses the microphone
    @Volatile private var muted = false // Android gives silence instead of sound
    @Volatile private var bright = true
    @Volatile private var pausedUntil = 0L // Ultron talks, or was just called
    @Volatile private var state = "waiting"
        set(now) { val news = field != now; field = now; if (news) tell() }

    private val recordings = object : AudioManager.AudioRecordingCallback() {
        override fun onRecordingConfigChanged(all: List<AudioRecordingConfiguration>) {
            others = all.any { it.clientAudioSessionId != session && it.clientAudioSource != HOTWORD }
            muted = all.any { it.clientAudioSessionId == session && it.isClientSilenced }
            tell()
            ring()
        }
    }
    private val screen = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            bright = intent.action != Intent.ACTION_SCREEN_OFF
            ring()
        }
    }

    private fun ring() = synchronized(bell) { bell.notifyAll() }
    private fun tell() = sendBroadcast(Intent(STATE).setPackage(packageName).putExtra("state", if (muted) "muted" else state))

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        bright = power.isInteractive
        audio.registerAudioRecordingCallback(recordings, main)
        registerReceiver(screen, IntentFilter(Intent.ACTION_SCREEN_OFF).apply { addAction(Intent.ACTION_SCREEN_ON) })
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == TURN_OFF) switch(this).delete()
        // Not sticky: Android would start it again without the microphone. Opening Ultron starts it.
        // Settings asks every second: a notice that is there already isn't posted again.
        val there = running && intent?.action == ASK && notes.activeNotifications.any { it.id == NOTE }
        if (!wanted(this) || !there && !show()) {
            stopSelf()
            return START_NOT_STICKY
        }
        if (intent?.action == BUSY) {
            // Never for good: Ultron may be closed in the middle of an answer. Until then it says so again.
            val busy = intent.getBooleanExtra("busy", false)
            pausedUntil = if (busy) SystemClock.elapsedRealtime() + 120_000 else 0
            if (busy) {
                main.removeCallbacks(knock)
                notes.cancel(CALL_NOTE)
            }
            ring()
        }
        if (!running) {
            running = true
            ear = Thread({ run() }, "ultron-wake").apply { start() }
        }
        tell()
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        running = false
        ring()
        main.removeCallbacks(knock)
        notes.cancel(CALL_NOTE)
        audio.unregisterAudioRecordingCallback(recordings)
        runCatching { unregisterReceiver(screen) }
        super.onDestroy()
    }

    /** The notice Android asks for. False when Android doesn't let Ultron listen from where it is now. */
    private fun show(): Boolean {
        notes.createNotificationChannel(NotificationChannel("wake", "Listening for “Hey Ultron”", NotificationManager.IMPORTANCE_LOW).apply { setShowBadge(false) })
        val off = PendingIntent.getService(this, 0, Intent(this, WakeService::class.java).setAction(TURN_OFF), PendingIntent.FLAG_IMMUTABLE)
        val back = PendingIntent.getService(this, 1, Intent(this, WakeService::class.java).setAction(ASK), PendingIntent.FLAG_IMMUTABLE)
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val note = Notification.Builder(this, "wake")
            .setSmallIcon(R.drawable.wake).setColor(RED)
            .setContentTitle("Say “Hey Ultron”").setContentText("Listening for its name. Nothing is recorded or sent.")
            .setContentIntent(open).setOngoing(true)
            .setDeleteIntent(back) // Android 14 lets you swipe it away: it returns, "Turn off" is the way to end it
            .addAction(Notification.Action.Builder(null, "Turn off", off).build())
            .build()
        return runCatching {
            if (Build.VERSION.SDK_INT >= 30) startForeground(NOTE, note, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE) else startForeground(NOTE, note)
        }.onFailure { Log.w(TAG, "Android doesn't let it listen now", it) }.isSuccess
    }

    // ------------------------------------------------------------- listening
    private fun may() = running && !others && (bright || screenOff(this)) && SystemClock.elapsedRealtime() > pausedUntil

    private fun run() {
        val spotter = runCatching { KeywordSpotter(null, config(model(this))) }.onFailure { Log.e(TAG, "wake", it) }.getOrNull()
        if (spotter == null) {
            state = "broken"
            return
        }
        while (running) {
            if (!noticed(this)) {
                main.post { stopSelf() }
                break
            }
            if (!may() || audio.mode != AudioManager.MODE_NORMAL) {
                state = "waiting"
                synchronized(bell) { if (running) bell.wait(1_000) }
                continue
            }
            val heard = runCatching { listen(spotter) }.onFailure { Log.w(TAG, "microphone", it) }.getOrNull()
            if (heard == null) synchronized(bell) { if (running) bell.wait(3_000) } // the microphone didn't open
            else if (heard && running) {
                pausedUntil = SystemClock.elapsedRealtime() + 8_000 // time for Ultron to open
                main.post { call() }
            }
        }
        spotter.release()
    }

    /** True: it was called. False: it has to stop listening. Null: no microphone. */
    @SuppressLint("MissingPermission") // wanted() checks it
    private fun listen(spotter: KeywordSpotter): Boolean? {
        val least = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val mic = AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(least, RATE * 2))
        if (mic.state != AudioRecord.STATE_INITIALIZED) {
            mic.release()
            return null
        }
        session = mic.audioSessionId
        val stream = spotter.createStream("")
        val gate = WakeRules.Gate()
        val block = ShortArray(BLOCK)
        val before = ArrayDeque<FloatArray>() // the last half second before someone speaks: the "Hey"
        awake.acquire()
        try {
            mic.startRecording()
            if (mic.recordingState != AudioRecord.RECORDSTATE_RECORDING) return null
            state = "listening"
            var blocks = 0
            while (may()) {
                if (++blocks % 10 == 0 && audio.mode != AudioManager.MODE_NORMAL) return false
                if (blocks % 600 == 0 && !noticed(this)) return false
                if (mic.read(block, 0, BLOCK) != BLOCK) return null
                val sound = FloatArray(BLOCK) { block[it] / 32768f }
                // In a quiet room there is nothing to look at, which saves most of the battery.
                if (!gate.open(sound)) {
                    before.addLast(sound)
                    if (before.size > 5) before.removeFirst()
                    continue
                }
                while (before.isNotEmpty()) stream.acceptWaveform(before.removeFirst(), RATE)
                stream.acceptWaveform(sound, RATE)
                while (spotter.isReady(stream)) {
                    spotter.decode(stream)
                    if (spotter.getResult(stream).keyword.isEmpty()) continue
                    Log.i(TAG, "heard its name")
                    return true
                }
            }
            return false
        } finally {
            runCatching { mic.stop() }
            mic.release()
            stream.release()
            session = 0
            muted = false
            awake.release()
        }
    }

    private fun config(dir: File): KeywordSpotterConfig {
        val words = File(dir, "keywords.txt").apply { writeText(WakeRules.KEYWORDS) }
        fun at(name: String) = File(dir, name).path
        return KeywordSpotterConfig(
            featConfig = FeatureConfig(sampleRate = RATE, featureDim = 80),
            modelConfig = OnlineModelConfig(
                transducer = OnlineTransducerModelConfig(encoder = at("encoder.onnx"), decoder = at("decoder.onnx"), joiner = at("joiner.onnx")),
                tokens = at("tokens.txt"), numThreads = 1, modelType = "zipformer2",
            ),
            maxActivePaths = 4, keywordsFile = words.path, keywordsScore = 2f, keywordsThreshold = .1f, numTrailingBlanks = 1,
        )
    }

    // ---------------------------------------------------------------- called
    /** Opens Ultron. Android allows that only with "Display over other apps"; without it, a notification asks for a tap. */
    @Suppress("DEPRECATION") // the only way for a service to light the screen
    private fun call() {
        if (!power.isInteractive)
            power.newWakeLock(PowerManager.SCREEN_BRIGHT_WAKE_LOCK or PowerManager.ACQUIRE_CAUSES_WAKEUP, "ultron:called").acquire(5_000)
        runCatching { startActivity(called()) }.onFailure { Log.w(TAG, "open", it) }
        main.postDelayed(knock, if (Settings.canDrawOverlays(this)) 6_000 else 1_000)
    }

    private fun called() = Intent().setClassName(this, "com.ultron.phone.Called")
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK).putExtra(CALLED_AT, SystemClock.elapsedRealtime())

    /** Ultron didn't open (it would have said it is busy by now). */
    private val knock = Runnable {
        notes.createNotificationChannel(NotificationChannel("called", "Ultron heard you", NotificationManager.IMPORTANCE_HIGH))
        val tap = PendingIntent.getActivity(this, 1, called(), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        notes.notify(CALL_NOTE, Notification.Builder(this, "called")
            .setSmallIcon(R.drawable.wake).setColor(RED)
            .setContentTitle("Yes?").setContentText("Tap to talk to Ultron.")
            .setContentIntent(tap).setAutoCancel(true).setTimeoutAfter(WakeRules.CALL_LASTS - 5_000)
            .build())
    }

    companion object {
        private const val TAG = "Ultron"
        private const val RATE = 16_000
        private const val BLOCK = RATE / 10 // a tenth of a second
        private const val NOTE = 7310
        private const val CALL_NOTE = 7311
        private const val RED = 0xFFFF2A1F.toInt()
        private const val HOTWORD = 1999 // how the phone's own assistant listens for its name, all the time on some phones
        const val TURN_OFF = "com.ultron.phone.wake.TURN_OFF"
        const val BUSY = "com.ultron.phone.wake.BUSY"
        const val ASK = "com.ultron.phone.wake.ASK"
        const val STATE = "com.ultron.phone.wake.STATE"
        const val CALLED_AT = "calledAt"

        // Files, not SharedPreferences: those don't work between two processes.
        fun model(context: Context) = File(context.filesDir, "wake")
        fun hasModel(context: Context) = WakeRules.PARTS.all { File(model(context), it.name).length() == it.size }
        /** There while "Hey Ultron" is switched on. */
        fun switch(context: Context) = File(context.filesDir, "wake.on")
        /** There when a dark screen ends the listening. */
        fun brightOnly(context: Context) = File(context.filesDir, "wake.bright")
        fun screenOff(context: Context) = !brightOnly(context).exists()
        /** Its notice can be seen. It never listens without. */
        @RequiresApi(29)
        fun noticed(context: Context) = context.getSystemService(NotificationManager::class.java).let {
            it.areNotificationsEnabled() && it.getNotificationChannel("wake")?.importance != NotificationManager.IMPORTANCE_NONE
        }
        fun wanted(context: Context) = Build.VERSION.SDK_INT >= 29 && switch(context).exists() && hasModel(context) && noticed(context) &&
            context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
    }
}
