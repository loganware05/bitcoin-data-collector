"""Production loopback smoke test. Synthetic files, offline feeds and no ledger."""

import os
import json
import math
import socket
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from urllib.request import urlopen
from playwright.sync_api import sync_playwright, expect
from collector_browser import CLOCK, NOW, TERMINAL, write_tick


def export(reports):
    rows = []
    for i, r in enumerate(reports):
        at = r["timestamp"]

        def feature(value):
            return dict(at=at, valid=True, value=value)

        p = 0.46 + 0.005 * i + 0.08 * math.sin(i / 3)
        mid = p + 0.065 * math.sin(i / 2.7)
        c = dict(
            at=at,
            ticker=r["contract_ticker"],
            open_time=r["open_time_utc"],
            close_time=r["close_time_utc"],
            target_usd=str(r["target_price"]),
            index_source=at,
            index_received=at,
            book_source=at,
            book_received=at,
            index_usd=r["settlement_index"],
            spread=0.03,
            midpoint=mid,
            probability=p,
        )
        gap = None
        if i >= 4:
            old = rows[i - 4]["current"]
            a = 100 * (mid - old["midpoint"])
            b = 100 * (p - old["probability"])
            gap = dict(feature(a - b), market_change_pp=a, model_change_pp=b)
        context = dict(
            flow=feature(0.32),
            vwap=feature(65580 + i * 0.73),
            liquidity=dict(
                feature(0.03), yes=dict(five_ask=0.65), no=dict(five_ask=0.38)
            ),
            closing=dict(at=at, valid=False, reason="before_final_minute"),
        )
        rows.append(
            dict(
                version="btc15-indicators-v1",
                mode="observation",
                run_id="private-test",
                current=c,
                gap60=gap,
                distance_default=feature(0.54),
                distance_realized=feature(0.48),
                context_v1=context,
            )
        )
    comparisons = [
        dict(
            available_at=reports[-1]["timestamp"],
            model=f"{m}-v1",
            minutes="5–10",
            basis=b,
            contracts=24,
            missing=0.08,
            brier=0.22,
            calibration=0.04,
            net=1.75,
            drawdown=3,
            low=-0.02,
            high=0.03,
        )
        for m, b in zip("BCD", ["settlement", "early exit", "pending"])
    ]
    return dict(
        schema="btc15.research.v1",
        source="synthetic",
        observations=rows[::-1],
        comparisons=comparisons,
        secret="/private/never-send",
    )


def exercise(base, file, data, reports, folder):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        page = browser.new_page(viewport=dict(width=1440, height=1040))
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script(f"Date.now = () => {NOW}")
        page.goto(base)
        panel = page.get_by_role("region", name="Signal Research", exact=True)
        button = panel.get_by_role("button")
        button.focus()
        button.press("Enter")
        expect(panel).to_contain_text("33 / 33")
        expect(panel).to_contain_text("D-v1")
        expect(panel.get_by_role("img")).to_have_count(3)
        panel.screenshot(path=folder / "desktop.png")
        page.set_viewport_size(dict(width=390, height=844))
        page.wait_for_timeout(300)
        assert panel.evaluate(
            "e=>e.scrollWidth<=e.clientWidth && e.getBoundingClientRect().right<=innerWidth"
        )
        panel.screenshot(path=folder / "mobile.png")
        page.set_viewport_size(dict(width=1440, height=1040))
        file.write_text("invalid")
        expect(panel).to_contain_text("Disconnected", timeout=9000)
        expect(panel).not_to_contain_text("D-v1")
        file.write_text(json.dumps(data | dict(observations=data["observations"][4:])))
        expect(panel).to_contain_text("Delayed", timeout=9000)
        page.get_by_role("button", name="Demo", exact=True).click()
        expect(panel).to_contain_text("Demo · Synthetic")
        expect(panel).not_to_contain_text("D-v1")
        page.get_by_role("button", name="Replay", exact=True).click()
        bundle = file.parent / "bundle.json"
        bundle.write_text(json.dumps(dict(decisions=reports, research=data)))
        page.get_by_test_id("local-import-input").set_input_files(str(bundle))
        expect(page.get_by_test_id("imported-badge")).to_be_visible()
        timeline = page.get_by_role(
            "slider", name="Replay timeline scrubber (no look-ahead)"
        )
        timeline.press("End")
        expect(panel).to_contain_text("D-v1")
        timeline.press("Home")
        expect(panel).not_to_contain_text("D-v1")
        expect(panel).not_to_contain_text("33 / 33")
        button.press("Space")
        expect(button).to_have_attribute("aria-expanded", "false")
        assert not errors, errors
        browser.close()


def main():
    folder = Path(sys.argv[1]).resolve()
    folder.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory() as temp:
        root = Path(temp)
        ticks = root / "ticks"
        ticks.mkdir()
        reports = [
            json.loads(
                write_tick(
                    ticks,
                    480 - i * 15,
                    round(
                        65572 + 1.5 * i + 14 * math.sin(i / 3) + 5 * math.sin(i * 2), 2
                    ),
                ).read_text()
            )["decisions"][0]
            for i in range(33)
        ]
        data = export(reports)
        file = root / "research.json"
        file.write_text(json.dumps(data))
        clock = root / "clock.mjs"
        clock.write_text(f"Date.now = () => {NOW};")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        env = dict(
            os.environ,
            KXBTC15M_OUTPUT_DIR=str(ticks),
            PORT=str(port),
            BTC15_OFFLINE="1",
            BTC15_PAPER_TRACKER="0",
            BTC15_RESEARCH="1",
            BTC15_RESEARCH_FILE=str(file),
        )
        server = subprocess.Popen(
            [
                "node",
                "--import",
                "tsx",
                "--import",
                clock.as_uri(),
                "server.ts",
                "--collector",
            ],
            cwd=TERMINAL,
            env=env,
        )
        try:
            for _ in range(80):
                try:
                    with urlopen(base + "/api/bridge/research", timeout=2) as res:
                        payload = res.read()
                        assert b"private" not in payload and b"secret" not in payload
                        break
                except OSError:
                    sleep(0.15)
            else:
                raise RuntimeError("offline collector failed")
            exercise(base, file, data, reports, folder)
            print(
                "PASS: keyboard, mobile, isolation, recovery, replay, offline startup"
            )
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    main()
