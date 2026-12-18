package ai.guardian.app.brain

import org.json.JSONArray
import org.json.JSONObject

/**
 * On-device Guardian Brain scam screen for call, SMS, and chat text.
 * Message content stays on the phone — this does not upload it.
 * Rule text matches monster_ai/modules/guardian/brain/scam_rules.py,
 * including hk-scam-2026.12 and hk-scam-future-2g-targeted.1.
 *
 * Number prefixes 2, 3, and 58 are supporting signals only. A 2G receive
 * flag with ordinary text is not a verdict. Emergency numbers fail open.
 * This screen does not read or control the phone radio.
 */
object ScamFilter {
    const val RULES_VERSION = "hk-scam-2026.12"
    const val FUTURE_RULES_VERSION = "hk-scam-future-2g-targeted.1"

    private val highKeywords = listOf(
        "轉帳驗證", "转账验证", "驗證碼當金額", "验证码当金额",
        "把驗證碼輸入轉帳金額", "把验证码输入转账金额",
        "不要告訴家人", "不要告诉家人", "不要告訴銀行", "不要告诉银行",
        "絕對保密", "绝对保密", "案件機密", "案件机密",
        "不要掛線", "不要挂线", "原線不要掛斷", "原线不要挂断",
        "用另一部手機撥號", "用另一部手机拨号",
        "開NFC", "开启NFC", "開啟NFC",
        "下載這個App", "下载这个App", "下載APK", "下载APK",
        "螢幕共享", "屏幕共享", "遠端協助", "远程协助",
        "WhatsApp安全中心", "帳戶即將被停用", "账户即将被停用",
        "訂單問題需要退款", "订单问题需要退款",
        "猜猜我是誰", "猜猜我是谁", "我換咗電話", "我换了电话",
        "緊急要用錢", "紧急要用钱", "保證金", "保证金",
        "資產審查", "资产审查", "假冒警方", "廉政公署",
        "衞生署", "衛生署", "卫生署", "公安", "洗黑錢", "洗黑钱", "涉案",
    )

    private val mediumKeywords = listOf(
        "退款", "取消訂單", "取消订单", "帳戶異常", "账户异常",
        "驗證身份", "验证身份", "客服", "銀聯", "银联",
        "淘寶", "淘宝", "拼多多", "HKTVmall", "Alipay", "香港航空",
        "電訊商", "电信商", "保費到期", "保费到期", "會籍", "会籍",
        "包裹問題", "包裹问题", "高回報", "高回报", "保證獲利", "保证获利",
        "投資機會", "投资机会", "加密貨幣", "加密货币",
    )

    private val emergency = setOf("999", "112", "992")

    private val hashSenderOfficialMarkers = listOf(
        "銀行", "银行", "HSBC", "滙豐", "汇丰", "恒生", "中銀", "中银",
        "渣打", "東亞", "东亚", "BOC", "官方", "Alipay", "支付寶", "支付宝",
    )
    private val bankUpgradeMarkers = listOf(
        "系統升級", "系统升级", "系統更新", "系统更新",
        "系統維護", "系统维护", "系統正在升級", "系统正在升级",
    )
    private val cashRebateMarkers = listOf(
        "回贈", "回赠", "現金回贈", "现金回赠", "現金獎賞", "现金奖赏",
        "幾百", "几百", "港幣", "港币",
    )
    private val loginOrVerifyMarkers = listOf(
        "登入", "登录", "登錄", "驗證", "验证", "核實", "核实",
        "點擊", "点击", "login", "verify",
    )
    private val alipayHkMarkers = listOf(
        "AlipayHK", "Alipay HK", "支付寶HK", "支付宝HK", "支付寶香港", "支付宝香港",
    )
    private val accountSuspendedMarkers = listOf(
        "暫停", "暂停", "停用", "凍結", "冻结", "被限制", "因安全原因", "安全原因",
    )
    private val clickLinkMarkers = listOf(
        "點擊", "点击", "連結", "链接", "link", "http://", "https://",
    )
    private val fakeBaseStationMarkers = listOf("偽基站", "伪基站", "假基站")
    private val signalDropMarkers = listOf(
        "訊號突然", "信号突然", "突然跌", "突然降", "跌落2G", "跌至2G",
        "降至2G", "變成2G", "变成2G", "轉為2G", "转为2G", "轉到2G", "转到2G",
        "掉到2G", "掉落2G",
    )
    private val suspiciousSmsMarkers = listOf(
        "短訊", "短信", "SMS", "sms", "連結", "链接", "登入", "登录",
        "驗證", "验证", "銀行", "银行", "Alipay", "回贈", "回赠",
    )
    private val receiveNetwork2gTokens = listOf("2G", "GSM", "EDGE", "GPRS")
    private val verificationContentMarkers = listOf(
        "驗證", "验证", "核實", "核实", "驗證碼", "验证码", "驗證身份", "验证身份",
        "verify", "verification", "OTP", "otp", "登入", "登录", "登錄", "login",
        "點擊連結", "点击链接", "click the link",
        "帳戶異常", "账户异常", "帳戶暫停", "账户暂停", "帳戶停用", "账户停用",
    )
    private val targetedPersonalMarkers = listOf(
        "親愛的", "亲爱的", "根據你的", "根据你的", "根據您的", "根据您的",
        "你的帳戶", "你的账户", "你的户口", "您的帳戶", "您的账户",
        "專屬於你", "专属于你", "為你準備", "为你准备", "你最近的", "您最近的",
        "根據紀錄", "根据记录", "針對你", "针对你", "你本人", "您本人",
        "Dear ", "dear ",
    )
    private val targetedActionMarkers = listOf(
        "點擊", "点击", "click", "登入", "登录", "登錄", "login",
        "提供密碼", "提供密码", "輸入密碼", "输入密码", "驗證碼", "验证码",
        "身份證", "身份证", "信用卡", "交出", "提供你的", "提供您的",
        "核實身份", "核实身份",
    )

