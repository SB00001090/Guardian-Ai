package ai.guardian.app.brain

import org.json.JSONArray
import org.json.JSONObject

/**
 * On-device Guardian Brain scam screen for call metadata.
 * Call and SMS text stays on the phone — this does not upload it.
 * Rule text matches monster_ai/modules/guardian/brain/scam_rules.py.
 */
object ScamFilter {
    private val highKeywords = listOf(
        "轉帳驗證", "验证码当金额", "驗證碼當金額", "把驗證碼輸入轉帳金額",
        "不要告訴家人", "不要告訴銀行", "絕對保密", "案件機密",
        "不要掛線", "原線不要掛斷", "用另一部手機撥號",
        "開NFC", "開啟NFC", "下載這個App", "下載APK",
        "螢幕共享", "遠端協助", "WhatsApp安全中心", "帳戶即將被停用",
        "訂單問題需要退款", "猜猜我是誰", "我換咗電話", "緊急要用錢",
        "保證金", "資產審查", "假冒警方", "廉政公署", "衞生署", "衛生署",
        "公安", "洗黑錢", "涉案",
    )

    private val mediumKeywords = listOf(
        "退款", "取消訂單", "帳戶異常", "驗證身份", "客服", "銀聯",
        "淘寶", "拼多多", "HKTVmall", "Alipay", "香港航空", "電訊商",
        "保費到期", "會籍", "包裹問題", "高回報", "保證獲利", "投資機會", "加密貨幣",
    )

    private val emergency = setOf("999", "112", "992")

    data class Assessment(
        val riskLevel: String,
        val reasons: List<String>,
        val action: String,
        val channel: String,
    ) {
        fun toJson(): JSONObject {
            val reasonsJson = JSONArray()
            reasons.forEach { reasonsJson.put(it) }
            return JSONObject()
                .put("risk_level", riskLevel)
                .put("reasons", reasonsJson)
                .put("action", action)
                .put("channel", channel)
        }
    }

    fun evaluate(
        text: String,
        channel: String = "call",
        knownContact: Boolean = false,
        number: String? = null,
    ): Assessment {
        require(channel == "call" || channel == "sms" || channel == "message") {
            "unsupported channel: $channel"
        }
        val blob = text
        val reasons = mutableListOf<String>()
        var high = false
        var medium = false
        for (keyword in highKeywords) {
            if (contains(blob, keyword)) {
                reasons += "keyword:$keyword"
                high = true
            }
        }
        for (keyword in mediumKeywords) {
            if (contains(blob, keyword)) {
                reasons += "keyword:$keyword"
                medium = true
            }
        }
        if (behaviorHit(blob)) {
            reasons += "behavior:hk_scam"
            high = true
        }
        var level = when {
            high -> "high"
            medium -> "medium"
            else -> "low"
        }
        var action = when (level) {
            "high" -> "block"
            "medium" -> "warn"
            else -> "allow"
        }
        if (knownContact || isEmergency(number)) {
            reasons += if (isEmergency(number)) "fail_open:emergency" else "fail_open:known_contact"
            if (action == "block") {
                level = "medium"
                action = "warn"
            }
        }
        return Assessment(level, reasons, action, channel)
    }

    private fun contains(text: String, keyword: String): Boolean {
        if (keyword in text) return true
        return keyword.lowercase() in text.lowercase()
    }

    private fun behaviorHit(text: String): Boolean {
        val code = "驗證碼" in text || "验证码" in text
        val amount = "金額" in text || "金额" in text
        if (code && amount) return true
        val download = "下載" in text || "下载" in text || "安裝" in text
        val app = "App" in text || "APP" in text || "APK" in text || "apk" in text
        if (download && app && "NFC" in text.uppercase()) return true
        val secrecy = listOf("不要告訴", "絕對保密", "案件機密").any { it in text }
        val family = listOf("家人", "屋企", "銀行").any { it in text }
        if (secrecy && family) return true
        val stay = listOf("不要掛", "原線").any { it in text }
        val other = listOf("另一部", "另一支", "第二部").any { it in text }
        if (stay && other) return true
        val acquaintance = listOf("猜猜我是誰", "我換咗電話", "朋友").any { it in text }
        val urgent = listOf("緊急要用錢", "即刻轉帳", "馬上轉帳").any { it in text }
        return acquaintance && urgent
    }

    private fun isEmergency(number: String?): Boolean {
        val digits = number.orEmpty().filter { it.isDigit() }
        if (digits in emergency) return true
        return digits.startsWith("852") && digits.removePrefix("852") in emergency
    }
}
