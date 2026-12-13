"""MonsterGuard threat-intel cache and report-only guild audit."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from monster_ai.config import GuardSettings, _apply_env_overrides
from monster_ai.modules.discord.guard.audit import (
    AuditReport,
    ConfigIntegrityMonitor,
    GuildAuditService,
    GuildSnapshot,
    MemberSnapshot,
    MessageSnapshot,
    RoleSnapshot,
    WebhookSnapshot,
    build_audit_report,
    classify_audit_trigger,
    collect_discord_guild,
    everyone_gained_dangerous,
    probe_reason,
    role_permission_trigger,
)
from monster_ai.modules.discord.guard.behavior import BehaviorTracker
from monster_ai.modules.discord.guard.cogs.admin import guard_audit
from monster_ai.modules.discord.guard.redact import redact_secrets
from monster_ai.modules.discord.guard.threat import MessageContext
from monster_ai.modules.discord.guard.threat_intel import (
    DEFAULT_THREAT_FEEDS,
    ThreatIntelRefresher,
    ThreatIntelStore,
    feed_url_allowed,
    parse_feed_payload,
)
from monster_ai.modules.discord.guard.url_scanner import UrlScanner

TOKEN = "MTIzNDU2Nzg5MDEyMzQ1Njc4.Abcdef.ghijklmnopqrstuvwxyz0123456789"
WEBHOOK = "https://discord.com/api/webhooks/123456789012345678/super-secret-webhook-token-xyz"
SECRET_VALUE = "super-secret-value"


def test_default_feeds_are_public_https() -> None:
    assert DEFAULT_THREAT_FEEDS
    for url in DEFAULT_THREAT_FEEDS:
        assert feed_url_allowed(url)
        assert "token" not in url.lower()
        assert "@" not in url


def test_guard_settings_audit_is_report_only() -> None:
    guard = GuardSettings()
    assert guard.threat_intel_enabled is True
    assert guard.audit_enabled is True
    assert guard.audit_auto_remediate is False
    assert all(url.startswith("https://") for url in guard.threat_intel_feeds)


def test_feed_env_override_splits_public_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "MONSTERGUARD_THREAT_FEEDS",
        "https://example.com/a.txt, https://example.com/b.txt",
    )
    data = _apply_env_overrides({})
    feeds = data["modules"]["discord"]["guard"]["threat_intel_feeds"]
    assert feeds == ["https://example.com/a.txt", "https://example.com/b.txt"]


def test_parse_feed_urls_hostfile_and_csv() -> None:
    payload = """
    # comment
    https://evil.example/login
    0.0.0.0 bad-domain.test
    phish.example,1
    not-a-domain
    https://1.2.3.4/path
    """
    domains = parse_feed_payload(payload, max_domains=100)
    assert domains == {"evil.example", "bad-domain.test", "phish.example", "1.2.3.4"}


def test_html_and_json_errors_are_bad_payloads() -> None:
    assert parse_feed_payload("<!DOCTYPE html><html>no</html>", max_domains=10) == set()
    assert parse_feed_payload('{"error": "nope"}', max_domains=10) == set()
    assert parse_feed_payload("", max_domains=10) == set()


def test_json_array_feed_parses_hosts() -> None:
    payload = '["https://array-phish.example/a", "nope"]'
    assert parse_feed_payload(payload, max_domains=10) == {"array-phish.example"}


def test_feed_urls_with_secrets_or_http_are_rejected() -> None:
    assert not feed_url_allowed("http://feeds.example/list.txt")
    assert not feed_url_allowed("https://user:pass@feeds.example/list.txt")
    assert not feed_url_allowed("https://feeds.example/list.txt?token=abc")


@pytest.mark.asyncio
async def test_refresh_keeps_last_good_cache(tmp_path) -> None:
    cache = tmp_path / "threat_intel" / "cache.json"
    store = ThreatIntelStore(cache, max_domains=100)

    async def fetch_ok(url: str, timeout: float) -> str:
        assert url.startswith("https://")
        assert timeout == 5
        return "https://cached-phish.test/login\n0.0.0.0 other-phish.test\n"

    result = await store.refresh(["https://feeds.example/list.txt"], timeout=5, fetch=fetch_ok)
    assert result.updated is True
    assert result.used_cache is False
    assert "cached-phish.test" in store.domains

    async def fetch_down(url: str, timeout: float) -> str:
        raise TimeoutError("timed out token=super-secret-value")

    failed = await store.refresh(["https://feeds.example/list.txt"], timeout=5, fetch=fetch_down)
    assert failed.updated is False
    assert failed.used_cache is True
    assert "cached-phish.test" in store.domains
    assert SECRET_VALUE not in " ".join(failed.errors)
    assert "super-secret" not in " ".join(failed.errors)

    async def fetch_html(url: str, timeout: float) -> str:
        return "<html><body>bad gateway</body></html>"

    html = await store.refresh(["https://feeds.example/list.txt"], timeout=5, fetch=fetch_html)
    assert html.updated is False
    assert "cached-phish.test" in store.domains

    reloaded = ThreatIntelStore(cache, max_domains=100)
    assert "cached-phish.test" in reloaded.domains
    assert "other-phish.test" in reloaded.domains


@pytest.mark.asyncio
async def test_rejected_feeds_are_not_requested(tmp_path) -> None:
    store = ThreatIntelStore(tmp_path / "cache.json", max_domains=10)
    called: list[str] = []

    async def fetch(url: str, timeout: float) -> str:
        called.append(url)
        return "evil.example\n"

    result = await store.refresh(
        ["http://insecure.example/feed.txt", "https://user:pass@feeds.example/list"],
        timeout=1,
        fetch=fetch,
    )
    assert called == []
    assert result.updated is False
    assert result.errors


@pytest.mark.asyncio
async def test_refresher_primes_scanner_and_swallows_errors(tmp_path) -> None:
    cache = tmp_path / "cache.json"
    store = ThreatIntelStore(cache, max_domains=20)

    async def fetch_ok(url: str, timeout: float) -> str:
        return "phish.example\n"

    await store.refresh(["https://feeds.example/list.txt"], timeout=1, fetch=fetch_ok)
    scanner = UrlScanner()

    async def fetch_boom(url: str, timeout: float) -> str:
        raise RuntimeError(f"network down {WEBHOOK}")

    refresher = ThreatIntelRefresher(
        ThreatIntelStore(cache, max_domains=20),
        feeds=["https://feeds.example/list.txt"],
        interval_seconds=30,
        timeout_seconds=1,
        scanner=scanner,
        fetch=fetch_boom,
    )
    result = await refresher.refresh_once()
    assert "phish.example" in scanner.intel_domains
    assert result.used_cache is True
    assert refresher.last_error is not None
    assert "super-secret-webhook-token-xyz" not in refresher.last_error

    hit = await scanner.scan(["https://login.phish.example/steal"])
    assert hit.score >= 80
    assert any(reason.startswith("threat_intel:") for reason in hit.reasons)


@pytest.mark.asyncio
async def test_static_blacklist_and_heuristics_still_match(tmp_path) -> None:
    blacklist = tmp_path / "domains.txt"
    blacklist.write_text("discrod-gift.com\n", encoding="utf-8")
    scanner = UrlScanner(blacklist)
    listed = await scanner.scan(["https://login.discrod-gift.com/claim"])
    assert listed.score >= 80
    assert any(reason.startswith("blacklist:") for reason in listed.reasons)

    lookalike = scanner.match(["https://disc0rd-gift.xyz/free"])
    assert lookalike.score >= 40
    assert scanner.match(["https://discord.com/channels/1"]).score == 0


def _young_context(content: str, *, author_id: int) -> MessageContext:
    created = datetime.now(timezone.utc) - timedelta(days=1)
    return MessageContext(
        content=content,
        urls=[],
        author_id=author_id,
        author_name=f"user{author_id}",
        account_created_at=created,
        guild_id=77,
        channel_id=1,
        message_id=author_id,
        attachment_names=[],
        mention_everyone=False,
    )


def test_raid_behavior_triggers_audit_classification() -> None:
    tracker = BehaviorTracker()
    result = None
    for author_id in range(1, 6):
        result = tracker.score(_young_context(f"spam {author_id}", author_id=author_id))
    assert result is not None
    assert "behavior:possible_raid" in result.reasons
    assert classify_audit_trigger("pipeline", result.reasons) == "behavior:possible_raid"
    assert classify_audit_trigger("pipeline", ["keyword:nitro"]) is None
    assert classify_audit_trigger("anomaly:unexpected_bot_join", []) == "anomaly:unexpected_bot_join"


def test_probe_and_permission_helpers() -> None:
    assert probe_reason("send the bot token", mentioned_bot=False) == "anomaly:token_probe"
    assert probe_reason("please reverse engineer this", mentioned_bot=True) == "anomaly:token_probe"
    assert probe_reason("hello there", mentioned_bot=True) is None

    class Perms:
        def __init__(self, **flags: bool) -> None:
            for name in (
                "administrator",
                "manage_guild",
                "manage_roles",
                "manage_webhooks",
                "manage_channels",
            ):
                setattr(self, name, flags.get(name, False))

    assert role_permission_trigger(Perms(), Perms(administrator=True)) == "anomaly:dangerous_permission_change"
    assert role_permission_trigger(Perms(administrator=True), Perms(administrator=True)) is None

    class Overwrite:
        def __init__(self, **flags: bool) -> None:
            self.allow = Perms(**flags)

    everyone = object()
    assert everyone_gained_dangerous({}, {everyone: Overwrite(manage_webhooks=True)}, everyone)
    assert not everyone_gained_dangerous(
        {everyone: Overwrite(manage_webhooks=True)},
        {everyone: Overwrite(manage_webhooks=True)},
        everyone,
    )


def _risky_snapshot() -> GuildSnapshot:
    return GuildSnapshot(
        guild_id=55,
        bot_id=1000,
        roles=[
            RoleSnapshot(
                id=1,
                name=f"@everyone {TOKEN}",
                permissions={"administrator"},
                member_count=100,
                is_everyone=True,
            ),
            RoleSnapshot(
                id=2,
                name="mods",
                permissions={"manage_webhooks", "manage_channels"},
                member_count=15,
                is_everyone=False,
            ),
            RoleSnapshot(
                id=3,
                name="owner",
                permissions={"administrator"},
                member_count=1,
                is_everyone=False,
            ),
        ],
        webhooks=[
            WebhookSnapshot(id=9, name=f"alerts {WEBHOOK}", channel_id=4),
        ],
        members=[
            MemberSnapshot(id=1000, name="MonsterGuard", bot=True, permissions={"administrator"}),
            MemberSnapshot(id=2000, name="helper-bot", bot=True, permissions={"manage_guild", "manage_roles"}),
            MemberSnapshot(id=3000, name="human", bot=False, permissions={"administrator"}),
        ],
        messages=[
            MessageSnapshot(
                id=8,
                channel_id=4,
                content=f"claim https://login.phish.example/a {WEBHOOK}",
                author_id=3,
            ),
            MessageSnapshot(id=10, channel_id=4, content="https://disc0rd-gift.xyz/free", author_id=3),
        ],
        webhook_error=f"listed token={SECRET_VALUE}",
    )


def test_audit_findings_and_secret_redaction(tmp_path) -> None:
    scanner = UrlScanner()
    scanner.set_intel_domains({"phish.example"})
    report = build_audit_report(_risky_snapshot(), scanner, trigger="behavior:possible_raid", broad_role_members=10)
    kinds = {finding.kind for finding in report.findings}
    assert {"dangerous_role", "webhook", "risky_bot", "phishing_link"} <= kinds
    assert report.report_only is True
    assert report.remediation_performed is False

    role_summaries = [finding.summary for finding in report.findings if finding.kind == "dangerous_role"]
    assert any("@everyone" in summary or "100 members" in summary for summary in role_summaries)
    assert not any(summary.startswith("Role owner") for summary in role_summaries)
    assert any("helper-bot" in finding.summary for finding in report.findings if finding.kind == "risky_bot")
    assert not any("MonsterGuard" in finding.summary for finding in report.findings if finding.kind == "risky_bot")

    rendered = json.dumps(report.to_dict(), ensure_ascii=False) + report.notification_text()
    assert TOKEN not in rendered
    assert "super-secret-webhook-token-xyz" not in rendered
    assert SECRET_VALUE not in rendered
    assert "phish.example" in rendered

    log_path = tmp_path / "audit.jsonl"
    service_report = AuditReport(
        guild_id=55,
        trigger="behavior:possible_raid",
        findings=report.findings,
    )
    from monster_ai.modules.discord.guard.audit import AuditLog

    AuditLog(log_path).write(service_report)
    logged = log_path.read_text(encoding="utf-8")
    assert "behavior:possible_raid" in logged
    assert TOKEN not in logged
    assert "super-secret-webhook-token-xyz" not in logged
    assert SECRET_VALUE not in logged


@pytest.mark.asyncio
async def test_raid_reason_runs_audit_and_benign_does_not(tmp_path) -> None:
    seen: list[int] = []
    notified: list[str] = []

    async def collect(guild, **kwargs):
        seen.append(guild.id)
        return GuildSnapshot(guild_id=guild.id)

    async def notify(report):
        notified.append(report.notification_text())

    service = GuildAuditService(
        enabled=True,
        scanner=UrlScanner(),
        log_path=tmp_path / "audit.jsonl",
        cooldown_seconds=600,
        max_concurrent=2,
        request_delay_seconds=0,
        notify=notify,
        collector=collect,
    )
    guild = SimpleNamespace(id=77, kick=AsyncMock(), ban=AsyncMock(), edit_role=AsyncMock())
    report = await service.maybe_run(
        guild,
        trigger="pipeline",
        reasons=["behavior:possible_raid"],
    )
    assert report is not None
    assert report.trigger == "behavior:possible_raid"
    assert seen == [77]
    assert notified
    assert "僅回報" in notified[0]
    guild.kick.assert_not_called()
    guild.ban.assert_not_called()
    guild.edit_role.assert_not_called()

    skipped = await service.maybe_run(guild, trigger="pipeline", reasons=["behavior:duplicate_spam"])
    assert skipped is None

    benign = await service.maybe_run(guild, trigger="pipeline", reasons=["keyword:hello"])
    assert benign is None
    assert seen == [77]


@pytest.mark.asyncio
async def test_raid_audit_runs_when_monotonic_clock_is_young(tmp_path, monkeypatch) -> None:
    """A fresh runner or container can have time.monotonic() under the cooldown."""
    monkeypatch.setattr(
        "monster_ai.modules.discord.guard.audit.time.monotonic",
        lambda: 12.0,
    )

    async def collect(guild, **kwargs):
        return GuildSnapshot(guild_id=int(guild.id))

    service = GuildAuditService(
        enabled=True,
        scanner=UrlScanner(),
        log_path=tmp_path / "audit.jsonl",
        cooldown_seconds=600,
        collector=collect,
    )
    guild = SimpleNamespace(id=77)
    report = await service.maybe_run(
        guild,
        trigger="pipeline",
        reasons=["behavior:possible_raid"],
    )
    assert report is not None
    assert report.trigger == "behavior:possible_raid"
    assert report.report_only is True
    again = await service.maybe_run(
        guild,
        trigger="pipeline",
        reasons=["behavior:possible_raid"],
    )
    assert again is None


@pytest.mark.asyncio
async def test_auto_remediate_flag_still_does_not_mutate(tmp_path, caplog) -> None:
    async def collect(guild, **kwargs):
        return GuildSnapshot(guild_id=guild.id, webhooks=[WebhookSnapshot(id=1, name="hook", channel_id=2)])

    service = GuildAuditService(
        enabled=True,
        scanner=UrlScanner(),
        log_path=tmp_path / "audit.jsonl",
        auto_remediate=True,
        request_delay_seconds=0,
        collector=collect,
    )
    guild = SimpleNamespace(id=9, kick=AsyncMock(), webhooks=AsyncMock())
    with caplog.at_level("WARNING"):
        report = await service.maybe_run(guild, trigger="anomaly:webhook_change", force=True)
    assert report is not None
    assert report.remediation_performed is False
    assert report.auto_remediate_requested is True
    guild.kick.assert_not_called()
    guild.webhooks.assert_not_called()
    assert "report-only" in caplog.text


@pytest.mark.asyncio
async def test_audit_bounds_concurrency_and_redacts_collector_errors(tmp_path, caplog) -> None:
    current = 0
    peak = 0

    async def collect(guild, **kwargs):
        nonlocal current, peak
        current += 1
        peak = max(peak, current)
        await asyncio.sleep(0.05)
        current -= 1
        return GuildSnapshot(guild_id=int(guild.id))

    service = GuildAuditService(
        enabled=True,
        scanner=UrlScanner(),
        log_path=tmp_path / "audit.jsonl",
        max_concurrent=1,
        cooldown_seconds=600,
        collector=collect,
    )
    await asyncio.gather(
        service.maybe_run(SimpleNamespace(id=1), trigger="manual", force=True),
        service.maybe_run(SimpleNamespace(id=2), trigger="anomaly:webhook_change", force=True),
    )
    assert peak == 1

    async def explode(guild, **kwargs):
        raise RuntimeError(f"discord 429 {WEBHOOK} token={SECRET_VALUE}")

    noisy = GuildAuditService(
        enabled=True,
        scanner=UrlScanner(),
        log_path=tmp_path / "other.jsonl",
        collector=explode,
    )
    with caplog.at_level("WARNING"):
        result = await noisy.maybe_run(SimpleNamespace(id=3), trigger="anomaly:config_tamper")
    assert result is None
    assert "super-secret-webhook-token-xyz" not in caplog.text
    assert SECRET_VALUE not in caplog.text


@pytest.mark.asyncio
async def test_collect_lists_webhooks_without_urls_and_scans_history() -> None:
    secret_url = WEBHOOK

    class Hook:
        id = 9
        name = "ops"
        channel_id = 4
        url = secret_url

    class Channel:
        id = 4

        def history(self, limit: int = 50):
            assert limit == 2

            async def _gen():
                yield SimpleNamespace(
                    id=3,
                    content="see https://phish.example/login",
                    author=SimpleNamespace(id=5),
                )

            return _gen()

    class Guild:
        id = 42
        me = SimpleNamespace(id=7)
        roles = [SimpleNamespace(id=1, name="@everyone", permissions=set(), members=[], is_everyone=True)]
        members = [SimpleNamespace(id=7, name="MonsterGuard", bot=True, guild_permissions=set())]
        text_channels = [Channel()]
        member_count = 1
        kick = AsyncMock()

        async def webhooks(self):
            return [Hook()]

    snapshot = await collect_discord_guild(
        Guild(),
        max_channels=1,
        max_messages=2,
        request_delay_seconds=0,
    )
    assert snapshot.webhooks[0].name == "ops"
    assert not hasattr(snapshot.webhooks[0], "url")
    dumped = json.dumps(
        [{"name": hook.name, "channel_id": hook.channel_id} for hook in snapshot.webhooks]
    )
    assert "super-secret" not in dumped
    assert snapshot.messages[0].content.startswith("see https://")
    scanner = UrlScanner()
    scanner.set_intel_domains({"phish.example"})
    report = build_audit_report(snapshot, scanner, trigger="manual")
    assert any(finding.kind == "phishing_link" for finding in report.findings)
    Guild.kick.assert_not_called()


def test_integrity_monitor_detects_local_edit(tmp_path) -> None:
    target = tmp_path / "bot.py"
    target.write_text("print('ok')\n", encoding="utf-8")
    monitor = ConfigIntegrityMonitor([target])
    monitor.capture()
    assert monitor.changed_paths() == []
    target.write_text("print('tampered')\n", encoding="utf-8")
    changed = monitor.changed_paths()
    assert changed == [str(target)]


def test_secrets_redacted_from_plain_text() -> None:
    raw = f"leak {TOKEN} and {WEBHOOK} token={SECRET_VALUE}"
    cleaned = redact_secrets(raw)
    assert TOKEN not in cleaned
    assert "super-secret-webhook-token-xyz" not in cleaned
    assert SECRET_VALUE not in cleaned
    assert "[redacted" in cleaned


@pytest.mark.asyncio
async def test_guard_audit_command_checks_manage_guild() -> None:
    denied = MagicMock()
    denied.guild = MagicMock()
    denied.user.guild_permissions.manage_guild = False
    denied.response.send_message = AsyncMock()
    denied.client.audits = MagicMock()
    audit_callback = getattr(guard_audit, "callback", guard_audit)
    await audit_callback(denied)
    denied.response.send_message.assert_awaited()
    denied.client.audits.maybe_run.assert_not_called()

    allowed = MagicMock()
    allowed.guild = SimpleNamespace(id=5)
    allowed.user.guild_permissions.manage_guild = True
    allowed.response.defer = AsyncMock()
    allowed.followup.send = AsyncMock()
    report = AuditReport(guild_id=5, trigger="manual")
    allowed.client.audits.maybe_run = AsyncMock(return_value=report)
    await audit_callback(allowed)
    allowed.client.audits.maybe_run.assert_awaited()
    kwargs = allowed.client.audits.maybe_run.await_args.kwargs
    assert kwargs["trigger"] == "manual"
    assert kwargs["force"] is True
    sent = allowed.followup.send.await_args.args[0]
    assert "僅回報" in sent
    assert TOKEN not in sent
