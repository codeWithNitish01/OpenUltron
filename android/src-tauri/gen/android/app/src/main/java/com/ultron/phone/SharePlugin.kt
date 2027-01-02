package com.ultron.phone

import android.app.Activity
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.ImageDecoder
import android.graphics.pdf.PdfRenderer
import android.net.Uri
import android.os.Build
import android.os.ParcelFileDescriptor
import android.util.Base64
import android.util.Log
import androidx.core.content.IntentCompat
import app.tauri.annotation.Command
import app.tauri.annotation.TauriPlugin
import app.tauri.plugin.Invoke
import app.tauri.plugin.JSObject
import app.tauri.plugin.Plugin
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.URL
import java.util.concurrent.Executors
import kotlin.math.max
import kotlin.math.roundToInt

/**
 * Android's Share menu: a link, text, photo or PDF from any app, for frontend/src/lib/share.ts.
 * take: what was shared, once. Nothing is sent anywhere; you ask about it first.
 * page: reads the shared link. The address comes from the share itself, never from the HUD.
 */
@TauriPlugin
class SharePlugin(private val activity: Activity) : Plugin(activity) {
    private val work = Executors.newSingleThreadExecutor()
    // Opened again from the recent apps, Android repeats the old share: that one is done.
    @Volatile private var waiting: Intent? =
        activity.intent?.takeIf { isShare(it) && it.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY == 0 }
    @Volatile private var link: String? = null

    private fun isShare(i: Intent) = i.action == Intent.ACTION_SEND

    override fun onNewIntent(intent: Intent) {
        if (isShare(intent)) waiting = intent
    }

    @Command
    fun take(invoke: Invoke) {
        val i = waiting ?: return invoke.resolve(JSObject())
        waiting = null
        activity.intent = Intent(activity, activity.javaClass)
        work.execute {
            try {
                invoke.resolve(read(i))
            } catch (e: Throwable) { // a huge or broken file must not close Ultron
                Log.w("Ultron", "Share", e)
                invoke.reject("I couldn’t open that. Try sharing it again, or share a screenshot of it.")
            }
        }
    }

    private fun read(i: Intent): JSObject {
        val out = JSObject()
        val text = i.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString().orEmpty().take(MAX_TEXT)
        link = ShareRules.link(text)
        out.put("title", i.getStringExtra(Intent.EXTRA_SUBJECT).orEmpty().take(200))
        out.put("text", text)
        out.put("link", link.orEmpty())
        val file = IntentCompat.getParcelableExtra(i, Intent.EXTRA_STREAM, Uri::class.java) ?: return out
        // Only what the other app itself hands over: never a path, and never Ultron's own files.
        if (!ShareRules.mayOpen(file.scheme, file.authority, activity.packageName)) throw IOException("not a shared file")
        val type = activity.contentResolver.getType(file) ?: i.type.orEmpty()
        when {
            type.startsWith("image/") -> out.put("image", jpeg(photo(file)))
            type == "application/pdf" -> firstPage(file, out)
            type.startsWith("text/") -> out.put("text", open(file).reader().use { r ->
                val part = CharArray(MAX_TEXT)
                var n = 0
                while (n < part.size) { val got = r.read(part, n, part.size - n); if (got < 0) break; n += got }
                String(part, 0, n)
            })
            else -> throw IOException("type $type")
        }
        return out
    }

    private fun open(file: Uri) = activity.contentResolver.openInputStream(file) ?: throw IOException("empty")

    private fun photo(file: Uri): Bitmap {
        if (Build.VERSION.SDK_INT >= 28) // turns it upright, too
            return ImageDecoder.decodeBitmap(ImageDecoder.createSource(activity.contentResolver, file)) { d, info, _ ->
                d.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
                val by = SIDE.toFloat() / max(info.size.width, info.size.height)
                if (by < 1) d.setTargetSize(max(1, (info.size.width * by).roundToInt()), max(1, (info.size.height * by).roundToInt()))
            }
        val size = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        open(file).use { BitmapFactory.decodeStream(it, null, size) }
        val small = BitmapFactory.Options().apply { inSampleSize = max(1, max(size.outWidth, size.outHeight) / SIDE) }
        return open(file).use { BitmapFactory.decodeStream(it, null, small) } ?: throw IOException("no picture")
    }

