"""
A-Pay Adaptive Threat & Bot Shield (Python SDK).

Provides multi-layer protection against:
1. Known & newly emerging AI crawlers (GPTBot, Claude-User, Perplexity-User, DuckAssistBot, Meta, Amazonbot)
2. CLI / Python / Headless scrapers (python-requests, httpx, aiohttp, curl, scrapy, playwright, selenium)
3. Spoofed browser headers (Mozilla/5.0 scripts missing Accept-Language or Sec-Fetch-* browser context)
4. Hacker & exploit attempts (SQLi, XSS, path traversal, .env/.git recon, attack scanners, auth tampering)
5. Repeat-offender auto-quarantine & unauthenticated burst throttling with bounded O(1) memory.
"""

from __future__ import annotations

import hashlib
import re
import time
import uuid
from collections import OrderedDict, deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote_plus

AI_CRAWLER_USER_AGENTS: tuple[str, ...] = (
    "gptbot",
    "chatgpt-user",
    "oai-searchbot",
    "claudebot",
    "claude-web",
    "claude-user",
    "anthropic-ai",
    "perplexitybot",
    "perplexity-user",
    "bytespider",
    "ccbot",
    "google-extended",
    "googleother",
    "gemini-deep-research",
    "cohere-ai",
    "mistralai-user",
    "diffbot",
    "facebookbot",
    "omgilibot",
    "omgili",
    "imagesiftbot",
    "applebot-extended",
    "amazonbot",
    "meta-externalagent",
    "meta-externalfetcher",
    "duckassistbot",
    "timpibot",
    "youbot",
    "petalbot",
    "ai2bot",
    "friendlycrawler",
    "kangaroobot",
    "webzio-extended",
    "pangubot",
    "semrushbot-ocob",
    "grokbot",
    "deepseekbot",
)

CLI_SCRAPER_USER_AGENTS: tuple[str, ...] = (
    "python-requests",
    "python-urllib",
    "python-httpx",
    "aiohttp",
    "pycurl",
    "scrapy",
    "mechanize",
    "beautifulsoup",
    "curl/",
    "wget/",
    "httpie",
    "node-fetch",
    "undici",
    "axios/",
    "got/",
    "superagent",
    "go-http-client",
    "reqwest/",
    "java/",
    "apache-httpclient",
    "okhttp",
    "guzzlehttp",
    "libwww-perl",
    "lwp-trivial",
    "powershell",
    "invoke-webrequest",
    "headlesschrome",
    "playwright",
    "puppeteer",
    "selenium",
    "phantomjs",
    "webdriver",
    "curl_cffi",
    "cloudscraper",
)

ATTACK_SCANNER_USER_AGENTS: tuple[str, ...] = (
    "sqlmap",
    "nikto",
    "nuclei",
    "nmap",
    "masscan",
    "zgrab",
    "gobuster",
    "dirbuster",
    "feroxbuster",
    "ffuf",
    "wfuzz",
    "burpsuite",
    "acunetix",
    "nessus",
    "openvas",
    "wpscan",
    "hydra",
    "metasploit",
    "havij",
    "commix",
    "xsstrike",
    "dalfox",
    "jaeles",
)

SEO_WHITELIST_USER_AGENTS: tuple[str, ...] = (
    "googlebot",
    "bingbot",
    "slurp",
    "duckduckbot",
    "yandexbot",
    "baiduspider",
)

RECON_PATH_SEGMENTS: tuple[str, ...] = (
    "/.env",
    "/.git",
    "/.svn",
    "/.hg",
    "/.ds_store",
    "/wp-config",
    "/phpinfo",
    "/phpmyadmin",
    "/adminer",
    "/etc/passwd",
    "/etc/shadow",
    "/proc/self",
    "/server-status",
    "/actuator/env",
    "/.aws/credentials",
    "/id_rsa",
    "/backup.sql",
    "/dump.sql",
    "/cgi-bin/",
    "/boaform",
    "/hnap1",
)

