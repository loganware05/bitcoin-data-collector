import json
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock
import pytest
import kxbtc15m_monitor as monitor
from kalshi_client import FetchResult, normalize_market
from kxbtc15m_index_provider import signed_brti
import kxbtc15m_label_history as hist

RAW = json.loads(
    (Path(__file__).parent / "fixtures/kxbtc15m/market_pack.json").read_text()
)["markets"][0]
NOW = datetime.fromisoformat(RAW["updated_time"])
START = NOW - timedelta(hours=1)
END = NOW + timedelta(hours=1)


def tick(folder, mp, now=NOW, ticker=None):
    raw = dict(
        RAW,
        quote_time=now.isoformat(),
        yes_bid_size_fp=5,
        yes_ask_size_fp=5,
        open_time=(now - timedelta(minutes=5)).isoformat(),
        close_time=(now + timedelta(minutes=10)).isoformat(),
        ticker=ticker or RAW["ticker"],
        event_ticker=ticker or RAW["event_ticker"],
        updated_time=now.isoformat(),
    )
    client = Mock()
    client.fetch_kxbtc15m_markets.return_value = FetchResult(
        [normalize_market(raw)], [], True
    )
    client.fetch_cf_brti_observation.return_value = signed_brti(
        {
            "data": {
                "payload": {"id": "BRTI", "value": 65586.65, "time": now.isoformat()}
            }
        },
        now,
    )
    mp.delenv("KXBTC15M_CAPTURE_DEPTH", raising=False)
    mp.setattr(monitor, "datetime", Mock(now=lambda tz: now))
    row = monitor.monitor_once(client, output_dir=folder)[0]
    assert hist.verified(row)
    close = now + timedelta(minutes=10)
    return dict(
        ticker=raw["ticker"],
        series_ticker="KXBTC15M",
        status="finalized",
        close_time=close.isoformat(),
        floor_strike=row["target_price"],
        expiration_value=66000,
        result="yes",
        finalized_at=(close + timedelta(seconds=10)).isoformat(),
    )


def harvest(*items, at=END - timedelta(seconds=1)):
    return hist.pages(lambda cursor: (list(items), None, at))


def test_paging():
    assert harvest().state == "empty"
    assert hist.pages(lambda c: ([{}], "a", END), 1).state == "page_limit"
    assert hist.pages(lambda c: ([{}], "a", END)).state == "repeated_cursor"

    def fetch(c):
        if c:
            raise OSError
        return [{}], "a", END

    assert hist.pages(fetch).state == "partial"
    assert hist.pages(lambda c: fetch(True)).state == "request_failed"


def test_overlap_and_rotation(tmp_path, monkeypatch):
    a, b = tmp_path / "a", tmp_path / "b"
    m = tick(a, monkeypatch)
    tick(b, monkeypatch)
    with hist.history(tmp_path / "state") as db:
        hist.stage_legacy(db, [m])

        def run(h):
            return hist.refresh(db, dict(local=a, external=b), h, START, END)

        assert run(harvest())["combined"]["matched_contracts"] == 0
        r = run(harvest(m, m))
        assert r["cached"] == {"local": 1, "external": 1}
        assert (
            r["combined"]["matched_contracts"]
            == r["combined"]["verified_observations"]
            == 1
        )
        assert (
            run(harvest(dict(m, ticker="KXBTC15M-OTHER")))["combined"][
                "matched_contracts"
            ]
            == 1
        )
        r = run(harvest(dict(m, expiration_value=64000, result="no")))
        assert (
            r["combined"]["conflicts"] == 1 and not r["combined"]["matched_contracts"]
        )
        assert hist.reconcile(db, 2, START, "local")["matched_contracts"] == 1
        assert db.execute("select count(*) from versions").fetchone() == (1,)


def test_deadline_conflicts_and_rollback(tmp_path, monkeypatch):
    a = tmp_path / "a"
    m = tick(a, monkeypatch)
    with hist.history(tmp_path / "state") as db:

        def run(h):
            return hist.refresh(db, dict(local=a), h, START, END)

        assert run(harvest(dict(m, result="no")))["rejected_facts"] == 1
        assert run(harvest(m, at=END))["combined"]["matched_contracts"] == 0
        assert run(harvest(dict(m, floor_strike=1)))["combined"]["conflicts"] == 1
        monkeypatch.setattr(hist, "scan", Mock(side_effect=OSError))
        with pytest.raises(OSError):
            run(harvest(m))
        assert db.execute("select count(*) from generations").fetchone() == (3,)


@pytest.mark.parametrize("count,markets", [(564, 33), (43, 18)])
def test_tick_count_does_not_multiply_outcomes(tmp_path, monkeypatch, count, markets):
    root = tmp_path / "ticks"
    facts = [
        tick(root, monkeypatch, NOW + hist.STEP * i, f"KXBTC15M-TEST{i}")
        for i in range(markets)
    ]
    files = list(root.glob("*.json"))
    for i in range(count - markets):
        (root / f"kxbtc15m_tick_repeat{i}.json").write_bytes(
            files[i % markets].read_bytes()
        )
    cutoff = END + hist.STEP * markets
    with hist.history(tmp_path / "state") as db:
        h = harvest(*facts, at=cutoff - timedelta(seconds=1))
        r = hist.refresh(db, {"local": root}, h, START, cutoff)["combined"]
        assert r["verified_ticks_before_dedup"] == count
        assert r["matched_contracts"] == markets
        assert hist.reconcile(db, 1, START) == r


def test_conflicting_identity_and_repair(tmp_path, monkeypatch):
    a, b = tmp_path / "a", tmp_path / "b"
    m = tick(a, monkeypatch)
    tick(b, monkeypatch)
    p = next(b.glob("*.json"))
    original = p.read_bytes()
    d = json.loads(original)
    d["decisions"][0]["target_price"] += 1
    p.write_text(json.dumps(d))
    with hist.history(tmp_path / "state") as db:

        def run():
            return hist.refresh(db, dict(local=a, external=b), harvest(m), START, END)[
                "combined"
            ]

        assert run()["conflicting_observations"] == 1
        p.write_bytes(b"")
        run()
        p.write_bytes(original)
        assert run()["matched_contracts"] == 1
        assert db.execute(
            "select reason from inventory where generation=2 and root='external'"
        ).fetchone() == ("empty",)


def test_untrusted_export_never_matches(tmp_path, monkeypatch):
    a = tmp_path / "a"
    m = tick(a, monkeypatch)
    with hist.history(tmp_path / "state") as db:
        hist.stage_legacy(db, [m, m])
        assert db.execute("select count(*) from imports").fetchone() == (1,)
        for fact in [
            dict(m, ticker="KXBTC15M-OTHER"),
            dict(m, close_time=NOW.isoformat()),
            dict(m, finalized_at=None),
        ]:
            r = hist.refresh(db, dict(local=a), harvest(fact), START, END)
            assert r["combined"]["matched_contracts"] == 0
