"""Rule matchers for ClickFix command, lure, and process indicators.

These matchers look for defensive indicator combinations. They do not build,
decode, or execute payloads.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_WS = re.compile(r"\s+")

_POWERSHELL = re.compile(r"\b(?:powershell|pwsh)(?:\.exe)?\b", re.IGNORECASE)
_ENCODED_FLAG = re.compile(
    r"(?:^|[\s/])-(?:e|en|enc|enco|encod|encode|encoded|encodedc|encodedco|"
    r"encodedcom|encodedcomm|encodedcomma|encodedcomman|encodedcommand)\b",
    re.IGNORECASE,
)
_IEX = re.compile(r"\b(?:iex|invoke-expression)\b", re.IGNORECASE)
_IRM_IWR = re.compile(
    r"\b(?:irm|iwr|invoke-webrequest|invoke-restmethod)\b",
    re.IGNORECASE,
)
_DOWNLOAD_CRADLE = re.compile(
    r"\b(?:downloadstring|downloadfile|net\.webclient|bitstransfer|"
    r"start-bitstransfer|invoke-webrequest|invoke-restmethod|iwr|irm)\b",
    re.IGNORECASE,
)
_MSHTA = re.compile(r"\bmshta(?:\.exe)?\b", re.IGNORECASE)
_HTTP = re.compile(r"https?://", re.IGNORECASE)
_MSHTA_SCRIPT = re.compile(r"\b(?:javascript|vbscript)\s*:", re.IGNORECASE)
_CMD_C = re.compile(r"\bcmd(?:\.exe)?\s+/c\b", re.IGNORECASE)
_BASE64 = re.compile(r"\b(?:base64|frombase64string|encodedcommand|-enc)\b", re.IGNORECASE)
_HIDDEN = re.compile(
    r"(?:-windowstyle\s+hidden|-w(?:indow)?\s+hidden|-window\s+hidden|"
    r"windowstyle\s*=\s*hidden)",
    re.IGNORECASE,
)
_WIN_R = re.compile(
    r"\bwin(?:dows)?\s*\+\s*r\b|"
    r"\bwindows key\b.{0,16}\br\b|"
    r"(?:按下|按).{0,8}(?:win(?:dows)?\s*\+\s*r|windows\s*鍵\s*\+\s*r)",
    re.IGNORECASE,
)
_WIN_X = re.compile(r"\bwin(?:dows)?\s*\+\s*x\b", re.IGNORECASE)
_CTRL_V = re.compile(r"\b(?:ctrl|control)\s*\+\s*v\b", re.IGNORECASE)
_PASTE = re.compile(r"\b(?:paste|pasting)\b|貼上|粘贴", re.IGNORECASE)
_PASTE_RUN = re.compile(
    r"(?:paste|貼上|粘贴).{0,40}(?:run|執行|运行|對話框|对话框)|"
    r"(?:run|執行|运行).{0,40}(?:paste|貼上|粘贴)|"
    r"(?:press|按下|按).{0,20}(?:enter|回車|回车)",
    re.IGNORECASE,
)
_PASTE_INSTRUCTION = re.compile(
    r"(?:paste|pasting|貼上|粘贴).{0,40}(?:command|指令|命令|copied|clipboard|"
    r"powershell|pwsh|terminal|cmd|run dialog|執行|运行|address bar)|"
    r"(?:command|指令|命令).{0,24}(?:paste|貼上|粘贴)",
    re.IGNORECASE,
)
_PASTE_HOST = re.compile(
    r"\b(?:powershell|pwsh|windows terminal|terminal|command prompt|cmd|"
    r"run dialog|file explorer|address bar)\b|"
    r"(?:執行對話框|执行对话框|終端|终端|命令提示字元|命令提示符)",
    re.IGNORECASE,
)
_VERIFY_LURE = re.compile(
    r"\b(?:captcha|recaptcha|verify(?:ing)? you are human|prove you are human|"
    r"i(?:'| a)?m not a robot|human verification|security check|cloudflare|"
    r"click to verify|complete (?:the )?verification|"
    r"verification (?:required|failed|needed)|verify (?:your )?identity|"
    r"identity (?:check|verification)|unusual activity)\b|"
    r"(?:驗證|验证|人機|人机|我不是機器人|我不是机器人|"
    r"身份驗證|身份验证|驗證身份|验证身份|請驗證|请验证)",
    re.IGNORECASE,
)
_AI_IMPERSONATION = re.compile(
    r"\b(?:chatgpt|gpt-4o?|gpt-5|copilot|claude|gemini|grok)\b|"
    r"\b(?:ai|artificial intelligence)\s+(?:assistant|chatbot|agent|voice|clone)\b|"
    r"\b(?:deepfake|voice clone|video clone|ai[- ]generated voice)\b|"
    r"\bthis is (?:chatgpt|copilot|claude|gemini|your (?:ceo|manager|boss))\b|"
    r"(?:AI|人工智能)\s*(?:助手|助理|客服)|"
    r"(?:假冒|冒充).{0,16}(?:AI|助手|經理|经理|老板|老闆)|"
    r"(?:語音複製|语音克隆|深度偽造|深度伪造)",
    re.IGNORECASE,
)
_SCRIPT_HOST = re.compile(
    r"\b(?:powershell|pwsh|mshta|cmd|wscript|cscript)(?:\.exe)?\b",
    re.IGNORECASE,
)


def normalize(text: str) -> str:
    return _WS.sub(" ", (text or "")).strip()


@dataclass
class IndicatorHit:
    rule_id: str
    category: str
    indicators: list[str] = field(default_factory=list)
    severity: str = "yes"


def _hit(rule_id: str, category: str, indicators: list[str], severity: str = "yes") -> IndicatorHit:
    return IndicatorHit(rule_id=rule_id, category=category, indicators=indicators, severity=severity)


def match_command_indicators(text: str) -> list[IndicatorHit]:
    """Match clipboard or command-line indicator combinations."""
    blob = normalize(text)
    if not blob:
        return []
    hits: list[IndicatorHit] = []
    has_ps = bool(_POWERSHELL.search(blob))
    has_http = bool(_HTTP.search(blob))

    if has_ps and _ENCODED_FLAG.search(blob):
        hits.append(_hit("powershell_encoded", "command_pattern", ["powershell", "encodedcommand"]))
    if has_ps and _IEX.search(blob):
        hits.append(_hit("powershell_iex", "command_pattern", ["powershell", "iex"]))
    if has_ps and _IRM_IWR.search(blob):
        hits.append(_hit("powershell_download", "command_pattern", ["powershell", "irm_or_iwr"]))
    if _MSHTA.search(blob) and has_http:
        hits.append(_hit("mshta_http", "command_pattern", ["mshta", "http"]))
    if _MSHTA.search(blob) and _MSHTA_SCRIPT.search(blob):
        hits.append(_hit("mshta_script", "command_pattern", ["mshta", "script_protocol"]))
    if _CMD_C.search(blob) and has_http:
        hits.append(_hit("cmd_http", "command_pattern", ["cmd_/c", "http"]))
    if has_ps and _BASE64.search(blob):
        hits.append(_hit("base64_powershell", "command_pattern", ["base64", "powershell"]))
    if _DOWNLOAD_CRADLE.search(blob) and (has_ps or _MSHTA.search(blob) or _CMD_C.search(blob)):
        if not any(item.rule_id == "powershell_download" for item in hits):
            hits.append(_hit("download_cradle", "payload_feature", ["download_cradle"]))
    return hits


def match_lure_indicators(text: str) -> list[IndicatorHit]:
    """Match fake-verification wording that steers the user toward paste-and-run."""
    blob = normalize(text)
    if not blob:
        return []
    hits: list[IndicatorHit] = []
    win_r = bool(_WIN_R.search(blob))
    win_x = bool(_WIN_X.search(blob))
    ctrl_v = bool(_CTRL_V.search(blob))
    paste_word = bool(_PASTE.search(blob))
    paste_run = bool(_PASTE_RUN.search(blob))
    paste_instruction = bool(_PASTE_INSTRUCTION.search(blob))
    paste_host = bool(_PASTE_HOST.search(blob))
    verify = bool(_VERIFY_LURE.search(blob))
    ai_impersonation = bool(_AI_IMPERSONATION.search(blob))
    paste_signal = ctrl_v or paste_run or paste_word
    directed_paste = ctrl_v or paste_run or paste_instruction or (paste_word and paste_host)

    if win_r and paste_signal:
        hits.append(_hit("lure_win_r_paste", "page_wording", ["win+r", "paste"]))
    elif verify and (win_r or directed_paste):
        hits.append(_hit("lure_verify_paste", "page_wording", ["verification", "paste_or_run"]))
    elif ai_impersonation and directed_paste:
        hits.append(_hit("lure_ai_impersonation", "page_wording", ["ai_impersonation", "paste_or_run"]))
    elif win_x and paste_signal and (verify or paste_host or ai_impersonation):
        hits.append(_hit("lure_win_x_paste", "page_wording", ["win+x", "paste"]))
    return hits


def match_process_indicators(
    *,
    parent_name: str,
    process_name: str,
    command_line: str,
) -> list[IndicatorHit]:
    """Match explorer-spawned script hosts with hidden or download-style flags."""
    parent = (parent_name or "").lower()
    name = (process_name or "").lower()
    cmdline = normalize(command_line)
    hits: list[IndicatorHit] = []

    child_ok = name in {"powershell.exe", "pwsh.exe", "mshta.exe", "powershell", "pwsh", "mshta"}
    parent_ok = parent in {"explorer.exe", "explorer"}
    if not (child_ok and parent_ok):
        return hits

    command_hits = match_command_indicators(cmdline)
    hidden = bool(_HIDDEN.search(cmdline))
    mshta_http = name.startswith("mshta") and bool(_HTTP.search(cmdline))
    if not (hidden or command_hits or mshta_http):
        return hits

    hits.append(
        _hit(
            "explorer_script_host",
            "process_behavior",
            ["explorer", name.replace(".exe", "")],
            "yes" if (hidden or command_hits or mshta_http) else "suspicious",
        )
    )
    if hidden:
        hits.append(_hit("hidden_window", "process_behavior", ["hidden_window"]))
    hits.extend(command_hits)
    if mshta_http and not any(item.rule_id == "mshta_http" for item in hits):
        hits.append(_hit("mshta_http", "command_pattern", ["mshta", "http"]))
    return hits


def extract_feature_tokens(text: str) -> list[str]:
    """Collect distinctive defensive features for knowledge-base learning."""
    blob = normalize(text)
    tokens: list[str] = []
    checks = (
        ("powershell", _POWERSHELL),
        ("encodedcommand", _ENCODED_FLAG),
        ("iex", _IEX),
        ("irm_or_iwr", _IRM_IWR),
        ("download_cradle", _DOWNLOAD_CRADLE),
        ("mshta", _MSHTA),
        ("http", _HTTP),
        ("script_protocol", _MSHTA_SCRIPT),
        ("cmd_/c", _CMD_C),
        ("base64", _BASE64),
        ("hidden_window", _HIDDEN),
        ("win+r", _WIN_R),
        ("win+x", _WIN_X),
        ("ctrl+v", _CTRL_V),
        ("paste", _PASTE),
        ("paste_or_run", _PASTE_RUN),
        ("paste_instruction", _PASTE_INSTRUCTION),
        ("verification", _VERIFY_LURE),
        ("ai_impersonation", _AI_IMPERSONATION),
        ("script_host", _SCRIPT_HOST),
    )
    for label, pattern in checks:
        if pattern.search(blob) and label not in tokens:
            tokens.append(label)
    return tokens


def extract_lure_phrases(text: str) -> list[str]:
    """Pull short verification or paste-and-run phrases for later review."""
    blob = normalize(text)
    phrases: list[str] = []
    for pattern in (_VERIFY_LURE, _AI_IMPERSONATION):
        for match in pattern.finditer(blob):
            phrase = match.group(0).strip()
            if phrase and phrase.casefold() not in {item.casefold() for item in phrases}:
                phrases.append(phrase[:80])
    if _WIN_R.search(blob) and "win+r" not in {item.casefold() for item in phrases}:
        phrases.append("Win+R")
    if _WIN_X.search(blob) and "win+x" not in {item.casefold() for item in phrases}:
        phrases.append("Win+X")
    if _CTRL_V.search(blob) and "ctrl+v" not in {item.casefold() for item in phrases}:
        phrases.append("Ctrl+V")
    return phrases[:8]
