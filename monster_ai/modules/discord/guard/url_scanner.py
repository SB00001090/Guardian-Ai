"""URL normalization and blacklist scanning."""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse

from monster_ai.modules.discord.guard.threat import ThreatResult

_SUSPICIOUS_TLDS = {".xyz", ".top", ".click", ".gq", ".tk", ".ml", ".cf", ".ga", ".buzz", ".icu"}
_DISCORD_LOOKALIKE = re.compile(r"disc[o0]rd|dlscord|discord[\s.-]?app|discord[\s.-]?gift", re.I)
_HOMOGLYPH_O = re.compile(r"[\u043e\u03bf]")  # Cyrillic/Greek o
_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)


class UrlScanner:
    def __init__(self, blacklist_path: Path | None = None) -> None:
        self._static_domains: set[str] = set()
        self._intel_domains: set[str] = set()
        if blacklist_path and blacklist_path.exists():
            for line in blacklist_path.read_text(encoding="utf-8").splitlines():
                line = line.strip().lower()
                if line and not line.startswith("#"):
                    self._static_domains.add(line)

    def add_domain(self, domain: str) -> None:
        cleaned = domain.lower().strip().rstrip(".")
        if cleaned:
            self._static_domains.add(cleaned)

    def set_intel_domains(self, domains: set[str]) -> None:
        cleaned: set[str] = set()
        for domain in domains:
            host = domain.lower().strip().rstrip(".")
            if host:
                cleaned.add(host)
        self._intel_domains = cleaned

    @property
    def intel_domains(self) -> set[str]:
        return set(self._intel_domains)

    def extract_urls(self, text: str) -> list[str]:
        return _URL_RE.findall(text or "")

    def normalize_host(self, url: str) -> str:
        return self._normalize_host(url)

    def _normalize_host(self, url: str) -> str:
        try:
            parsed = urlparse(url if "://" in url else f"http://{url}")
            return (parsed.hostname or "").lower().rstrip(".")
        except Exception:  # noqa: BLE001
            return ""

    def _listed(self, host: str) -> str:
        """Return the matched domain, or an empty string."""
        host = host.lower().rstrip(".")
        candidates = [host]
        parts = host.split(".")
        for index in range(1, len(parts) - 1):
            candidates.append(".".join(parts[index:]))
        for candidate in candidates:
            if candidate in self._static_domains or candidate in self._intel_domains:
                return candidate
        return ""

    def match(self, urls: list[str]) -> ThreatResult:
        result = ThreatResult()
        for url in urls:
            host = self._normalize_host(url)
            if not host:
                continue

            listed = self._listed(host)
            if listed:
                source = "threat_intel" if listed in self._intel_domains and listed not in self._static_domains else "blacklist"
                result.merge(
                    ThreatResult(
                        score=80,
                        reasons=[f"{source}:{host}"],
                        scam_type="phishing",
                        recommended_action="delete",
                    )
                )
                continue

            if _DISCORD_LOOKALIKE.search(host) and "discord.com" not in host and "discord.gg" not in host:
                result.merge(
                    ThreatResult(
                        score=55,
                        reasons=[f"lookalike_domain:{host}"],
                        scam_type="nitro",
                    )
                )

            if _HOMOGLYPH_O.search(host):
                result.merge(
                    ThreatResult(score=60, reasons=[f"homoglyph_domain:{host}"], scam_type="phishing")
                )

            tld = "." + host.rsplit(".", 1)[-1] if "." in host else ""
            if tld in _SUSPICIOUS_TLDS and _DISCORD_LOOKALIKE.search(url):
                result.merge(
                    ThreatResult(score=40, reasons=[f"suspicious_tld:{tld}"], scam_type="phishing")
                )

        return result

    async def scan(self, urls: list[str]) -> ThreatResult:
        return self.match(urls)
