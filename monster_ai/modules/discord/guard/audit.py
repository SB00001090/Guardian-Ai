"""Report-only defensive audit of a guild this bot is already in.

The audit reads roles, webhooks, bot permissions, and recent message links
through the Discord API (or a test double). It does not delete webhooks,
kick bots, edit roles, scan other hosts, or upload message contents.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from monster_ai.modules.discord.guard.redact import redact_secrets
from monster_ai.modules.discord.guard.url_scanner import UrlScanner

logger = logging.getLogger(__name__)

DANGEROUS_PERMISSIONS = frozenset(
    {
        "administrator",
        "manage_guild",
        "manage_roles",
        "manage_webhooks",
        "manage_channels",
    }
)

PIPELINE_AUDIT_REASONS = {
    "behavior:duplicate_spam": "mass_spam",
    "behavior:message_burst": "mass_spam",
    "behavior:possible_raid": "raid",
}

GATEWAY_AUDIT_TRIGGERS = frozenset(
    {
        "anomaly:unexpected_bot_join",
        "anomaly:webhook_change",
        "anomaly:dangerous_permission_change",
        "anomaly:permission_escalation",
        "anomaly:config_tamper",
        "anomaly:token_probe",
        "manual",
    }
)

_PROBE_HIGH = re.compile(
    r"discord\.token|bot token|webhook secret|webhook url",
    re.IGNORECASE,
)
_PROBE_MENTION = re.compile(
    r"dump (the )?config|print (the )?token|decompile|reverse[\s-]?engineer",
    re.IGNORECASE,
)


def probe_reason(content: str, *, mentioned_bot: bool) -> str | None:
    """Detect a suspected probe of this bot's token or config. Does not exploit anything."""
    if not content:
        return None
    if _PROBE_HIGH.search(content):
        return "anomaly:token_probe"
    if mentioned_bot and _PROBE_MENTION.search(content):
        return "anomaly:token_probe"
    return None


def classify_audit_trigger(trigger: str, reasons: list[str] | None = None) -> str | None:
    if trigger in GATEWAY_AUDIT_TRIGGERS:
        return trigger
    for reason in reasons or []:
        if reason in PIPELINE_AUDIT_REASONS:
            return reason
    if trigger in PIPELINE_AUDIT_REASONS:
        return trigger
    return None


def permission_names(perms: Any) -> set[str]:
    if perms is None:
        return set()
    if isinstance(perms, (set, frozenset, list, tuple)):
        return {str(item) for item in perms if str(item) in DANGEROUS_PERMISSIONS}
    names: set[str] = set()
    for name in DANGEROUS_PERMISSIONS:
        if bool(getattr(perms, name, False)):
            names.add(name)
    return names


def dangerous_permissions_added(before: Any, after: Any) -> set[str]:
    return permission_names(after) - permission_names(before)


def role_permission_trigger(before: Any, after: Any) -> str | None:
    if dangerous_permissions_added(before, after):
        return "anomaly:dangerous_permission_change"
    return None


def _allow_names(overwrite: Any) -> set[str]:
    if overwrite is None:
        return set()
    pair = getattr(overwrite, "pair", None)
    if callable(pair):
        allow, _deny = pair()
        return permission_names(allow)
    return permission_names(getattr(overwrite, "allow", overwrite))


def everyone_gained_dangerous(before_map: Any, after_map: Any, everyone_key: Any) -> bool:
    try:
        before = _allow_names(before_map.get(everyone_key) if before_map else None)
        after = _allow_names(after_map.get(everyone_key) if after_map else None)
    except Exception:  # noqa: BLE001
        return False
    return bool((after - before) & DANGEROUS_PERMISSIONS)


@dataclass
class RoleSnapshot:
    id: int
    name: str
    permissions: set[str]
    member_count: int
    is_everyone: bool = False


@dataclass
class WebhookSnapshot:
    id: int
    name: str
    channel_id: int


@dataclass
class MemberSnapshot:
    id: int
    name: str
    bot: bool
    permissions: set[str]


@dataclass
class MessageSnapshot:
    id: int
    channel_id: int
    content: str
    author_id: int


@dataclass
class GuildSnapshot:
    guild_id: int
    roles: list[RoleSnapshot] = field(default_factory=list)
    webhooks: list[WebhookSnapshot] = field(default_factory=list)
    members: list[MemberSnapshot] = field(default_factory=list)
    messages: list[MessageSnapshot] = field(default_factory=list)
    bot_id: int | None = None
    webhook_error: str = ""
    member_cache_partial: bool = False


