"""Hong Kong high-frequency scam rules for 2026.

Number prefixes 2, 3, and 58 are supporting signals only. A normal Hong Kong
number that starts with those digits is not, by itself, a high-risk verdict.

Future-placement rules for 2G scam SMS and targeted phishing live in
``FUTURE_RULES_VERSION``. They are grouped so they can be placed later, and
they are callable now. Detection is message text plus optional caller-supplied
sender and receive-network metadata. These rules do not read or control the
phone radio.
"""

from __future__ import annotations

RULES_VERSION = "hk-scam-2026.12"

# Prepared for later placement. ScamFilter evaluates this group now.
FUTURE_RULES_VERSION = "hk-scam-future-2g-targeted.1"
FUTURE_RULE_GROUPS: tuple[str, ...] = ("2g_sms", "targeted_scam")

# 帳戶異常 is listed by operators as both high and medium. It stays medium
# unless a high keyword or behavior rule is also present, so ordinary
# shopping and customer-service wording does not become a block.
HIGH_RISK_KEYWORDS: tuple[str, ...] = (
    "轉帳驗證",
    "转账验证",
    "驗證碼當金額",
    "验证码当金额",
    "把驗證碼輸入轉帳金額",
    "把验证码输入转账金额",
    "不要告訴家人",
    "不要告诉家人",
    "不要告訴銀行",
    "不要告诉银行",
    "絕對保密",
    "绝对保密",
    "案件機密",
    "案件机密",
    "不要掛線",
    "不要挂线",
    "原線不要掛斷",
    "原线不要挂断",
    "用另一部手機撥號",
    "用另一部手机拨号",
    "開NFC",
    "开启NFC",
    "開啟NFC",
    "下載這個App",
    "下载这个App",
    "下載APK",
    "下载APK",
    "螢幕共享",
    "屏幕共享",
    "遠端協助",
    "远程协助",
    "WhatsApp安全中心",
    "帳戶即將被停用",
    "账户即将被停用",
    "訂單問題需要退款",
    "订单问题需要退款",
    "猜猜我是誰",
    "猜猜我是谁",
    "我換咗電話",
    "我换了电话",
    "緊急要用錢",
    "紧急要用钱",
    "保證金",
    "保证金",
    "資產審查",
    "资产审查",
    "假冒警方",
    "廉政公署",
    "衞生署",
    "衛生署",
    "卫生署",
    "公安",
    "洗黑錢",
    "洗黑钱",
    "涉案",
)

MEDIUM_RISK_KEYWORDS: tuple[str, ...] = (
    "退款",
    "取消訂單",
    "取消订单",
    "帳戶異常",
    "账户异常",
    "驗證身份",
    "验证身份",
    "客服",
    "銀聯",
    "银联",
    "淘寶",
    "淘宝",
    "拼多多",
    "HKTVmall",
    "Alipay",
    "香港航空",
    "電訊商",
    "电信商",
    "保費到期",
    "保费到期",
    "會籍",
    "会籍",
    "包裹問題",
    "包裹问题",
    "高回報",
    "高回报",
    "保證獲利",
    "保证获利",
    "投資機會",
    "投资机会",
    "加密貨幣",
    "加密货币",
)

CHANNELS: frozenset[str] = frozenset({"call", "sms", "message"})

# Caller-ID / dialed numbers that must fail open.
EMERGENCY_NUMBERS: frozenset[str] = frozenset({"999", "112", "992"})

# --- Future placement: 2G scam SMS (偽基站) ---------------------------------
# A "#" sender, a 2G mention, or a bank name is never high risk by itself.
# These tokens only fire when combined into a reported lure.

HASH_SENDER_OFFICIAL_MARKERS: tuple[str, ...] = (
    "銀行",
    "银行",
    "HSBC",
    "滙豐",
    "汇丰",
    "恒生",
    "中銀",
    "中银",
    "渣打",
    "東亞",
    "东亚",
    "BOC",
    "官方",
    "Alipay",
    "支付寶",
    "支付宝",
)

BANK_UPGRADE_MARKERS: tuple[str, ...] = (
    "系統升級",
    "系统升级",
    "系統更新",
    "系统更新",
    "系統維護",
    "系统维护",
    "系統正在升級",
    "系统正在升级",
)

