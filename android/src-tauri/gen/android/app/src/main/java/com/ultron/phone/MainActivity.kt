package com.ultron.phone

import android.Manifest
import android.app.SearchManager
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.provider.MediaStore
import android.speech.tts.TextToSpeech
import android.view.View
import androidx.activity.SystemBarStyle
import androidx.activity.enableEdgeToEdge
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import java.util.Locale

class MainActivity : TauriActivity(), TextToSpeech.OnInitListener {

  private var teluguTts: TextToSpeech? = null
  private var isTtsReady = false

  override fun onCreate(savedInstanceState: Bundle?) {
    // Ultron is always dark: light status and navigation icons, whatever the phone's theme.
    enableEdgeToEdge(SystemBarStyle.dark(Color.TRANSPARENT), SystemBarStyle.dark(Color.TRANSPARENT))
    super.onCreate(savedInstanceState)

    // Edge to edge, Android no longer makes room for the keyboard: lift Ultron above it.
    ViewCompat.setOnApplyWindowInsetsListener(findViewById<View>(android.R.id.content)) { view, insets ->
      view.setPadding(0, 0, 0, insets.getInsets(WindowInsetsCompat.Type.ime()).bottom)
      insets
    }

    ensureMicPermission()
    teluguTts = TextToSpeech(this, this)
  }

  override fun onInit(status: Int) {
    if (status == TextToSpeech.SUCCESS) {
      val teLocale = Locale("te", "IN")
      val res = teluguTts?.setLanguage(teLocale)
      if (res == TextToSpeech.LANG_MISSING_DATA || res == TextToSpeech.LANG_NOT_SUPPORTED) {
        teluguTts?.setLanguage(Locale.US)
      }
      isTtsReady = true
    }
  }
  fun speakTelugu(text: String) {
    if (isTtsReady && text.isNotBlank()) {
      teluguTts?.speak(text, TextToSpeech.QUEUE_FLUSH, null, "ultron_te_tts")
    }
  }

  fun openAppByName(appName: String): Boolean {
    val pm = packageManager
    val intentQueries = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
    val activities = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
      pm.queryIntentActivities(intentQueries, PackageManager.ResolveInfoFlags.of(0L))
    } else {
      @Suppress("DEPRECATION")
      pm.queryIntentActivities(intentQueries, 0)
    }

    val match = activities.firstOrNull {
      it.loadLabel(pm).toString().contains(appName, ignoreCase = true)
    } ?: return false

    val launchIntent = pm.getLaunchIntentForPackage(match.activityInfo.packageName)?.apply {
      addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    } ?: return false

    startActivity(launchIntent)
    speakTelugu("$appName open chesthunna")
    return true
  }

  fun playSong(query: String) {
    val intent = Intent(MediaStore.INTENT_ACTION_MEDIA_PLAY_FROM_SEARCH).apply {
      putExtra(MediaStore.EXTRA_MEDIA_FOCUS, "vnd.android.cursor.item/*")
      putExtra(SearchManager.QUERY, query)
      addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    }
    runCatching {
      startActivity(intent)
      speakTelugu("$query play chesthunna")
    }
  }

  fun createTeluguRecognizerIntent(): Intent =
    Intent(android.speech.RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
      putExtra(
        android.speech.RecognizerIntent.EXTRA_LANGUAGE_MODEL,
        android.speech.RecognizerIntent.LANGUAGE_MODEL_FREE_FORM
      )
      putExtra(android.speech.RecognizerIntent.EXTRA_LANGUAGE, "te-IN")
      putExtra(android.speech.RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
    }

  private fun ensureMicPermission() {
    val granted = ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) ==
      PackageManager.PERMISSION_GRANTED
    if (!granted) {
      ActivityCompat.requestPermissions(this, arrayOf(Manifest.permission.RECORD_AUDIO), 1001)
    }
  }

  override fun onDestroy() {
    teluguTts?.stop()
    teluguTts?.shutdown()
    teluguTts = null
    super.onDestroy()
  }
}
