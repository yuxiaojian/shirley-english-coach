package app.shirley.coach

import android.content.ContentValues
import android.content.Context
import android.os.Environment
import android.provider.MediaStore
import android.util.Log
import android.webkit.JavascriptInterface

/**
 * `window.ShirleyShell`, the contract with app/index.html (see wiki/android.md):
 *   isShell(): boolean, isKiosk(): boolean, saveBackup(filename, text): string (display path, "" on failure).
 * Every method answers only while the main frame is on the base origin ([pageOrigin]).
 */
class ShellBridge(
    private val context: Context,
    private val kiosk: Kiosk,
    private val allowed: () -> Boolean,
) {
    @JavascriptInterface
    fun isShell(): Boolean = allowed()

    @JavascriptInterface
    fun isKiosk(): Boolean = allowed() && kiosk.inLockTask

    @JavascriptInterface
    fun saveBackup(filename: String?, text: String?): String {
        if (!allowed() || text == null) return ""
        val name = safeName(filename)
        val resolver = context.contentResolver
        val values = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, "application/json")
            put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }
        val uri = try {
            resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
        } catch (e: Exception) {
            Log.w(TAG, "backup insert failed", e); null
        } ?: return ""
        return try {
            resolver.openOutputStream(uri, "w")!!.use { it.write(text.toByteArray(Charsets.UTF_8)) }
            resolver.update(uri, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null)
            // MediaStore renames on a clash ("name (1).json"); report the name it really used.
            val shown = resolver.query(uri, arrayOf(MediaStore.MediaColumns.DISPLAY_NAME), null, null, null)
                ?.use { c -> if (c.moveToFirst()) c.getString(0) else null } ?: name
            "${Environment.DIRECTORY_DOWNLOADS}/$shown"
        } catch (e: Exception) {
            Log.w(TAG, "backup write failed", e)
            runCatching { resolver.delete(uri, null, null) }
            ""
        }
    }

    private fun safeName(filename: String?): String {
        var n = (filename ?: "").substringAfterLast('/').replace(Regex("[^A-Za-z0-9._-]"), "_").trim('.', '_')
        if (n.isEmpty()) n = "shirley-backup"
        if (!n.lowercase().endsWith(".json")) n += ".json"
        return n.take(120)
    }

    companion object {
        private const val TAG = "ShirleyBridge"
    }
}
