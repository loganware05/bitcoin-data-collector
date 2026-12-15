"""Synthetic published exports. The worker and its private database are never needed."""
import csv
import json
from datetime import timedelta

from playwright.sync_api import expect


def publish(directory, clock, empty=False, current_signal=False):
    def stamp(t):
        return t.strftime('%Y-%m-%dT%H:%M:%SZ')

    directory.mkdir(exist_ok=True)
    current = clock.replace(minute=15, second=0)
    start = current - timedelta(hours=1)
    arms = ['original', 'timed', 'cap']
    strategies = {a: dict(signals=0, waiting=0, missed=0, open=0, closed=0, correct=0,
                          wins=0, losses=0, net=None, avg_net=None) for a in arms}
    with (directory / 'trades.csv').open('w', newline='') as file:
        out = csv.writer(file)
        out.writerow('arm ticker o strike signal side ask status reason decision received price fee outcome settled net'.split())
        for index in range(0 if empty else 5):
            opened = start + timedelta(minutes=15 * index)
            for arm in arms:
                if index == 4 and arm == 'timed' and not current_signal:
                    continue
                signal = opened + timedelta(minutes=8 if arm == 'timed' else 3)
                if index == 4 and arm == 'timed':
                    signal = opened + timedelta(minutes=7)
                side = 'no' if arm == 'timed' and index in (1, 2) else 'yes'
                outcome = ['yes', 'no', 'no', 'yes', None][index]
                settled = stamp(opened + timedelta(minutes=15, seconds=8)) if outcome else None
                missed = arm == 'cap' and index == 1
                status = 'missed' if missed else 'closed' if outcome else 'open'
                price = None if missed else 0.49 if arm == 'timed' else [0.5, 0.6, 0.51, 0.45, 0.50][index]
                counts = strategies[arm]
                counts['signals'] += 1
                counts[status] += 1
                net = None
                if status == 'closed':
                    net = round(5 * ((side == outcome) - price) - 0.1, 8)
                    counts['correct'] += int(side == outcome)
                    counts['wins'] += int(net > 0)
                    counts['losses'] += int(net < 0)
                    counts['net'] = round((counts['net'] or 0) + net, 8)
                    counts['avg_net'] = round(counts['net'] / counts['closed'], 8)
                ticker = 'KXBTC15M-26NOV141530-T65586.65' if current_signal and index == 4 else f'KXBTC15M-FIXTURE-{index}'
                out.writerow([arm, ticker, stamp(opened), 65000, stamp(signal), side,
                              0.55, status, 'above cap' if missed else None, stamp(signal + timedelta(seconds=10)),
                              stamp(signal + timedelta(seconds=11)), price, None if missed else 0.1, outcome, settled, net])
    status = dict(phase='Observing', start=stamp(start), end=stamp(start + timedelta(days=7)), updated=stamp(clock),
                  completed=4, missing=0, limited=1, last_sample=stamp(clock - timedelta(seconds=10)), strategies=strategies)
    (directory / 'status.json').write_text(json.dumps(status))


def inspect_experiment(page, base, directory, clock, evidence):
    view = page.get_by_role('region', name='Forward experiment', exact=True)
    switch = page.get_by_role('button', name='Forward experiment', exact=True)
    switch.press('Enter')
    expect(view).to_contain_text('Waiting for the first verified settlement')
    expect(view).to_contain_text('No signals recorded yet')
    publish(directory, clock)
    expect(view.get_by_role('article')).to_have_count(3, timeout=16000)
    expect(view.get_by_role('article', name='Original momentum')).to_contain_text('−$0.70', timeout=16000)
    expect(view.get_by_role('article', name='3–8 minutes left')).to_contain_text('+$9.80')
    expect(view.get_by_role('article', name='Signal-price cap')).to_contain_text('+$2.40')
    view.get_by_text('Settlement table', exact=False).press('Enter')
    expect(view.get_by_role('table')).to_contain_text('−$0.70')
    view.get_by_text('Settlement table', exact=False).press('Enter')
    view.get_by_role('button', name='Show more positions').click()
    expect(view.get_by_role('listitem')).to_have_count(14)
    choose = view.get_by_role('combobox')
    choose.select_option('cap')
    expect(view.get_by_role('listitem')).to_have_count(5)
    expect(view.get_by_role('list')).to_contain_text('above cap')
    choose.select_option('all')
    page.mouse.move(0, 0)
    for width in (1440, 390, 320):
        page.set_viewport_size({'width': width, 'height': 900})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        assert view.evaluate('node => node.scrollWidth <= node.clientWidth')
        page.get_by_role('tabpanel').screenshot(path=evidence / f'forward-{width}.png')
    page.set_viewport_size({'width': 1440, 'height': 960})
    # A mixed generation must leave the last dated values visible until the next coherent export.
    (directory / 'status.json').write_text('{}')
    expect(view.get_by_role('alert')).to_contain_text('Last successful snapshot', timeout=16000)
    expect(view.get_by_role('article', name='Signal-price cap')).to_contain_text('+$2.40')
    publish(directory, clock)
    expect(view.get_by_role('alert')).to_have_count(0, timeout=16000)
    page.get_by_role('button', name='Paper tracker', exact=True).press('Enter')
    expect(view).to_have_count(0)
    expect(page.get_by_role('region', name='Paper tracker', exact=True)).to_be_visible()
    # Start from a fresh document so late layout changes and the first fetch are covered.
    page.goto('about:blank')
    page.goto(base + '/#forward-experiment')
    expect(view).to_be_visible()
    expect(switch).to_be_focused()
    expect(view.get_by_role('article').first).to_be_in_viewport()
