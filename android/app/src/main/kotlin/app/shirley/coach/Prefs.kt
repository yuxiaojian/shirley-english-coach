package app.shirley.coach

import android.content.Context
import android.net.Uri
import android.util.Base64
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec

/** The shell's own settings: the base URL, the parent PIN (salted hash only) and whether kiosk mode is wanted. */
class Prefs(context: Context) {
    private val sp = context.getSharedPreferences("shell", Context.MODE_PRIVATE)

    /** The page's base URL, without a trailing slash. Set by `--es base_url`, else the build default. */
    var baseUrl: String
        get() = sp.getString(KEY_BASE_URL, null) ?: BuildConfig.DEFAULT_BASE_URL
        set(value) = sp.edit().putString(KEY_BASE_URL, value.trimEnd('/')).apply()

    val baseOrigin: String get() = originOf(baseUrl) ?: ""

    /** True unless the parent chose "Leave kiosk mode". Only matters when the app is the device owner. */
    var kioskWanted: Boolean
        get() = sp.getBoolean(KEY_KIOSK, true)
        set(value) = sp.edit().putBoolean(KEY_KIOSK, value).apply()

    val hasPin: Boolean get() = sp.contains(KEY_PIN_HASH)

    fun setPin(pin: String) {
        val salt = ByteArray(16).also { SecureRandom().nextBytes(it) }
        sp.edit()
            .putString(KEY_PIN_SALT, b64(salt))
            .putString(KEY_PIN_HASH, b64(hash(pin, salt, ITERATIONS)))
            .putInt(KEY_PIN_ITER, ITERATIONS)
            .apply()
    }

    fun checkPin(pin: String): Boolean {
        val salt = sp.getString(KEY_PIN_SALT, null) ?: return false
        val stored = sp.getString(KEY_PIN_HASH, null) ?: return false
        val iter = sp.getInt(KEY_PIN_ITER, ITERATIONS)
        val got = hash(pin, Base64.decode(salt, Base64.NO_WRAP), iter)
        return MessageDigest.isEqual(got, Base64.decode(stored, Base64.NO_WRAP))
    }

    private fun hash(pin: String, salt: ByteArray, iter: Int): ByteArray {
        val spec = PBEKeySpec(pin.toCharArray(), salt, iter, 256)
        try {
            return SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
        } finally {
            spec.clearPassword()
        }
    }

    private fun b64(b: ByteArray) = Base64.encodeToString(b, Base64.NO_WRAP)

    companion object {
        private const val KEY_BASE_URL = "base_url"
        private const val KEY_KIOSK = "kiosk_wanted"
        private const val KEY_PIN_SALT = "pin_salt"
        private const val KEY_PIN_HASH = "pin_hash"
        private const val KEY_PIN_ITER = "pin_iter"
        private const val ITERATIONS = 120_000

        /** "scheme://host[:port]" with default ports dropped, or null if it isn't an http(s) URL. */
        fun originOf(url: String?): String? {
            if (url == null) return null
            val u = Uri.parse(url)
            val scheme = u.scheme?.lowercase() ?: return null
            if (scheme != "http" && scheme != "https") return null
            val host = u.host?.lowercase() ?: return null
            if (host.isEmpty()) return null
            val port = u.port
            val defaultPort = if (scheme == "https") 443 else 80
            return if (port == -1 || port == defaultPort) "$scheme://$host" else "$scheme://$host:$port"
        }
    }
}
