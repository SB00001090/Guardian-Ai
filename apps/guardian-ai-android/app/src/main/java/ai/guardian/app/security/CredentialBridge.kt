package ai.guardian.app.security

import android.content.Context

/**
 * Local API-token cache. Guardian sync uses [ai.guardian.app.guardian.GuardianCredentials]
 * and an E2E passphrase. This app does not request Call Guard tokens.
 */
object CredentialBridge {
    private const val PREFS = "guardian_ai"
    private const val KEY_TOKEN = "api_token"
    private const val KEY_EXPIRES = "api_token_expires"

    fun getToken(context: Context): String? {
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val expires = prefs.getLong(KEY_EXPIRES, 0)
        val token = prefs.getString(KEY_TOKEN, null)
        if (token != null && System.currentTimeMillis() / 1000 < expires - 30) {
            return token
        }
        return null
    }

    fun clear(context: Context) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit()
            .remove(KEY_TOKEN)
            .remove(KEY_EXPIRES)
            .apply()
    }
}
