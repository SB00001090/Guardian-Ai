"""Hong Kong high-frequency scam rules for 2026.

Number prefixes 2, 3, and 58 are supporting signals only. A normal Hong Kong
number that starts with those digits is not, by itself, a high-risk verdict.
"""

from __future__ import annotations

RULES_VERSION = "hk-scam-2026.12"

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
