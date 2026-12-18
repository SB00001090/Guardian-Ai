package ai.guardian.app.brain

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.telephony.TelephonyManager
import androidx.core.content.ContextCompat

/**
 * Reads the phone's current mobile network generation when the OS already
 * allows it. This is a receive-network label for [ScamFilter] only.
 * It does not change radio state, scan base stations, or send messages.
 */
object ReceiveNetwork {
    // Values match TelephonyManager.NETWORK_TYPE_* so unit tests can run
    // without loading the Android framework constants.
    private const val TYPE_GPRS = 1
    private const val TYPE_EDGE = 2
    private const val TYPE_GSM = 16

    fun labelForTelephonyType(networkType: Int): String? = when (networkType) {
        TYPE_GPRS -> "GPRS"
        TYPE_EDGE -> "EDGE"
        TYPE_GSM -> "GSM"
        else -> null
    }

    fun current(context: Context): String? {
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.READ_PHONE_STATE)
            != PackageManager.PERMISSION_GRANTED
        ) {
            return null
        }
        return try {
            val telephony = context.getSystemService(Context.TELEPHONY_SERVICE) as? TelephonyManager
                ?: return null
            val type = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
                telephony.dataNetworkType
            } else {
                @Suppress("DEPRECATION")
                telephony.networkType
            }
            labelForTelephonyType(type)
        } catch (_: SecurityException) {
            null
        }
    }
}
