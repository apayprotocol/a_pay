/**
 * A-Pay Adaptive Threat & Bot Shield (TypeScript Gateway).
 *
 * Captures and defends against:
 * 1. Full catalog of AI crawlers (GPTBot, Claude-User, Perplexity-User, DuckAssistBot, Meta, Amazonbot)
 * 2. CLI / Python / Headless scrapers (python-requests, httpx, aiohttp, curl, scrapy, playwright, selenium)
 * 3. Spoofed browser headers (Mozilla/5.0 scripts missing Accept-Language or Sec-Fetch-* browser context)
 * 4. Hacker & exploit attempts (SQLi, XSS, path traversal, .env/.git recon, attack scanners, auth tampering)
 * 5. Repeat-offender auto-quarantine & unauthenticated burst throttling with bounded O(1) memory.
 */
import { createHash, randomUUID } from 'node:crypto';

export const AI_CRAWLER_USER_AGENTS = [
  'gptbot',
  'chatgpt-user',
  'oai-searchbot',
  'claudebot',
  'claude-web',
  'claude-user',
  'anthropic-ai',
  'perplexitybot',
  'perplexity-user',
  'bytespider',
  'ccbot',
  'google-extended',
  'googleother',
  'gemini-deep-research',
  'cohere-ai',
  'mistralai-user',
  'diffbot',
  'facebookbot',
  'omgilibot',
  'omgili',
  'imagesiftbot',
  'applebot-extended',
  'amazonbot',
  'meta-externalagent',
  'meta-externalfetcher',
  'duckassistbot',
  'timpibot',
  'youbot',
  'petalbot',
  'ai2bot',
  'friendlycrawler',
  'kangaroobot',
  'webzio-extended',
  'pangubot',
  'semrushbot-ocob',
  'grokbot',
  'deepseekbot',
] as const;

export const CLI_SCRAPER_USER_AGENTS = [
  'python-requests',
  'python-urllib',
  'python-httpx',
  'aiohttp',
  'pycurl',
  'scrapy',
  'mechanize',
  'beautifulsoup',
  'curl/',
  'wget/',
  'httpie',
  'node-fetch',
  'undici',
  'axios/',
  'got/',
  'superagent',
  'go-http-client',
  'reqwest/',
  'java/',
  'apache-httpclient',
  'okhttp',
  'guzzlehttp',
  'libwww-perl',
  'lwp-trivial',
  'powershell',
  'invoke-webrequest',
  'headlesschrome',
  'playwright',
  'puppeteer',
  'selenium',
  'phantomjs',
  'webdriver',
  'curl_cffi',
  'cloudscraper',
] as const;

export const ATTACK_SCANNER_USER_AGENTS = [
  'sqlmap',
  'nikto',
  'nuclei',
  'nmap',
  'masscan',
  'zgrab',
  'gobuster',
  'dirbuster',
  'feroxbuster',
  'ffuf',
  'wfuzz',
  'burpsuite',
  'acunetix',
  'nessus',
  'openvas',
  'wpscan',
  'hydra',
  'metasploit',
  'havij',
  'commix',
  'xsstrike',
  'dalfox',
  'jaeles',
] as const;

export const SEO_WHITELIST_USER_AGENTS = [
  'googlebot',
  'bingbot',
  'slurp',
  'duckduckbot',
  'yandexbot',
  'baiduspider',
] as const;

const RECON_PATH_SEGMENTS = [
  '/.env',
  '/.git',
  '/.svn',
  '/.hg',
  '/.ds_store',
  '/wp-config',
  '/phpinfo',
  '/phpmyadmin',
  '/adminer',
  '/etc/passwd',
  '/etc/shadow',
  '/proc/self',
  '/server-status',
  '/actuator/env',
  '/.aws/credentials',
  '/id_rsa',
  '/backup.sql',
  '/dump.sql',
  '/cgi-bin/',
  '/boaform',
  '/hnap1',
];

