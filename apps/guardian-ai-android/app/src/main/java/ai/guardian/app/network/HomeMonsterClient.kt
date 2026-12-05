package ai.guardian.app.network

import android.content.Context

/** OkHttp helper for Tunnel / USB health checks. Developed by Suckbob | Guardian Ai */
class HomeMonsterClient(context: Context) {
    private val connection = ConnectionManager.get(context)

    fun getBaseUrl(): String? = connection.getBaseUrl()

    fun connectionState(): ConnectionState = connection.state.value

    fun connectionMode(): ConnectionMode = connection.mode.value

    fun testConnection(): String = connection.testConnectionMessage()

    fun ping(): Boolean = connection.probeHealth()
}