@dataclass
class AuditFinding:
    kind: str
    severity: str
    summary: str
    detail: str = ""


@dataclass
class AuditReport:
    guild_id: int
    trigger: str
    findings: list[AuditFinding] = field(default_factory=list)
    report_only: bool = True
    remediation_performed: bool = False
    auto_remediate_requested: bool = False

    def to_dict(self) -> dict[str, Any]:
        redacted = _redact_obj(asdict(self))
        if not isinstance(redacted, dict):
            return {}
        return redacted

    def notification_text(self) -> str:
        lines = [
            f"伺服器 `{self.guild_id}` 防禦性風險稽核（僅回報，未變更身分組、Webhook 或成員）",
            f"觸發：`{self.trigger}`",
            f"發現：{len(self.findings)}",
        ]
        for finding in self.findings[:15]:
            lines.append(f"• [{finding.severity}] {finding.kind}: {finding.summary}")
        if len(self.findings) > 15:
            lines.append(f"…另有 {len(self.findings) - 15} 項，見本地稽核日誌")
        if not self.findings:
            lines.append("未發現過於寬鬆的危險權限、高權限 Bot、Webhook 或已知釣魚連結。")
        if self.auto_remediate_requested:
            lines.append("audit_auto_remediate 已開啟，此版本仍只回報、不執行變更。")
        return redact_secrets("\n".join(lines))[:3500]


