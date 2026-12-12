import test from 'node:test';
import assert from 'node:assert/strict';
import {
  createRateLimiter,
  isBlockedHost,
  redactUpstreamError,
  resolveBridgeConfig,
  validateBridgeOrigin,
  validateCandlesQuery,
  validateTradesQuery,
} from './readOnlyProxy';

test('bridge origin validator permits trusted HTTPS and blocks HTTP, localhost, private IPs, and credentials', () => {
  assert.equal(validateBridgeOrigin('https://btc15-bridge.example.com').valid, true);
  assert.equal(validateBridgeOrigin('http://btc15-bridge.example.com').valid, false);
  assert.equal(validateBridgeOrigin('https://localhost:8000').valid, false);
  assert.equal(validateBridgeOrigin('https://127.0.0.1:8000').valid, false);
  assert.equal(validateBridgeOrigin('https://169.254.169.254').valid, false);
  assert.equal(validateBridgeOrigin('https://10.0.0.5').valid, false);
  assert.equal(validateBridgeOrigin('https://192.168.1.25').valid, false);
  assert.equal(validateBridgeOrigin('https://user:pass@btc15-bridge.example.com').valid, false);
  assert.equal(isBlockedHost('172.16.0.1'), true);
  assert.equal(isBlockedHost('172.31.255.254'), true);
  assert.equal(isBlockedHost('172.32.0.1'), false);
});

test('bridge config remains disabled without secrets and in unprotected shared previews', () => {
  const unconfigured = resolveBridgeConfig({});
  assert.equal(unconfigured.configured, false);
  assert.equal(unconfigured.enabled, false);

  const sharedBlocked = resolveBridgeConfig({
    BTC_BRIDGE_URL: 'https://btc15-bridge.example.com',
    APP_URL: 'https://ais-pre-example.us-east1.run.app',
  });
  assert.equal(sharedBlocked.configured, true);
  assert.equal(sharedBlocked.enabled, false);
  assert.equal(sharedBlocked.sharedPreviewBlocked, true);

  const explicitlyEnabled = resolveBridgeConfig({
    BTC_BRIDGE_URL: 'https://btc15-bridge.example.com',
    APP_URL: 'https://ais-pre-example.us-east1.run.app',
    BTC_BRIDGE_ENABLE_SHARED_PREVIEW: 'true',
  });
  assert.equal(explicitlyEnabled.enabled, true);
});

test('query validators restrict interval, limit bounds, and ticker format', () => {
  assert.equal(validateCandlesQuery({ interval: '1m', limit: '90' }).ok, true);
  assert.equal(validateCandlesQuery({ interval: '5m' }).ok, false);
  assert.equal(validateCandlesQuery({ interval: '1m', limit: '999' }).ok, false);

  assert.equal(validateTradesQuery({ ticker: 'KXBTC15M-26DEC091415' }).ok, true);
  assert.equal(validateTradesQuery({ ticker: '../etc/passwd' }).ok, false);
  assert.equal(validateTradesQuery({ limit: '500' }).ok, false);
});

test('rate limiter enforces window cap and error redactor never leaks secrets', () => {
  const limiter = createRateLimiter({ windowMs: 10_000, maxRequests: 2 });
  assert.equal(limiter.allow('1.2.3.4', 1000), true);
  assert.equal(limiter.allow('1.2.3.4', 2000), true);
  assert.equal(limiter.allow('1.2.3.4', 3000), false);
  assert.equal(limiter.allow('1.2.3.4', 11_001), true);

  assert.ok(redactUpstreamError(401).includes('redacted'));
  assert.ok(!redactUpstreamError(500).includes('Bearer'));
});
