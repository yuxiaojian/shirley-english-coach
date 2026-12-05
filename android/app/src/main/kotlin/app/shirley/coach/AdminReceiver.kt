package app.shirley.coach

import android.app.admin.DeviceAdminReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent

/** The device-admin component that becomes the device owner (`dpm set-device-owner app.shirley.coach/.AdminReceiver`). */
class AdminReceiver : DeviceAdminReceiver() {
    override fun onDisabled(context: Context, intent: Intent) {
        // Removed from outside (e.g. `adb shell dpm remove-active-admin`): Android drops the owner's policies;
        // undo what is ours to undo, so the app goes back to being a normal app.
        Kiosk(context).setHomeAliasEnabled(false)
    }

    companion object {
        fun component(context: Context) = ComponentName(context, AdminReceiver::class.java)
    }
}
