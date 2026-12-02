import test from 'node:test';
import assert from 'node:assert/strict';
import { APayGateway, SlidingWindowNonceCache, ThreatShield, apayExpress } from '../dist/index.js';

test('SlidingWindowNonceCache prevents replay attacks', () => {
  const cache = new SlidingWindowNonceCache(60, 1000);
  const nonce = 'test-nonce-12345';

  assert.equal(cache.consume(nonce), true, 'First consumption must succeed');
  assert.equal(cache.consume(nonce), false, 'Immediate replay must be rejected');
});

test('APayGateway generates standard HTTP 402 challenge on missing auth header', async () => {
  const gateway = new APayGateway({
    receiverAddress: '0x5eC06f4219C6b44CfE7c91463dD65B7B8E0fbEfc',
    priceUsdc: 0.002,
    network: 'base',
    chainId: 84532,
  });

  const result = await gateway.verifyRequest(null);
  assert.equal(result.authorized, false);
  assert.ok(result.challenge);
  assert.equal(result.challenge['X-APay-Receiver'], '0x5eC06f4219C6b44CfE7c91463dD65B7B8E0fbEfc');
  assert.equal(result.challenge['X-APay-Amount'], '2000'); // 0.002 * 10^6
  assert.equal(result.challenge['X-APay-Currency'], 'USDC');
  assert.equal(result.challenge['X-APay-Scheme'], 'eip712');
  assert.ok(result.challenge['X-APay-Nonce']);
});

test('APayGateway rejects malformed authorization headers', async () => {
  const gateway = new APayGateway({
    receiverAddress: '0x5eC06f4219C6b44CfE7c91463dD65B7B8E0fbEfc',
    priceUsdc: 0.001,
  });

  const res1 = await gateway.verifyRequest('Bearer invalid-token');
  assert.equal(res1.authorized, false);
  assert.ok(res1.challenge, 'Non-APay scheme should trigger 402 challenge');

  const res2 = await gateway.verifyRequest('APay eip712:invalid');
  assert.equal(res2.authorized, false);
  assert.equal(res2.error, 'Malformed authorization header');
});

test('APayGateway rejects underpayment attempts (amount < priceBaseUnits)', async () => {
  const gateway = new APayGateway({
    receiverAddress: '0x5eC06f4219C6b44CfE7c91463dD65B7B8E0fbEfc',
    priceUsdc: 0.002, // 2000 base units
  });

  // Payer attempts to pay 100 base units ($0.0001) instead of 2000
  const underpaidHeader = 'APay eip712:0xmockSig:0x90b2aC9C6eb22686205eB2962f62392D67e375A0:test-nonce-underpay:100';
  const result = await gateway.verifyRequest(underpaidHeader);

  assert.equal(result.authorized, false);
  assert.ok(result.error?.includes('Underpayment: Signed amount 100 is less than required price'));
});

test('APayGateway generates DUAL currency challenge headers (USDC + APAY)', async () => {
  const gateway = new APayGateway({
    receiverAddress: '0x5eC06f4219C6b44CfE7c91463dD65B7B8E0fbEfc',
    currency: 'DUAL',
    priceUsdc: 0.001,
    priceApay: 4.0,
  });

  const result = await gateway.verifyRequest(null);
  assert.equal(result.authorized, false);
  assert.ok(result.challenge);
  assert.equal(result.challenge['X-APay-Currency'], 'DUAL');
  assert.equal(result.challenge['X-APay-Amount-USDC'], '1000');
  assert.equal(result.challenge['X-APay-Amount-APAY'], '4000000000000000000'); // 4.0 * 10^18
  assert.equal(result.challenge['X-APay-Token-USDC'], '0x036CbD53842c5426634e7929541eC2318f3dCF7e');
  assert.equal(result.challenge['X-APay-Token-APAY'], '0x8dd4ff9035c7d4e0Bef30aa64FC30d128A4066C3');
});

