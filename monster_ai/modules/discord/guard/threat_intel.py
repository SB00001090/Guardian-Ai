"""Local cache of public phishing feeds.

Feeds are fetched with HTTPS GET only. Message text, guild data, and tokens
are never sent. A failed refresh keeps the last good cache.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable
from urllib.parse import urlparse

import httpx

from monster_ai.modules.discord.guard.redact import redact_secrets
from monster_ai.modules.discord.guard.url_scanner import UrlScanner

logger = logging.getLogger(__name__)

DEFAULT_THREAT_FEEDS: tuple[str, ...] = (
    "https://openphish.com/feed.txt",
    "https://raw.githubusercontent.com/mitchellkrogza/Phishing.Database/master/phishing-domains-ACTIVE.txt",
)

_HOST_RE = re.compile(
    r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"
)
_IPV4_RE = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")
_SKIP_HOSTS = {"localhost", "0.0.0.0", "127.0.0.1", "broadcasthost"}

FetchFunc = Callable[[str, float], Awaitable[str]]

_MAX_BODY_BYTES = 8_000_000
_USER_AGENT = "MonsterGuard/2.1 (local threat-intel cache; no message upload)"


@dataclass
class FeedCacheEntry:
    fetched_at: float
    domains: list[str]


@dataclass
class RefreshResult:
    updated: bool
    domain_count: int
    errors: list[str] = field(default_factory=list)
    used_cache: bool = False


def feed_url_allowed(url: str) -> bool:
    """Public HTTPS feeds only. Reject credentials and non-HTTPS URLs."""
    try:
        parsed = urlparse(url.strip())
    except Exception:  # noqa: BLE001
        return False
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    if parsed.username or parsed.password:
        return False
    query = (parsed.query or "").lower()
    if any(key in query for key in ("token=", "apikey=", "api_key=", "secret=", "password=")):
        return False
    return True


def _host_from_token(token: str) -> str:
    token = token.strip().strip(".").lower()
    if token.startswith("*."):
        token = token[2:]
    if "://" in token or token.startswith("//"):
        try:
            parsed = urlparse(token if "://" in token else f"http:{token}")
            token = (parsed.hostname or "").lower()
        except Exception:  # noqa: BLE001
            return ""
    token = token.split("/")[0].split("?")[0].split("#")[0]
    if "@" in token:
        token = token.rsplit("@", 1)[-1]
    if ":" in token and token.count(":") == 1 and not token.startswith("["):
        token = token.split(":", 1)[0]
    return token.strip(".")


def _valid_host(host: str) -> bool:
    if not host or host in _SKIP_HOSTS:
        return False
    if _IPV4_RE.match(host):
        octets = [int(part) for part in host.split(".")]
        return all(0 <= part <= 255 for part in octets) and host not in _SKIP_HOSTS
    return _HOST_RE.match(host) is not None


def parse_feed_payload(text: str, *, max_domains: int) -> set[str]:
    """Parse a plaintext, hostfile, CSV, or JSON-array feed.

    HTML, JSON objects, and empty bodies return an empty set so the caller
    can keep the previous cache.
    """
    if max_domains < 1:
        return set()
    sample = text.lstrip("\ufeff \t\r\n")
    if not sample:
        return set()
    head = sample[:500].lstrip().lower()
    if head.startswith("<"):
        return set()
    if head.startswith("{"):
        return set()
    if head.startswith("["):
        return _parse_json_array(sample, max_domains=max_domains)

    found: list[str] = []
    seen: set[str] = set()
    for raw_line in sample.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("!") or line.startswith("//"):
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[0] in {"0.0.0.0", "127.0.0.1"}:
            token = parts[1]
        else:
            token = parts[0]
        if "," in token and "://" not in token:
            token = token.split(",", 1)[0]
        elif "," in token and token.lower().startswith("http"):
            token = token.split(",", 1)[0]
        host = _host_from_token(token)
        if not _valid_host(host) or host in seen:
            continue
        seen.add(host)
        found.append(host)
        if len(found) >= max_domains:
            break
    return set(found)


def _parse_json_array(text: str, *, max_domains: int) -> set[str]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return set()
    if not isinstance(data, list):
        return set()
    found: set[str] = set()
    for item in data:
        if not isinstance(item, str):
            continue
        host = _host_from_token(item.strip())
        if _valid_host(host):
            found.add(host)
        if len(found) >= max_domains:
            break
    return found


class ThreatIntelStore:
    """On-disk domain cache. Writes stay under the guard data directory."""

    def __init__(self, cache_path: Path, *, max_domains: int = 50_000) -> None:
        self.cache_path = cache_path
        self.max_domains = max(1, max_domains)
        self._by_feed: dict[str, FeedCacheEntry] = {}
        self.domains: set[str] = set()
        self.last_good_at: float | None = None
        self.load()

    def load(self) -> None:
        if not self.cache_path.is_file():
            return
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("threat intel cache unreadable, starting empty: %s", redact_secrets(str(exc)))
            return
        feeds = data.get("feeds")
        if not isinstance(feeds, dict):
            return
        loaded: dict[str, FeedCacheEntry] = {}
        for url, entry in feeds.items():
            if not isinstance(url, str) or not isinstance(entry, dict):
                continue
            domains = entry.get("domains")
            if not isinstance(domains, list):
                continue
            clean = [d.lower() for d in domains if isinstance(d, str) and _valid_host(d.lower())]
            loaded[url] = FeedCacheEntry(
                fetched_at=float(entry.get("fetched_at") or 0),
                domains=clean[: self.max_domains],
            )
        self._by_feed = loaded
        self._rebuild()
        updated = data.get("updated_at")
        self.last_good_at = float(updated) if isinstance(updated, (int, float)) else None

    def save(self) -> None:
        payload = {
            "version": 1,
            "updated_at": self.last_good_at,
            "domain_count": len(self.domains),
            "feeds": {
                url: {"fetched_at": entry.fetched_at, "domains": entry.domains}
                for url, entry in self._by_feed.items()
            },
        }
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.cache_path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.cache_path)

    def _rebuild(self) -> None:
        ordered: list[str] = []
        seen: set[str] = set()
        entries = sorted(self._by_feed.items(), key=lambda item: item[1].fetched_at, reverse=True)
        for _url, entry in entries:
            for domain in entry.domains:
                if domain in seen:
                    continue
                seen.add(domain)
                ordered.append(domain)
                if len(ordered) >= self.max_domains:
                    break
            if len(ordered) >= self.max_domains:
                break
        self.domains = set(ordered)

    async def refresh(
        self,
        feeds: list[str],
        *,
        timeout: float,
        fetch: FetchFunc | None = None,
        max_concurrent: int = 2,
    ) -> RefreshResult:
        """Refresh feeds. Failed or bad payloads leave that feed's cache in place."""
        fetcher = fetch or default_fetch
        errors: list[str] = []
        allowed = [url.strip() for url in feeds if url and url.strip()]
        if not allowed:
            return RefreshResult(False, len(self.domains), ["no feeds configured"], used_cache=bool(self.domains))

        semaphore = asyncio.Semaphore(max(1, max_concurrent))
        written: list[str] = []

        async def _one(url: str) -> None:
            label = urlparse(url).hostname or "feed"
            if not feed_url_allowed(url):
                errors.append(f"{label}: rejected non-https feed")
                return
            try:
                async with semaphore:
                    body = await fetcher(url, timeout)
            except Exception as exc:  # noqa: BLE001
                errors.append(redact_secrets(f"{label}: {exc}"))
                return
            parsed = parse_feed_payload(body, max_domains=self.max_domains)
            if not parsed:
                errors.append(f"{label}: bad or empty payload")
                return
            self._by_feed[url] = FeedCacheEntry(fetched_at=time.time(), domains=sorted(parsed))
            written.append(url)

        await asyncio.gather(*(_one(url) for url in allowed))
        if not written:
            return RefreshResult(False, len(self.domains), errors, used_cache=bool(self.domains))
        self._rebuild()
        self.last_good_at = time.time()
        try:
            self.save()
        except OSError as exc:
            errors.append(redact_secrets(f"cache write failed: {exc}"))
        return RefreshResult(True, len(self.domains), errors, used_cache=False)


