package app.shirley.coach

import android.Manifest
import android.app.Activity
import android.app.ActivityManager
import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.os.UserManager
import android.util.Log

/**
 * Device owner + lock task. Everything [enter] sets, [leave] undoes, and [remove] also gives up the device owner,
 * so the phone can go back to a clean state (see wiki/android.md, "Return checklist").
 */
class Kiosk(private val context: Context) {
    private val dpm = context.getSystemService(DevicePolicyManager::class.java)
    private val am = context.getSystemService(ActivityManager::class.java)
    private val admin = AdminReceiver.component(context)
    private val pkg = context.packageName

    val isDeviceOwner: Boolean get() = dpm.isDeviceOwnerApp(pkg)

    val inLockTask: Boolean get() = am.lockTaskModeState != ActivityManager.LOCK_TASK_MODE_NONE

    /** Configure kiosk mode and lock the task. Only as device owner; call from a resumed activity. */
    fun enter(activity: Activity) {
        if (!isDeviceOwner) return
        dpm.setLockTaskPackages(admin, arrayOf(pkg))
        dpm.setLockTaskFeatures(admin, DevicePolicyManager.LOCK_TASK_FEATURE_NONE)
        setHomeAliasEnabled(true)
        val home = IntentFilter(Intent.ACTION_MAIN).apply {
            addCategory(Intent.CATEGORY_HOME)
            addCategory(Intent.CATEGORY_DEFAULT)
        }
        dpm.addPersistentPreferredActivity(admin, home, homeAlias())
        dpm.setStatusBarDisabled(admin, true)
        dpm.setKeyguardDisabled(admin, true)
        RESTRICTIONS.forEach { dpm.addUserRestriction(admin, it) }
        grantMic()
        if (!inLockTask) activity.startLockTask()
    }

    /** Leave kiosk mode: the phone works normally again, but the app stays device owner (can re-enter). */
    fun leave(activity: Activity?) {
        if (inLockTask) runCatching { activity?.stopLockTask() }
        if (!isDeviceOwner) return
        dpm.clearPackagePersistentPreferredActivities(admin, pkg)
        setHomeAliasEnabled(false)
        dpm.setStatusBarDisabled(admin, false)
        dpm.setKeyguardDisabled(admin, false)
        RESTRICTIONS.forEach { dpm.clearUserRestriction(admin, it) }
        // Empty allowlist, so android:lockTaskMode="if_whitelisted" doesn't re-lock on the next launch.
        dpm.setLockTaskPackages(admin, arrayOf())
    }

    /** Undo everything and give up the device owner. Afterwards the app can be uninstalled like any app. */
    fun remove(activity: Activity?) {
        leave(activity)
        if (!isDeviceOwner) return
        runCatching {
            dpm.setPermissionGrantState(admin, pkg, Manifest.permission.RECORD_AUDIO,
                DevicePolicyManager.PERMISSION_GRANT_STATE_DEFAULT)
        }
        @Suppress("DEPRECATION")
        dpm.clearDeviceOwnerApp(pkg)
        if (dpm.isAdminActive(admin)) runCatching { dpm.removeActiveAdmin(admin) }
        Log.i(TAG, "device owner cleared")
    }

    /** As device owner, grant the mic to ourselves, so no permission dialog is needed inside lock task. */
    fun grantMic() {
        if (!isDeviceOwner) return
        runCatching {
            dpm.setPermissionGrantState(admin, pkg, Manifest.permission.RECORD_AUDIO,
                DevicePolicyManager.PERMISSION_GRANT_STATE_GRANTED)
        }.onFailure { Log.w(TAG, "could not grant RECORD_AUDIO", it) }
    }

    /**
     * Lock task only lets allowlisted packages start. The file picker (for Restore) is another package, so it
     * is allowed for as long as the picker is open. [restorePackages] puts the allowlist back.
     */
    fun allowPicker(pickerPackage: String?) {
        if (!isDeviceOwner || !inLockTask || pickerPackage == null || pickerPackage == "android") return
        dpm.setLockTaskPackages(admin, arrayOf(pkg, pickerPackage))
    }

    fun restorePackages() {
        if (!isDeviceOwner || !inLockTask) return
        dpm.setLockTaskPackages(admin, arrayOf(pkg))
    }

    fun setHomeAliasEnabled(enabled: Boolean) {
        context.packageManager.setComponentEnabledSetting(
            homeAlias(),
            if (enabled) PackageManager.COMPONENT_ENABLED_STATE_ENABLED
            else PackageManager.COMPONENT_ENABLED_STATE_DEFAULT,  // default = disabled in the manifest
            PackageManager.DONT_KILL_APP,
        )
    }

    private fun homeAlias() = ComponentName(pkg, "$pkg.HomeAlias")

    companion object {
        private const val TAG = "ShirleyKiosk"

        /** Set in kiosk mode, cleared on leave and removal. Never DISALLOW_FACTORY_RESET or
         *  DISALLOW_DEBUGGING_FEATURES: a reset and adb are needed to return the phone. */
        val RESTRICTIONS = listOf(
            UserManager.DISALLOW_INSTALL_APPS,
            UserManager.DISALLOW_ADD_USER,
            UserManager.DISALLOW_SAFE_BOOT,
        )
    }
}
