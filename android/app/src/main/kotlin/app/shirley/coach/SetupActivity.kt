package app.shirley.coach

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.widget.Toast

/**
 * Setup over adb. The manifest guards it with android.permission.DUMP, which the adb shell holds and no
 * installable app can get, so only someone with USB access can change the URL or the PIN:
 *
 *   adb shell am start -n app.shirley.coach/.SetupActivity \
 *     --es base_url 'https://…'  --es setup_url 'https://…/?t=…'  --es parent_pin '…'
 *
 * Every extra is optional. Never logs the URL, the token or the PIN.
 */
class SetupActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val prefs = Prefs(this)
        val notes = mutableListOf<String>()

        intent.getStringExtra(EXTRA_BASE_URL)?.trim()?.takeIf { it.isNotEmpty() }?.let { url ->
            if (Prefs.originOf(url) != null) {
                prefs.baseUrl = url
                notes += "base URL saved"
            } else {
                notes += "base_url ignored: not an http(s) URL"
            }
        }
        intent.getStringExtra(EXTRA_PIN)?.let { pin ->
            if (pin.length in 4..12 && pin.all { it in '0'..'9' }) {  // the exit dialog has a number pad
                prefs.setPin(pin)
                notes += "PIN saved"
            } else {
                notes += "parent_pin ignored: use 4 to 12 digits"
            }
        }
        intent.getStringExtra(EXTRA_SETUP_URL)?.trim()?.takeIf { it.isNotEmpty() }?.let { url ->
            if (Prefs.originOf(url) == prefs.baseOrigin) {
                Pending.setupUrl = url
                notes += "setup link loading"
            } else {
                notes += "setup_url ignored: not on the base URL's origin"
            }
        }

        if (notes.isNotEmpty()) Toast.makeText(this, notes.joinToString("; "), Toast.LENGTH_LONG).show()
        startActivity(Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            .putExtra(MainActivity.EXTRA_RELOAD, true))
        finish()
    }

    companion object {
        const val EXTRA_BASE_URL = "base_url"
        const val EXTRA_SETUP_URL = "setup_url"
        const val EXTRA_PIN = "parent_pin"
    }
}

/** Hands the one-time setup URL to MainActivity in memory only (never an intent extra others could send). */
object Pending {
    @Volatile
    var setupUrl: String? = null

    fun take(): String? = setupUrl.also { setupUrl = null }
}