test('ThreatShield captures AI bots, python scrapers, spoofed Mozilla/5.0, and hacker exploits', () => {
  const shield = new ThreatShield({ quarantineThreshold: 3 });

  const duck = shield.inspectRequest({
    method: 'GET',
    path: '/news',
    headers: { 'User-Agent': 'DuckAssistBot/1.0' },
    clientIp: '203.0.113.5',
  });
  assert.equal(duck.action, 'challenge_402');

  const py = shield.inspectRequest({
    method: 'GET',
    path: '/news',
    headers: { 'User-Agent': 'python-requests/2.31.0' },
    clientIp: '203.0.113.6',
  });
  assert.equal(py.action, 'challenge_402');
  assert.equal(py.category, 'cli_scraper');

  const spoof = shield.inspectRequest({
    method: 'GET',
    path: '/news',
    headers: { 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0', Accept: '*/*' },
    clientIp: '203.0.113.7',
  });
  assert.equal(spoof.action, 'challenge_402');
  assert.equal(spoof.category, 'spoofed_browser');

  const human = shield.inspectRequest({
    method: 'GET',
    path: '/news',
    headers: {
      'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0',
      'Accept-Language': 'en-US,en;q=0.9',
      Accept: 'text/html',
      'Sec-Fetch-Mode': 'navigate',
    },
    clientIp: '203.0.113.8',
  });
  assert.equal(human.action, 'allow');

  // 3 hacker attempts -> auto-quarantine
  const attackerIp = '198.51.100.88';
  assert.equal(shield.inspectRequest({ method: 'GET', path: '/.env', clientIp: attackerIp }).action, 'blocked_403');
  assert.equal(
    shield.inspectRequest({ method: 'GET', path: '/items', query: 'q=UNION SELECT *', clientIp: attackerIp }).action,
    'blocked_403'
  );
  assert.equal(
    shield.inspectRequest({ method: 'GET', path: '/', headers: { 'User-Agent': 'nuclei/3.0' }, clientIp: attackerIp }).action,
    'blocked_403'
  );
  const quarantined = shield.inspectRequest({
    method: 'GET',
    path: '/home',
    headers: {
      'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0',
      'Accept-Language': 'en-US',
      Accept: 'text/html',
      'Sec-Fetch-Mode': 'navigate',
    },
    clientIp: attackerIp,
  });
  assert.equal(quarantined.action, 'blocked_403');
  assert.equal(quarantined.category, 'quarantined_ip');
});

test('apayExpress with aiBotsOnly passes humans free and blocks exploit probes', async () => {
  const mw = apayExpress({
    receiverAddress: '0x5eC06f4219C6b44CfE7c91463dD65B7B8E0fbEfc',
    priceUsdc: 0.001,
    aiBotsOnly: true,
  });

  const runMw = (req) =>
    new Promise((resolve) => {
      let status = 200;
      const headers = {};
      const res = {
        status(code) {
          status = code;
        },
        setHeader(k, v) {
          headers[k] = v;
        },
        json(body) {
          resolve({ status, headers, body, nextCalled: false });
        },
      };
      mw(req, res, () => resolve({ status: 200, headers, nextCalled: true }));
    });

  const exploit = await runMw({ method: 'GET', path: '/.git/config', headers: { 'user-agent': 'Mozilla/5.0' }, ip: '198.51.100.1' });
  assert.equal(exploit.status, 403);
  assert.equal(exploit.body.event, 'APAY_THREAT_CAPTURED');

  const bot = await runMw({ method: 'GET', path: '/blog', headers: { 'user-agent': 'Perplexity-User/1.0' }, ip: '198.51.100.2' });
  assert.equal(bot.status, 402);

  const human = await runMw({
    method: 'GET',
    path: '/blog',
    headers: {
      'user-agent': 'Mozilla/5.0 (Windows NT 10.0) Chrome/131.0.0.0',
      'accept-language': 'en-US',
      accept: 'text/html',
      'sec-fetch-mode': 'navigate',
    },
    ip: '198.51.100.3',
  });
  assert.equal(human.nextCalled, true);
});