    /** The AI sees a page as a picture, so scans work too. */
    private fun firstPage(file: Uri, out: JSObject) {
        val copy = File(activity.cacheDir, "shared.pdf") // PdfRenderer can't read every app's stream directly
        try {
            open(file).use { from ->
                copy.outputStream().use { to ->
                    val part = ByteArray(1 shl 16)
                    var all = 0L
                    while (true) {
                        val n = from.read(part)
                        if (n < 0) break
                        all += n
                        if (all > MAX_PDF) throw IOException("too big")
                        to.write(part, 0, n)
                    }
                }
            }
            ParcelFileDescriptor.open(copy, ParcelFileDescriptor.MODE_READ_ONLY).use { fd ->
                PdfRenderer(fd).use { pdf ->
                    pdf.openPage(0).use { page ->
                        val by = PDF_SIDE.toFloat() / max(page.width, page.height)
                        val b = Bitmap.createBitmap(max(1, (page.width * by).roundToInt()), max(1, (page.height * by).roundToInt()), Bitmap.Config.ARGB_8888)
                        b.eraseColor(Color.WHITE)
                        page.render(b, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                        out.put("image", jpeg(b))
                        out.put("pages", pdf.pageCount)
                    }
                }
            }
        } finally {
            copy.delete()
        }
    }

    private fun jpeg(b: Bitmap): String {
        val bytes = ByteArrayOutputStream().also { b.compress(Bitmap.CompressFormat.JPEG, 85, it) }
        return "data:image/jpeg;base64," + Base64.encodeToString(bytes.toByteArray(), Base64.NO_WRAP)
    }

    @Command
    fun page(invoke: Invoke) {
        val from = link ?: return invoke.reject("No link was shared")
        work.execute {
            try {
                invoke.resolve(JSObject().apply { put("page", fetch(from)) })
            } catch (e: Exception) {
                Log.w("Ultron", "Shared page", e)
                invoke.reject("page failed: ${e.javaClass.simpleName}")
            }
        }
    }

    /** Every hop is checked: a page on the internet can't send Ultron to something in your home. */
    private fun fetch(from: String): String {
        var at = URL(from)
        repeat(6) {
            if (!ShareRules.isWeb(at) || !InetAddress.getAllByName(at.host).all(ShareRules::isPublic)) throw IOException("not a public page")
            val c = at.openConnection() as HttpURLConnection
            try {
                c.instanceFollowRedirects = false
                c.connectTimeout = 6_000
                c.readTimeout = 8_000
                c.setRequestProperty("User-Agent", "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Mobile Safari/537.36")
                if (c.responseCode in 300..399) {
                    at = ShareRules.https(URL(at, c.getHeaderField("Location") ?: throw IOException("no address")))
                    return@repeat
                }
                if (c.responseCode != 200) throw IOException("HTTP ${c.responseCode}")
                if (c.contentType?.startsWith("text/") != true) throw IOException("not a page")
                return c.inputStream.reader().use { r ->
                    val out = StringBuilder()
                    val part = CharArray(8192)
                    while (out.length < 1_500_000) { val n = r.read(part); if (n < 0) break; out.append(part, 0, n) }
                    out.toString()
                }
            } finally {
                c.disconnect()
            }
        }
        throw IOException("too many hops")
    }

    private companion object {
        const val MAX_TEXT = 20_000
        const val MAX_PDF = 50_000_000L
        const val SIDE = 1280 // pixels of the longer side
        const val PDF_SIDE = 1600 // small print
    }
}

object ShareRules {
    private val LINK = Regex("https?://[^\\s<>\"]+", RegexOption.IGNORE_CASE)

    /** The first web address in what was shared, as https. */
    fun link(text: String): String? = LINK.find(text)?.value?.trimEnd('.', ',', ')', ']', '!', '?', ';', ':', '\'')
        ?.let { runCatching { https(URL(it)).toString() }.getOrNull() }

    fun https(u: URL): URL = if (u.protocol == "http" && u.port in setOf(-1, 80)) URL("https", u.host, u.file) else u

    /** https on its usual port, without a login in the address. */
    fun isWeb(u: URL) = u.protocol == "https" && u.port in setOf(-1, 443) && u.userInfo == null && u.host.isNotEmpty()

    /** Not this phone, your home network or your Tailscale network. */
    fun isPublic(a: InetAddress): Boolean {
        val b = a.address
        val first = b[0].toInt() and 0xff
        val second = b[1].toInt() and 0xff
        val shared = b.size == 4 && (first == 0 || (first == 100 && second in 64..127))
        val own6 = b.size == 16 && first and 0xfe == 0xfc
        return !(shared || own6 || a.isAnyLocalAddress || a.isLoopbackAddress || a.isLinkLocalAddress || a.isSiteLocalAddress || a.isMulticastAddress)
    }

    fun mayOpen(scheme: String?, authority: String?, me: String) =
        scheme == "content" && authority != null && authority.substringAfter('@').let { it != me && !it.startsWith("$me.") }
}
