"""MonsterGuard Discord bot v2.0 — Developed by Suckbob | Monster AI Ecosystem."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

import discord
from discord.ext import commands

from monster_ai.config import Settings
from monster_ai.modules.discord.constants import DEVELOPER_CREDIT, PRODUCT_NAME, VERSION
from monster_ai.modules.discord.guard.actions import ActionEngine
from monster_ai.modules.discord.guard.audit import (
    ConfigIntegrityMonitor,
    GuildAuditService,
    classify_audit_trigger,
    everyone_gained_dangerous,
    probe_reason,
    role_permission_trigger,
)
from monster_ai.modules.discord.guard.guild_config import GuildConfigStore
from monster_ai.modules.discord.guard.pipeline import DetectionPipeline
from monster_ai.modules.discord.guard.privacy import PrivacySafeLogger
from monster_ai.modules.discord.guard.redact import redact_secrets
from monster_ai.modules.discord.guard.threat_intel import ThreatIntelRefresher, ThreatIntelStore
from monster_ai.modules.discord.guard.ui.embeds import alert_embed, neon_footer

if TYPE_CHECKING:
    from monster_ai.core.self_repair import SelfRepairEngine
    from monster_ai.modules.chat.service import ChatService
    from monster_ai.modules.discord.bot import DiscordService
    from monster_ai.modules.roleplay.service import RoleplayService

logger = logging.getLogger(__name__)


class MonsterGuardBot(commands.Bot):
    def __init__(
        self,
        settings: Settings,
        *,
        repair: SelfRepairEngine | None = None,
        chat: ChatService | None = None,
        roleplay: RoleplayService | None = None,
        discord_service: DiscordService | None = None,
    ) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        intents.guilds = True
        intents.members = True

        super().__init__(command_prefix="!", intents=intents)

        self.monster_settings = settings
        self.guard_settings = settings.modules.discord.guard
        self.repair = repair
        self.chat = chat
        self.roleplay = roleplay
        self.discord_service = discord_service

        data_dir = Path(self.guard_settings.data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)

        self.guild_store = GuildConfigStore(data_dir / "guild_config.db")
        self.pipeline = DetectionPipeline(settings, repair, data_dir)
        self.privacy_log = PrivacySafeLogger(
            data_dir / "events.jsonl",
            retention_hours=self.guard_settings.privacy_retention_hours,
        )
        self.actions = ActionEngine(self.privacy_log)
        self._stats: dict[str, int] = {"scanned": 0, "blocked": 0, "warned": 0}
        self._guild_cmds_cleared = False
        self.audits: GuildAuditService | None = None
        self._intel: ThreatIntelRefresher | None = None
        self._integrity: ConfigIntegrityMonitor | None = None
        self._integrity_task: asyncio.Task[None] | None = None
        self._background_tasks: set[asyncio.Task[None]] = set()

    async def setup_hook(self) -> None:
        await self.guild_store.init()
        self._start_defense_tasks()
        from monster_ai.modules.discord.guard.cogs.guard_group import guard_group

        self.tree.add_command(guard_group)
        await self._load_cogs()
        try:
            await self.tree.sync()
            logger.info("MonsterGuard v%s slash commands synced", VERSION)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Slash sync failed (set MONSTER_DISCORD_APP_ID?): %s", exc)

    async def _load_cogs(self) -> None:
        from monster_ai.modules.discord.guard.cogs import (
            admin,
            ai_commands,
            chat_bridge,
            commercial,
            education,
            features,
            intro,
            learning,
            monitor,
            report,
            setup_wizard,
        )

        await setup_wizard.setup(self)
        await admin.setup(self)
        await intro.setup(self)
        await monitor.setup(self)
        await ai_commands.setup(self)
        await chat_bridge.setup(self)
        await learning.setup(self)
        await education.setup(self)
        await features.setup(self)
        await report.setup(self)
        if self.guard_settings.trial_reminder_enabled:
            await commercial.setup(self)

    def _start_defense_tasks(self) -> None:
        guard = self.guard_settings
        data_dir = Path(guard.data_dir)
        try:
            if guard.threat_intel_enabled:
                store = ThreatIntelStore(
                    data_dir / "threat_intel" / "cache.json",
                    max_domains=guard.threat_intel_max_domains,
                )
                self._intel = ThreatIntelRefresher(
                    store,
                    feeds=list(guard.threat_intel_feeds),
                    interval_seconds=guard.threat_intel_refresh_seconds,
                    timeout_seconds=guard.threat_intel_timeout_seconds,
                    scanner=self.pipeline.urls,
                )
                self._intel.start()
            if guard.audit_enabled:
                self.audits = GuildAuditService(
                    enabled=True,
                    scanner=self.pipeline.urls,
                    log_path=data_dir / "audit.jsonl",
                    cooldown_seconds=guard.audit_cooldown_seconds,
                    max_concurrent=guard.audit_max_concurrent,
                    broad_role_members=guard.audit_broad_role_members,
                    history_channels=guard.audit_history_channels,
                    history_messages=guard.audit_history_messages,
                    request_delay_seconds=guard.audit_request_delay_seconds,
                    auto_remediate=guard.audit_auto_remediate,
                    notify=self._notify_audit,
                )
                if guard.audit_integrity_seconds > 0:
                    self._integrity = ConfigIntegrityMonitor.for_guard_package()
                    self._integrity.capture()
                    self._integrity_task = self._spawn(self._integrity_loop())
        except Exception as exc:  # noqa: BLE001
            logger.warning("defense tasks not started: %s", redact_secrets(str(exc)))

    def _spawn(self, coro: Any) -> asyncio.Task[None]:
        task = asyncio.create_task(coro)
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        task.add_done_callback(self._log_task_error)
        return task

    @staticmethod
    def _log_task_error(task: asyncio.Task[None]) -> None:
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.warning("background guard task failed: %s", redact_secrets(str(exc)))

    def _schedule_audit(
        self,
        guild: Any,
        trigger: str,
        reasons: list[str] | None = None,
        *,
        force: bool = False,
    ) -> None:
        if not self.audits or not self.guard_settings.audit_enabled or guild is None:
            return
        self._spawn(self._run_audit(guild, trigger, reasons, force))

    async def _run_audit(
        self,
        guild: Any,
        trigger: str,
        reasons: list[str] | None,
        force: bool,
    ) -> None:
        try:
            if self.audits is None:
                return
            await self.audits.maybe_run(guild, trigger=trigger, reasons=reasons, force=force)
        except Exception as exc:  # noqa: BLE001
            logger.warning("audit task failed: %s", redact_secrets(str(exc)))

    async def _integrity_loop(self) -> None:
        interval = max(30, int(self.guard_settings.audit_integrity_seconds))
        while True:
            try:
                await asyncio.sleep(interval)
                if self._integrity is None:
                    return
                changed = self._integrity.changed_paths()
                if not changed:
                    continue
                logger.warning("guard file integrity change detected (%s files)", len(changed))
                for guild in list(self.guilds):
                    self._schedule_audit(guild, "anomaly:config_tamper", ["anomaly:config_tamper"])
                self._integrity.capture()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("integrity check failed: %s", redact_secrets(str(exc)))

    async def _notify_audit(self, report: Any) -> None:
        text = report.notification_text()
        channel_ids: list[int] = []
        guild = self.get_guild(report.guild_id)
        if guild is not None:
            try:
                cfg = await self.guild_store.get(guild.id)
            except Exception as exc:  # noqa: BLE001
                logger.debug("audit guild config skipped: %s", redact_secrets(str(exc)))
                cfg = None
            if cfg and cfg.mod_channel_id:
                channel_ids.append(int(cfg.mod_channel_id))
        alert_id = int(self.guard_settings.notify_channel_id or 0)
        if alert_id and alert_id not in channel_ids:
            channel_ids.append(alert_id)
        embed = alert_embed("MonsterGuard 風險稽核", text, level="warn")
        for channel_id in channel_ids:
            channel = self.get_channel(channel_id)
            if channel is None and guild is not None:
                channel = guild.get_channel(channel_id)
            if channel is None:
                continue
            try:
                await channel.send(embed=embed)
            except Exception as exc:  # noqa: BLE001
                logger.warning("audit notify failed: %s", redact_secrets(str(exc)))

    async def _stop_defense_tasks(self) -> None:
        if self._intel is not None:
            await self._intel.stop()
        if self._integrity_task is not None:
            self._integrity_task.cancel()
            try:
                await self._integrity_task
            except asyncio.CancelledError:
                pass
            self._integrity_task = None
        for task in list(self._background_tasks):
            task.cancel()
        self._background_tasks.clear()

    async def close(self) -> None:
        try:
            await self._stop_defense_tasks()
        except Exception as exc:  # noqa: BLE001
            logger.warning("defense shutdown failed: %s", redact_secrets(str(exc)))
        await super().close()

    async def on_ready(self) -> None:
        logger.info(
            "%s v%s logged in as %s (%s guilds) — %s",
            PRODUCT_NAME,
            VERSION,
            self.user,
            len(self.guilds),
            DEVELOPER_CREDIT,
        )
        if self.discord_service:
            self.discord_service._reconnect.on_connect_success()  # noqa: SLF001
        try:
            await self.change_presence(
                status=discord.Status.online,
                activity=discord.Activity(
                    type=discord.ActivityType.watching,
                    name=f"{PRODUCT_NAME} v{VERSION} · /intro /status /防盜",
                ),
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("Presence update skipped: %s", exc)
        if not self._guild_cmds_cleared:
            self._guild_cmds_cleared = True
            try:
                for guild in self.guilds:
                    self.tree.clear_commands(guild=guild)
                    await self.tree.sync(guild=guild)
                logger.info("Cleared guild-scoped slash duplicates (global commands only)")
            except Exception as exc:  # noqa: BLE001
                logger.warning("Guild command cleanup failed: %s", exc)

    async def on_app_command_error(
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        logger.exception("Slash command error: %s", error)
        msg = "指令執行失敗，請確認 Bot 在線並稍後再試。"
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass

    async def on_member_join(self, member: discord.Member) -> None:
        if member.bot:
            if self.user is None or member.id != self.user.id:
                self._schedule_audit(
                    member.guild,
                    "anomaly:unexpected_bot_join",
                    ["anomaly:unexpected_bot_join"],
                )
            return
        if not self.guard_settings.welcome_intro_enabled:
            return
        try:
            from monster_ai.modules.discord.guard.cogs.intro import send_welcome_intro

            channel: discord.abc.Messageable | None = None
            cfg = await self.guild_store.get(member.guild.id)
            if cfg.mod_channel_id:
                channel = member.guild.get_channel(cfg.mod_channel_id)
            if channel is None and member.guild.system_channel:
                channel = member.guild.system_channel
            notify_id = self.guard_settings.notify_channel_id
            if channel is None and notify_id:
                channel = member.guild.get_channel(notify_id)
            if channel is None:
                return
            await send_welcome_intro(channel, self, member)
        except discord.Forbidden:
            pass
        except Exception as exc:  # noqa: BLE001
            logger.warning("Welcome intro failed: %s", redact_secrets(str(exc)))

    async def on_guild_join(self, guild: discord.Guild) -> None:
        try:
            if guild.owner:
                from monster_ai.modules.discord.guard.capabilities import INTERCEPT_CATEGORIES

                intercept_preview = "、".join(c.title for c in INTERCEPT_CATEGORIES[:4]) + " 等"
                embed = discord.Embed(
                    title=f"{PRODUCT_NAME} v{VERSION} 已加入伺服器",
                    description=(
                        "感謝邀請 MonsterGuard！請執行 **`/guard setup`** 完成設定。\n\n"
                        f"**可攔截：**{intercept_preview}\n"
                        "**指令：** `/intro` `/monsterai` `/status` `/ai` `/callguard` `/防盜`\n\n"
                        "也可使用 **`/chat`** 與本地 Monster AI 對話。"
                    ),
                    color=0x00F5FF,
                )
                embed.set_footer(text=neon_footer())
                await guild.owner.send(embed=embed)
        except discord.Forbidden:
            pass

    async def on_webhooks_update(self, channel: discord.abc.GuildChannel) -> None:
        try:
            guild = getattr(channel, "guild", None)
            self._schedule_audit(guild, "anomaly:webhook_change", ["anomaly:webhook_change"])
        except Exception as exc:  # noqa: BLE001
            logger.warning("webhook audit skipped: %s", redact_secrets(str(exc)))

    async def on_guild_role_update(self, before: discord.Role, after: discord.Role) -> None:
        try:
            trigger = role_permission_trigger(before.permissions, after.permissions)
            me = after.guild.me if after.guild else None
            if me is not None and after in getattr(me, "roles", []) and getattr(after, "managed", False):
                before_sig = getattr(before.permissions, "value", role_permission_trigger(before.permissions, None))
                after_sig = getattr(after.permissions, "value", role_permission_trigger(None, after.permissions))
                if before_sig != after_sig:
                    trigger = "anomaly:config_tamper"
            if trigger:
                self._schedule_audit(after.guild, trigger, [trigger])
        except Exception as exc:  # noqa: BLE001
            logger.warning("role update audit skipped: %s", redact_secrets(str(exc)))

    async def on_member_update(self, before: discord.Member, after: discord.Member) -> None:
        try:
            if self.user is not None and after.id == self.user.id:
                if getattr(before, "guild_permissions", None) != getattr(after, "guild_permissions", None):
                    self._schedule_audit(after.guild, "anomaly:config_tamper", ["anomaly:config_tamper"])
                return
            trigger = role_permission_trigger(
                getattr(before, "guild_permissions", None),
                getattr(after, "guild_permissions", None),
            )
            if trigger:
                self._schedule_audit(after.guild, "anomaly:permission_escalation", [trigger])
        except Exception as exc:  # noqa: BLE001
            logger.warning("member update audit skipped: %s", redact_secrets(str(exc)))

    async def on_guild_channel_update(self, before: discord.abc.GuildChannel, after: discord.abc.GuildChannel) -> None:
        try:
            guild = getattr(after, "guild", None)
            everyone = getattr(guild, "default_role", None) if guild is not None else None
            if everyone is None:
                return
            if everyone_gained_dangerous(
                getattr(before, "overwrites", {}),
                getattr(after, "overwrites", {}),
                everyone,
            ):
                self._schedule_audit(
                    guild,
                    "anomaly:dangerous_permission_change",
                    ["anomaly:dangerous_permission_change"],
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("channel permission audit skipped: %s", redact_secrets(str(exc)))

    async def on_message(self, message: discord.Message) -> None:
        await self.process_commands(message)

        if message.author.bot or not message.guild:
            return
        if not self.guard_settings.enabled:
            return

        guild_cfg = await self.guild_store.get(message.guild.id)
        if not guild_cfg.guard_enabled or not guild_cfg.setup_complete:
            return

        asyncio.create_task(self._scan_message_safe(message, guild_cfg))

    async def _scan_message_safe(self, message: discord.Message, guild_cfg) -> None:
        try:
            await self._scan_message(message, guild_cfg)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Guard pipeline error: %s", exc)

    async def _scan_message(self, message: discord.Message, guild_cfg) -> None:
        created = message.author.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)

        ctx = self.pipeline.build_context(
            content=message.content or "",
            author_id=message.author.id,
            author_name=str(message.author),
            account_created_at=created,
            guild_id=message.guild.id,
            channel_id=message.channel.id,
            message_id=message.id,
            attachment_names=[a.filename for a in message.attachments],
            mention_everyone=message.mention_everyone,
            guild_cfg=guild_cfg,
            is_bot=message.author.bot,
        )

        self._stats["scanned"] += 1
        result = await self.pipeline.analyze(ctx)
        action = await self.actions.execute(message, result, guild_cfg)
        if action == "blocked":
            self._stats["blocked"] += 1
        elif action == "warned":
            self._stats["warned"] += 1

        mentioned_bot = bool(self.user and self.user in message.mentions)
        probe = probe_reason(message.content or "", mentioned_bot=mentioned_bot)
        if probe:
            self._schedule_audit(message.guild, probe, [probe])
        if classify_audit_trigger("pipeline", result.reasons):
            self._schedule_audit(message.guild, "pipeline", list(result.reasons))

    def status_dict(self) -> dict[str, Any]:
        return {
            "guilds": len(self.guilds),
            "rules_version": self.pipeline.rules_version,
            "scanned": self._stats["scanned"],
            "blocked": self._stats["blocked"],
            "warned": self._stats["warned"],
            "blocked_24h": 0,
            "guard_enabled": self.guard_settings.enabled,
            "chat_bridge": self.guard_settings.chat_bridge_enabled,
            "ai_backend": self.guard_settings.ai_backend,
            "mode": self.guard_settings.mode,
            "version": VERSION,
            "threat_intel": self._intel.status() if self._intel else {"domains": 0},
            "audit_enabled": self.guard_settings.audit_enabled,
        }