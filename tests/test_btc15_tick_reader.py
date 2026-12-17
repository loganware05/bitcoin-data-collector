import json
import os
import pytest
import kxbtc15m_tick_reader as reader

GOOD = json.dumps(
    dict(
        series="KXBTC15M",
        timestamp="2026-12-01T00:00:00Z",
        approved_for_execution=False,
        count=0,
        decisions=[],
    )
).encode()


def test_quarantine_preserves_sources(tmp_path):
    cases = [
        GOOD,
        b"",
        GOOD,
        b"{",
        b"\xff",
        b"[]",
        GOOD.replace(b"KXBTC15M", b"OTHER"),
        b"x" * (reader.LIMIT + 1),
    ]
    paths = []
    for i, b in enumerate(cases):
        p = tmp_path / f"kxbtc15m_tick_{i}.json"
        p.write_bytes(b)
        paths.append(p)
    (tmp_path / "kxbtc15m_tick_8.json").symlink_to(paths[0])
    assert [r.reason for r in reader.scan(tmp_path)] == [
        None,
        "empty",
        None,
        "malformed",
        "malformed",
        "schema",
        "series",
        "oversized",
        "symlink",
    ]
    assert [p.read_bytes() for p in paths] == cases
    with pytest.raises(ValueError):
        list(reader.strict_ticks(tmp_path))
    paths[1].write_bytes(GOOD)
    assert sum(bool(r.payload) for r in reader.scan(tmp_path)) == 3


def test_incomplete_and_racing(tmp_path, monkeypatch):
    missing = tmp_path / "missing"
    assert next(reader.scan(missing)).reason == "root_unavailable"
    assert not missing.exists()
    p = tmp_path / "kxbtc15m_tick_a.json"
    p.write_bytes(GOOD)

    def changed(*args):
        p.write_bytes(b"")
        return False

    assert next(reader.scan(tmp_path, known=changed)).reason == "changing"
    original = os.open

    def denied(name, *args, **kwargs):
        if name == p.name:
            raise PermissionError
        return original(name, *args, **kwargs)

    monkeypatch.setattr(os, "open", denied)
    assert next(reader.scan(tmp_path)).reason == "unreadable"
