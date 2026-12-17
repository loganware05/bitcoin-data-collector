"""Exercise the production server with actual Python decisions and synthetic market inputs."""
import json
import math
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

from experiment_browser import inspect_experiment, publish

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


def write_archive(ticks):
    depth = ticks / 'depth_v1'
    depth.mkdir()
    source = json.loads(next(ticks.glob('*.json')).read_text())
    start = CLOCK.replace(minute=0)
    for i in range(60):
        if i in (9, 10, 25, 41):
            continue
        at = start + timedelta(seconds=i * 15 + 3)
        name = at.strftime('kxbtc15m_tick_%Y%m%dT%H%M%SZ.json')
        report = dict(source['decisions'][0], timestamp=at.isoformat(), contract_ticker='KXBTC15M-ARCHIVE',
                      open_time_utc=start.isoformat(), close_time_utc=(start + timedelta(minutes=15)).isoformat(),
                      settlement_index=65580 + round(30 * math.sin(i / 8), 2))
        (ticks / name).write_text(json.dumps(dict(source, timestamp=at.isoformat(), decisions=[report])))
        best = 48 + round(18 * math.sin(i / 8))
        book = {key: [[(top - j * 2) / 100, 1 + (i * 13 + j * 37) ** 2 % 850]
                      for j in range(10)] for key, top in [('yes_dollars', best), ('no_dollars', 98 - best)]}
        sample = dict(report, book_received=(at + timedelta(seconds=1)).isoformat(),
                      raw_book=dict(orderbook_fp=book))
        (depth / name).write_text(json.dumps(dict(version=1, decision_file=name, samples=[sample])))


def inspect_archive(page, evidence):
    picker = page.get_by_label('Local depth window UTC')
    picker.select_option(value=str(int(CLOCK.replace(minute=0).timestamp() * 1000)))
    heat = page.get_by_role('region', name='Liquidity heatmap')
    expect(heat).to_contain_text('56 samples')
    expect(page.get_by_role('region', name='Recorded order book')).to_contain_text('Two-sided')
    heat.get_by_role('button', name='NO bids').click()
    price = heat.get_by_label('Inspect price band')
    price.press('Home')
    price.press('ArrowRight')
    expect(heat).to_contain_text('5–10¢')
    price.press('ArrowUp')
    for _ in range(4):
        price.press('ArrowUp')
    expect(heat).to_contain_text('30–35¢')
    page.screenshot(path=evidence / 'replay.png', full_page=True)
    page.set_viewport_size({'width': 390, 'height': 844})
    page.wait_for_timeout(350)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.screenshot(path=evidence / 'replay-mobile.png', full_page=True)
    page.set_viewport_size({'width': 1440, 'height': 960})
    timeline = page.get_by_role('slider', name='Replay timeline scrubber (no look-ahead)')
    timeline.press('Home')
    expect(heat).to_contain_text('0 samples')
    expect(page.get_by_role('table', name='YES bid depth')).to_have_count(0)
    page.get_by_role('button', name='Step forward 15 seconds').click()
    expect(heat).to_contain_text('1 sample')
    page.get_by_role('button', name='Clear import').click()
    expect(heat).to_have_count(0)
    timeline.press('End')
    page.get_by_role('tab', name='Paper results').click()
    history = page.get_by_role('region', name='Closed paper history')
    expect(history).to_contain_text('2 wins')
    expect(history).to_contain_text('+$3.40')
    page.get_by_role('tabpanel').screenshot(path=evidence / 'paper.png')
    timeline.press('Home')
    expect(history).to_have_count(0)


def clock_fixture(temp, state, age=0):
    folder = temp / ('c' * 32)
    folder.mkdir(exist_ok=True)
    status = dict(version=1, run='c'*32, state=state,
                  updated=(CLOCK - timedelta(seconds=age)).isoformat(),
                  last_success=(CLOCK - timedelta(seconds=age+20)).isoformat(),
                  heartbeat_age=0, recorder='Paused' if state == 'Paused' else 'Recording',
                  accepted=3 if state == 'Healthy' else 1, spread=.004 if state == 'Healthy' else None,
                  failure=None if state == 'Healthy' else 'insufficient', retry_s=30)
    (folder / 'status.json').write_text(json.dumps(status))