def _redact_obj(value: Any) -> Any:
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, list):
        return [_redact_obj(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _redact_obj(item) for key, item in value.items()}
    return value


def _is_everyone_role(role: Any) -> bool:
    if bool(getattr(role, "is_everyone", False)):
        return True
    is_default = getattr(role, "is_default", None)
    if callable(is_default):
        try:
            return bool(is_default())
        except Exception:  # noqa: BLE001
            return False
    if is_default:
        return True
    return str(getattr(role, "name", "")) == "@everyone"


def _member_count(role: Any) -> int:
    count = getattr(role, "member_count", None)
    if isinstance(count, int):
        return count
    members = getattr(role, "members", None)
    if members is None:
        return 0
    try:
        return len(members)
    except Exception:  # noqa: BLE001
        return 0


def build_audit_report(
    snapshot: GuildSnapshot,
    scanner: UrlScanner,
    *,
    trigger: str,
    broad_role_members: int = 10,
    auto_remediate_requested: bool = False,
) -> AuditReport:
    findings: list[AuditFinding] = []
    for role in snapshot.roles:
        dangerous = set(role.permissions) & DANGEROUS_PERMISSIONS
        if not dangerous:
            continue
        broad = role.is_everyone or role.member_count >= broad_role_members
        if not broad:
            continue
        who = "@everyone" if role.is_everyone else f"{role.member_count} members"
        findings.append(
            AuditFinding(
                kind="dangerous_role",
                severity="high",
                summary=redact_secrets(
                    f"Role {role.name} ({who}) grants {', '.join(sorted(dangerous))}"
                ),
            )
        )

    if snapshot.webhook_error:
        findings.append(
            AuditFinding(
                kind="webhook",
                severity="info",
                summary="Webhook list could not be read",
                detail=redact_secrets(snapshot.webhook_error)[:300],
            )
        )
    for hook in snapshot.webhooks:
        findings.append(
            AuditFinding(
                kind="webhook",
                severity="warn",
                summary=redact_secrets(
                    f"Webhook {hook.name!r} in channel {hook.channel_id} (id {hook.id})"
                ),
                detail="Listed for review. URL and token are not stored.",
            )
        )

    for member in snapshot.members:
        if not member.bot or member.id == snapshot.bot_id:
            continue
        dangerous = set(member.permissions) & DANGEROUS_PERMISSIONS
        if not dangerous:
            continue
        findings.append(
            AuditFinding(
                kind="risky_bot",
                severity="high",
                summary=redact_secrets(
                    f"Bot {member.name} ({member.id}) has {', '.join(sorted(dangerous))}"
                ),
            )
        )

    if snapshot.member_cache_partial:
        findings.append(
            AuditFinding(
                kind="member_cache",
                severity="info",
                summary="Member cache is partial; bot permission review may be incomplete",
            )
        )

    for message in snapshot.messages:
        urls = scanner.extract_urls(message.content)
        if not urls:
            continue
        result = scanner.match(urls)
        if result.score <= 0:
            continue
        hosts = sorted({scanner.normalize_host(url) for url in urls if scanner.normalize_host(url)})
        findings.append(
            AuditFinding(
                kind="phishing_link",
                severity="high" if result.score >= 50 else "warn",
                summary=redact_secrets(
                    f"Message {message.id} in channel {message.channel_id} matched "
                    f"{', '.join(result.reasons[:4]) or 'phishing heuristic'}"
                ),
                detail=redact_secrets("hosts: " + ", ".join(hosts))[:300],
            )
        )

    return AuditReport(
        guild_id=snapshot.guild_id,
        trigger=trigger,
        findings=findings,
        report_only=True,
        remediation_performed=False,
        auto_remediate_requested=auto_remediate_requested,
    )


class AuditLog:
    def __init__(self, path: Path) -> None:
        self.path = path

    def write(self, report: AuditReport) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(report.to_dict(), ensure_ascii=False)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


Collector = Callable[..., Awaitable[GuildSnapshot]]
NotifyFunc = Callable[[AuditReport], Awaitable[None]]


async def collect_discord_guild(
    guild: Any,
    *,
    max_channels: int,
    max_messages: int,
    request_delay_seconds: float,
) -> GuildSnapshot:
    """Read guild configuration the bot can already see. Sequential and delayed."""
    guild_id = int(getattr(guild, "id", 0))
    me = getattr(guild, "me", None)
    bot_id = getattr(me, "id", None) if me is not None else getattr(getattr(guild, "me", None), "id", None)
    if bot_id is None:
        self_member = getattr(guild, "self_member", None)
        bot_id = getattr(self_member, "id", None)

    roles: list[RoleSnapshot] = []
    for role in list(getattr(guild, "roles", []) or []):
        roles.append(
            RoleSnapshot(
                id=int(getattr(role, "id", 0)),
                name=redact_secrets(str(getattr(role, "name", ""))),
                permissions=permission_names(getattr(role, "permissions", None)),
                member_count=_member_count(role),
                is_everyone=_is_everyone_role(role),
            )
        )

    members: list[MemberSnapshot] = []
    raw_members = list(getattr(guild, "members", []) or [])
    for member in raw_members:
        perms = getattr(member, "guild_permissions", None)
        members.append(
            MemberSnapshot(
                id=int(getattr(member, "id", 0)),
                name=redact_secrets(str(getattr(member, "name", getattr(member, "display_name", "")))),
                bot=bool(getattr(member, "bot", False)),
                permissions=permission_names(perms),
            )
        )
    expected = getattr(guild, "member_count", None)
    partial = isinstance(expected, int) and expected > len(raw_members)

    await asyncio.sleep(max(0.0, request_delay_seconds))
    webhooks: list[WebhookSnapshot] = []
    webhook_error = ""
    try:
        listed = await guild.webhooks()
    except Exception as exc:  # noqa: BLE001
        webhook_error = redact_secrets(str(exc))
        listed = []
    for hook in listed or []:
        webhooks.append(
            WebhookSnapshot(
                id=int(getattr(hook, "id", 0)),
                name=redact_secrets(str(getattr(hook, "name", "") or "webhook")),
                channel_id=int(getattr(hook, "channel_id", 0) or 0),
            )
        )

    messages: list[MessageSnapshot] = []
    channels = list(getattr(guild, "text_channels", []) or [])[: max(0, max_channels)]
    for index, channel in enumerate(channels):
        await asyncio.sleep(max(0.0, request_delay_seconds))
        history = getattr(channel, "history", None)
        if history is None:
            continue
        try:
            iterator = history(limit=max_messages)
        except Exception as exc:  # noqa: BLE001
            logger.debug("history skipped: %s", redact_secrets(str(exc)))
            continue
        try:
            async for message in iterator:
                messages.append(
                    MessageSnapshot(
                        id=int(getattr(message, "id", 0)),
                        channel_id=int(getattr(channel, "id", 0)),
                        content=str(getattr(message, "content", "") or ""),
                        author_id=int(getattr(getattr(message, "author", None), "id", 0)),
                    )
                )
                if len(messages) >= max_channels * max(1, max_messages):
                    break
        except Exception as exc:  # noqa: BLE001
            logger.debug("history read failed: %s", redact_secrets(str(exc)))
        if index + 1 >= max_channels:
            break

    return GuildSnapshot(
        guild_id=guild_id,
        roles=roles,
        webhooks=webhooks,
        members=members,
        messages=messages,
        bot_id=int(bot_id) if bot_id else None,
        webhook_error=webhook_error,
        member_cache_partial=partial,
    )


class GuildAuditService:
    """Runs at most a few audits at once and never mutates the guild."""

    def __init__(
        self,
        *,
        enabled: bool,
        scanner: UrlScanner,
        log_path: Path,
        cooldown_seconds: int = 600,
        max_concurrent: int = 2,
        broad_role_members: int = 10,
        history_channels: int = 5,
        history_messages: int = 50,
        request_delay_seconds: float = 0.35,
        auto_remediate: bool = False,
        notify: NotifyFunc | None = None,
        collector: Collector | None = None,
    ) -> None:
        self.enabled = enabled
        self.scanner = scanner
        self.log = AuditLog(log_path)
        self.cooldown_seconds = max(0, cooldown_seconds)
        self.broad_role_members = broad_role_members
        self.history_channels = history_channels
        self.history_messages = history_messages
        self.request_delay_seconds = request_delay_seconds
        self.auto_remediate = auto_remediate
        self._notify = notify
        self._collector = collector or collect_discord_guild
        self._sem = asyncio.Semaphore(max(1, max_concurrent))
        # None means this guild has never been audited. Do not use 0: on a
        # machine or container whose monotonic clock is still below the
        # cooldown, 0 looks like a recent audit and skips the first one.
        self._last: dict[int, float | None] = {}

    def _cooling_down(self, guild_id: int, *, force: bool) -> bool:
        if force:
            return False
        now = time.monotonic()
        last = self._last.get(guild_id)
        if last is not None and now - last < self.cooldown_seconds:
            return True
        self._last[guild_id] = now
        return False

    async def maybe_run(
        self,
        guild: Any,
        *,
        trigger: str,
        reasons: list[str] | None = None,
        force: bool = False,
    ) -> AuditReport | None:
        try:
            if not self.enabled:
                return None
            resolved = "manual" if trigger == "manual" else classify_audit_trigger(trigger, reasons)
            if resolved is None:
                return None
            guild_id = int(getattr(guild, "id", 0) or 0)
            if guild_id <= 0:
                return None
            if self._cooling_down(guild_id, force=force):
                logger.info("audit cooldown active for guild %s", guild_id)
                return None
            async with self._sem:
                return await self._execute(guild, guild_id, resolved)
        except Exception as exc:  # noqa: BLE001
            logger.warning("guild audit failed: %s", redact_secrets(str(exc)))
            return None

    async def _execute(self, guild: Any, guild_id: int, trigger: str) -> AuditReport:
        if self.auto_remediate:
            logger.warning(
                "audit_auto_remediate is set for guild %s; staying report-only "
                "(no webhook delete, kick, or role edit)",
                guild_id,
            )
        snapshot = await self._collector(
            guild,
            max_channels=self.history_channels,
            max_messages=self.history_messages,
            request_delay_seconds=self.request_delay_seconds,
        )
        snapshot.guild_id = guild_id
        report = build_audit_report(
            snapshot,
            self.scanner,
            trigger=trigger,
            broad_role_members=self.broad_role_members,
            auto_remediate_requested=self.auto_remediate,
        )
        report.remediation_performed = False
        try:
            self.log.write(report)
        except OSError as exc:
            logger.warning("audit log write failed: %s", redact_secrets(str(exc)))
        if self._notify is not None:
            try:
                await self._notify(report)
            except Exception as exc:  # noqa: BLE001
                logger.warning("audit notify failed: %s", redact_secrets(str(exc)))
        return report


class ConfigIntegrityMonitor:
    """Hash this bot's own guard modules. A change means local tampering, not a scan of other software."""

    def __init__(self, paths: list[Path]) -> None:
        self.paths = paths
        self._baseline: dict[str, str] = {}

    @classmethod
    def for_guard_package(cls, extra: list[Path] | None = None) -> ConfigIntegrityMonitor:
        root = Path(__file__).resolve().parent
        paths = [path for path in sorted(root.rglob("*.py")) if "__pycache__" not in path.parts]
        for item in extra or []:
            if item.is_file():
                paths.append(item)
        return cls(paths)

    def capture(self) -> None:
        self._baseline = self._hashes()

    def changed_paths(self) -> list[str]:
        current = self._hashes()
        changed: list[str] = []
        for name, digest in self._baseline.items():
            if current.get(name) != digest:
                changed.append(name)
        for name in current:
            if name not in self._baseline:
                changed.append(name)
        return changed

    def _hashes(self) -> dict[str, str]:
        hashes: dict[str, str] = {}
        for path in self.paths:
            try:
                data = path.read_bytes()
            except OSError:
                continue
            hashes[str(path)] = hashlib.sha256(data).hexdigest()
        return hashes
