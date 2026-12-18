"""Guardian Brain scam filter — Hong Kong 2026 patterns on the real input path."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from monster_ai.app import create_app
from monster_ai.config import LearningSettings, Settings, load_settings
from monster_ai.llm.prompt_templates import GUARDIAN_BRAIN_SCAM_SYSTEM
from monster_ai.modules.chat.service import ChatService
from monster_ai.modules.discord.guard.guild_config import GuildConfig
from monster_ai.modules.discord.guard.pipeline import DetectionPipeline
from monster_ai.modules.guardian.brain.gate import BrainGate
from monster_ai.modules.guardian.brain.personal_mask import mask_personal_data
from monster_ai.modules.guardian.brain.scam_filter import ScamFilter
from monster_ai.modules.guardian.brain.vulnerability_logger import VulnerabilityLogger
from monster_ai.modules.learning.engine import LearningEngine
from monster_ai.modules.roleplay.service import RoleplayService


def test_high_risk_phrases_block():
    scam = ScamFilter()
    for phrase in ("請立刻做轉帳驗證", "這是 WhatsApp安全中心", "猜猜我是誰"):
        result = scam.evaluate(phrase, channel="sms")
        assert result.risk_level == "high", phrase
        assert result.action == "block", phrase
        assert result.reasons


def test_normal_conversation_stays_low():
    scam = ScamFilter()
    for phrase in ("你好，今天天氣不錯", "hello, how are you?", "週末去行山嗎？"):
        result = scam.evaluate(phrase, channel="message")
        assert result.risk_level == "low", phrase
        assert result.action == "allow", phrase


def test_medium_shopping_context_is_not_high():
    scam = ScamFilter()
    result = scam.evaluate(
        "HKTVmall 客服話我帳戶異常，想退款，仲要驗證身份",
        channel="message",
    )
    assert result.risk_level == "medium"
    assert result.action == "warn"
    assert result.action != "block"


def test_local_numbers_are_not_a_high_verdict():
    scam = ScamFilter()
    for phrase in ("我電話係 21234567", "公司線 3456 7890", "58-123456 呢個號碼"):
        result = scam.evaluate(phrase, channel="call")
        assert result.risk_level == "low", phrase
        assert result.action == "allow", phrase
        assert not any(reason.startswith("keyword:") for reason in result.reasons)


def test_scam_script_still_blocks_when_a_local_number_is_present():
    result = ScamFilter().evaluate("由 21234567 打來，叫我做轉帳驗證", channel="call")
    assert result.risk_level == "high"
    assert result.action == "block"
    assert any(reason == "number_prefix:2" for reason in result.reasons)


def test_behavior_rules_raise_split_phrasing_to_high():
    scam = ScamFilter()
    samples = (
        "請把驗證碼打入金額欄",
        "下載一個 App 然後開啟 NFC",
        "不要告訴你的家人同銀行",
        "原線唔好收線，用另一部手機打",
        "朋友話我換咗電話，即刻轉帳",
    )
    for phrase in samples:
        result = scam.evaluate(phrase, channel="call")
        assert result.risk_level == "high", phrase
        assert result.action == "block", phrase


def test_emergency_numbers_and_known_contacts_fail_open():
    scam = ScamFilter()
    emergency = scam.evaluate("轉帳驗證，不要掛線", channel="call", number="999")
    assert emergency.action != "block"
    assert emergency.risk_level == "medium"
    assert "fail_open:emergency" in emergency.reasons

    for number in ("112", "992", "+852 999"):
        opened = scam.evaluate("涉案", channel="call", number=number)
        assert opened.action != "block", number

    known = scam.evaluate("猜猜我是誰，緊急要用錢", channel="sms", known_contact=True)
    assert known.action != "block"
    assert known.risk_level == "medium"
    assert "fail_open:known_contact" in known.reasons

    plain_emergency = scam.evaluate("請打 999", channel="call", number="999")
    assert plain_emergency.action == "allow"
    assert plain_emergency.risk_level == "low"


def test_personal_data_mask_is_local_and_idempotent():
    raw = "身份證 A123456(7) 電郵 a.b@example.com 電話 9123 4567 卡 4111111111111111 驗證碼 883311"
    once = mask_personal_data(raw)
    twice = mask_personal_data(once)
    assert once == twice
    assert "A123456" not in twice
    assert "example.com" not in twice
    assert "9123" not in twice
    assert "4111111111111111" not in twice
    assert "883311" not in twice
    assert "[HKID]" in twice
    assert "[email]" in twice
    assert "[phone]" in twice
    assert "[card]" in twice
    assert "[otp]" in twice


def test_audit_log_omits_payload_and_personal_data(tmp_path):
    gate = BrainGate(tmp_path / "screen.jsonl")
    blocked = gate.screen("轉帳驗證，身份證 A123456(7)", channel="sms")
    assert blocked.blocked is True
    assert blocked.stored_text == "[已攔截高風險詐騙內容]"

    marked = gate.screen(
        "HKTVmall 客服要退款，身份證 A123456(7)，電話 91234567",
        channel="message",
    )
    assert marked.risk_level == "medium"
    assert "A123456" not in marked.stored_text
    assert "91234567" not in marked.stored_text

    raw_log = (tmp_path / "screen.jsonl").read_text(encoding="utf-8")
    assert "A123456" not in raw_log
    assert "91234567" not in raw_log
    lines = [line for line in raw_log.splitlines() if line.strip()]
    assert len(lines) == 2
    import json

    high_row = json.loads(lines[0])
    medium_row = json.loads(lines[1])
    assert high_row["action"] == "block"
    assert high_row["text"] is None
    assert medium_row["risk_level"] == "medium"
    assert medium_row["text"]
    assert "A123456" not in medium_row["text"]


def test_vulnerability_log_records_findings_and_masks_personal_data(tmp_path):
    logger = VulnerabilityLogger(tmp_path / "logs")
    assert logger.get_recent() == "暫無記錄"
    gate = BrainGate(tmp_path / "screen.jsonl", vulnerability_logger=logger)

    gate.screen("今晚一齊食飯", channel="message")
    assert logger.get_recent() == "暫無記錄"
    assert not logger.log_path.exists()

    pii = "身份證 A123456(7)，電話 91234567，電郵 a@b.com，卡 4111111111111111"
    gate.screen(f"HKTVmall 客服要退款，{pii}", channel="sms")
    gate.screen(f"請做轉帳驗證，{pii}", channel="call")

    text = logger.log_path.read_text(encoding="utf-8")
    assert "event_type: scam" in text
    assert "risk_level: medium" in text
    assert "risk_level: high" in text
    assert "channel: sms" in text
    assert "channel: phone" in text
    assert "-" * 60 in text
    assert "A123456" not in text
    assert "91234567" not in text
    assert "a@b.com" not in text
    assert "4111111111111111" not in text
    assert "[HKID]" in text
    assert "[phone]" in text
    assert "[email]" in text
    assert "[card]" in text
    assert "body_stored: False" in text
    assert "keyword:轉帳驗證" in text
    recent = logger.get_recent(lines=50)
    assert "risk_level: high" in recent
    assert recent != "暫無記錄"


def test_high_vulnerability_entry_keeps_reasons_not_the_body(tmp_path):
    logger = VulnerabilityLogger(tmp_path)
    logger.log(
        "scam",
        "high",
        channel="whatsapp",
        content="秘密 A123456(7) 91234567 a@b.com 4111111111111111",
        reasons="keyword:轉帳驗證",
    )
    text = logger.log_path.read_text(encoding="utf-8")
    assert "channel: whatsapp" in text
    assert "keyword:轉帳驗證" in text
    assert "秘密" not in text
    assert "A123456" not in text
    assert "91234567" not in text
    assert "a@b.com" not in text
    assert "4111111111111111" not in text


def test_system_prompt_matches_fail_open_policy():
    assert "Guardian Brain" in GUARDIAN_BRAIN_SCAM_SYSTEM
    assert "999" in GUARDIAN_BRAIN_SCAM_SYSTEM
    assert "Call Guard" in GUARDIAN_BRAIN_SCAM_SYSTEM


def test_hash_sender_fake_bank_upgrade_rebate_sms_is_blocked():
    result = ScamFilter().evaluate(
        "銀行系統升級，登入即可獲現金回贈幾百港幣",
        channel="sms",
        sender="#HSBC",
    )
    assert result.risk_level == "high"
    assert result.action == "block"
    assert "future:2g_sms:hash_sender_bank_lure" in result.reasons


def test_fake_alipayhk_suspended_account_sms_is_blocked():
    result = ScamFilter().evaluate(
        "AlipayHK：因安全原因，你的帳戶已被暫停，請點擊連結核實身份",
        channel="sms",
    )
    assert result.risk_level == "high"
    assert result.action == "block"
    assert "future:2g_sms:alipayhk_suspended" in result.reasons


def test_targeted_personalized_phishing_lure_is_caught():
    result = ScamFilter().evaluate(
        "親愛的陳先生，根據你的帳戶紀錄，請點擊連結登入並核實身份",
        channel="sms",
    )
    assert result.risk_level == "high"
    assert result.action == "block"
    assert "future:targeted_scam:personalized_lure" in result.reasons


def test_signal_drop_to_2g_with_suspicious_sms_is_blocked():
    result = ScamFilter().evaluate(
        "電話訊號突然跌落2G，隨後收到銀行短訊要你登入領回贈",
        channel="sms",
    )
    assert result.risk_level == "high"
    assert result.action == "block"
    assert "future:2g_sms:signal_drop" in result.reasons


def test_benign_mentions_of_2g_bank_or_name_stay_allowed():
    scam = ScamFilter()
    samples = (
        "我部電話而家係2G，上網好慢",
        "銀行今日休息，聽日先去",
        "陳先生，今晚一齊食飯",
        "支付寶香港今日運作正常",
        "#週末 行山團集合",
    )
    for phrase in samples:
        result = scam.evaluate(phrase, channel="sms")
        assert result.risk_level == "low", phrase
        assert result.action == "allow", phrase


def test_2g_receive_network_plus_verification_is_blocked():
    scam = ScamFilter()
    for network in ("2G", "GSM", "EDGE", "NETWORK_TYPE_EDGE"):
        result = scam.evaluate("請驗證身份後再繼續", channel="sms", network_type=network)
        assert result.risk_level == "high", network
        assert result.action == "block", network
        assert "future:2g_sms:receive_network" in result.reasons


def test_2g_receive_network_alone_does_not_block_benign_text():
    result = ScamFilter().evaluate("今晚一齊食飯", channel="sms", network_type="2G")
    assert result.risk_level == "low"
    assert result.action == "allow"
    assert "receive_network:2g" not in result.reasons
    assert "future:2g_sms:receive_network" not in result.reasons


def test_2g_receive_network_raises_login_rebate_sms_without_hash_sender():
    lure = "銀行系統升級，登入即可獲現金回贈幾百港幣"
    on_2g = ScamFilter().evaluate(lure, channel="sms", sender="HSBC", network_type="2G")
    assert on_2g.risk_level == "high"
    assert on_2g.action == "block"
    assert "future:2g_sms:receive_network" in on_2g.reasons

    on_lte = ScamFilter().evaluate(lure, channel="sms", sender="HSBC", network_type="LTE")
    assert on_lte.action != "block"


def test_content_rules_still_work_when_network_type_is_omitted():
    result = ScamFilter().evaluate(
        "AlipayHK：因安全原因，你的帳戶已被暫停，請點擊連結核實身份",
        channel="sms",
    )
    assert result.risk_level == "high"
    assert result.action == "block"

    ordinary = ScamFilter().evaluate("請驗證身份", channel="sms")
    assert ordinary.risk_level == "medium"
    assert ordinary.action == "warn"


def test_future_rules_can_be_left_unplaced():
    scam = ScamFilter(future_rules_enabled=False)
    result = scam.evaluate(
        "銀行系統升級，登入即可獲現金回贈幾百港幣",
        channel="sms",
        sender="#HSBC",
        network_type="2G",
    )
    assert result.action != "block"
    assert not any(reason.startswith("future:") for reason in result.reasons)


def test_future_high_risk_log_keeps_reason_not_body(tmp_path):
    logger = VulnerabilityLogger(tmp_path)
    scam = ScamFilter(vulnerability_logger=logger)
    body = "AlipayHK：因安全原因，你的帳戶已被暫停，請點擊連結核實身份"
    result = scam.evaluate(body, channel="sms")
    assert result.action == "block"
    text = logger.log_path.read_text(encoding="utf-8")
    assert "future:2g_sms:alipayhk_suspended" in text
    assert "帳戶已被暫停" not in text
    assert "body_stored: False" in text


def _settings(tmp_path) -> Settings:
    settings = Settings()
    settings.modules.roleplay.characters_dir = str(tmp_path / "characters")
    settings.modules.roleplay.chats_dir = str(tmp_path / "chats")
    settings.guardian.data_dir = str(tmp_path / "guardian")
    settings.persona.enabled = False
    settings.learning.enabled = False
    return settings


@pytest.mark.asyncio
async def test_roleplay_input_blocks_before_the_model(tmp_path):
    repair = MagicMock()
    repair.generate = AsyncMock(return_value="should not run")
    repair.state = MagicMock(active_backend="ollama")
    roleplay = RoleplayService(_settings(tmp_path), repair, learning=None)
    session = roleplay.create_session("scam")
    result = await roleplay.send_message(session.id, "請做轉帳驗證，不要告訴家人。身份證 A123456(7)")
    assert result["blocked"] is True
    assert "已攔截" in result["content"]
    repair.generate.assert_not_called()
    saved = roleplay.get_session(session.id)
    assert saved is not None
    blob = " ".join(message["content"] for message in saved.messages)
    assert "轉帳驗證" not in blob
    assert "A123456" not in blob
    on_disk = (tmp_path / "chats" / f"{session.id}.json").read_text(encoding="utf-8")
    assert "轉帳驗證" not in on_disk
    assert "A123456" not in on_disk


@pytest.mark.asyncio
async def test_roleplay_medium_continues_with_warning(tmp_path):
    repair = MagicMock()
    repair.generate = AsyncMock(return_value="先唔好俾資料。")
    repair.state = MagicMock(active_backend="ollama")
    roleplay = RoleplayService(_settings(tmp_path), repair, learning=None)
    session = roleplay.create_session("shop")
    result = await roleplay.send_message(session.id, "淘寶客服話我要退款")
    assert result["blocked"] is False
    assert result["scam"]["risk_level"] == "medium"
    assert "中等詐騙風險" in result["content"]
    assert "先唔好俾資料" in result["content"]
    system = repair.generate.await_args.kwargs["system"]
    assert "Guardian Brain" in system
    repair.generate.assert_awaited()


@pytest.mark.asyncio
async def test_chat_service_blocks_high_risk(tmp_path):
    repair = MagicMock()
    repair.generate = AsyncMock(return_value="nope")
    repair.state = MagicMock(active_backend="ollama")
    chat = ChatService(repair, _settings(tmp_path), learning=None)
    result = await chat.send("WhatsApp安全中心要我開NFC")
    assert result["blocked"] is True
    assert result["backend"] == "guardian-brain"
    repair.generate.assert_not_called()


@pytest.mark.asyncio
async def test_learning_engine_blocks_before_generation(tmp_path):
    settings = LearningSettings(
        enabled=True,
        data_dir=str(tmp_path / "learning"),
        reflect_enabled=False,
        knowledge_extraction=False,
        web_learning_enabled=False,
        roleplay_web_enabled=False,
    )
    repair = MagicMock()
    repair.generate = AsyncMock(return_value="nope")
    repair.state = MagicMock(active_backend="ollama")
    engine = LearningEngine(settings, repair)
    result = await engine.generate(
        user_message="猜猜我是誰，我換咗電話",
        system="You are helpful.",
    )
    assert result["blocked"] is True
    assert "已攔截" in result["content"]
    repair.generate.assert_not_called()
    log = (tmp_path / "learning" / "brain_screen.jsonl").read_text(encoding="utf-8")
    assert "猜猜我是誰，我換咗電話" not in log
    assert '"text": null' in log


@pytest.mark.asyncio
async def test_discord_pipeline_blocks_hk_scam_before_ai():
    pipe = DetectionPipeline(Settings(), repair=None)
    ctx = pipe.build_context(
        content="WhatsApp安全中心通知你帳戶即將被停用",
        author_id=1,
        author_name="tester",
        account_created_at=datetime.now(timezone.utc),
        guild_id=1,
        channel_id=1,
        message_id=1,
        attachment_names=[],
        mention_everyone=False,
        guild_cfg=GuildConfig(guild_id=1, ai_enabled=True),
    )
    result = await pipe.analyze(ctx)
    assert result.recommended_action == "delete"
    assert result.score >= ctx.block_threshold
    assert any(reason.startswith("hk:") for reason in result.reasons)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "guardian:\n  enabled: true\n  data_dir: ./data/guardian\n",
        encoding="utf-8",
    )
    settings = load_settings(cfg)
    settings.protection.monsterlock.enabled = False
    settings.protection.monsterlock.self_destruct_enabled = False
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


def test_brain_screen_endpoint(client):
    high = client.post(
        "/api/guardian/brain/screen",
        json={"text": "廉政公署話你涉案，要轉帳驗證", "channel": "call", "number": "21234567"},
    )
    assert high.status_code == 200
    body = high.json()
    assert body["risk_level"] == "high"
    assert body["action"] == "block"
    assert body["blocked"] is True
    assert "轉帳驗證" not in body["stored_text"]

    medium = client.post(
        "/api/guardian/brain/screen",
        json={"text": "拼多多客服話包裹問題要退款", "channel": "sms"},
    )
    assert medium.status_code == 200
    assert medium.json()["risk_level"] == "medium"
    assert medium.json()["action"] == "warn"

    low = client.post(
        "/api/guardian/brain/screen",
        json={"text": "今晚見", "channel": "message"},
    )
    assert low.status_code == 200
    assert low.json()["risk_level"] == "low"
    assert low.json()["action"] == "allow"

    opened = client.post(
        "/api/guardian/brain/screen",
        json={"text": "轉帳驗證", "channel": "call", "number": "999", "known_contact": False},
    )
    assert opened.status_code == 200
    assert opened.json()["action"] != "block"

    rejected = client.post(
        "/api/guardian/brain/screen",
        json={"text": "hello", "channel": "email"},
    )
    assert rejected.status_code == 400

    hashed = client.post(
        "/api/guardian/brain/screen",
        json={
            "text": "銀行系統升級，登入即可獲現金回贈幾百港幣",
            "channel": "sms",
            "sender": "#HSBC",
        },
    )
    assert hashed.status_code == 200
    assert hashed.json()["risk_level"] == "high"
    assert hashed.json()["action"] == "block"

    received = client.post(
        "/api/guardian/brain/screen",
        json={"text": "請驗證身份後再繼續", "channel": "sms", "network_type": "GSM"},
    )
    assert received.status_code == 200
    assert received.json()["action"] == "block"

    benign_2g = client.post(
        "/api/guardian/brain/screen",
        json={"text": "今晚一齊食飯", "channel": "sms", "network_type": "2G"},
    )
    assert benign_2g.status_code == 200
    assert benign_2g.json()["action"] == "allow"