CASH_REBATE_MARKERS: tuple[str, ...] = (
    "回贈",
    "回赠",
    "現金回贈",
    "现金回赠",
    "現金獎賞",
    "现金奖赏",
    "幾百",
    "几百",
    "港幣",
    "港币",
)

LOGIN_OR_VERIFY_MARKERS: tuple[str, ...] = (
    "登入",
    "登录",
    "登錄",
    "驗證",
    "验证",
    "核實",
    "核实",
    "點擊",
    "点击",
    "login",
    "verify",
)

ALIPAYHK_MARKERS: tuple[str, ...] = (
    "AlipayHK",
    "Alipay HK",
    "支付寶HK",
    "支付宝HK",
    "支付寶香港",
    "支付宝香港",
)

ACCOUNT_SUSPENDED_MARKERS: tuple[str, ...] = (
    "暫停",
    "暂停",
    "停用",
    "凍結",
    "冻结",
    "被限制",
    "因安全原因",
    "安全原因",
)

CLICK_LINK_MARKERS: tuple[str, ...] = (
    "點擊",
    "点击",
    "連結",
    "链接",
    "link",
    "http://",
    "https://",
)

FAKE_BASE_STATION_MARKERS: tuple[str, ...] = (
    "偽基站",
    "伪基站",
    "假基站",
)

SIGNAL_DROP_MARKERS: tuple[str, ...] = (
    "訊號突然",
    "信号突然",
    "突然跌",
    "突然降",
    "跌落2G",
    "跌至2G",
    "降至2G",
    "變成2G",
    "变成2G",
    "轉為2G",
    "转为2G",
    "轉到2G",
    "转到2G",
    "掉到2G",
    "掉落2G",
)

SUSPICIOUS_SMS_MARKERS: tuple[str, ...] = (
    "短訊",
    "短信",
    "SMS",
    "sms",
    "連結",
    "链接",
    "登入",
    "登录",
    "驗證",
    "验证",
    "銀行",
    "银行",
    "Alipay",
    "回贈",
    "回赠",
)

# Receive-network values a caller may pass. The filter does not observe radio.
RECEIVE_NETWORK_2G_TOKENS: tuple[str, ...] = ("2G", "GSM", "EDGE", "GPRS")

VERIFICATION_CONTENT_MARKERS: tuple[str, ...] = (
    "驗證",
    "验证",
    "核實",
    "核实",
    "驗證碼",
    "验证码",
    "驗證身份",
    "验证身份",
    "verify",
    "verification",
    "OTP",
    "otp",
    "登入",
    "登录",
    "登錄",
    "login",
    "點擊連結",
    "点击链接",
    "click the link",
    "帳戶異常",
    "账户异常",
    "帳戶暫停",
    "账户暂停",
    "帳戶停用",
    "账户停用",
)

# --- Future placement: 精準詐騙 / targeted phishing -------------------------
# A person's name or a greeting is not enough. The lure must look personally
# tailored and also ask the recipient to click, log in, or hand over secrets.

TARGETED_PERSONAL_MARKERS: tuple[str, ...] = (
    "親愛的",
    "亲爱的",
    "根據你的",
    "根据你的",
    "根據您的",
    "根据您的",
    "你的帳戶",
    "你的账户",
    "你的户口",
    "您的帳戶",
    "您的账户",
    "專屬於你",
    "专属于你",
    "為你準備",
    "为你准备",
    "你最近的",
    "您最近的",
    "根據紀錄",
    "根据记录",
    "針對你",
    "针对你",
    "你本人",
    "您本人",
    "Dear ",
    "dear ",
)

TARGETED_ACTION_MARKERS: tuple[str, ...] = (
    "點擊",
    "点击",
    "click",
    "登入",
    "登录",
    "登錄",
    "login",
    "提供密碼",
    "提供密码",
    "輸入密碼",
    "输入密码",
    "驗證碼",
    "验证码",
    "身份證",
    "身份证",
    "信用卡",
    "交出",
    "提供你的",
    "提供您的",
    "核實身份",
    "核实身份",
)