_TRAVERSAL_RE = re.compile(
    r"(\.\./|\.\.\\|%2e%2e|%252e%252e|php://filter|php://input|file://|expect://|/etc/passwd|/etc/shadow)",
    re.IGNORECASE,
)
_SQLI_RE = re.compile(
    r"(union\s+(all\s+)?select|information_schema|waitfor\s+delay|pg_sleep|benchmark\s*\(|sleep\s*\(\s*\d|'\s+or\s+['\"]?1['\"]?\s*=\s*['\"]?1)",
    re.IGNORECASE,
)
_XSS_RCE_RE = re.compile(
    r"(<script\b|javascript:|onerror\s*=|onload\s*=|<svg/onload|\$\{jndi:|\$\{env:|\{\{7\*7\}\}|cmd\.exe|/bin/sh|/bin/bash|;\s*cat\s+|\|\s*nc\s+)",
    re.IGNORECASE,
)


@dataclass
class ThreatEvent:
    """Structured telemetry event emitted whenever A-Pay captures a bot, scraper, or hacker attempt."""

    incident_id: str
    category: str
    action: str
    severity: str
    score: int
    signals: list[str]
    client_ip_hash: str
    method: str
    path: str
    user_agent: str
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        """Serialize threat event into a JSON-safe dictionary."""
        return {
            "captured": True,
            "event": "APAY_THREAT_CAPTURED",
            "incident_id": self.incident_id,
            "category": self.category,
            "action": self.action,
            "severity": self.severity,
            "score": self.score,
            "signals": self.signals,
            "client_ip_hash": self.client_ip_hash,
            "method": self.method,
            "path": self.path,
            "user_agent": self.user_agent,
            "timestamp": self.timestamp,
        }


@dataclass
class ThreatAssessment:
    """Outcome returned by ThreatShield.inspect_request()."""

    action: str  # "allow" | "challenge_402" | "blocked_403" | "throttled_429"
    category: str
    severity: str
    score: int
    signals: list[str]
    is_automated: bool
    is_threat: bool
    event: ThreatEvent | None = None

    @property
    def status_code(self) -> int:
        """HTTP status code associated with this assessment."""
        if self.action == "blocked_403":
            return 403
        if self.action == "throttled_429":
            return 429
        if self.action == "challenge_402":
            return 402
        return 200

    def to_headers(self) -> dict[str, str]:
        """Return A-Pay telemetry headers describing the capture decision."""
        headers: dict[str, str] = {
            "X-APay-Threat-Category": self.category,
            "X-APay-Threat-Score": str(self.score),
        }
        if self.event is not None:
            headers["X-APay-Threat-Captured"] = "true"
            headers["X-APay-Incident-Id"] = self.event.incident_id
            headers["X-APay-Threat-Action"] = self.action
        return headers


