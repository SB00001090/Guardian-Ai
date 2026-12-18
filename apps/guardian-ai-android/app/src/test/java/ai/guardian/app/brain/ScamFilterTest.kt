package ai.guardian.app.brain

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ScamFilterTest {
    @Test
    fun highRiskPhrasesBlock() {
        for (phrase in listOf("請做轉帳驗證", "WhatsApp安全中心", "猜猜我是誰", "请立刻做转账验证")) {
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
    fun simplifiedShoppingContextIsNotHigh() {
        val result = ScamFilter.evaluate("淘宝客服说包裹问题要退款", channel = "sms")
        assertEquals("medium", result.riskLevel)
        assertEquals("warn", result.action)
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
        assertTrue(emergency.reasons.contains("fail_open:emergency"))
        for (number in listOf("112", "992", "+852 999")) {
            val opened = ScamFilter.evaluate("涉案", channel = "call", number = number)
            assertNotEquals(number, "block", opened.action)
        }
        val known = ScamFilter.evaluate("不要告訴家人", channel = "call", knownContact = true)
        assertNotEquals("block", known.action)
        val local = ScamFilter.evaluate("21234567", channel = "call")
        assertEquals("low", local.riskLevel)
        assertEquals("allow", local.action)
    }

    @Test
    fun localHongKongNumbersAreNotHighByThemselves() {
        for (phrase in listOf("我電話係 21234567", "公司線 3456 7890", "58-123456 呢個號碼")) {
            val result = ScamFilter.evaluate(phrase, channel = "call")
            assertEquals(phrase, "low", result.riskLevel)
            assertEquals(phrase, "allow", result.action)
        }
    }

    @Test
    fun scamScriptStillBlocksWhenALocalNumberIsPresent() {
        val result = ScamFilter.evaluate("由 21234567 打來，叫我做轉帳驗證", channel = "call")
        assertEquals("high", result.riskLevel)
        assertEquals("block", result.action)
        assertTrue(result.reasons.contains("number_prefix:2"))
    }

    @Test
    fun behaviorRulesRaiseSplitPhrasingToHigh() {
        val samples = listOf(
            "請把驗證碼打入金額欄",
            "下載一個 App 然後開啟 NFC",
            "不要告訴你的家人同銀行",
            "原線唔好收線，用另一部手機打",
            "朋友話我換咗電話，即刻轉帳",
        )
        for (phrase in samples) {
            val result = ScamFilter.evaluate(phrase, channel = "call")
            assertEquals(phrase, "high", result.riskLevel)
            assertEquals(phrase, "block", result.action)
        }
    }

    @Test
    fun hashSenderFakeBankUpgradeRebateSmsIsBlocked() {
        val result = ScamFilter.evaluate(
            "銀行系統升級，登入即可獲現金回贈幾百港幣",
            channel = "sms",
            sender = "#HSBC",
        )
        assertEquals("high", result.riskLevel)
        assertEquals("block", result.action)
        assertTrue(result.reasons.contains("future:2g_sms:hash_sender_bank_lure"))
    }

    @Test
    fun fakeAlipayHkSuspendedAccountSmsIsBlocked() {
        val result = ScamFilter.evaluate(
            "AlipayHK：因安全原因，你的帳戶已被暫停，請點擊連結核實身份",
            channel = "sms",
        )
        assertEquals("high", result.riskLevel)
        assertEquals("block", result.action)
        assertTrue(result.reasons.contains("future:2g_sms:alipayhk_suspended"))
    }

    @Test
    fun targetedPersonalizedPhishingLureIsCaught() {
        val result = ScamFilter.evaluate(
            "親愛的陳先生，根據你的帳戶紀錄，請點擊連結登入並核實身份",
            channel = "sms",
        )
        assertEquals("high", result.riskLevel)
        assertEquals("block", result.action)
        assertTrue(result.reasons.contains("future:targeted_scam:personalized_lure"))
    }

    @Test
    fun signalDropTo2gWithSuspiciousSmsIsBlocked() {
        val result = ScamFilter.evaluate(
            "電話訊號突然跌落2G，隨後收到銀行短訊要你登入領回贈",
            channel = "sms",
        )
        assertEquals("high", result.riskLevel)
        assertEquals("block", result.action)
        assertTrue(result.reasons.contains("future:2g_sms:signal_drop"))
    }

    @Test
    fun fakeBaseStationWithSuspiciousSmsIsBlocked() {
        val result = ScamFilter.evaluate(
            "附近出現偽基站，請立刻點擊短訊連結登入銀行",
            channel = "sms",
        )
        assertEquals("high", result.riskLevel)
        assertEquals("block", result.action)
        assertTrue(result.reasons.contains("future:2g_sms:fake_base_station"))
    }

    @Test
    fun benignMentionsOf2gBankOrNameStayAllowed() {
        val samples = listOf(
            "我部電話而家係2G，上網好慢",
            "銀行今日休息，聽日先去",
            "陳先生，今晚一齊食飯",
            "支付寶香港今日運作正常",
            "#週末 行山團集合",
        )
        for (phrase in samples) {
            val result = ScamFilter.evaluate(phrase, channel = "sms")
            assertEquals(phrase, "low", result.riskLevel)
            assertEquals(phrase, "allow", result.action)
        }
    }

    @Test
    fun twoGReceiveNetworkPlusVerificationIsBlocked() {
        for (network in listOf("2G", "GSM", "EDGE", "NETWORK_TYPE_EDGE")) {
            val result = ScamFilter.evaluate(
                "請驗證身份後再繼續",
                channel = "sms",
                networkType = network,
            )
            assertEquals(network, "high", result.riskLevel)
            assertEquals(network, "block", result.action)
            assertTrue(result.reasons.contains("future:2g_sms:receive_network"))
        }
    }

    @Test
    fun twoGReceiveNetworkAloneDoesNotBlockBenignText() {
        val result = ScamFilter.evaluate("今晚一齊食飯", channel = "sms", networkType = "2G")
        assertEquals("low", result.riskLevel)
        assertEquals("allow", result.action)
        assertFalse(result.reasons.contains("receive_network:2g"))
        assertFalse(result.reasons.contains("future:2g_sms:receive_network"))
    }

    @Test
    fun twoGReceiveNetworkRaisesLoginRebateSmsWithoutHashSender() {
        val lure = "銀行系統升級，登入即可獲現金回贈幾百港幣"
        val on2g = ScamFilter.evaluate(lure, channel = "sms", sender = "HSBC", networkType = "2G")
        assertEquals("high", on2g.riskLevel)
        assertEquals("block", on2g.action)
        assertTrue(on2g.reasons.contains("future:2g_sms:receive_network"))

        val onLte = ScamFilter.evaluate(lure, channel = "sms", sender = "HSBC", networkType = "LTE")
        assertNotEquals("block", onLte.action)
    }

    @Test
    fun contentRulesStillWorkWhenNetworkTypeIsOmitted() {
        val result = ScamFilter.evaluate(
            "AlipayHK：因安全原因，你的帳戶已被暫停，請點擊連結核實身份",
            channel = "sms",
        )
        assertEquals("high", result.riskLevel)
        assertEquals("block", result.action)

        val ordinary = ScamFilter.evaluate("請驗證身份", channel = "sms")
        assertEquals("medium", ordinary.riskLevel)
        assertEquals("warn", ordinary.action)
    }

    @Test
    fun highRiskAssessmentKeepsReasonsWithoutTheOriginalBody() {
        val body = "AlipayHK：因安全原因，你的帳戶已被暫停，請點擊連結核實身份"
        val result = ScamFilter.evaluate(body, channel = "sms")
        assertEquals("block", result.action)
        assertTrue(result.reasons.contains("future:2g_sms:alipayhk_suspended"))
        assertFalse(result.reasons.any { it.contains("帳戶已被暫停") })
        assertFalse(result.reasons.any { body in it })
    }

    @Test
    fun receiveNetworkMapsOnly2gFamilyTypes() {
        assertEquals("GPRS", ReceiveNetwork.labelForTelephonyType(1))
        assertEquals("EDGE", ReceiveNetwork.labelForTelephonyType(2))
        assertEquals("GSM", ReceiveNetwork.labelForTelephonyType(16))
        assertEquals(null, ReceiveNetwork.labelForTelephonyType(13))
        assertTrue(ScamFilter.is2gReceiveNetwork("NETWORK_TYPE_EDGE"))
        assertFalse(ScamFilter.is2gReceiveNetwork("LTE"))
        assertFalse(ScamFilter.is2gReceiveNetwork(null))
    }
}
