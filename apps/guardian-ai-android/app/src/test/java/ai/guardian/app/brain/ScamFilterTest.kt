package ai.guardian.app.brain

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test

class ScamFilterTest {
    @Test
    fun highRiskPhrasesBlock() {
        for (phrase in listOf("請做轉帳驗證", "WhatsApp安全中心", "猜猜我是誰")) {
            val result = ScamFilter.evaluate(phrase, channel = "sms")
            assertEquals(phrase, "high", result.riskLevel)
            assertEquals(phrase, "block", result.action)
        }
    }

    @Test
    fun ordinaryShoppingStaysMedium() {
        val result = ScamFilter.evaluate("HKTVmall 客服話我帳戶異常，想退款", channel = "message")
        assertEquals("medium", result.riskLevel)
        assertNotEquals("block", result.action)
    }

    @Test
    fun normalChatStaysLow() {
        val result = ScamFilter.evaluate("今晚一齊食飯？", channel = "message")
        assertEquals("low", result.riskLevel)
        assertEquals("allow", result.action)
    }

    @Test
    fun emergencyAndKnownContactAreNotBlocked() {
        val emergency = ScamFilter.evaluate("轉帳驗證", channel = "call", number = "999")
        assertNotEquals("block", emergency.action)
        val known = ScamFilter.evaluate("不要告訴家人", channel = "call", knownContact = true)
        assertNotEquals("block", known.action)
        val local = ScamFilter.evaluate("21234567", channel = "call")
        assertEquals("low", local.riskLevel)
        assertEquals("allow", local.action)
    }
}
