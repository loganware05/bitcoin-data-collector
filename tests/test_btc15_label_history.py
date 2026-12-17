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


@pytest.mark.parametrize(
    "days,contracts,ok", [(13, 50, False), (14, 49, False), (14, 50, True)]
)
def test_shadow_thresholds(days, contracts, ok):
    from kxbtc15m_label_shadow import reasons

    assert (
        not reasons(
            dict(
                verified_days=days,
                matched_contracts=contracts,
                conflicts=0,
                conflicting_observations=0,
            )
        )
    ) == ok


def test_publication_replay_and_failure(tmp_path, monkeypatch):
    import kxbtc15m_label_shadow as shadow

    a, b, state = tmp_path / "local", tmp_path / "external", tmp_path / "store"
    roots = dict(local=a, external=b)
    start = shadow.slot(NOW)
    end = start + timedelta(days=14)
    facts = []
    for i in range(50):
        when = NOW + timedelta(days=i % 14) + hist.STEP * (i // 14)
        facts.append(tick(a, monkeypatch, when, f"KXBTC15M-DEMO{i}"))
    tick(b, monkeypatch, NOW, "KXBTC15M-DEMO0")
    for i in range(14 * 96):
        (a / f"kxbtc15m_tick_empty{i}.json").write_text(
            json.dumps(
                dict(
                    series="KXBTC15M",
                    timestamp=(start + hist.STEP * i).isoformat(),
                    count=0,
                    decisions=[],
                    approved_for_execution=False,
                )
            )
        )
    h = harvest(*facts, at=end - timedelta(seconds=1))

    def run():
        return shadow.publish(state, roots, h, start, end, "synthetic")

    first = run()
    assert first["would_meet_floors"] and first["combined"]["matched_contracts"] == 50
    second = run()
    assert second["combined"] == first["combined"] and second["roots"] == first["roots"]
    assert second["cached"] == dict(local=1394, external=1)
    assert not shadow.read_report(state, end + timedelta(minutes=31))[
        "would_meet_floors"
    ]
    assert not shadow.read_report(state, end - timedelta(seconds=1))[
        "would_meet_floors"
    ]
    before = (state / "current.json").read_bytes()
    original = shadow.atomic_json

    def interrupt(path, data):
        if path.name == "current.json":
            raise OSError
        original(path, data)

    with monkeypatch.context() as mp:
        mp.setattr(shadow, "atomic_json", interrupt)
        with pytest.raises(OSError):
            run()
    assert (state / "current.json").read_bytes() == before
    assert not shadow.read_report(state, end)["would_meet_floors"]
    b.rename(tmp_path / "unmounted")
    degraded = run()
    assert "external_incomplete" in degraded["blocked"] and not b.exists()
    assert degraded["last_complete_cutoff"] == end.isoformat()
    (state / f"generation-{degraded['generation']}.json").write_bytes(b"{}")
    assert shadow.read_report(state, end)["blocked"] == ["unavailable"]


def test_shadow_command(tmp_path, monkeypatch):
    import subprocess, sys

    folder = tmp_path / "local"
    tick(folder, monkeypatch)
    captured = tmp_path / "pages.json"
    captured.write_text(
        json.dumps(dict(first=dict(markets=[], next=None, received=NOW.isoformat())))
    )
    cmd = [
        sys.executable,
        str(Path(hist.__file__).with_name("kxbtc15m_label_shadow.py")),
        "--local",
        str(folder),
        "--external",
        str(tmp_path / "absent"),
        "--pages",
        str(captured),
        "--state",
        str(tmp_path / "store"),
        "--start",
        NOW.replace(minute=15).isoformat(),
        "--cutoff",
        END.isoformat(),
        "--producer",
        "fixture",
    ]
    summary = json.loads(subprocess.check_output(cmd))
    assert not summary["would_meet_floors"] and not summary["approved_for_execution"]
    assert "harvest_empty" in summary["blocked"]
    assert summary["combined"]["missing_ranges"]


def test_legacy_only_and_failed_refresh(tmp_path, monkeypatch):
    import kxbtc15m_label_shadow as shadow

    a, b = tmp_path / "a", tmp_path / "b"
    m = tick(a, monkeypatch)
    tick(b, monkeypatch)
    for folder in [a, b]:
        p = next(folder.glob("*.json"))
        data = json.loads(p.read_bytes())
        del data["decisions"][0]["observation_id"]
        p.write_text(json.dumps(data))
    for h in [
        harvest(m),
        hist.pages(lambda c: ([m], "cursor", END - timedelta(seconds=1))),
    ]:
        report = shadow.publish(
            tmp_path / "out",
            dict(local=a, external=b),
            h,
            shadow.slot(NOW),
            END,
            "fixture",
        )
        assert report["combined"]["matched_contracts"] == 0
        assert report["combined"]["verified_days"] == 0
        assert report["combined"]["legacy_join_rows_across_roots"] == 2
        assert not report["would_meet_floors"]
    assert "harvest_repeated_cursor" in report["blocked"]
