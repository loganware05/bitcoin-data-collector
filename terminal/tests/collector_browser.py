"""Exercise the production server with actual Python decisions and synthetic market inputs."""
import json
import os
import socket
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

TERMINAL = Path(__file__).resolve().parents[1]
ROOT = TERMINAL.parent
sys.path.insert(0, str(ROOT))
from kxbtc15m_decision_engine import decide_from_raw_market  # noqa: E402

CLOCK = datetime(2026, 11, 14, 15, 23, 0, tzinfo=UTC)
NOW = int(CLOCK.timestamp() * 1000)


def write_tick(directory, age, price):
    market = json.loads((ROOT / 'tests/fixtures/kxbtc15m/market_pack.json').read_text())['markets'][0]
    when = CLOCK - timedelta(seconds=age)
    report = decide_from_raw_market(
        market, settlement_index=price, settlement_index_source='fixture',
        now=when, annualized_volatility=0.4,
    )
    tick = dict(timestamp=when.isoformat(), series='KXBTC15M', count=1,
                decisions=[report], approved_for_execution=False)
    file = directory / when.strftime('kxbtc15m_tick_%Y%m%dT%H%M%SZ.json')
    file.write_text(json.dumps(tick))
    return file


def exercise(base, temp, ticks, evidence, public):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
        page = browser.new_page(viewport={'width': 1440, 'height': 960})
        errors = []
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        page.add_init_script(f'Date.now = () => {NOW}')
        page.goto(base)
        expect(page.get_by_text('Local monitor', exact=True)).to_be_visible()
        expect(page.get_by_test_id('settlement-reference')).to_have_text('$65,620.00')
        expect(page.get_by_test_id('demo-badge')).to_have_count(0)
        if public:
            expect(page.get_by_test_id('spot-price')).to_have_text('$65,623.25')
            expect(page.get_by_role('table', name='YES bid depth')).to_contain_text('48¢')
            expect(page.get_by_role('table', name='NO bid depth')).to_contain_text('46¢')
            tape = page.get_by_role('region', name='Public trade tape')
            expect(tape).to_contain_text('13')
            tape.get_by_role('button', name='Coinbase BTC-USD').click()
            expect(tape).to_contain_text('0.00003214')
            expect(tape).to_contain_text('BUY')
            tape.get_by_role('button', name='Kalshi').click()
            page.get_by_role('button', name='Settlement samples').click()
            expect(page.get_by_text('Settlement reference · sampled')).to_be_visible()
            page.get_by_role('button', name='Coinbase BTC-USD · 1m').click()
            expect(page.get_by_role('region', name='1-minute BTC candlestick chart')).to_be_visible()
        else:
            expect(page.get_by_test_id('spot-price')).to_have_text('Unavailable')
            expect(page.get_by_text('Offline · Public feeds disabled')).to_be_visible()
        expect(page.get_by_test_id('displayed-recommendation')).to_have_text('NO TRADE')
        expect(page.get_by_text('Decision stale', exact=True).first).to_be_visible()
        # A new report must appear without reloading the page.
        latest = write_tick(ticks, 0, 65625.15)
        expect(page.get_by_test_id('settlement-reference')).to_have_text('$65,625.15', timeout=20000)
        page.get_by_role('button', name='Inspect evidence').click()
        expect(page.get_by_role('dialog')).to_be_visible()
        page.keyboard.press('Escape')
        expect(page.get_by_role('dialog')).to_have_count(0)
        page.mouse.move(0, 0)
        page.evaluate('window.scrollTo(0, 0)')
        page.screenshot(path=evidence / 'connected.png', full_page=True)
        page.set_viewport_size({'width': 390, 'height': 844})
        expect(page.get_by_text('KXBTC15M-26NOV141530-T65586.65', exact=True).first).to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.wait_for_timeout(300)
        page.screenshot(path=evidence / 'mobile.png', full_page=True)
        page.set_viewport_size({'width': 1440, 'height': 960})
        with page.expect_download() as download:
            page.get_by_role('button', name='Export selected window as JSON').click()
        artifact = temp / 'window.json'
        download.value.save_as(artifact)
        data = json.loads(artifact.read_text())
        assert data['window_decisions'][-1]['settlement_index'] == 65625.15
        if public:
            assert len(data['window_trades']) == 19
            assert data['window_candles'][-1]['time_sec'] == NOW // 1000 - 60
        else:
            assert not data['window_trades'] and not data['window_candles']
        page.get_by_role('button', name='Replay', exact=True).click()
        upload = page.get_by_test_id('local-import-input')
        upload.set_input_files(str(artifact))
        expect(page.get_by_test_id('imported-badge')).to_be_visible()
        expect(page.get_by_role('region', name='Kalshi order book')).to_have_count(0)
        expect(page.get_by_test_id('settlement-reference')).to_have_text('$65,625.15')
        upload.set_input_files([str(latest), str(sorted(ticks.iterdir())[0])])
        expect(page.get_by_text('Loaded local import', exact=False)).to_contain_text('2 decision rows')
        page.get_by_role('button', name='Terminal', exact=True).click()
        page.get_by_role('button', name='Demo', exact=True).click()
        expect(page.get_by_test_id('demo-badge')).to_be_visible()
        expect(page.get_by_test_id('settlement-reference')).to_have_text('$94,352.18')
        page.get_by_role('button', name='Connected', exact=True).click()
        expect(page.get_by_test_id('settlement-reference')).to_have_text('$65,625.15')
        if public:
            page.route('**/api/bridge/market', lambda route: route.fulfill(status=503))
            expect(page.get_by_text('Public feeds unavailable')).to_be_visible(timeout=12000)
            expect(page.get_by_text('Settlement reference · sampled')).to_be_visible()
            expect(page.get_by_test_id('settlement-reference')).to_have_text('$65,625.15')
        assert not errors, errors
        browser.close()


def main():
    evidence = Path(sys.argv[1])
    evidence.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory() as folder:
        temp = Path(folder)
        ticks = temp / 'ticks'
        ticks.mkdir()
        for i, price in enumerate([65560, 65577, 65572, 65580, 65584, 65573, 65591, 65600,
                                   65585, 65582, 65574, 65597, 65601, 65610, 65602, 65620]):
            write_tick(ticks, 270 - 15 * i, price)
        # Freeze both clocks outside application code. The last initial tick is stale.
        clock = temp / 'clock.mjs'
        clock.write_text(f'Date.now = () => {NOW};')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        base = f'http://127.0.0.1:{port}'
        public = '--feeds' in sys.argv
        env = dict(os.environ, KXBTC15M_OUTPUT_DIR=str(ticks), PORT=str(port),
                   BTC15_OFFLINE='0' if public else '1')
        server = subprocess.Popen(['node', '--import', 'tsx', '--import', clock.as_uri(),
                                   '--import', './tests/market_fixture.mjs',
                                   'server.ts', '--collector'], cwd=TERMINAL, env=env)
        try:
            deadline = monotonic() + 15
            while True:
                try:
                    with urlopen(base + '/api/bridge/status', timeout=2) as response:
                        assert json.load(response)['localCollector']
                    break
                except OSError:
                    if server.poll() is not None or monotonic() > deadline:
                        raise
                    sleep(0.1)
            before = {f: f.read_bytes() for f in ticks.iterdir()}
            exercise(base, temp, ticks, evidence, public)
            assert all(file.read_bytes() == data for file, data in before.items())
            print('PASS: monitor fixture, update, mobile, keyboard, export, replay, mode isolation')
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == '__main__':
    main()
