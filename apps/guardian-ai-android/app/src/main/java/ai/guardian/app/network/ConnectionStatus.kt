package ai.guardian.app.network

import org.json.JSONObject

/**
 * Pure connection-status helpers for the home screen and auto-reconnect loop.
 * No Tailscale, QR, or LAN address handling.
 */
object ConnectionStatus {
    const val MIN_RECONNECT_MS = 5_000L
    const val MAX_RECONNECT_MS = 60_000L
    const val KEEPALIVE_MS = 60_000L

    /** Backoff after failed probes. Attempt 0 waits 5s, then 10s, 20s, 40s, then 60s. */
    fun reconnectDelayMs(failedAttempts: Int): Long {
        val exp = failedAttempts.coerceIn(0, 4)
        return (MIN_RECONNECT_MS shl exp).coerceAtMost(MAX_RECONNECT_MS)
    }

    fun waitBeforeNextProbe(connected: Boolean, failedAttempts: Int): Long =
        if (connected) KEEPALIVE_MS else reconnectDelayMs(failedAttempts)

    fun offlineState(hasCache: Boolean): ConnectionState =
        if (hasCache) ConnectionState.DEGRADED else ConnectionState.OFFLINE

    /**
     * Short label for a cached `/health` body. Raw JSON is not shown, so a
     * tunnel URL inside the payload is not copied onto the screen or a notification.
     */
    fun summarizeHealth(body: String?): String? {
        if (body.isNullOrBlank()) return null
        return try {
            val json = JSONObject(body)
            val parts = mutableListOf<String>()
            if (json.has("ok")) {
                parts += if (json.optBoolean("ok", false)) "服務曾回應 ok" else "服務曾回應未就緒"
            }
            safeToken(json.optString("version"))?.let { parts += "v$it" }
            safeToken(json.optString("status"))?.let { parts += it }
            parts.take(3).joinToString(" · ").ifBlank { "已儲存上次健康檢查" }
        } catch (_: Exception) {
            "已儲存上次健康檢查"
        }
    }

    fun formatAge(nowMs: Long, thenMs: Long?): String {
        if (thenMs == null || thenMs <= 0L) return "尚未成功連線"
        val minutes = ((nowMs - thenMs).coerceAtLeast(0L)) / 60_000L
        return when {
            minutes < 1L -> "剛剛連線成功"
            minutes < 60L -> "上次成功 $minutes 分鐘前"
            else -> {
                val hours = minutes / 60L
                if (hours < 48L) "上次成功 $hours 小時前" else "上次成功 ${hours / 24L} 日前"
            }
        }
    }

    fun reconnectLabel(state: ConnectionState, failedAttempts: Int): String? = when (state) {
        ConnectionState.CONNECTED -> null
        ConnectionState.CONNECTING -> "正在連線…"
        else -> if (failedAttempts <= 0) "將自動重試 USB 與 Tunnel" else "自動重試第 $failedAttempts 次"
    }

    private fun safeToken(raw: String): String? {
        val value = raw.trim()
        if (value.isEmpty() || value.length > 40) return null
        if (value.contains("http", ignoreCase = true) || value.contains("://")) return null
        return value
    }
}
