package ai.guardian.app

import ai.guardian.app.network.ConnectionState
import ai.guardian.app.network.ConnectionStatus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ConnectionStatusTest {
    @Test
    fun reconnectBackoffCapsAtOneMinute() {
        assertEquals(5_000L, ConnectionStatus.reconnectDelayMs(0))
        assertEquals(10_000L, ConnectionStatus.reconnectDelayMs(1))
        assertEquals(20_000L, ConnectionStatus.reconnectDelayMs(2))
        assertEquals(60_000L, ConnectionStatus.reconnectDelayMs(8))
        assertEquals(ConnectionStatus.KEEPALIVE_MS, ConnectionStatus.waitBeforeNextProbe(true, 4))
        assertEquals(20_000L, ConnectionStatus.waitBeforeNextProbe(false, 2))
    }

    @Test
    fun offlineStateUsesCache() {
        assertEquals(ConnectionState.DEGRADED, ConnectionStatus.offlineState(true))
        assertEquals(ConnectionState.OFFLINE, ConnectionStatus.offlineState(false))
    }

    @Test
    fun healthSummaryDropsUrls() {
        val summary = ConnectionStatus.summarizeHealth(
            """{"ok":true,"version":"1.4.0","status":"ready","tunnel":"https://secret.trycloudflare.com"}""",
        )
        assertEquals("服務曾回應 ok · v1.4.0 · ready", summary)
        assertTrue(summary!!.contains("https").not())
        assertEquals("已儲存上次健康檢查", ConnectionStatus.summarizeHealth("not-json"))
        assertNull(ConnectionStatus.summarizeHealth("  "))
    }

    @Test
    fun formatAgeAndReconnectLabel() {
        val now = 1_700_000_000_000L
        assertEquals("尚未成功連線", ConnectionStatus.formatAge(now, null))
        assertEquals("剛剛連線成功", ConnectionStatus.formatAge(now, now - 10_000L))
        assertEquals("上次成功 5 分鐘前", ConnectionStatus.formatAge(now, now - 5 * 60_000L))
        assertEquals("上次成功 3 小時前", ConnectionStatus.formatAge(now, now - 3 * 3_600_000L))
        assertNull(ConnectionStatus.reconnectLabel(ConnectionState.CONNECTED, 2))
        assertEquals("正在連線…", ConnectionStatus.reconnectLabel(ConnectionState.CONNECTING, 2))
        assertEquals("自動重試第 2 次", ConnectionStatus.reconnectLabel(ConnectionState.DEGRADED, 2))
    }
}