const TRAVERSAL_RE =
  /(\.\.\/|\.\.\\|%2e%2e|%252e%252e|php:\/\/filter|php:\/\/input|file:\/\/|expect:\/\/|\/etc\/passwd|\/etc\/shadow)/i;
const SQLI_RE =
  /(union\s+(all\s+)?select|information_schema|waitfor\s+delay|pg_sleep|benchmark\s*\(|sleep\s*\(\s*\d|'\s+or\s+['"]?1['"]?\s*=\s*['"]?1)/i;
const XSS_RCE_RE =
  /(<script\b|javascript:|onerror\s*=|onload\s*=|<svg\/onload|\$\{jndi:|\$\{env:|\{\{7\*7\}\}|cmd\.exe|\/bin\/sh|\/bin\/bash|;\s*cat\s+|\|\s*nc\s+)/i;

export type ThreatAction = 'allow' | 'challenge_402' | 'blocked_403' | 'throttled_429';
export type ThreatSeverity = 'none' | 'low' | 'medium' | 'high' | 'critical';

export interface ThreatEvent {
  captured: true;
  event: 'APAY_THREAT_CAPTURED';
  incidentId: string;
  category: string;
  action: ThreatAction;
  severity: ThreatSeverity;
  score: number;
  signals: string[];
  clientIpHash: string;
  method: string;
  path: string;
  userAgent: string;
  timestamp: number;
}

export interface ThreatAssessment {
  action: ThreatAction;
  statusCode: number;
  category: string;
  severity: ThreatSeverity;
  score: number;
  signals: string[];
  isAutomated: boolean;
  isThreat: boolean;
  event?: ThreatEvent;
  headers: Record<string, string>;
}

export interface ThreatShieldOptions {
  maxEntries?: number;
  quarantineThreshold?: number;
  quarantineSeconds?: number;
  maxUnauthRpm?: number;
  antiSpoof?: boolean;
  enableRateLimitForLocal?: boolean;
  onThreatCaptured?: (event: ThreatEvent) => Promise<void> | void;
}

export interface InspectRequestInput {
  method?: string;
  path?: string;
  query?: string;
  headers?: Record<string, string | string[] | undefined> | Headers;
  clientIp?: string;
}

function safeDecode(text: string): string {
  let out = text.replace(/\+/g, ' ');
  for (let i = 0; i < 2; i += 1) {
    try {
      const next = decodeURIComponent(out);
      if (next === out) break;
      out = next;
    } catch {
      break;
    }
  }
  return out;
}

function normalizeHeaders(
  headers?: Record<string, string | string[] | undefined> | Headers
): Record<string, string> {
  const out: Record<string, string> = {};
  if (!headers) return out;
  if (typeof (headers as Headers).forEach === 'function') {
    (headers as Headers).forEach((value, key) => {
      out[key.toLowerCase()] = value;
    });
    return out;
  }
  for (const [k, v] of Object.entries(headers)) {
    if (v === undefined) continue;
    out[k.toLowerCase()] = Array.isArray(v) ? v.join(', ') : String(v);
  }
  return out;
}

export class ThreatShield {
  private maxEntries: number;
  private quarantineThreshold: number;
  private quarantineMs: number;
  private maxUnauthRpm: number;
  private antiSpoof: boolean;
  private enableRateLimitForLocal: boolean;
  private onThreatCaptured?: (event: ThreatEvent) => Promise<void> | void;

  private quarantine = new Map<string, number>();
  private strikes = new Map<string, { count: number; windowStart: number }>();
  private rateWindows = new Map<string, { count: number; windowStart: number }>();
  private events: ThreatEvent[] = [];

  constructor(options: ThreatShieldOptions = {}) {
    this.maxEntries = Math.max(100, options.maxEntries ?? 50_000);
    this.quarantineThreshold = Math.max(1, options.quarantineThreshold ?? 3);
    this.quarantineMs = Math.max(10_000, (options.quarantineSeconds ?? 900) * 1000);
    this.maxUnauthRpm = Math.max(10, options.maxUnauthRpm ?? 120);
    this.antiSpoof = options.antiSpoof ?? true;
    this.enableRateLimitForLocal = options.enableRateLimitForLocal ?? false;
    this.onThreatCaptured = options.onThreatCaptured;
  }

  public static hashIp(clientIp: string): string {
    return createHash('sha256')
      .update(clientIp || 'unknown')
      .digest('hex')
      .slice(0, 12);
  }

  private evictOldest<T>(map: Map<string, T>): void {
    while (map.size >= this.maxEntries) {
      const oldest = map.keys().next();
      if (oldest.done) break;
      map.delete(oldest.value);
    }
  }

  private isQuarantined(ipKey: string, now: number): boolean {
    const expiry = this.quarantine.get(ipKey);
    if (expiry === undefined) return false;
    if (expiry <= now) {
      this.quarantine.delete(ipKey);
      return false;
    }
    return true;
  }

  public recordStrike(clientIp: string): number {
    const now = Date.now();
    const ipKey = ThreatShield.hashIp(clientIp);
    const existing = this.strikes.get(ipKey);
    let count = 0;
    let windowStart = now;
    if (existing && now - existing.windowStart <= this.quarantineMs) {
      count = existing.count;
      windowStart = existing.windowStart;
    }
    count += 1;
    this.evictOldest(this.strikes);
    this.strikes.set(ipKey, { count, windowStart });

    if (count >= this.quarantineThreshold) {
      this.evictOldest(this.quarantine);
      this.quarantine.set(ipKey, now + this.quarantineMs);
    }
    return count;
  }

  private checkRateBurst(clientIp: string, now: number): boolean {
    if (
      !this.enableRateLimitForLocal &&
      (clientIp === '127.0.0.1' ||
        clientIp === '::1' ||
        clientIp === '::ffff:127.0.0.1' ||
        clientIp === 'localhost' ||
        clientIp === 'unknown' ||
        clientIp === '')
    ) {
      return false;
    }

    const ipKey = ThreatShield.hashIp(clientIp);
    const existing = this.rateWindows.get(ipKey);
    let count = 0;
    let windowStart = now;
    if (existing && now - existing.windowStart < 60_000) {
      count = existing.count;
      windowStart = existing.windowStart;
    }
    count += 1;
    this.evictOldest(this.rateWindows);
    this.rateWindows.set(ipKey, { count, windowStart });
    return count > this.maxUnauthRpm;
  }

  public recentEvents(limit = 50): ThreatEvent[] {
    const slice = this.events.slice(-Math.max(1, Math.min(limit, 200)));
    return slice.reverse();
  }

  private buildAssessment(
    action: ThreatAction,
    category: string,
    severity: ThreatSeverity,
    score: number,
    signals: string[],
    isAutomated: boolean,
    isThreat: boolean,
    clientIp: string,
    method: string,
    path: string,
    userAgent: string,
    now: number
  ): ThreatAssessment {
    const statusCode =
      action === 'blocked_403' ? 403 : action === 'throttled_429' ? 429 : action === 'challenge_402' ? 402 : 200;

    const headers: Record<string, string> = {
      'X-APay-Threat-Category': category,
      'X-APay-Threat-Score': String(score),
    };

    let event: ThreatEvent | undefined;
    if (action !== 'allow') {
      event = {
        captured: true,
        event: 'APAY_THREAT_CAPTURED',
        incidentId: `thr_${randomUUID().replace(/-/g, '').slice(0, 12)}`,
        category,
        action,
        severity,
        score,
        signals,
        clientIpHash: ThreatShield.hashIp(clientIp),
        method: method.toUpperCase(),
        path: path.slice(0, 200),
        userAgent: userAgent.slice(0, 160),
        timestamp: now,
      };
      this.events.push(event);
      if (this.events.length > 200) {
        this.events.shift();
      }
      headers['X-APay-Threat-Captured'] = 'true';
      headers['X-APay-Incident-Id'] = event.incidentId;
      headers['X-APay-Threat-Action'] = action;

      if (this.onThreatCaptured) {
        Promise.resolve(this.onThreatCaptured(event)).catch(() => {});
      }
    }

    return {
      action,
      statusCode,
      category,
      severity,
      score,
      signals,
      isAutomated,
      isThreat,
      event,
      headers,
    };
  }

  public inspectRequest(input: InspectRequestInput): ThreatAssessment {
    const now = Date.now();
    const method = input.method || 'GET';
    const path = input.path || '/';
    const query = input.query || '';
    const clientIp = input.clientIp || 'unknown';
    const normHeaders = normalizeHeaders(input.headers);
    const ua = normHeaders['user-agent'] || '';
    const uaLower = ua.toLowerCase();
    const authHeader = normHeaders['authorization'] || '';
    const referer = normHeaders['referer'] || '';
    const xff = normHeaders['x-forwarded-for'] || '';
    const pathLower = path.toLowerCase();
    const combinedSurface = query ? `${pathLower}?${query.toLowerCase()}` : pathLower;

    // 0. Active Quarantine
    const ipKey = ThreatShield.hashIp(clientIp);
    if (this.isQuarantined(ipKey, now)) {
      return this.buildAssessment(
        'blocked_403',
        'quarantined_ip',
        'critical',
        100,
        ['active_quarantine'],
        true,
        true,
        clientIp,
        method,
        path,
        ua,
        now
      );
    }

    // 1. Header / Auth Tampering
    const tamperSignals: string[] = [];
    if (authHeader.length > 4096) tamperSignals.push('oversized_authorization');
    if ([authHeader, ua, referer].some((v) => /[\x00\r\n]/.test(v))) {
      tamperSignals.push('header_crlf_or_null');
    }
    if (xff) {
      const hops = xff
        .split(',')
        .map((h) => h.trim())
        .filter(Boolean);
      if (hops.length > 10 || hops.some((h) => h.includes('169.254.169.254'))) {
        tamperSignals.push('spoofed_proxy_chain');
      }
    }
    if (tamperSignals.length > 0) {
      this.recordStrike(clientIp);
      return this.buildAssessment(
        'blocked_403',
        'auth_tamper',
        'high',
        90,
        tamperSignals,
        true,
        true,
        clientIp,
        method,
        path,
        ua,
        now
      );
    }

    // 2. Attack Scanners
    const matchedScanner = ATTACK_SCANNER_USER_AGENTS.find((s) => uaLower.includes(s));
    if (matchedScanner) {
      this.recordStrike(clientIp);
      return this.buildAssessment(
        'blocked_403',
        'attack_scanner',
        'critical',
        98,
        [`scanner:${matchedScanner}`],
        true,
        true,
        clientIp,
        method,
        path,
        ua,
        now
      );
    }

    // 3. Recon Paths & Exploit Payloads
    const exploitSignals: string[] = [];
    const isWellKnown = pathLower.startsWith('/.apay/') || pathLower.startsWith('/.well-known/');
    if (!isWellKnown) {
      const recon = RECON_PATH_SEGMENTS.find((seg) => pathLower.includes(seg));
      if (recon) exploitSignals.push(`recon:${recon}`);
    }
    const blob = `${combinedSurface} ${safeDecode(combinedSurface)} ${uaLower} ${safeDecode(uaLower)} ${referer.toLowerCase()}`;
    if (TRAVERSAL_RE.test(blob)) exploitSignals.push('path_traversal_or_lfi');
    if (SQLI_RE.test(blob)) exploitSignals.push('sql_injection');
    if (XSS_RCE_RE.test(blob)) exploitSignals.push('xss_or_rce_probe');

    if (exploitSignals.length > 0) {
      const category = exploitSignals.every((s) => s.startsWith('recon:')) ? 'recon_probe' : 'exploit_payload';
      this.recordStrike(clientIp);
      return this.buildAssessment(
        'blocked_403',
        category,
        'critical',
        95,
        exploitSignals,
        true,
        true,
        clientIp,
        method,
        path,
        ua,
        now
      );
    }

    // 4. Unauthenticated Rate Burst
    const isPaidAuth =
      authHeader.startsWith('APay eip712:') ||
      authHeader.startsWith('APay session:') ||
      authHeader.startsWith('APay channel:') ||
      authHeader.startsWith('APay sig:');
    if (!isPaidAuth && this.checkRateBurst(clientIp, now)) {
      return this.buildAssessment(
        'throttled_429',
        'rate_burst',
        'high',
        85,
        ['unauthenticated_rate_burst'],
        true,
        true,
        clientIp,
        method,
        path,
        ua,
        now
      );
    }

    // 5. Known AI Crawlers
    const matchedAi = AI_CRAWLER_USER_AGENTS.find((b) => uaLower.includes(b));
    if (matchedAi) {
      return this.buildAssessment(
        'challenge_402',
        'ai_crawler',
        'low',
        60,
        [`ai_crawler:${matchedAi}`],
        true,
        false,
        clientIp,
        method,
        path,
        ua,
        now
      );
    }

    // 6. SEO Search Engine Whitelist
    if (SEO_WHITELIST_USER_AGENTS.some((seo) => uaLower.includes(seo))) {
      return this.buildAssessment(
        'allow',
        'seo_crawler',
        'none',
        0,
        ['seo_whitelist'],
        true,
        false,
        clientIp,
        method,
        path,
        ua,
        now
      );
    }

    // 7. CLI / Python / Headless Scrapers & Missing UA
    if (ua.trim().length < 8) {
      return this.buildAssessment(
        'challenge_402',
        'cli_scraper',
        'medium',
        70,
        ['missing_or_short_ua'],
        true,
        false,
        clientIp,
        method,
        path,
        ua,
        now
      );
    }

    const matchedCli = CLI_SCRAPER_USER_AGENTS.find((c) => uaLower.includes(c));
    if (matchedCli) {
      return this.buildAssessment(
        'challenge_402',
        'cli_scraper',
        'medium',
        72,
        [`cli_scraper:${matchedCli}`],
        true,
        false,
        clientIp,
        method,
        path,
        ua,
        now
      );
    }

    // 8. Spoofed Mozilla/5.0 Browser Anomaly
    if (this.antiSpoof && uaLower.includes('mozilla/5.0')) {
      const spoofSignals: string[] = [];
      const acceptLang = (normHeaders['accept-language'] || '').trim();
      const acceptHdr = (normHeaders['accept'] || '').toLowerCase();
      const hasSecFetch =
        'sec-fetch-mode' in normHeaders || 'sec-fetch-site' in normHeaders || 'sec-fetch-dest' in normHeaders;
      const claimsModernBrowser = ['chrome/', 'edg/', 'firefox/', 'crios/', 'fxios/'].some((tok) =>
        uaLower.includes(tok)
      );

      if (!acceptLang) {
        spoofSignals.push('missing_accept_language');
      } else if (claimsModernBrowser && !hasSecFetch && !acceptHdr.includes('text/html')) {
        spoofSignals.push('missing_sec_fetch_context');
      }

      if (spoofSignals.length > 0) {
        return this.buildAssessment(
          'challenge_402',
          'spoofed_browser',
          'medium',
          78,
          spoofSignals,
          true,
          false,
          clientIp,
          method,
          path,
          ua,
          now
        );
      }
    }

    return this.buildAssessment('allow', 'human_browser', 'none', 0, [], false, false, clientIp, method, path, ua, now);
  }
}
