package app.shirley.coach

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.text.InputType
import android.util.Log
import android.view.MotionEvent
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.webkit.CookieManager
import android.webkit.PermissionRequest
import android.webkit.RenderProcessGoneDetail
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.Toast
import android.window.OnBackInvokedDispatcher

/**
 * The whole app: a full-screen WebView on the base origin (app/index.html, served by server/server.py), plus
 * what a page can't do: the mic grant, keep-screen-on, kiosk mode and its parent-only exit, and the backup bridge.
 */
class MainActivity : Activity() {
    private lateinit var prefs: Prefs
    private lateinit var kiosk: Kiosk
    private lateinit var web: WebView

    /** The main frame's origin, kept for the JS bridge (which runs off the UI thread). */
    @Volatile
    private var pageOrigin: String? = null

    private var pendingMic: PermissionRequest? = null
    private var fileCallback: ValueCallback<Array<Uri>>? = null
    private var parentDialog: AlertDialog? = null

    private val handler = Handler(Looper.getMainLooper())
    private val openParent = Runnable { cornerArmed = false; showParentDialog() }
    private var cornerArmed = false
    private val cornerPx by lazy { (CORNER_DP * resources.displayMetrics.density) }

    private var wrongPins = 0
    private var lockedUntil = 0L

    @SuppressLint("SetJavaScriptEnabled", "JavascriptInterface")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = Prefs(this)
        kiosk = Kiosk(this)

        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG)

        web = WebView(this)
        val root = FrameLayout(this).apply {
            setBackgroundColor(getColor(R.color.shirley_bg))
            addView(web, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT))
        }
        setContentView(root)
        goFullScreen(root)

        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true            // localStorage: cards, history, settings
            mediaPlaybackRequiresUserGesture = false
            setSupportMultipleWindows(true)     // so window.open reaches onCreateWindow, which refuses it
            javaScriptCanOpenWindowsAutomatically = false
            allowFileAccess = false
            allowContentAccess = false
            setGeolocationEnabled(false)
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            safeBrowsingEnabled = true
            userAgentString = "$userAgentString ShirleyShell/${BuildConfig.VERSION_NAME}"
        }
        CookieManager.getInstance().apply {
            setAcceptCookie(true)
            setAcceptThirdPartyCookies(web, false)
        }
        web.webViewClient = ShellClient()
        web.webChromeClient = ShellChrome()
        web.setDownloadListener { _, _, _, _, _ -> }  // no downloads, no browser
        web.addJavascriptInterface(ShellBridge(this, kiosk) { isBaseOrigin(pageOrigin) }, "ShirleyShell")

        if (Build.VERSION.SDK_INT >= 33) {
            onBackInvokedDispatcher.registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT) { onBack() }
        }

        if (savedInstanceState == null || web.restoreState(savedInstanceState) == null) loadStart()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        if (intent.getBooleanExtra(EXTRA_RELOAD, false)) loadStart()
    }

    override fun onResume() {
        super.onResume()
        web.onResume()
        if (kiosk.isDeviceOwner) {
            if (prefs.kioskWanted) runCatching { kiosk.enter(this) }.onFailure { Log.w(TAG, "kiosk enter failed", it) }
            else kiosk.grantMic()
        }
    }

    override fun onPause() {
        CookieManager.getInstance().flush()
        web.onPause()
        cancelCorner()
        super.onPause()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        web.saveState(outState)
    }

    override fun onDestroy() {
        handler.removeCallbacksAndMessages(null)
        web.destroy()
        super.onDestroy()
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) goFullScreen(window.decorView)
    }

    // --- loading and navigation -------------------------------------------------------------------------------

    /** The one-time setup link (sets the device cookie, then redirects), else the base URL. */
    private fun loadStart() {
        val url = Pending.take() ?: (prefs.baseUrl + "/")
        web.loadUrl(url)
    }

    private fun isBaseOrigin(url: String?): Boolean {
        val o = Prefs.originOf(url) ?: return false
        return o == prefs.baseOrigin
    }

    private inner class ShellClient : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            val ok = isBaseOrigin(request.url.toString())
            if (!ok) Log.i(TAG, "blocked navigation to another origin (${request.url.scheme})")
            return !ok  // true = cancel. Other origins and schemes (intent:, tel:, mailto:) never load.
        }

        override fun onPageStarted(view: WebView, url: String?, favicon: Bitmap?) {
            pageOrigin = Prefs.originOf(url)
        }

        override fun doUpdateVisitedHistory(view: WebView, url: String?, isReload: Boolean) {
            pageOrigin = Prefs.originOf(url)
        }

        override fun onPageFinished(view: WebView, url: String?) {
            pageOrigin = Prefs.originOf(url)
            CookieManager.getInstance().flush()
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (request.isForMainFrame) showOffline()
        }

        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            Log.w(TAG, "WebView renderer gone (crash=${detail.didCrash()}); restarting")
            recreate()
            return true
        }
    }

    /** A calm bilingual page when the server can't be reached; it retries on its own. */
    private fun showOffline() {
        pageOrigin = null
        val base = prefs.baseUrl + "/"
        val html = """
            <!doctype html><meta name="viewport" content="width=device-width, initial-scale=1">
            <body style="font-family:sans-serif;background:#f8f1e7;color:#333;display:flex;align-items:center;
              justify-content:center;height:100vh;margin:0;text-align:center">
            <div><p style="font-size:22px">暂时连不上网络<br><span style="font-size:16px;color:#777">Can't connect right now</span></p>
            <p><a href="$base" style="font-size:20px;color:#2f6f5e">重试 · Try again</a></p></div>
            <script>setTimeout(function(){ location.href = ${'"'}$base${'"'}; }, 15000);</script>
        """.trimIndent()
        web.loadDataWithBaseURL(null, html, "text/html", "utf-8", null)
    }

    private inner class ShellChrome : WebChromeClient() {
        override fun onCreateWindow(view: WebView, isDialog: Boolean, isUserGesture: Boolean, resultMsg: android.os.Message?): Boolean {
            Log.i(TAG, "blocked window.open")
            return false
        }

        override fun onPermissionRequest(request: PermissionRequest) {
            runOnUiThread {
                val wantsMic = PermissionRequest.RESOURCE_AUDIO_CAPTURE in request.resources
                if (!wantsMic || !isBaseOrigin(request.origin.toString())) {
                    request.deny()
                    return@runOnUiThread
                }
                if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                    request.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE))
                } else {
                    pendingMic?.deny()
                    pendingMic = request
                    requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO, Manifest.permission.MODIFY_AUDIO_SETTINGS), REQ_MIC)
                }
            }
        }

        override fun onPermissionRequestCanceled(request: PermissionRequest) {
            if (pendingMic == request) pendingMic = null
        }

        override fun onShowFileChooser(
            view: WebView,
            callback: ValueCallback<Array<Uri>>,
            params: FileChooserParams,
        ): Boolean {
            if (!isBaseOrigin(pageOrigin)) return false
            Log.i(TAG, "file chooser for ${params.acceptTypes.joinToString()}")
            fileCallback?.onReceiveValue(null)
            fileCallback = callback
            // OPEN_DOCUMENT goes straight to the system picker (one package, so it can be allowlisted in lock
            // task), not to a chooser. "*/*": a .json in Downloads is often typed octet-stream; the page checks it.
            val intent = Intent(Intent.ACTION_OPEN_DOCUMENT)
                .addCategory(Intent.CATEGORY_OPENABLE)
                .setType("*/*")
                .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.mode == FileChooserParams.MODE_OPEN_MULTIPLE)
            // Inside lock task, the system picker is another package and must be allowlisted while it's open.
            kiosk.allowPicker(intent.resolveActivity(packageManager)?.packageName)
            return try {
                @Suppress("DEPRECATION")
                startActivityForResult(intent, REQ_FILE)
                true
            } catch (e: ActivityNotFoundException) {
                kiosk.restorePackages()
                fileCallback = null
                false
            }
        }
    }

    @Deprecated("Activity result API needs androidx; this is the platform one")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode == REQ_FILE) {
            kiosk.restorePackages()
            fileCallback?.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(resultCode, data))
            fileCallback = null
            return
        }
        @Suppress("DEPRECATION")
        super.onActivityResult(requestCode, resultCode, data)
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        if (requestCode != REQ_MIC) return
        val req = pendingMic ?: return
        pendingMic = null
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
            req.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE))
        } else {
            req.deny()
        }
    }

    // --- back, full screen ----------------------------------------------------------------------------------

    private fun onBack() {
        if (kiosk.inLockTask) return  // kiosk: Back does nothing
        if (web.canGoBack()) web.goBack() else moveTaskToBack(true)
    }

    // Below API 33 only; from 33 on the OnBackInvokedCallback registered in onCreate gets every back.
    @Deprecated("Only used below API 33")
    @Suppress("DEPRECATION")
    @SuppressLint("GestureBackNavigation")
    override fun onBackPressed() {
        onBack()
    }

    @Suppress("DEPRECATION")
    private fun goFullScreen(root: View) {
        if (Build.VERSION.SDK_INT >= 30) {
            window.setDecorFitsSystemWindows(false)
            window.insetsController?.apply {
                hide(WindowInsets.Type.systemBars())
                systemBarsBehavior = WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            }
            // Keep the page clear of the camera cutout and of bars while they're swiped in.
            root.setOnApplyWindowInsetsListener { v, insets ->
                val i = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout())
                v.setPadding(i.left, i.top, i.right, i.bottom)
                WindowInsets.CONSUMED
            }
        } else {
            window.decorView.systemUiVisibility = (View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                or View.SYSTEM_UI_FLAG_FULLSCREEN or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                or View.SYSTEM_UI_FLAG_LAYOUT_STABLE)
        }
    }

    // --- the hidden parent gesture: hold the top-left corner for 5 s ---------------------------------------

    override fun dispatchTouchEvent(ev: MotionEvent): Boolean {
        when (ev.actionMasked) {
            MotionEvent.ACTION_DOWN -> if (inCorner(ev.rawX, ev.rawY, 0f)) {
                cornerArmed = true
                handler.postDelayed(openParent, HOLD_MS)
            }
            MotionEvent.ACTION_MOVE -> if (cornerArmed && !inCorner(ev.rawX, ev.rawY, cornerPx / 2)) cancelCorner()
            MotionEvent.ACTION_POINTER_DOWN, MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> cancelCorner()
        }
        return super.dispatchTouchEvent(ev)  // the page still gets every touch
    }

    private fun inCorner(x: Float, y: Float, slop: Float) = x <= cornerPx + slop && y <= cornerPx + slop

    private fun cancelCorner() {
        if (cornerArmed) handler.removeCallbacks(openParent)
        cornerArmed = false
    }

    private fun showParentDialog() {
        if (parentDialog?.isShowing == true || isFinishing) return
        if (!prefs.hasPin) {
            showParentOptions()
            return
        }
        val now = SystemClock.elapsedRealtime()
        if (now < lockedUntil) {
            toast("请稍后再试 · Try again in ${(lockedUntil - now) / 1000 + 1} s")
            return
        }
        val input = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD
            hint = "PIN"
        }
        val pad = (20 * resources.displayMetrics.density).toInt()
        val box = FrameLayout(this).apply { setPadding(pad, pad / 2, pad, 0); addView(input) }
        parentDialog = AlertDialog.Builder(this)
            .setTitle("家长 · Parent")
            .setMessage("输入家长密码 · Enter the parent PIN")
            .setView(box)
            .setPositiveButton("OK") { _, _ ->
                if (prefs.checkPin(input.text.toString())) {
                    wrongPins = 0
                    showParentOptions()
                } else {
                    wrongPins++
                    if (wrongPins >= MAX_WRONG) {
                        wrongPins = 0
                        lockedUntil = SystemClock.elapsedRealtime() + LOCKOUT_MS
                    }
                    toast("密码不对 · Wrong PIN")
                }
            }
            .setNegativeButton("取消 · Cancel", null)
            .create()
            .also {
                it.window?.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_VISIBLE)
                it.show()
                input.requestFocus()
            }
    }

    private fun showParentOptions() {
        val owner = kiosk.isDeviceOwner
        val locked = kiosk.inLockTask
        val labels = mutableListOf<String>()
        val actions = mutableListOf<() -> Unit>()
        if (owner && locked) {
            labels += "退出锁定模式 · Leave kiosk mode"
            actions += { prefs.kioskWanted = false; kiosk.leave(this); toast("Kiosk mode off") }
        }
        if (owner && !locked) {
            labels += "进入锁定模式 · Enter kiosk mode"
            actions += { prefs.kioskWanted = true; kiosk.enter(this) }
        }
        if (owner) {
            labels += "完全移除锁定 · Remove kiosk completely"
            actions += { confirmRemove() }
        }
        labels += "重新加载 · Reload page"
        actions += { web.clearCache(false); loadStart() }
        val title = if (owner) "家长 · Parent" else "家长 · Parent (not device owner)"
        parentDialog = AlertDialog.Builder(this)
            .setTitle(title)
            .setItems(labels.toTypedArray()) { _, which -> actions[which]() }
            .setNegativeButton("取消 · Cancel", null)
            .show()
    }

    private fun confirmRemove() {
        parentDialog = AlertDialog.Builder(this)
            .setTitle("完全移除锁定? · Remove kiosk completely?")
            .setMessage("The phone goes back to normal and Shirley becomes an ordinary app that can be uninstalled. " +
                "To lock it again, the device owner must be set up over USB.")
            .setPositiveButton("移除 · Remove") { _, _ ->
                runCatching { kiosk.remove(this) }
                    .onSuccess { prefs.kioskWanted = true; toast("Kiosk removed. Shirley is a normal app now.") }
                    .onFailure { Log.w(TAG, "remove failed", it); toast("Remove failed: ${it.javaClass.simpleName}") }
            }
            .setNegativeButton("取消 · Cancel", null)
            .show()
    }

    private fun toast(msg: String) = Toast.makeText(this, msg, Toast.LENGTH_LONG).show()

    companion object {
        const val EXTRA_RELOAD = "app.shirley.coach.RELOAD"
        private const val TAG = "Shirley"
        private const val REQ_MIC = 1
        private const val REQ_FILE = 2
        private const val CORNER_DP = 60f
        private const val HOLD_MS = 5_000L
        private const val MAX_WRONG = 5
        private const val LOCKOUT_MS = 60_000L
    }
}
