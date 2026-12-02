"""Comprehensive tests for A-Pay Adaptive Threat & Bot Shield (Python SDK)."""

from __future__ import annotations

from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from apay.fastapi import APayPaywall
from apay.proxy import create_proxy_app
from apay.threat_shield import ThreatShield


def test_threat_shield_catches_missing_ai_bots_and_cli_scrapers():
    shield = ThreatShield()

    for ua in (
        "DuckAssistBot/1.0 (+https://duckduckgo.com)",
        "Claude-User/1.0",
        "Perplexity-User/1.0",
        "meta-externalfetcher/1.1",
        "Amazonbot/0.1",
        "python-requests/2.31.0",
        "python-httpx/0.27.0",
        "curl/8.5.0",
        "Scrapy/2.11.0",
        "Mozilla/5.0 (compatible; HeadlessChrome/124.0)",
        "",
    ):
        assessment = shield.inspect_request(
            method="GET",
            path="/articles/alpha",
            headers={"User-Agent": ua},
            client_ip="203.0.113.10",
        )
        assert assessment.action == "challenge_402", f"Expected 402 for UA={ua!r}, got {assessment.action}"
        assert assessment.is_automated is True


def test_threat_shield_catches_spoofed_mozilla_and_allows_real_browser():
    shield = ThreatShield()

    # Python script spoofing Mozilla/5.0 without Accept-Language or Sec-Fetch-*
    spoofed = shield.inspect_request(
        method="GET",
        path="/articles/alpha",
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
            "Accept": "*/*",
        },
        client_ip="203.0.113.11",
    )
    assert spoofed.action == "challenge_402"
    assert spoofed.category == "spoofed_browser"

    # Python script spoofing Chrome + Accept-Language but still missing Sec-Fetch-* on API JSON fetch
    spoofed_with_lang = shield.inspect_request(
        method="GET",
        path="/api/data",
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept": "*/*",
        },
        client_ip="203.0.113.12",
    )
    assert spoofed_with_lang.action == "challenge_402"
    assert spoofed_with_lang.category == "spoofed_browser"

    # Real desktop human browser with Accept-Language + Sec-Fetch-* + text/html
    human = shield.inspect_request(
        method="GET",
        path="/articles/alpha",
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept": "text/html,application/xhtml+xml",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
        },
        client_ip="203.0.113.13",
    )
    assert human.action == "allow"
    assert human.is_automated is False


def test_threat_shield_captures_hackers_and_auto_quarantines():
    captured_events = []
    shield = ThreatShield(
        quarantine_threshold=3,
        quarantine_seconds=300,
        on_threat_captured=lambda ev: captured_events.append(ev),
    )

    # 1. Sensitive recon path
    r1 = shield.inspect_request(
        method="GET",
        path="/.env",
        headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en-US"},
        client_ip="198.51.100.77",
    )
    assert r1.action == "blocked_403"
    assert r1.category == "recon_probe"

    # 2. SQL injection probe
    r2 = shield.inspect_request(
        method="GET",
        path="/search",
        query="q=1' UNION SELECT username,password FROM users--",
        headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en-US"},
        client_ip="198.51.100.77",
    )
    assert r2.action == "blocked_403"
    assert r2.category == "exploit_payload"

    # 3. Scanner tool (3rd strike triggers automatic quarantine!)
    r3 = shield.inspect_request(
        method="GET",
        path="/",
        headers={"User-Agent": "sqlmap/1.8"},
        client_ip="198.51.100.77",
    )
    assert r3.action == "blocked_403"
    assert r3.category == "attack_scanner"

    # 4. Subsequent normal browser request from same attacker IP is auto-quarantined!
    r4 = shield.inspect_request(
        method="GET",
        path="/home",
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Chrome/131.0.0.0",
            "Accept-Language": "en-US",
            "Accept": "text/html",
            "Sec-Fetch-Mode": "navigate",
        },
        client_ip="198.51.100.77",
    )
    assert r4.action == "blocked_403"
    assert r4.category == "quarantined_ip"
    assert len(captured_events) == 4
    assert len(shield.recent_events(limit=10)) == 4


def test_proxy_and_fastapi_integrate_threat_shield():
    receiver = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"
    proxy_app = create_proxy_app(
        target_url="http://127.0.0.1:9",
        receiver_wallet=receiver,
        price_usdc=0.001,
        ai_bots_only=True,
    )
    proxy_client = TestClient(proxy_app)

    # Exploit attempt blocked with 403 before forwarding
    exploit_resp = proxy_client.get("/wp-config.php")
    assert exploit_resp.status_code == 403
    assert exploit_resp.headers.get("X-APay-Threat-Captured") == "true"
    assert exploit_resp.json()["event"] == "APAY_THREAT_CAPTURED"

    # Python scraper gets 402 Payment Required even in ai_bots_only mode
    py_resp = proxy_client.get("/articles", headers={"User-Agent": "python-requests/2.31.0"})
    assert py_resp.status_code == 402
    assert py_resp.headers.get("X-APay-Threat-Category") == "cli_scraper"

    # Starlette/FastAPI APayPaywall blocks hacker attempts immediately with 403
    paywall = APayPaywall(price_usdc=0.001, receiver_wallet=receiver, ai_bots_only=True)

    async def get_intel(request):
        claim = await paywall(request)
        return JSONResponse({"ok": True, "payer": claim.payer})

    api = Starlette(routes=[Route("/intel", get_intel, methods=["GET"])])
    api_client = TestClient(api)
    assert api_client.get("/intel", params={"q": "../../../etc/passwd"}).status_code == 403
    assert api_client.get("/intel", headers={"User-Agent": "Claude-User/1.0"}).status_code == 402
    human_ok = api_client.get(
        "/intel",
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0",
            "Accept-Language": "en-US",
            "Accept": "text/html",
            "Sec-Fetch-Mode": "navigate",
        },
    )
    assert human_ok.status_code == 200
    assert human_ok.json()["payer"] == "human-free-access"