class ThreatShield:
    """Bounded in-memory threat, anti-spoof, and auto-quarantine engine."""

    def __init__(
        self,
        *,
        max_entries: int = 50_000,
        quarantine_threshold: int = 3,
        quarantine_seconds: float = 900.0,
        max_unauth_rpm: int = 120,
        anti_spoof: bool = True,
        enable_rate_limit_for_local: bool = False,
        on_threat_captured: Callable[[ThreatEvent], Any] | None = None,
    ) -> None:
        self.max_entries = max(100, max_entries)
        self.quarantine_threshold = max(1, quarantine_threshold)
        self.quarantine_seconds = max(10.0, quarantine_seconds)
        self.max_unauth_rpm = max(10, max_unauth_rpm)
        self.anti_spoof = anti_spoof
        self.enable_rate_limit_for_local = enable_rate_limit_for_local
        self.on_threat_captured = on_threat_captured

        # Bounded OrderedDict caches: ip_key -> value
        self._quarantine: OrderedDict[str, float] = OrderedDict()
        self._strikes: OrderedDict[str, tuple[int, float]] = OrderedDict()
        self._rate_windows: OrderedDict[str, tuple[int, float]] = OrderedDict()
        self._events: deque[ThreatEvent] = deque(maxlen=200)

    @staticmethod
    def hash_ip(client_ip: str) -> str:
        """Return a short privacy-preserving SHA-256 prefix for an IP address."""
        return hashlib.sha256((client_ip or "unknown").encode("utf-8")).hexdigest()[:12]

    @staticmethod
    def _evict_bounded(cache: OrderedDict[str, Any], max_size: int) -> None:
        while len(cache) >= max_size:
            cache.popitem(last=False)

    def _is_quarantined(self, ip_key: str, now: float) -> bool:
        expiry = self._quarantine.get(ip_key)
        if expiry is None:
            return False
        if expiry <= now:
            self._quarantine.pop(ip_key, None)
            return False
        self._quarantine.move_to_end(ip_key)
        return True

    def record_strike(self, client_ip: str, reason: str = "security_violation") -> int:
        """Increment strike count for an IP and auto-quarantine once threshold is reached."""
        now = time.time()
        ip_key = self.hash_ip(client_ip)
        current_count, window_start = self._strikes.get(ip_key, (0, now))
        if now - window_start > self.quarantine_seconds:
            current_count = 0
            window_start = now
        new_count = current_count + 1
        self._evict_bounded(self._strikes, self.max_entries)
        self._strikes[ip_key] = (new_count, window_start)
        self._strikes.move_to_end(ip_key)

        if new_count >= self.quarantine_threshold:
            self._evict_bounded(self._quarantine, self.max_entries)
            self._quarantine[ip_key] = now + self.quarantine_seconds
            self._quarantine.move_to_end(ip_key)
        return new_count

    def _check_rate_burst(self, client_ip: str, now: float) -> bool:
        if not self.enable_rate_limit_for_local and client_ip in (
            "127.0.0.1",
            "::1",
            "localhost",
            "testclient",
            "unknown",
            "",
        ):
            return False

        ip_key = self.hash_ip(client_ip)
        count, window_start = self._rate_windows.get(ip_key, (0, now))
        if now - window_start >= 60.0:
            count = 0
            window_start = now
        count += 1
        self._evict_bounded(self._rate_windows, self.max_entries)
        self._rate_windows[ip_key] = (count, window_start)
        self._rate_windows.move_to_end(ip_key)
        return count > self.max_unauth_rpm

    def _emit_event(
        self,
        *,
        category: str,
        action: str,
        severity: str,
        score: int,
        signals: list[str],
        client_ip: str,
        method: str,
        path: str,
        user_agent: str,
        now: float,
    ) -> ThreatEvent:
        event = ThreatEvent(
            incident_id=f"thr_{uuid.uuid4().hex[:12]}",
            category=category,
            action=action,
            severity=severity,
            score=score,
            signals=signals,
            client_ip_hash=self.hash_ip(client_ip),
            method=method.upper(),
            path=path[:200],
            user_agent=user_agent[:160],
            timestamp=now,
        )
        self._events.append(event)
        if self.on_threat_captured is not None:
            try:
                self.on_threat_captured(event)
            except Exception:
                pass
        return event

    def recent_events(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return recent captured threat events in reverse chronological order."""
        items = list(self._events)[-max(1, min(limit, 200)) :]
        items.reverse()
        return [item.to_dict() for item in items]

    def inspect_request(
        self,
        *,
        method: str,
        path: str,
        query: str = "",
        headers: Mapping[str, str] | None = None,
        client_ip: str = "unknown",
    ) -> ThreatAssessment:
        """Analyze an incoming HTTP request for AI bots, scrapers, spoofing, and hacker attempts."""
        now = time.time()
        norm_headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        ua = norm_headers.get("user-agent", "")
        ua_lower = ua.lower()
        auth_header = norm_headers.get("authorization", "")
        referer = norm_headers.get("referer", "")
        xff = norm_headers.get("x-forwarded-for", "")
        path_lower = (path or "/").lower()
        combined_surface = f"{path_lower}?{query.lower()}" if query else path_lower

        # 0. Quarantined repeat attacker check
        ip_key = self.hash_ip(client_ip)
        if self._is_quarantined(ip_key, now):
            event = self._emit_event(
                category="quarantined_ip",
                action="blocked_403",
                severity="critical",
                score=100,
                signals=["active_quarantine"],
                client_ip=client_ip,
                method=method,
                path=path,
                user_agent=ua,
                now=now,
            )
            return ThreatAssessment(
                action="blocked_403",
                category="quarantined_ip",
                severity="critical",
                score=100,
                signals=["active_quarantine"],
                is_automated=True,
                is_threat=True,
                event=event,
            )

        # 1. Header / Auth tampering (oversized headers, null/CRLF injection, proxy spoofing)
        tamper_signals: list[str] = []
        if len(auth_header) > 4096:
            tamper_signals.append("oversized_authorization")
        if any("\x00" in v or "\r" in v or "\n" in v for v in (auth_header, ua, referer)):
            tamper_signals.append("header_crlf_or_null")
        if xff:
            hops = [h.strip() for h in xff.split(",") if h.strip()]
            if len(hops) > 10 or any("169.254.169.254" in h for h in hops):
                tamper_signals.append("spoofed_proxy_chain")
        if tamper_signals:
            self.record_strike(client_ip, "auth_tamper")
            event = self._emit_event(
                category="auth_tamper",
                action="blocked_403",
                severity="high",
                score=90,
                signals=tamper_signals,
                client_ip=client_ip,
                method=method,
                path=path,
                user_agent=ua,
                now=now,
            )
            return ThreatAssessment(
                action="blocked_403",
                category="auth_tamper",
                severity="high",
                score=90,
                signals=tamper_signals,
                is_automated=True,
                is_threat=True,
                event=event,
            )

        # 2. Attack scanner User-Agents
        matched_scanners = [s for s in ATTACK_SCANNER_USER_AGENTS if s in ua_lower]
        if matched_scanners:
            signals = [f"scanner:{matched_scanners[0]}"]
            self.record_strike(client_ip, "attack_scanner")
            event = self._emit_event(
                category="attack_scanner",
                action="blocked_403",
                severity="critical",
                score=98,
                signals=signals,
                client_ip=client_ip,
                method=method,
                path=path,
                user_agent=ua,
                now=now,
            )
            return ThreatAssessment(
                action="blocked_403",
                category="attack_scanner",
                severity="critical",
                score=98,
                signals=signals,
                is_automated=True,
                is_threat=True,
                event=event,
            )

        # 3. Recon paths & exploit payloads (SQLi, XSS, LFI, RCE, Log4Shell)
        exploit_signals: list[str] = []
        is_well_known = path_lower.startswith("/.apay/") or path_lower.startswith("/.well-known/")
        if not is_well_known:
            for seg in RECON_PATH_SEGMENTS:
                if seg in path_lower:
                    exploit_signals.append(f"recon:{seg}")
                    break

        inspection_blob = (
            f"{combined_surface} {unquote_plus(unquote_plus(combined_surface))} "
            f"{ua_lower} {unquote_plus(ua_lower)} {referer.lower()}"
        )
        if _TRAVERSAL_RE.search(inspection_blob):
            exploit_signals.append("path_traversal_or_lfi")
        if _SQLI_RE.search(inspection_blob):
            exploit_signals.append("sql_injection")
        if _XSS_RCE_RE.search(inspection_blob):
            exploit_signals.append("xss_or_rce_probe")

        if exploit_signals:
            category = (
                "recon_probe" if all(s.startswith("recon:") for s in exploit_signals) else "exploit_payload"
            )
            self.record_strike(client_ip, category)
            event = self._emit_event(
                category=category,
                action="blocked_403",
                severity="critical",
                score=95,
                signals=exploit_signals,
                client_ip=client_ip,
                method=method,
                path=path,
                user_agent=ua,
                now=now,
            )
            return ThreatAssessment(
                action="blocked_403",
                category=category,
                severity="critical",
                score=95,
                signals=exploit_signals,
                is_automated=True,
                is_threat=True,
                event=event,
            )

        # 4. Unauthenticated burst throttling (exempt valid paid auth schemes)
        is_paid_auth = auth_header.startswith(("APay eip712:", "APay session:", "APay channel:", "APay sig:"))
        if not is_paid_auth and self._check_rate_burst(client_ip, now):
            event = self._emit_event(
                category="rate_burst",
                action="throttled_429",
                severity="high",
                score=85,
                signals=["unauthenticated_rate_burst"],
                client_ip=client_ip,
                method=method,
                path=path,
                user_agent=ua,
                now=now,
            )
            return ThreatAssessment(
                action="throttled_429",
                category="rate_burst",
                severity="high",
                score=85,
                signals=["unauthenticated_rate_burst"],
                is_automated=True,
                is_threat=True,
                event=event,
            )

        # 5. Known AI Crawlers (checked before general SEO bots so applebot-extended etc. are monetized)
        matched_ai = [b for b in AI_CRAWLER_USER_AGENTS if b in ua_lower]
        if matched_ai:
            signals = [f"ai_crawler:{matched_ai[0]}"]
            event = self._emit_event(
                category="ai_crawler",
                action="challenge_402",
                severity="low",
                score=60,
                signals=signals,
                client_ip=client_ip,
                method=method,
                path=path,
                user_agent=ua,
                now=now,
            )
            return ThreatAssessment(
                action="challenge_402",
                category="ai_crawler",
                severity="low",
                score=60,
                signals=signals,
                is_automated=True,
                is_threat=False,
                event=event,
            )

        # 6. SEO Search Engine Whitelist
        if any(seo in ua_lower for seo in SEO_WHITELIST_USER_AGENTS):
            return ThreatAssessment(
                action="allow",
                category="seo_crawler",
                severity="none",
                score=0,
                signals=["seo_whitelist"],
                is_automated=True,
                is_threat=False,
            )

        # 7. CLI / Python / Headless Scrapers & Missing User-Agent
        if len(ua.strip()) < 8:
            signals = ["missing_or_short_ua"]
            event = self._emit_event(
                category="cli_scraper",
                action="challenge_402",
                severity="medium",
                score=70,
                signals=signals,
                client_ip=client_ip,
                method=method,
                path=path,
                user_agent=ua,
                now=now,
            )
            return ThreatAssessment(
                action="challenge_402",
                category="cli_scraper",
                severity="medium",
                score=70,
                signals=signals,
                is_automated=True,
                is_threat=False,
                event=event,
            )

        matched_cli = [c for c in CLI_SCRAPER_USER_AGENTS if c in ua_lower]
        if matched_cli:
            signals = [f"cli_scraper:{matched_cli[0]}"]
            event = self._emit_event(
                category="cli_scraper",
                action="challenge_402",
                severity="medium",
                score=72,
                signals=signals,
                client_ip=client_ip,
                method=method,
                path=path,
                user_agent=ua,
                now=now,
            )
            return ThreatAssessment(
                action="challenge_402",
                category="cli_scraper",
                severity="medium",
                score=72,
                signals=signals,
                is_automated=True,
                is_threat=False,
                event=event,
            )

        # 8. Spoofed Mozilla/5.0 Browser Anomaly Check (catches Python/Go bots faking Chrome/Safari UA)
        if self.anti_spoof and "mozilla/5.0" in ua_lower:
            spoof_signals: list[str] = []
            accept_lang = norm_headers.get("accept-language", "").strip()
            accept_hdr = norm_headers.get("accept", "").lower()
            has_sec_fetch = any(
                k in norm_headers for k in ("sec-fetch-mode", "sec-fetch-site", "sec-fetch-dest")
            )
            claims_modern_browser = any(
                tok in ua_lower for tok in ("chrome/", "edg/", "firefox/", "crios/", "fxios/")
            )

            if not accept_lang:
                spoof_signals.append("missing_accept_language")
            elif claims_modern_browser and not has_sec_fetch and "text/html" not in accept_hdr:
                spoof_signals.append("missing_sec_fetch_context")

            if spoof_signals:
                event = self._emit_event(
                    category="spoofed_browser",
                    action="challenge_402",
                    severity="medium",
                    score=78,
                    signals=spoof_signals,
                    client_ip=client_ip,
                    method=method,
                    path=path,
                    user_agent=ua,
                    now=now,
                )
                return ThreatAssessment(
                    action="challenge_402",
                    category="spoofed_browser",
                    severity="medium",
                    score=78,
                    signals=spoof_signals,
                    is_automated=True,
                    is_threat=False,
                    event=event,
                )

        return ThreatAssessment(
            action="allow",
            category="human_browser",
            severity="none",
            score=0,
            signals=[],
            is_automated=False,
            is_threat=False,
        )
