"""Test suite for Docker and Cloudflare edge deployment configurations."""

from __future__ import annotations

import subprocess
from pathlib import Path

from click.testing import CliRunner

from apay.cli import main


def test_cli_protect_envvar_mapping():
    """Verify apay protect correctly binds environment variables."""
    runner = CliRunner()
    result = runner.invoke(main, ["protect", "--help"])
    assert result.exit_code == 0
    assert "--target" in result.output
    assert "--price" in result.output
    assert "--wallet" in result.output
    assert "--redis-url" in result.output


def test_cloudflare_worker_files_integrity():
    """Verify Cloudflare Worker manifest, documentation, and configuration files exist."""
    cf_dir = Path("cloudflare")
    assert (cf_dir / "worker.js").exists(), "worker.js must exist"
    assert (cf_dir / "wrangler.toml").exists(), "wrangler.toml must exist"
    assert (cf_dir / "README.md").exists(), "README.md must exist"

    # Verify wrangler.toml contains required fields
    content = (cf_dir / "wrangler.toml").read_text()
    assert "RECEIVER_WALLET" in content
    assert "PRICE_USDC" in content
    assert "MONETIZE_AI_ONLY" in content


def test_cloudflare_worker_execution_via_node():
    """Verify Cloudflare Worker edge execution and AI crawler detection using Node runtime."""
    node_test_script = """
import worker from './cloudflare/worker.js';

async function run() {
  const env = {
    RECEIVER_WALLET: '0xd08c8a337e5339d1c083e06d74a9265956ceea16',
    PRICE_USDC: '0.001',
    MONETIZE_AI_ONLY: 'true',
  };

  // 1. Diagnostics endpoint
  const r1 = await worker.fetch(new Request('http://localhost/.apay/status'), env, {});
  if (r1.status !== 200) throw new Error('Status failed');
  const d1 = await r1.json();
  if (d1.protocol !== 'A-Pay') throw new Error('Protocol signature missing');

  // 2. AI Scraper intercepted with HTTP 402
  const r2 = await worker.fetch(new Request('http://localhost/api/data', {
    headers: { 'User-Agent': 'Mozilla/5.0 (compatible; GPTBot/1.2; +https://openai.com/gptbot)' }
  }), env, {});
  if (r2.status !== 402) throw new Error('AI crawler was not challenged');
  if (!r2.headers.get('X-APay-Nonce')) throw new Error('Missing X-APay-Nonce header');
  const d2 = await r2.json();
  if (d2.pricing.amount_base_units !== '1000') throw new Error('Incorrect pricing units');

  // 3. CORS OPTIONS preflight
  const r3 = await worker.fetch(new Request('http://localhost/api/data', {
    method: 'OPTIONS'
  }), env, {});
  if (r3.status !== 204) throw new Error('CORS preflight failed');

  // 4. Newly added AI crawlers (DuckAssistBot, Claude-User, Perplexity-User, meta-externalfetcher)
  for (const botUa of ['DuckAssistBot/1.0', 'Claude-User/1.0', 'Perplexity-User/1.0', 'meta-externalfetcher/1.1']) {
    const rb = await worker.fetch(new Request('http://localhost/article', {
      headers: { 'User-Agent': botUa }
    }), env, {});
    if (rb.status !== 402) throw new Error(`Expected 402 for ${botUa}, got ${rb.status}`);
  }

  // 5. Python scraper & spoofed Mozilla/5.0 caught with 402
  const rPy = await worker.fetch(new Request('http://localhost/article', {
    headers: { 'User-Agent': 'python-requests/2.31.0' }
  }), env, {});
  if (rPy.status !== 402) throw new Error('python-requests was not challenged');

  const rSpoof = await worker.fetch(new Request('http://localhost/article', {
    headers: { 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0', 'Accept': '*/*' }
  }), env, {});
  if (rSpoof.status !== 402 || rSpoof.headers.get('X-APay-Threat-Category') !== 'spoofed_browser') {
    throw new Error('Spoofed Mozilla/5.0 was not captured');
  }

  // 6. Hacker recon (.env), SQLi & scanner tools auto-captured with 403 + quarantined on 3rd strike
  const attackerIp = '198.51.100.99';
  const rEnv = await worker.fetch(new Request('http://localhost/.env', {
    headers: { 'CF-Connecting-IP': attackerIp, 'User-Agent': 'Mozilla/5.0', 'Accept-Language': 'en-US' }
  }), env, {});
  if (rEnv.status !== 403 || rEnv.headers.get('X-APay-Threat-Captured') !== 'true') {
    throw new Error('Recon /.env was not blocked');
  }
  const rSqli = await worker.fetch(new Request('http://localhost/items?id=1%20UNION%20SELECT%201,2', {
    headers: { 'CF-Connecting-IP': attackerIp, 'User-Agent': 'Mozilla/5.0', 'Accept-Language': 'en-US' }
  }), env, {});
  if (rSqli.status !== 403) throw new Error('SQLi payload was not blocked');

  const rSqlmap = await worker.fetch(new Request('http://localhost/', {
    headers: { 'CF-Connecting-IP': attackerIp, 'User-Agent': 'sqlmap/1.8' }
  }), env, {});
  if (rSqlmap.status !== 403) throw new Error('sqlmap scanner was not blocked');

  // 4th request from same attacker IP even with clean browser headers is quarantined!
  const rQuarantined = await worker.fetch(new Request('http://localhost/home', {
    headers: {
      'CF-Connecting-IP': attackerIp,
      'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) Chrome/131.0.0.0',
      'Accept-Language': 'en-US',
      'Accept': 'text/html',
      'Sec-Fetch-Mode': 'navigate'
    }
  }), env, {});
  if (rQuarantined.status !== 403) throw new Error('Quarantined attacker IP was not blocked');

  // 7. Fake SEO bot (Googlebot UA from non-Google ASN) caught with 402
  const fakeSeoReq = new Request('http://localhost/article', {
    headers: { 'User-Agent': 'Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)' }
  });
  Object.defineProperty(fakeSeoReq, 'cf', { value: { asn: 14061, botManagement: { verifiedBot: false } } });
  const rFakeSeo = await worker.fetch(fakeSeoReq, env, {});
  if (rFakeSeo.status !== 402 || rFakeSeo.headers.get('X-APay-Threat-Category') !== 'fake_seo_bot') {
    throw new Error('Fake SEO bot was not captured');
  }

  // 8. Rate burst flood throttled with 429
  const burstEnv = { ...env, MAX_UNAUTH_RPM: '10' };
  const burstIp = '198.51.100.55';
  let burstStatus = 200;
  for (let i = 0; i < 12; i++) {
    const rb = await worker.fetch(new Request('http://localhost/article', {
      headers: { 'CF-Connecting-IP': burstIp, 'User-Agent': 'GPTBot/1.2' }
    }), burstEnv, {});
    burstStatus = rb.status;
  }
  if (burstStatus !== 429) throw new Error(`Expected 429 rate_burst, got ${burstStatus}`);

  // 9. Zero-redeploy Auto-Sync Rules test via local HTTP rules feed
  const http = await import('node:http');
  const feedServer = http.createServer((req, res) => {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({
      version: '2026.12.03-remote-test',
      ttl_seconds: 3600,
      ai_crawlers: ['gptbot', 'brandnew-ai-bot'],
      cli_scrapers: ['python-requests'],
      attack_scanners: ['sqlmap', 'evil-new-scanner'],
      recon_paths: ['/.env'],
      seo_whitelist: ['googlebot'],
      seo_asns: { googlebot: [15169] },
    }));
  });
  await new Promise((resolve) => feedServer.listen(0, '127.0.0.1', resolve));
  const feedPort = feedServer.address().port;
  const syncEnv = { ...env, RULES_FEED_URL: `http://127.0.0.1:${feedPort}/api/threat-rules` };

  try {
    const rStatusSync = await worker.fetch(new Request('http://localhost/.apay/status'), syncEnv, {});
    const statusJson = await rStatusSync.json();
    if (statusJson.rules_source !== 'remote_feed' || statusJson.rules_version !== '2026.12.03-remote-test') {
      throw new Error(`Auto-sync status mismatch: ${JSON.stringify(statusJson)}`);
    }

    const rNewBot = await worker.fetch(new Request('http://localhost/article', {
      headers: { 'User-Agent': 'BrandNew-AI-Bot/1.0' }
    }), syncEnv, {});
    if (rNewBot.status !== 402 || rNewBot.headers.get('X-APay-Rules-Version') !== '2026.12.03-remote-test') {
      throw new Error(`Brand-new remote AI bot was not auto-challenged: ${rNewBot.status}`);
    }

    const rNewScanner = await worker.fetch(new Request('http://localhost/article', {
      headers: { 'User-Agent': 'Evil-New-Scanner/2.0', 'CF-Connecting-IP': '198.51.100.123' }
    }), syncEnv, {});
    if (rNewScanner.status !== 403) {
      throw new Error(`Brand-new remote scanner was not auto-blocked: ${rNewScanner.status}`);
    }
  } finally {
    feedServer.close();
  }

  console.log('CLOUDFLARE_WORKER_VERIFIED');
}

run().catch(e => { console.error(e); process.exit(1); });
"""
    result = subprocess.run(
        ["node", "-e", node_test_script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"Node test failed: {result.stderr}"
    assert "CLOUDFLARE_WORKER_VERIFIED" in result.stdout


def test_dockerfile_and_compose_manifests():
    """Verify Dockerfile and docker-compose.yml configurations are valid."""
    dockerfile = Path("Dockerfile")
    assert dockerfile.exists()
    dockerfile_text = dockerfile.read_text()
    assert "FROM python:3.13-slim" in dockerfile_text
    assert 'ENTRYPOINT ["apay", "protect"]' in dockerfile_text

    compose = Path("docker-compose.yml")
    assert compose.exists()
    compose_text = compose.read_text()
    assert "apay-gateway" in compose_text
    assert "apay-redis" in compose_text
    assert "mock-upstream" in compose_text
