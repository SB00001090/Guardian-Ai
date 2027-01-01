"""Guardian Ai REST API."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/guardian", tags=["guardian"])


class SyncUploadRequest(BaseModel):
    provider: str = Field(pattern=r"^(google|github)$")
    provider_sub: str = Field(min_length=1)
    passphrase: str = Field(min_length=8)
    bundle_type: str = Field(pattern=r"^(oc_cards|chat_sessions|preferences|training_vault)$")
    payload: dict[str, Any] | list[Any]
    device_id: str = "web"
    google_access_token: str | None = None


class SyncDownloadRequest(BaseModel):
    provider: str = Field(pattern=r"^(google|github)$")
    provider_sub: str = Field(min_length=1)
    passphrase: str = Field(min_length=8)
    bundle_type: str = Field(pattern=r"^(oc_cards|chat_sessions|preferences|training_vault)$")
    google_access_token: str | None = None


class ErrorReportRequest(BaseModel):
    error_type: str
    message: str
    stack: str | None = None
    context: str | None = None
    source: str = "api"
    account_id: str | None = None
    discord_notify: bool = False
    jam_url: str | None = None
    auto_fix_action: str | None = None
    auto_fix_result: str | None = None
    incident_id: int | None = None


class OCProtectRequest(BaseModel):
    card: dict[str, Any]
    owner_id: str = "local"


class BackstoryRequest(BaseModel):
    card: dict[str, Any]
    owner_id: str = "local"
    theme: str = ""
    ephemeral: bool = False
    multimodal: bool = True


class VaultMessageRequest(BaseModel):
    session_id: str
    message: dict[str, Any]
    vault_key: str = Field(min_length=8)
    ephemeral: bool | None = None


class QualityGateRequest(BaseModel):
    score: float = Field(ge=0.0, le=1.0)


class TrainingUnlockRequest(BaseModel):
    passphrase: str | None = Field(default=None, min_length=8)


class NetworkLearningConsentRequest(BaseModel):
    consented: bool = True
    metrics: bool = False


class NetworkLearningTriggerRequest(BaseModel):
    force: bool = False
    topics: list[str] | None = None


class ToddlerFeedbackRequest(BaseModel):
    reason: str = "user_praise"


class ManuscriptRestoreRequest(BaseModel):
    version: int = Field(ge=1)


class DiaryAppendRequest(BaseModel):
    session_id: str
    messages: list[dict[str, Any]]
    vault_key: str = Field(min_length=8)
    mood: str | None = None


class DiaryReadRequest(BaseModel):
    date: str
    vault_key: str = Field(min_length=8)


class ShareCreateRequest(BaseModel):
    oc_id: str = Field(min_length=1)
    card: dict[str, Any]
    owner_id: str = "local"
    mode: str = Field(pattern=r"^(private|link|public)$")
    ttl_hours: int = Field(default=24, ge=1, le=168)
    passphrase: str = Field(min_length=8)


class ShareImportRequest(BaseModel):
    token: str = Field(min_length=16)
    passphrase: str = Field(min_length=8)


class AccountRegisterRequest(BaseModel):
    username: str = Field(min_length=3)
    display_name: str | None = None


class AccountLinkRequest(BaseModel):
    account_id: str = Field(min_length=1)
    provider: str = Field(pattern=r"^(google|github|discord)$")
    provider_sub: str = Field(min_length=1)
    display_name: str | None = None
    email: str | None = None


class DiscordWebhookRequest(BaseModel):
    webhook_url: str = Field(min_length=20)


class TrainingTextAssetRequest(BaseModel):
    label: str = Field(pattern=r"^(template|prompt|lora)$")
    name: str = Field(min_length=1)
    content: str = Field(min_length=1)
    metadata: dict[str, Any] | None = None


class BrainScreenRequest(BaseModel):
    text: str = ""
    channel: str = "message"
    known_contact: bool = False
    number: str | None = None
    sender: str | None = None
    network_type: str | None = None


class ClickFixAnalyzeRequest(BaseModel):
    text: str = ""
    source: str = Field(default="text", pattern=r"^(text|clipboard|page|process)$")


class ClickFixProcessRequest(BaseModel):
    parent_name: str = ""
    process_name: str = ""
    command_line: str = ""


class ClickFixReviewRequest(BaseModel):
    pattern_id: str = Field(min_length=1)
    approve: bool
    reviewer: str = "local"


def _guardian(request: Request):
    svc = getattr(request.app.state, "guardian", None)
    if svc is None or not svc.settings.enabled:
        raise HTTPException(503, "Guardian Ai disabled")
    return svc


def _network_learning(request: Request):
    svc = _guardian(request)
    if svc.network_learning is None:
        raise HTTPException(503, "Guardian network learning not initialized")
    return svc.network_learning


@router.get("/status")
async def guardian_status(request: Request) -> dict:
    svc = _guardian(request)
    return await svc.health()


@router.get("/disclaimer")
async def guardian_disclaimer(request: Request, locale: str = "zh-TW") -> dict:
    svc = _guardian(request)
    return svc.disclaimer(locale)


@router.post("/sync/upload")
async def sync_upload(body: SyncUploadRequest, request: Request) -> dict:
    svc = _guardian(request)
    return svc.sync_upload(
        provider=body.provider,
        provider_sub=body.provider_sub,
        passphrase=body.passphrase,
        bundle_type=body.bundle_type,
        payload=body.payload,
        device_id=body.device_id,
        google_access_token=body.google_access_token,
    )


@router.post("/sync/download")
async def sync_download(body: SyncDownloadRequest, request: Request) -> dict:
    svc = _guardian(request)
    return svc.sync_download(
        provider=body.provider,
        provider_sub=body.provider_sub,
        passphrase=body.passphrase,
        bundle_type=body.bundle_type,
        google_access_token=body.google_access_token,
    )


@router.get("/sync/list")
async def sync_list(
    request: Request,
    provider: str,
    provider_sub: str,
    google_access_token: str | None = None,
) -> dict:
    if provider not in {"google", "github"}:
        raise HTTPException(400, "provider must be google or github")
    svc = _guardian(request)
    return svc.sync_list(provider, provider_sub, google_access_token=google_access_token)


@router.post("/errors/report")
async def report_error(body: ErrorReportRequest, request: Request) -> dict:
    svc = _guardian(request)
    return await svc.report_error(
        error_type=body.error_type,
        message=body.message,
        stack=body.stack,
        context=body.context,
        source=body.source,
        account_id=body.account_id,
        discord_notify=body.discord_notify,
        jam_url=body.jam_url,
        auto_fix_action=body.auto_fix_action,
        auto_fix_result=body.auto_fix_result,
        incident_id=body.incident_id,
    )


@router.get("/errors/recent")
async def errors_recent(request: Request, limit: int = 20) -> dict:
    svc = _guardian(request)
    return {"cases": svc.errors.recent(limit)}


@router.get("/errors/summary")
async def error_summary(request: Request) -> dict:
    svc = _guardian(request)
    return svc.errors.summarize()


@router.post("/learning/supervise")
async def supervise_learning(request: Request) -> dict:
    svc = _guardian(request)
    return await svc.supervise_learning()


@router.get("/learning/directives")
async def learning_directives(request: Request, limit: int = 5) -> dict:
    svc = _guardian(request)
    return {"directives": svc.supervisor.latest_directives(limit)}


@router.post("/oc/protect")
async def protect_oc(body: OCProtectRequest, request: Request) -> dict:
    svc = _guardian(request)
    return svc.protect_oc(body.card, owner_id=body.owner_id)


@router.post("/backstory/generate")
async def generate_backstory(body: BackstoryRequest, request: Request) -> dict:
    """Enhanced Character Backstory — OC fingerprint gate + structured sections + multimodal hints."""
    svc = _guardian(request)
    return await svc.generate_backstory(
        card=body.card,
        owner_id=body.owner_id,
        theme=body.theme,
        ephemeral=body.ephemeral,
        multimodal=body.multimodal,
    )


@router.post("/vault/message")
async def vault_message(body: VaultMessageRequest, request: Request) -> dict:
    svc = _guardian(request)
    return svc.vault_store(
        body.session_id,
        body.message,
        vault_key=body.vault_key,
        ephemeral=body.ephemeral,
    )


@router.post("/quality/gate")
async def quality_gate(body: QualityGateRequest, request: Request) -> dict:
    svc = _guardian(request)
    return svc.quality_gate(body.score)


@router.get("/training/status")
async def training_status(request: Request) -> dict:
    svc = _guardian(request)
    vault_status = svc.training_vault.status() if svc.training_vault else None
    return {
        "training_encryption_enabled": svc.settings.training_encryption_enabled,
        "encrypt_quality_assets": svc.settings.encrypt_quality_assets,
        "vault": vault_status,
    }


@router.post("/training/unlock")
async def training_unlock(body: TrainingUnlockRequest, request: Request) -> dict:
    svc = _guardian(request)
    return svc.unlock_training_vault(body.passphrase)


@router.post("/training/lock")
async def training_lock(request: Request) -> dict:
    svc = _guardian(request)
    return svc.lock_training_vault()


@router.post("/training/migrate")
async def training_migrate(request: Request) -> dict:
    svc = _guardian(request)
    settings = request.app.state.settings
    return svc.migrate_training_assets(Path(settings.modules.image.quality.data_dir))


@router.post("/training/store-text")
async def training_store_text(body: TrainingTextAssetRequest, request: Request) -> dict:
    svc = _guardian(request)
    if svc.training_vault is None:
        raise HTTPException(503, "Training vault disabled")
    path = svc.training_vault.store_text_asset(
        label=body.label,
        name=body.name,
        content=body.content,
        metadata=body.metadata,
    )
    return {"ok": True, "path": str(path), "encrypted": True}


@router.get("/training/export")
async def training_export(request: Request) -> dict:
    svc = _guardian(request)
    return svc.export_training_for_sync()


@router.post("/training/import")
async def training_import(bundle: dict[str, Any], request: Request) -> dict:
    svc = _guardian(request)
    payload = bundle.get("bundle", bundle)
    return svc.import_training_from_sync(payload)


@router.get("/network-learning/status")
async def network_learning_status(request: Request) -> dict:
    nl = _network_learning(request)
    return nl.status()


@router.post("/network-learning/consent")
async def network_learning_consent(
    body: NetworkLearningConsentRequest,
    request: Request,
) -> dict:
    nl = _network_learning(request)
    if body.consented:
        return nl.grant_consent(metrics=body.metrics)
    return nl.revoke_consent()


@router.post("/network-learning/trigger")
async def network_learning_trigger(
    body: NetworkLearningTriggerRequest,
    request: Request,
) -> dict:
    nl = _network_learning(request)
    return await nl.trigger(force=body.force, topics=body.topics)


@router.get("/network-learning/directives")
async def network_learning_directives(request: Request, limit: int = 5) -> dict:
    nl = _network_learning(request)
    return {"directives": nl.latest_directives(limit)}


@router.get("/network-learning/art-triage/status")
async def art_triage_status(request: Request) -> dict:
    nl = _network_learning(request)
    return nl.art_triage_status()


@router.post("/network-learning/art-triage/run")
async def art_triage_run(request: Request) -> dict:
    nl = _network_learning(request)
    return await nl.run_art_triage()


@router.get("/connection")
async def connection_info(request: Request) -> dict:
    """Cloudflare Tunnel only — no Tailscale, no QR code."""
    import os

    svc = _guardian(request)
    tunnel = os.environ.get(svc.settings.tunnel_url_env, "")
    return {
        "mode": "cloudflare_tunnel",
        "tunnel_url": tunnel or None,
        "no_tailscale": True,
        "no_qr_code": True,
        "usb_apk_install": svc.settings.apk_usb_install_enabled,
        "oauth_providers": svc.settings.oauth_providers,
        "developer": "Developed by Suckbob | Guardian Ai",
        "connection_policy": "tunnel_or_usb_only",
    }


@router.get("/learning/toddler/status")
async def toddler_status(request: Request) -> dict:
    svc = _guardian(request)
    return svc.toddler_status()


@router.post("/learning/toddler/progress")
async def toddler_progress(request: Request) -> dict:
    svc = _guardian(request)
    return await svc.toddler_progress()


@router.post("/learning/toddler/feedback")
async def toddler_feedback(body: ToddlerFeedbackRequest, request: Request) -> dict:
    svc = _guardian(request)
    return svc.toddler_positive_feedback(reason=body.reason)


@router.get("/manuscript/{oc_id}/versions")
async def manuscript_versions(oc_id: str, request: Request) -> dict:
    svc = _guardian(request)
    return svc.manuscript_list(oc_id)


@router.post("/manuscript/{oc_id}/restore")
async def manuscript_restore(oc_id: str, body: ManuscriptRestoreRequest, request: Request) -> dict:
    svc = _guardian(request)
    return svc.manuscript_restore(oc_id, body.version)


@router.get("/manuscript/{oc_id}/diff")
async def manuscript_diff(
    oc_id: str,
    request: Request,
    v1: int,
    v2: int,
) -> dict:
    svc = _guardian(request)
    return svc.manuscript_diff(oc_id, v1, v2)


@router.post("/diary/{character_id}/append")
async def diary_append(character_id: str, body: DiaryAppendRequest, request: Request) -> dict:
    svc = _guardian(request)
    return svc.diary_append(
        character_id,
        session_id=body.session_id,
        messages=body.messages,
        vault_key=body.vault_key,
        mood=body.mood,
    )


@router.post("/diary/{character_id}/read")
async def diary_read(character_id: str, body: DiaryReadRequest, request: Request) -> dict:
    svc = _guardian(request)
    return svc.diary_get(character_id, body.date, vault_key=body.vault_key)


@router.post("/diary/{character_id}/summary")
async def diary_summary(character_id: str, body: DiaryReadRequest, request: Request) -> dict:
    svc = _guardian(request)
    return svc.diary_summary(character_id, vault_key=body.vault_key, date=body.date)


@router.get("/diary/{character_id}/dates")
async def diary_dates(character_id: str, request: Request) -> dict:
    svc = _guardian(request)
    return svc.diary_dates(character_id)


@router.post("/share/create")
async def share_create(body: ShareCreateRequest, request: Request) -> dict:
    svc = _guardian(request)
    return svc.share_create(
        oc_id=body.oc_id,
        card=body.card,
        owner_id=body.owner_id,
        mode=body.mode,
        ttl_hours=body.ttl_hours,
        passphrase=body.passphrase,
    )


@router.post("/share/import")
async def share_import(body: ShareImportRequest, request: Request) -> dict:
    svc = _guardian(request)
    return svc.share_import(token=body.token, passphrase=body.passphrase)


@router.get("/share/list")
async def share_list(request: Request, owner_id: str) -> dict:
    svc = _guardian(request)
    return svc.share_list(owner_id)


@router.post("/account/register")
async def account_register(body: AccountRegisterRequest, request: Request) -> dict:
    svc = _guardian(request)
    return svc.account_register(username=body.username, display_name=body.display_name)


@router.post("/account/link")
async def account_link(body: AccountLinkRequest, request: Request) -> dict:
    svc = _guardian(request)
    return svc.account_link_oauth(
        account_id=body.account_id,
        provider=body.provider,
        provider_sub=body.provider_sub,
        display_name=body.display_name,
        email=body.email,
    )


@router.post("/account/discord-webhook")
async def account_discord_webhook(
    request: Request,
    account_id: str,
    body: DiscordWebhookRequest,
) -> dict:
    svc = _guardian(request)
    return svc.account_bind_discord_webhook(account_id, webhook_url=body.webhook_url)


@router.get("/account/status")
async def account_status(request: Request, account_id: str) -> dict:
    svc = _guardian(request)
    return svc.account_status(account_id)


@router.post("/brain/screen")
async def brain_screen(body: BrainScreenRequest, request: Request) -> dict:
    """Screen a call, SMS, or chat message. Stays on this machine; nothing is uploaded."""
    from pathlib import Path

    from monster_ai.modules.guardian.brain.gate import BrainGate, brain_log_path

    svc = _guardian(request)
    gate = BrainGate(brain_log_path(Path(svc.settings.data_dir)))
    try:
        result = gate.screen(
            body.text,
            channel=body.channel,
            known_contact=body.known_contact,
            number=body.number,
            sender=body.sender,
            network_type=body.network_type,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return result.public_dict()


def _clickfix(request: Request):
    from monster_ai.modules.guardian.clickfix.service import ClickFixService

    svc = _guardian(request)
    existing = getattr(request.app.state, "clickfix", None)
    if existing is not None:
        return existing
    settings = svc.settings.clickfix
    created = ClickFixService(
        data_dir=svc.settings.data_dir,
        use_local_llm=settings.use_local_llm,
        ollama_url=settings.ollama_url,
        model=settings.model,
        clear_clipboard=settings.clear_clipboard,
        correlate_run_mru=settings.correlate_run_mru,
        learn=settings.learn,
    )
    request.app.state.clickfix = created
    return created


async def _publish_clickfix(request: Request, result) -> None:
    runtime = getattr(request.app.state, "clickfix_runtime", None)
    if runtime is not None:
        await runtime.publish_result(result)
        return
    from monster_ai.modules.guardian.clickfix.alerts import alert_from_result
    from monster_ai.protection.notifications.hub import SecurityAlert

    alert = alert_from_result(result)
    if alert is None:
        return
    _clickfix(request).remember_alert(alert)
    hub = getattr(getattr(request.app.state, "firewall", None), "hub", None)
    if hub is None:
        return
    await hub.notify(
        SecurityAlert(
            level=str(alert.get("level") or "warn"),
            message=str(alert.get("message") or "ClickFix 安全攔截"),
            action=str(alert.get("action") or "warn"),
            extra=alert,
        )
    )


@router.get("/clickfix/status")
async def clickfix_status(request: Request) -> dict:
    """Local ClickFix module status. Clipboard clearing stays off by default."""
    payload = _clickfix(request).status()
    settings = _guardian(request).settings.clickfix
    runtime = getattr(request.app.state, "clickfix_runtime", None)
    payload["enabled"] = bool(settings.enabled)
    payload["watch_clipboard"] = bool(settings.watch_clipboard)
    payload["watch_processes"] = bool(settings.watch_processes)
    payload["server_watch_active"] = runtime is not None
    return payload


@router.get("/clickfix/alerts")
async def clickfix_alerts(request: Request, limit: int = 20) -> dict:
    """Recent ClickFix alerts. Excerpts are redacted; clipboard dumps are not stored."""
    return {"alerts": _clickfix(request).recent_alerts(limit)}


@router.post("/clickfix/analyze")
async def clickfix_analyze(body: ClickFixAnalyzeRequest, request: Request) -> dict:
    """Analyze page text, a clipboard excerpt, or a command line. Nothing is uploaded."""
    result = _clickfix(request).analyze(body.text, source=body.source)
    await _publish_clickfix(request, result)
    return result.to_dict()


@router.post("/clickfix/analyze-process")
async def clickfix_analyze_process(body: ClickFixProcessRequest, request: Request) -> dict:
    """Analyze one observed process. Read-only; processes are not killed."""
    result = _clickfix(request).analyze_process(
        parent_name=body.parent_name,
        process_name=body.process_name,
        command_line=body.command_line,
    )
    await _publish_clickfix(request, result)
    return result.to_dict()


@router.get("/clickfix/kb")
async def clickfix_kb(request: Request, status: str | None = None) -> dict:
    service = _clickfix(request)
    return {
        "kb_version": service.knowledge_base.kb_version,
        "patterns": service.knowledge_base.list_patterns(status),
    }


@router.post("/clickfix/kb/review")
async def clickfix_kb_review(body: ClickFixReviewRequest, request: Request) -> dict:
    try:
        return _clickfix(request).review(
            body.pattern_id,
            approve=body.approve,
            reviewer=body.reviewer,
        )
    except KeyError as exc:
        raise HTTPException(404, f"unknown pattern: {body.pattern_id}") from exc


@router.get("/clickfix/kb/export")
async def clickfix_kb_export(request: Request) -> dict:
    service = _clickfix(request)
    dest = service.runtime_dir / "knowledge_base.export.json"
    path = service.export_knowledge_base(dest)
    return {"ok": True, "path": str(path), "kb_version": service.knowledge_base.kb_version}