def exercise(base, temp, ticks, evidence, public):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
        page = browser.new_page(viewport={'width': 1440, 'height': 960})
        errors = []
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        page.add_init_script(f'Date.now = () => {NOW}')
        clock_region = page.get_by_role('region', name='Research clock')
        if public:
            clock_fixture(temp, 'Healthy', 15)
            with urlopen(base + '/api/bridge/research-clock') as response:
                assert json.load(response)['state'] == 'Checking'
            clock_fixture(temp, 'Healthy', 10)
        page.goto(base)
        expect(page.get_by_text('Local monitor', exact=True)).to_be_visible()
        expect(page.get_by_test_id('settlement-reference')).to_have_text('$65,620.00')
        expect(page.get_by_test_id('demo-badge')).to_have_count(0)
        if public:
            expect(clock_region).to_contain_text('Healthy')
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
        toggle = page.get_by_role('switch', name='3–8 minutes left')
        if public:
            expect(toggle).to_have_attribute('aria-checked', 'false')
            publish(temp / 'experiment', CLOCK, current_signal=True)
            toggle.press('Space')
            rail = page.get_by_role('complementary', name='Paper decision engine readout')
            expect(rail.get_by_role('status')).to_contain_text('YES')
            expect(rail).to_contain_text('15:22:00 UTC · 8:00 left')
            expect(rail).to_contain_text('Signal ask 55¢')
            rail.screenshot(path=evidence / 'timed.png')
            page.set_viewport_size({'width': 390, 'height': 844})
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            rail.screenshot(path=evidence / 'timed-mobile.png')
            page.set_viewport_size({'width': 1440, 'height': 960})
            toggle.press('Enter')
            expect(page.get_by_test_id('displayed-recommendation')).to_be_visible()
            publish(temp / 'experiment', CLOCK, empty=True)
        else:
            expect(toggle).to_have_count(0)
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
            assert len(data['window_books']) == 1
            assert len(data['window_trades']) == 19
            assert data['window_candles'][-1]['time_sec'] == NOW // 1000 - 60
        else:
            assert not data['window_trades'] and not data['window_candles']
        page.get_by_role('tab', name='Paper results').click()
        tracker = page.get_by_role('region', name='Paper tracker', exact=True)
        if public:
            rows = page.get_by_role('region', name='Simulated fills and settlements')
            for label in ['Settled', 'Pending', 'Open · partial', 'No fill · price moved', '+$1.95', '−$3.05']:
                expect(rows).to_contain_text(label)
            expect(page.get_by_role('region', name='Closed paper history')).to_contain_text('−$1.10')
            page.get_by_role('tabpanel').screenshot(path=evidence / 'tracker.png')
            page.set_viewport_size({'width': 390, 'height': 844})
            page.wait_for_timeout(350)
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            expect(rows.get_by_role('list')).to_be_visible()
            expect(rows.get_by_role('list')).to_contain_text('−$3.05')
            rows.focus()
            rows.press('Home')
            page.get_by_role('tabpanel').screenshot(path=evidence / 'tracker-mobile.png')
            page.set_viewport_size({'width': 1440, 'height': 960})
        else:
            expect(tracker).to_have_count(0)
            expect(page.get_by_text('Tracker off · No ledger loaded')).to_be_visible()
        if public:
            inspect_experiment(page, base, temp / 'experiment', CLOCK, evidence)
        else:
            expect(page.get_by_text('Forward experiment')).to_have_count(0)
        page.get_by_role('button', name='Replay', exact=True).click()
        expect(page.get_by_text('Forward experiment')).to_have_count(0)
        expect(tracker).to_have_count(0)
        expect(toggle).to_have_count(0)
        expect(clock_region).to_have_count(0)
        upload = page.get_by_test_id('local-import-input')
        upload.set_input_files(str(artifact))
        expect(page.get_by_test_id('imported-badge')).to_be_visible()
        expect(page.get_by_role('region', name='Kalshi order book')).to_have_count(0)
        if public:
            expect(page.get_by_role('region', name='Recorded order book')).to_contain_text('48¢')
        expect(page.get_by_test_id('settlement-reference')).to_have_text('$65,625.15')
        upload.set_input_files([str(latest), str(sorted(ticks.glob('kxbtc15m_tick_*.json'))[-2])])
        expect(page.get_by_text('Loaded local import', exact=False)).to_contain_text('2 decision rows')
        inspect_archive(page, evidence)
        page.get_by_role('button', name='Terminal', exact=True).click()
        page.get_by_role('button', name='Demo', exact=True).click()
        expect(page.get_by_test_id('demo-badge')).to_be_visible()
        expect(clock_region).to_have_count(0)
        expect(page.get_by_text('Forward experiment')).to_have_count(0)
        expect(page.get_by_test_id('settlement-reference')).to_have_text('$94,352.18')
        page.get_by_role('button', name='Connected', exact=True).click()
        expect(page.get_by_test_id('settlement-reference')).to_have_text('$65,625.15')
        if public:
            page.route('**/api/bridge/market', lambda route: route.fulfill(status=503))
            expect(page.get_by_text('Public feeds unavailable')).to_be_visible(timeout=12000)
            expect(page.get_by_text('Settlement reference · sampled')).to_be_visible()
            expect(page.get_by_test_id('settlement-reference')).to_have_text('$65,625.15')
        if public:
            for state, age in [('Healthy', 9), ('Degraded', 5), ('Paused', 0), ('Unavailable', 35)]:
                clock_fixture(temp, 'Healthy' if state == 'Unavailable' else state, age)
                page.reload()
                expect(clock_region).to_contain_text(state)
                for width in [1440, 390]:
                    page.set_viewport_size({'width': width, 'height': 920})
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    clock_region.screenshot(path=evidence / f'clock-{state}-{width}.png')
        else:
            expect(clock_region).to_have_count(0)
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
        write_archive(ticks)
        # Freeze both clocks outside application code. The last initial tick is stale.
        clock = temp / 'clock.mjs'
        clock.write_text(f'Date.now = () => {NOW};')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        base = f'http://127.0.0.1:{port}'
        public = '--feeds' in sys.argv
        env = dict(os.environ, BTC15_CLOCK_ROOT=str(temp.resolve()), BTC15_CLOCK_RUN='c'*32,
                   KXBTC15M_OUTPUT_DIR=str(ticks), PORT=str(port),
                   BTC15_OFFLINE='0' if public else '1', BTC15_PAPER_TRACKER='1',
                   BTC15_PAPER_DIR=str(temp / 'paper'), BTC15_EXPERIMENT_DIR=str(temp / 'experiment'))
        publish(temp / 'experiment', CLOCK, empty=True)
        if public:
            subprocess.run(['node', '--import', 'tsx', 'tests/paper_fixture.ts',
                            str(temp / 'paper'), str(NOW)], cwd=TERMINAL, check=True)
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
            before = {f: f.read_bytes() for f in ticks.rglob('*.json')}
            exercise(base, temp, ticks, evidence, public)
            assert all(file.read_bytes() == data for file, data in before.items())
            assert (temp / 'paper' / 'tracker.sqlite').exists() == public
            print('PASS: monitor fixture, update, mobile, keyboard, export, replay, mode isolation')
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == '__main__':
    main()