async def default_fetch(url: str, timeout: float) -> str:
    """HTTPS GET with a size cap. No request body and no credentials."""
    if not feed_url_allowed(url):
        raise ValueError("feed URL is not allowed")
    timeout_cfg = httpx.Timeout(timeout)
    async with httpx.AsyncClient(timeout=timeout_cfg, follow_redirects=True) as client:
        async with client.stream(
            "GET",
            url,
            headers={"User-Agent": _USER_AGENT, "Accept": "text/plain"},
        ) as response:
            response.raise_for_status()
            if response.url.scheme != "https":
                raise ValueError("feed redirected off https")
            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > _MAX_BODY_BYTES:
                    break
                chunks.append(chunk)
    return b"".join(chunks).decode("utf-8", errors="replace")


class ThreatIntelRefresher:
    """Periodic refresh. Failures are logged and never raised to the gateway."""

    def __init__(
        self,
        store: ThreatIntelStore,
        *,
        feeds: list[str],
        interval_seconds: int,
        timeout_seconds: float,
        scanner: UrlScanner | None = None,
        fetch: FetchFunc | None = None,
    ) -> None:
        self.store = store
        self.feeds = list(feeds)
        self.interval_seconds = max(60, int(interval_seconds))
        self.timeout_seconds = timeout_seconds
        self.scanner = scanner
        self.fetch = fetch
        self.last_error: str | None = None
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._apply_scanner()

    def _apply_scanner(self) -> None:
        if self.scanner is not None:
            self.scanner.set_intel_domains(self.store.domains)

    def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self._stop.set()
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def refresh_once(self) -> RefreshResult:
        try:
            result = await self.store.refresh(
                self.feeds,
                timeout=self.timeout_seconds,
                fetch=self.fetch,
            )
        except Exception as exc:  # noqa: BLE001
            self.last_error = redact_secrets(str(exc))
            logger.warning("threat intel refresh failed: %s", self.last_error)
            result = RefreshResult(False, len(self.store.domains), [self.last_error], used_cache=True)
        else:
            if result.errors:
                self.last_error = "; ".join(result.errors)[:300]
                logger.warning("threat intel refresh kept cache: %s", self.last_error)
            else:
                self.last_error = None
                logger.info("threat intel cache has %s domains", result.domain_count)
        try:
            self._apply_scanner()
        except Exception as exc:  # noqa: BLE001
            self.last_error = redact_secrets(str(exc))
            logger.warning("threat intel scanner update failed: %s", self.last_error)
        return result

    async def _loop(self) -> None:
        try:
            await self.refresh_once()
            while not self._stop.is_set():
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=self.interval_seconds)
                except asyncio.TimeoutError:
                    await self.refresh_once()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("threat intel loop error: %s", redact_secrets(str(exc)))

    def status(self) -> dict[str, object]:
        return {
            "domains": len(self.store.domains),
            "last_good_at": self.store.last_good_at,
            "last_error": self.last_error,
            "feeds": len(self.feeds),
        }
