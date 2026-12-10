# Code review report — `depth41-reviewed`

- Repository: `/Users/loganware/btc-depth-41`
- Status: **completed**
- Created: 2026-12-10T06:08:40Z
- Domains: docs, python, tests
- Findings: 8 (verified=7, unverified=0, discarded=1)
- GitHub review posted: `False`

## Findings

### boundary-unknown-symbol-tests/test_hourly_scanner_ml_fallback.py-scanner: Cross-boundary import of unknown symbol `scanner`

- Severity: `high`
- Confidence: `0.9`
- Status: **verified**
- Skill: `code-reviewer`
- Evidence: `tests/test_hourly_scanner_ml_fallback.py`, `hourly_event_scanner.py`

`tests/test_hourly_scanner_ml_fallback.py` imports `scanner` from `hourly_event_scanner.py`, but the callee exports only ['HourlyScanConfig', 'build_arg_parser', 'collect_snapshot', 'filter_hourly_markets', 'main', 'print_summary_table', 'run_hourly_scan', 'write_scan_outputs']. Interface drift across the `tests` → `` boundary.

**Suggested fix:** Import an exported symbol from `hourly_event_scanner.py` or add `scanner` to its exports.

### boundary-unknown-symbol-tests/test_kxbtc15m_decision_engine.py-DEFAULT_BTC_SERIES_TICKERS: Cross-boundary import of unknown symbol `DEFAULT_BTC_SERIES_TICKERS`

- Severity: `high`
- Confidence: `0.9`
- Status: **verified**
- Skill: `code-reviewer`
- Evidence: `tests/test_kxbtc15m_decision_engine.py`, `kalshi_client.py`

`tests/test_kxbtc15m_decision_engine.py` imports `DEFAULT_BTC_SERIES_TICKERS` from `kalshi_client.py`, but the callee exports only ['FetchResult', 'KalshiClient', 'KalshiClientConfig', 'NormalizedMarket', 'is_btc_related_text', 'liquidity_score', 'mid_prob', 'normalize_market', 'parse_cf_brti_payload', 'sign_kalshi_request']. Interface drift across the `tests` → `` boundary.

**Suggested fix:** Import an exported symbol from `kalshi_client.py` or add `DEFAULT_BTC_SERIES_TICKERS` to its exports.

### boundary-unknown-symbol-tests/test_kxbtc15m_decision_engine.py-DEFAULT_BTC_SERIES_TICKERS-2: Cross-boundary import of unknown symbol `DEFAULT_BTC_SERIES_TICKERS`

- Severity: `high`
- Confidence: `0.9`
- Status: **verified**
- Skill: `code-reviewer`
- Evidence: `tests/test_kxbtc15m_decision_engine.py`, `kalshi_client.py`

`tests/test_kxbtc15m_decision_engine.py` imports `DEFAULT_BTC_SERIES_TICKERS` from `kalshi_client.py`, but the callee exports only ['FetchResult', 'KalshiClient', 'KalshiClientConfig', 'NormalizedMarket', 'is_btc_related_text', 'liquidity_score', 'mid_prob', 'normalize_market', 'parse_cf_brti_payload', 'sign_kalshi_request']. Interface drift across the `tests` → `` boundary.

**Suggested fix:** Import an exported symbol from `kalshi_client.py` or add `DEFAULT_BTC_SERIES_TICKERS` to its exports.

### boundary-unknown-symbol-tests/test_kxbtc15m_decision_engine.py-KXBTC15M_SERIES_TICKER: Cross-boundary import of unknown symbol `KXBTC15M_SERIES_TICKER`

- Severity: `high`
- Confidence: `0.9`
- Status: **verified**
- Skill: `code-reviewer`
- Evidence: `tests/test_kxbtc15m_decision_engine.py`, `kalshi_client.py`

`tests/test_kxbtc15m_decision_engine.py` imports `KXBTC15M_SERIES_TICKER` from `kalshi_client.py`, but the callee exports only ['FetchResult', 'KalshiClient', 'KalshiClientConfig', 'NormalizedMarket', 'is_btc_related_text', 'liquidity_score', 'mid_prob', 'normalize_market', 'parse_cf_brti_payload', 'sign_kalshi_request']. Interface drift across the `tests` → `` boundary.

**Suggested fix:** Import an exported symbol from `kalshi_client.py` or add `KXBTC15M_SERIES_TICKER` to its exports.

### boundary-unknown-symbol-tests/test_kxbtc15m_decision_engine.py-KXBTC15M_SERIES_TICKER-2: Cross-boundary import of unknown symbol `KXBTC15M_SERIES_TICKER`

- Severity: `high`
- Confidence: `0.9`
- Status: **verified**
- Skill: `code-reviewer`
- Evidence: `tests/test_kxbtc15m_decision_engine.py`, `kalshi_client.py`

`tests/test_kxbtc15m_decision_engine.py` imports `KXBTC15M_SERIES_TICKER` from `kalshi_client.py`, but the callee exports only ['FetchResult', 'KalshiClient', 'KalshiClientConfig', 'NormalizedMarket', 'is_btc_related_text', 'liquidity_score', 'mid_prob', 'normalize_market', 'parse_cf_brti_payload', 'sign_kalshi_request']. Interface drift across the `tests` → `` boundary.

**Suggested fix:** Import an exported symbol from `kalshi_client.py` or add `KXBTC15M_SERIES_TICKER` to its exports.

### boundary-unknown-symbol-tests/test_kxbtc15m_decision_engine.py-_clamp_poll: Cross-boundary import of unknown symbol `_clamp_poll`

- Severity: `high`
- Confidence: `0.9`
- Status: **verified**
- Skill: `code-reviewer`
- Evidence: `tests/test_kxbtc15m_decision_engine.py`, `kxbtc15m_monitor.py`

`tests/test_kxbtc15m_decision_engine.py` imports `_clamp_poll` from `kxbtc15m_monitor.py`, but the callee exports only ['main', 'monitor_once', 'resolve_settlement_index', 'run_loop']. Interface drift across the `tests` → `` boundary.

**Suggested fix:** Import an exported symbol from `kxbtc15m_monitor.py` or add `_clamp_poll` to its exports.

### boundary-unknown-symbol-tests/test_kxbtc15m_decision_engine.py-_clamp_poll-2: Cross-boundary import of unknown symbol `_clamp_poll`

- Severity: `high`
- Confidence: `0.9`
- Status: **verified**
- Skill: `code-reviewer`
- Evidence: `tests/test_kxbtc15m_decision_engine.py`, `kxbtc15m_monitor.py`

`tests/test_kxbtc15m_decision_engine.py` imports `_clamp_poll` from `kxbtc15m_monitor.py`, but the callee exports only ['main', 'monitor_once', 'resolve_settlement_index', 'run_loop']. Interface drift across the `tests` → `` boundary.

**Suggested fix:** Import an exported symbol from `kxbtc15m_monitor.py` or add `_clamp_poll` to its exports.

### noise-style-nit: Style nit without evidence

- Severity: `low`
- Confidence: `0.2`
- Status: **discarded**
- Skill: `code-reviewer`
- Evidence: _none_

Placeholder low-signal nit used to exercise discard rules.

_Discard reason:_ `missing_evidence_paths`

## Provenance

```json
{
  "boundary": {
    "candidates": 7,
    "enabled": true,
    "notes": [
      "boundary check: 22 file(s) checked against inode store"
    ]
  },
  "candidates_source": "specialists+boundary",
  "github_review_posted": false,
  "hermetic": true,
  "invoke_model": false,
  "pipeline": "northstar.review.v1"
}
```
