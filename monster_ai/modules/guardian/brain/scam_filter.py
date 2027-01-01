"""Rule scorer for call, SMS, and chat scam screening."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from monster_ai.modules.guardian.brain.scam_rules import (
    ACCOUNT_SUSPENDED_MARKERS,
    ALIPAYHK_MARKERS,
    BANK_UPGRADE_MARKERS,
    CASH_REBATE_MARKERS,
    CHANNELS,
    CLICK_LINK_MARKERS,
    EMERGENCY_NUMBERS,
    FAKE_BASE_STATION_MARKERS,
    FUTURE_RULES_VERSION,
    HASH_SENDER_OFFICIAL_MARKERS,
    HIGH_RISK_KEYWORDS,
    LOGIN_OR_VERIFY_MARKERS,
    MEDIUM_RISK_KEYWORDS,
    RECEIVE_NETWORK_2G_TOKENS,
    RULES_VERSION,
    SIGNAL_DROP_MARKERS,
    SUSPICIOUS_SMS_MARKERS,
    TARGETED_ACTION_MARKERS,
    TARGETED_PERSONAL_MARKERS,
    VERIFICATION_CONTENT_MARKERS,
)
from monster_ai.modules.guardian.brain.vulnerability_logger import VulnerabilityLogger

# Match 2G as a radio generation, not as part of 2GB or similar.
_TWO_G = re.compile(r"(?<![A-Za-z0-9])2G(?![A-Za-z0-9])", re.IGNORECASE)

# Sender names that start with "#" mimic registered bank or official IDs.
_HASH_SENDER = re.compile(
    r"(?:^|[\s\[\(]|寄件者[:：]|發送者[:：]|发件人[:：]|From:\s*)"
    r"#([A-Za-z0-9\u4e00-\u9fff][\w\u4e00-\u9fff.-]{0,24})",
    re.IGNORECASE,
)

# Supporting signal only: HK numbers starting with 2, 3, or 58.
_NUMBER = re.compile(
    r"(?<!\d)(?:\+?852[\s-]?)?"
    r"(?:"
    r"58[\s-]?\d{6}"
    r"|[23]\d{3}[\s-]?\d{4}"
    r"|[23][\s-]?\d{7}"
    r")"
    r"(?!\d)"
)


def _contains(text: str, keyword: str) -> bool:
    if keyword in text:
        return True
    folded = keyword.casefold()
    return folded != keyword and folded in text.casefold()


def _any_contains(text: str, markers: tuple[str, ...]) -> bool:
    return any(_contains(text, marker) for marker in markers)


def _digits(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def is_emergency_number(number: str | None) -> bool:
    digits = _digits(number)
    if not digits:
        return False
    if digits in EMERGENCY_NUMBERS:
        return True
    if digits.startswith("852") and digits[3:] in EMERGENCY_NUMBERS:
        return True
    return False


def _number_prefixes(text: str) -> list[str]:
    found: list[str] = []
    for match in _NUMBER.finditer(text):
        digits = _digits(match.group(0))
        if digits.startswith("852"):
            digits = digits[3:]
        if len(digits) < 8:
            continue
        if digits.startswith("58"):
            prefix = "58"
        elif digits[0] in {"2", "3"}:
            prefix = digits[0]
        else:
            continue
        if prefix not in found:
            found.append(prefix)
    return found


def _behavior_reasons(text: str) -> list[str]:
    reasons: list[str] = []
    upper = text.upper()
    if "驗證碼" in text or "验证码" in text:
        if any(token in text for token in ("金額", "金额", "轉帳金額", "转账金额")):
            reasons.append("behavior:otp_as_amount")
    download = any(token in text for token in ("下載", "下载", "安裝", "安装"))
    app = any(token in text for token in ("APP", "APK")) or "App" in text or "app" in text
    if download and app and "NFC" in upper:
        reasons.append("behavior:app_and_nfc")
    secrecy = any(
        token in text
        for token in ("不要告訴", "不要告诉", "唔好話", "唔好话", "絕對保密", "绝对保密", "案件機密", "案件机密")
    )
    family_or_bank = any(token in text for token in ("家人", "屋企", "銀行", "银行"))
    if secrecy and family_or_bank:
        reasons.append("behavior:secrecy")
    stay = any(token in text for token in ("不要掛", "不要挂", "原線", "原线", "唔好收線", "唔好收线"))
    other_phone = any(token in text for token in ("另一部", "另一支", "第二部", "另一個電話", "另一个电话"))
    if stay and other_phone:
        reasons.append("behavior:stay_on_line")
    acquaintance = any(
        token in text
        for token in ("猜猜我是誰", "猜猜我是谁", "我換咗電話", "我换了电话", "我是你", "朋友", "熟人")
    )
    urgent_money = any(
        token in text
        for token in (
            "緊急要用錢",
            "紧急要用钱",
            "即刻轉帳",
            "即刻转账",
            "馬上轉帳",
            "马上转账",
            "緊急轉帳",
            "紧急转账",
        )
    )
    if acquaintance and urgent_money:
        reasons.append("behavior:urgent_acquaintance_transfer")
    return reasons


def _hash_sender(sender: str | None, text: str) -> bool:
    if sender and sender.strip().startswith("#"):
        return True
    return bool(_HASH_SENDER.search(text or ""))


def is_2g_receive_network(network_type: str | None) -> bool:
    """True when the caller reports the message arrived on 2G, GSM, or EDGE."""
    if not network_type or not str(network_type).strip():
        return False
    folded = str(network_type).strip().upper()
    return any(token in folded for token in RECEIVE_NETWORK_2G_TOKENS)


def _future_2g_reasons(text: str, *, sender: str | None) -> list[str]:
    """Content rules for 2G / fake-base-station scam SMS. Text only."""
    reasons: list[str] = []
    hash_sender = _hash_sender(sender, text)
    official = _any_contains(text, HASH_SENDER_OFFICIAL_MARKERS) or (
        bool(sender) and _any_contains(sender, HASH_SENDER_OFFICIAL_MARKERS)
    )
    upgrade = _any_contains(text, BANK_UPGRADE_MARKERS)
    rebate = _any_contains(text, CASH_REBATE_MARKERS)
    login_or_verify = _any_contains(text, LOGIN_OR_VERIFY_MARKERS)
    if hash_sender and official and (upgrade or rebate) and (login_or_verify or rebate):
        reasons.append("future:2g_sms:hash_sender_bank_lure")
    alipayhk = _any_contains(text, ALIPAYHK_MARKERS)
    suspended = _any_contains(text, ACCOUNT_SUSPENDED_MARKERS)
    click_or_verify = _any_contains(text, CLICK_LINK_MARKERS) or login_or_verify
    if alipayhk and suspended and click_or_verify:
        reasons.append("future:2g_sms:alipayhk_suspended")
    fake_station = _any_contains(text, FAKE_BASE_STATION_MARKERS)
    signal_drop = _any_contains(text, SIGNAL_DROP_MARKERS) or (
        bool(_TWO_G.search(text)) and _any_contains(text, ("突然", "訊號", "信号", "網絡", "网络"))
    )
    suspicious_sms = _any_contains(text, SUSPICIOUS_SMS_MARKERS)
    if fake_station and suspicious_sms:
        reasons.append("future:2g_sms:fake_base_station")
    if signal_drop and suspicious_sms:
        reasons.append("future:2g_sms:signal_drop")
    return reasons


def _future_targeted_reasons(text: str) -> list[str]:
    """Personalized lure plus a click, login, or credential request."""
    personal = _any_contains(text, TARGETED_PERSONAL_MARKERS)
    action = _any_contains(text, TARGETED_ACTION_MARKERS)
    if personal and action:
        return ["future:targeted_scam:personalized_lure"]
    return []


def _verification_or_account_content(text: str) -> bool:
    return _any_contains(text, VERIFICATION_CONTENT_MARKERS)


@dataclass
class ScamAssessment:
    risk_level: str
    reasons: list[str] = field(default_factory=list)
    action: str = "allow"
    channel: str = "message"

    def to_dict(self) -> dict[str, object]:
        return {
            "risk_level": self.risk_level,
            "reasons": list(self.reasons),
            "action": self.action,
            "channel": self.channel,
            "rules_version": RULES_VERSION,
            "future_rules_version": FUTURE_RULES_VERSION,
        }


class ScamFilter:
    """Score one call, SMS, or message. Number prefixes never decide high alone."""

    def __init__(
        self,
        vulnerability_logger: VulnerabilityLogger | None = None,
        *,
        future_rules_enabled: bool = True,
    ) -> None:
        self.vulnerability_logger = vulnerability_logger
        self.future_rules_enabled = future_rules_enabled

    def evaluate(
        self,
        text: str,
        *,
        channel: str,
        known_contact: bool = False,
        number: str | None = None,
        sender: str | None = None,
        network_type: str | None = None,
    ) -> ScamAssessment:
        if channel not in CHANNELS:
            raise ValueError(f"unsupported channel: {channel}")
        blob = text or ""
        reasons: list[str] = []

        for keyword in HIGH_RISK_KEYWORDS:
            if _contains(blob, keyword):
                reasons.append(f"keyword:{keyword}")
        high_hit = any(reason.startswith("keyword:") for reason in reasons)

        for keyword in MEDIUM_RISK_KEYWORDS:
            if _contains(blob, keyword):
                reasons.append(f"keyword:{keyword}")
        medium_hit = any(
            reason.startswith("keyword:") and reason.split(":", 1)[1] in MEDIUM_RISK_KEYWORDS
            for reason in reasons
        )

        for reason in _behavior_reasons(blob):
            if reason not in reasons:
                reasons.append(reason)
        if any(reason.startswith("behavior:") for reason in reasons):
            high_hit = True

        received_on_2g = is_2g_receive_network(network_type)
        if self.future_rules_enabled:
            for reason in _future_2g_reasons(blob, sender=sender):
                if reason not in reasons:
                    reasons.append(reason)
            for reason in _future_targeted_reasons(blob):
                if reason not in reasons:
                    reasons.append(reason)
            if any(reason.startswith("future:") for reason in reasons):
                high_hit = True
            # Caller-supplied receive network is a supporting signal only.
            # 2G / GSM / EDGE plus verification or scam content raises the
            # verdict. The flag alone, with ordinary text, does not block.
            verification_or_scam = high_hit or _verification_or_account_content(blob)
            if received_on_2g and verification_or_scam:
                if "future:2g_sms:receive_network" not in reasons:
                    reasons.append("future:2g_sms:receive_network")
                high_hit = True
            elif received_on_2g:
                reasons.append("receive_network:2g")

        for prefix in _number_prefixes(blob):
            label = f"number_prefix:{prefix}"
            if label not in reasons:
                reasons.append(label)
        if number:
            for prefix in _number_prefixes(number):
                label = f"number_prefix:{prefix}"
                if label not in reasons:
                    reasons.append(label)

        if high_hit:
            level, action = "high", "block"
        elif medium_hit:
            level, action = "medium", "warn"
        else:
            level, action = "low", "allow"

        # A 2/3/58 number is not a verdict. Drop the supporting tag when nothing
        # else fired so ordinary local numbers stay a clean low result.
        # A 2G receive flag with benign text is likewise not a verdict.
        if level == "low":
            reasons = [
                reason
                for reason in reasons
                if not reason.startswith("number_prefix:") and reason != "receive_network:2g"
            ]

        emergency = is_emergency_number(number)
        if known_contact or emergency:
            tag = "fail_open:emergency" if emergency else "fail_open:known_contact"
            if known_contact and emergency:
                extra = ["fail_open:emergency", "fail_open:known_contact"]
            else:
                extra = [tag]
            for item in extra:
                if item not in reasons:
                    reasons.append(item)
            if level == "high" or action == "block":
                level, action = "medium", "warn"

        assessment = ScamAssessment(risk_level=level, reasons=reasons, action=action, channel=channel)
        self._record_finding(blob, assessment)
        return assessment

    def _record_finding(self, text: str, assessment: ScamAssessment) -> None:
        """High and medium findings go to the local vulnerability log. Low does not."""
        logger = self.vulnerability_logger
        if logger is None or assessment.risk_level not in {"high", "medium"}:
            return
        logger.log(
            "scam",
            assessment.risk_level,
            channel=assessment.channel,
            content="" if assessment.risk_level == "high" else text,
            reasons="; ".join(assessment.reasons),
            action=assessment.action,
        )