    private val twoG = Regex("""(?<![A-Za-z0-9])2G(?![A-Za-z0-9])""", RegexOption.IGNORE_CASE)
    private val hashSenderInText = Regex(
        """(?:^|[\s\[(]|寄件者[:：]|發送者[:：]|发件人[:：]|From:\s*)#([A-Za-z0-9\u4e00-\u9fff][\w\u4e00-\u9fff.-]{0,24})""",
        RegexOption.IGNORE_CASE,
    )
    private val hkNumber = Regex(
        """(?<!\d)(?:\+?852[\s-]?)?(?:58[\s-]?\d{6}|[23]\d{3}[\s-]?\d{4}|[23][\s-]?\d{7})(?!\d)""",
    )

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
                .put("rules_version", RULES_VERSION)
                .put("future_rules_version", FUTURE_RULES_VERSION)
        }
    }

    fun evaluate(
        text: String,
        channel: String = "call",
        knownContact: Boolean = false,
        number: String? = null,
        sender: String? = null,
        networkType: String? = null,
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
        for (reason in behaviorReasons(blob)) {
            if (reason !in reasons) reasons += reason
        }
        if (reasons.any { it.startsWith("behavior:") }) {
            high = true
        }

        val receivedOn2g = is2gReceiveNetwork(networkType)
        for (reason in future2gReasons(blob, sender)) {
            if (reason !in reasons) reasons += reason
        }
        for (reason in futureTargetedReasons(blob)) {
            if (reason !in reasons) reasons += reason
        }
        if (reasons.any { it.startsWith("future:") }) {
            high = true
        }
        // Caller-supplied or locally read receive network is supporting only.
        // 2G / GSM / EDGE plus verification or scam content raises the verdict.
        // The flag alone, with ordinary text, does not block.
        val verificationOrScam = high || verificationOrAccountContent(blob)
        if (receivedOn2g && verificationOrScam) {
            if ("future:2g_sms:receive_network" !in reasons) {
                reasons += "future:2g_sms:receive_network"
            }
            high = true
        } else if (receivedOn2g) {
            reasons += "receive_network:2g"
        }

        for (prefix in numberPrefixes(blob) + numberPrefixes(number.orEmpty())) {
            val label = "number_prefix:$prefix"
            if (label !in reasons) reasons += label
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

        // A 2/3/58 number is not a verdict. Drop the supporting tag when nothing
        // else fired so ordinary local numbers stay a clean low result.
        // A 2G receive flag with benign text is likewise not a verdict.
        val keptReasons = if (level == "low") {
            reasons.filter { !it.startsWith("number_prefix:") && it != "receive_network:2g" }
        } else {
            reasons.toList()
        }.toMutableList()

        val emergencyHit = isEmergency(number)
        if (knownContact || emergencyHit) {
            if (emergencyHit && "fail_open:emergency" !in keptReasons) {
                keptReasons += "fail_open:emergency"
            }
            if (knownContact && "fail_open:known_contact" !in keptReasons) {
                keptReasons += "fail_open:known_contact"
            }
            if (action == "block") {
                level = "medium"
                action = "warn"
            }
        }
        return Assessment(level, keptReasons, action, channel)
    }

    fun is2gReceiveNetwork(networkType: String?): Boolean {
        val folded = networkType?.trim()?.uppercase().orEmpty()
        if (folded.isEmpty()) return false
        return receiveNetwork2gTokens.any { it in folded }
    }

    private fun contains(text: String, keyword: String): Boolean {
        if (keyword in text) return true
        return keyword.lowercase() in text.lowercase()
    }

    private fun anyContains(text: String, markers: List<String>): Boolean =
        markers.any { contains(text, it) }

    private fun digits(value: String?): String = value.orEmpty().filter { it.isDigit() }

    private fun behaviorReasons(text: String): List<String> {
        val reasons = mutableListOf<String>()
        val upper = text.uppercase()
        if ("驗證碼" in text || "验证码" in text) {
            if (listOf("金額", "金额", "轉帳金額", "转账金额").any { it in text }) {
                reasons += "behavior:otp_as_amount"
            }
        }
        val download = listOf("下載", "下载", "安裝", "安装").any { it in text }
        val app = "APP" in upper || "APK" in upper || "App" in text || "app" in text
        if (download && app && "NFC" in upper) {
            reasons += "behavior:app_and_nfc"
        }
        val secrecy = listOf(
            "不要告訴", "不要告诉", "唔好話", "唔好话", "絕對保密", "绝对保密", "案件機密", "案件机密",
        ).any { it in text }
        val familyOrBank = listOf("家人", "屋企", "銀行", "银行").any { it in text }
        if (secrecy && familyOrBank) {
            reasons += "behavior:secrecy"
        }
        val stay = listOf("不要掛", "不要挂", "原線", "原线", "唔好收線", "唔好收线").any { it in text }
        val otherPhone = listOf("另一部", "另一支", "第二部", "另一個電話", "另一个电话").any { it in text }
        if (stay && otherPhone) {
            reasons += "behavior:stay_on_line"
        }
        val acquaintance = listOf(
            "猜猜我是誰", "猜猜我是谁", "我換咗電話", "我换了电话", "我是你", "朋友", "熟人",
        ).any { it in text }
        val urgentMoney = listOf(
            "緊急要用錢", "紧急要用钱", "即刻轉帳", "即刻转账",
            "馬上轉帳", "马上转账", "緊急轉帳", "紧急转账",
        ).any { it in text }
        if (acquaintance && urgentMoney) {
            reasons += "behavior:urgent_acquaintance_transfer"
        }
        return reasons
    }

    private fun hashSender(sender: String?, text: String): Boolean {
        if (!sender.isNullOrBlank() && sender.trim().startsWith("#")) return true
        return hashSenderInText.containsMatchIn(text)
    }

    private fun future2gReasons(text: String, sender: String?): List<String> {
        val reasons = mutableListOf<String>()
        val hashed = hashSender(sender, text)
        val official = anyContains(text, hashSenderOfficialMarkers) ||
            (!sender.isNullOrBlank() && anyContains(sender, hashSenderOfficialMarkers))
        val upgrade = anyContains(text, bankUpgradeMarkers)
        val rebate = anyContains(text, cashRebateMarkers)
        val loginOrVerify = anyContains(text, loginOrVerifyMarkers)
        if (hashed && official && (upgrade || rebate) && (loginOrVerify || rebate)) {
            reasons += "future:2g_sms:hash_sender_bank_lure"
        }
        val alipayHk = anyContains(text, alipayHkMarkers)
        val suspended = anyContains(text, accountSuspendedMarkers)
        val clickOrVerify = anyContains(text, clickLinkMarkers) || loginOrVerify
        if (alipayHk && suspended && clickOrVerify) {
            reasons += "future:2g_sms:alipayhk_suspended"
        }
        val fakeStation = anyContains(text, fakeBaseStationMarkers)
        val signalDrop = anyContains(text, signalDropMarkers) ||
            (twoG.containsMatchIn(text) && anyContains(text, listOf("突然", "訊號", "信号", "網絡", "网络")))
        val suspiciousSms = anyContains(text, suspiciousSmsMarkers)
        if (fakeStation && suspiciousSms) {
            reasons += "future:2g_sms:fake_base_station"
        }
        if (signalDrop && suspiciousSms) {
            reasons += "future:2g_sms:signal_drop"
        }
        return reasons
    }

    private fun futureTargetedReasons(text: String): List<String> {
        val personal = anyContains(text, targetedPersonalMarkers)
        val action = anyContains(text, targetedActionMarkers)
        return if (personal && action) listOf("future:targeted_scam:personalized_lure") else emptyList()
    }

    private fun verificationOrAccountContent(text: String): Boolean =
        anyContains(text, verificationContentMarkers)

    private fun numberPrefixes(text: String): List<String> {
        if (text.isBlank()) return emptyList()
        val found = mutableListOf<String>()
        for (match in hkNumber.findAll(text)) {
            var digits = digits(match.value)
            if (digits.startsWith("852")) digits = digits.removePrefix("852")
            if (digits.length < 8) continue
            val prefix = when {
                digits.startsWith("58") -> "58"
                digits[0] == '2' || digits[0] == '3' -> digits[0].toString()
                else -> continue
            }
            if (prefix !in found) found += prefix
        }
        return found
    }

    private fun isEmergency(number: String?): Boolean {
        val digits = digits(number)
        if (digits in emergency) return true
        return digits.startsWith("852") && digits.removePrefix("852") in emergency
    }
}
