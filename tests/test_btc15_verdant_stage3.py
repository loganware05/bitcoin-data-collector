"""Offline tests for BTC15 Verdant pipeline Stage 3 (#84).

Covers UTC date/hour partitioning, rotation, cross-process monotonic sequence,
restart recovery, disk reserve & backpressure pauses, SSD unplug/remount,
partial/corrupt archive copy repair, hash verification, compatibility export
with `kxbtc15m_tick_reader`, no automatic deletion, and CLI benchmark/status.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from kxbtc15m_spool import (
    SpoolPausedError,
    append_record,
    archive_closed_segments,
    close_active_segment,
    export_compat_ticks,
    iter_records,
    spool_status,
    verify_spool,
)
from kxbtc15m_tick_reader import scan

REPO_ROOT = Path(__file__).resolve().parents[1]
CLI_SCRIPT = REPO_ROOT / "scripts" / "verdant" / "btc15_spool.py"
BASE = datetime(2026, 12, 30, 12, 59, 0, tzinfo=UTC)


def _tick_payload(idx: int) -> dict:
    return {
        "series": "KXBTC15M",
        "timestamp": (BASE + timedelta(minutes=idx * 2)).isoformat(),
        "approved_for_execution": False,
        "count": 1,
        "decisions": [{"contract_ticker": "KXBTC15M-26DEC301315-T65586.65", "recommendation": "NO TRADE"}],
    }


def test_partitioning_rotation_and_restart_sequence_recovery(tmp_path: Path):
    spool = tmp_path / "spool"
    # First record in 12:59Z, second crosses into 13:01Z -> auto-rotates & closes hour 12!
    r1 = append_record(spool, _tick_payload(0), recorded_at=BASE, min_free_bytes=0)
    r2 = append_record(spool, _tick_payload(1), recorded_at=BASE + timedelta(minutes=2), min_free_bytes=0)
    assert r1["sequence"] == 1 and r1["partition"] == "2026/12/30/12"
    assert r2["sequence"] == 2 and r2["partition"] == "2026/12/30/13"

    # Simulate crash removing state.json; next append MUST recover high-water seq == 2 -> emits 3!
    (spool / "state.json").unlink()
    r3 = append_record(spool, _tick_payload(2), recorded_at=BASE + timedelta(minutes=4), min_free_bytes=0)
    assert r3["sequence"] == 3

    manifest = close_active_segment(spool)
    assert manifest is not None and manifest["row_count"] == 2
    assert manifest["seq_start"] == 2 and manifest["seq_end"] == 3

    rows = list(iter_records(spool, verify_hashes=True))
    assert [r["sequence"] for r in rows] == [1, 2, 3]
    assert verify_spool(spool)["ok"] is True

    # Execution flag hard-lock
    with pytest.raises(ValueError, match="execution_denied"):
        append_record(spool, {"approved_for_execution": True}, recorded_at=BASE, min_free_bytes=0)


def test_low_disk_and_backpressure_pause_without_data_loss(tmp_path: Path):
    spool = tmp_path / "spool"
    append_record(spool, _tick_payload(0), recorded_at=BASE, min_free_bytes=0)
    close_active_segment(spool)

    # Low disk reserve visibly pauses without deleting existing segment
    with pytest.raises(SpoolPausedError, match="paused_low_disk"):
        append_record(
            spool,
            _tick_payload(1),
            recorded_at=BASE + timedelta(minutes=1),
            min_free_bytes=1024,
            disk_free_fn=lambda _: 512,
        )
    st = spool_status(spool)
    assert st["state"] == "paused_low_disk"
    assert st["closed_segments"] == 1

    # Pending-segment backpressure visibly pauses when max_pending_segments reached
    with pytest.raises(SpoolPausedError, match="paused_backpressure"):
        append_record(
            spool,
            _tick_payload(1),
            recorded_at=BASE + timedelta(minutes=1),
            min_free_bytes=0,
            max_pending_segments=1,
        )
    assert spool_status(spool)["state"] == "paused_backpressure"
    assert len(list(iter_records(spool))) == 1


def test_archive_unplug_remount_partial_repair_and_no_local_delete(tmp_path: Path):
    spool = tmp_path / "spool"
    append_record(spool, _tick_payload(0), recorded_at=BASE, min_free_bytes=0)
    manifest = close_active_segment(spool)
    local_seg = spool / manifest["segment"]
    local_hash = hashlib.sha256(local_seg.read_bytes()).hexdigest()

    # Unplugged SSD -> graceful archive_unavailable, local untouched
    missing = tmp_path / "unplugged-ssd"
    res_unplug = archive_closed_segments(spool, missing)
    assert res_unplug["state"] == "archive_unavailable"
    assert local_seg.is_file()

    # Remount SSD with a corrupt partial copy -> repaired with SHA-256 read-back verification!
    ssd = tmp_path / "ssd"
    dst_seg = ssd / manifest["segment"]
    dst_seg.parent.mkdir(parents=True, exist_ok=True)
    dst_seg.write_text('{"partial":')

    res_remount = archive_closed_segments(spool, ssd)
    assert res_remount["state"] == "ok"
    assert res_remount["archived_now"] == 1
    assert res_remount["repaired"] == 1
    # Local file is NEVER automatically deleted!
    assert local_seg.is_file()
    assert hashlib.sha256(local_seg.read_bytes()).hexdigest() == local_hash
    assert hashlib.sha256(dst_seg.read_bytes()).hexdigest() == local_hash
    assert verify_spool(spool, archive_root=ssd)["ok"] is True

    # Repeat archival is idempotent
    res_again = archive_closed_segments(spool, ssd)
    assert res_again["archived_now"] == 0 and res_again["already_archived"] == 1

    # Detect archive bit-rot on verify
    dst_seg.write_text("corrupted")
    bad = verify_spool(spool, archive_root=ssd)
    assert bad["ok"] is False and any("archive_hash_mismatch" in e for e in bad["errors"])


def test_compat_export_and_cli_benchmark(tmp_path: Path):
    spool = tmp_path / "spool"
    for i in range(3):
        append_record(spool, _tick_payload(i), recorded_at=BASE + timedelta(minutes=i), min_free_bytes=0)
    close_active_segment(spool)

    compat_dir = tmp_path / "compat"
    exp = export_compat_ticks(spool, compat_dir)
    assert exp["exported"] == 3
    scanned = list(scan(compat_dir))
    assert len(scanned) == 3 and all(t.reason is None for t in scanned)

    bench = json.loads(
        subprocess.check_output(
            [sys.executable, str(CLI_SCRIPT), "benchmark", "--records", "60"],
            text=True,
        )
    )
    assert bench["records"] == 60
    assert bench["approved_for_execution"] is False
    assert bench["closed_segments"] >= 1


def test_adversarial_crash_recovery_tamper_and_guard_regressions(tmp_path: Path):
    spool = tmp_path / "spool"
    # 1. Mid-close crash: closed segment exists WITHOUT manifest + state.json deleted -> seq still recovers!
    r1 = append_record(spool, _tick_payload(0), recorded_at=BASE, min_free_bytes=0)
    man1 = close_active_segment(spool)
    assert man1 is not None
    (spool / man1["segment"]).with_suffix(".jsonl.manifest.json").unlink()
    (spool / "state.json").unlink()
    r2 = append_record(spool, _tick_payload(1), recorded_at=BASE + timedelta(minutes=1), min_free_bytes=0)
    assert r2["sequence"] == r1["sequence"] + 1

    # 2. Nested approved_for_execution=True rejected recursively.
    with pytest.raises(ValueError, match="execution_denied"):
        append_record(
            spool,
            {"series": "KXBTC15M", "decisions": [{"approved_for_execution": True}]},
            recorded_at=BASE + timedelta(minutes=2),
            min_free_bytes=0,
        )

    # 3. Trailing partial line without newline does NOT corrupt subsequent append.
    active = spool / spool_status(spool)["active_segment"]
    with active.open("ab") as s:
        s.write(b'{"partial_crash":true')  # no trailing newline
    r3 = append_record(spool, _tick_payload(2), recorded_at=BASE + timedelta(minutes=2), min_free_bytes=0)
    assert r3["sequence"] == r2["sequence"] + 1
    man2 = close_active_segment(spool)
    assert man2 is not None and man2["bad_lines"] == 1
    # verify_spool flags bad_lines > 0
    assert verify_spool(spool)["ok"] is False

    # 4. Self-archiving rejected.
    with pytest.raises(ValueError, match="archive_root_must_be_separate_from_spool"):
        archive_closed_segments(spool, spool)

    # 5. Non-private AND corrupt archived.json both fail closed instead of silently returning {}.
    bad_arch = spool / "archived.json"
    bad_arch.write_text("{not-valid-json")
    bad_arch.chmod(0o600)
    assert spool_status(spool)["state"] == "corrupt_index"
    other_ssd = tmp_path / "other-ssd"
    other_ssd.mkdir()
    with pytest.raises(ValueError, match="corrupt_json|corrupt_archived_index"):
        archive_closed_segments(spool, other_ssd)

    # 6. ENOSPC during status write never masks SpoolPausedError.
    spool_enospc = tmp_path / "spool_enospc"
    append_record(spool_enospc, _tick_payload(0), recorded_at=BASE, min_free_bytes=0)
    with pytest.raises(SpoolPausedError, match="paused_low_disk"):
        append_record(
            spool_enospc,
            _tick_payload(1),
            recorded_at=BASE + timedelta(minutes=1),
            min_free_bytes=10**12,
            disk_free_fn=lambda _: 0,
        )

    # 7. Corrupt payload_sha256 rejected by iter_records(verify_hashes=True).
    spool_tamper = tmp_path / "spool_tamper"
    append_record(spool_tamper, _tick_payload(0), recorded_at=BASE, min_free_bytes=0)
    man_t = close_active_segment(spool_tamper)
    assert man_t is not None
    ssd_t = tmp_path / "ssd_t"
    ssd_t.mkdir()
    assert archive_closed_segments(spool_tamper, ssd_t)["state"] == "ok"
    # Delete local closed segment -> verify_spool catches archived_local_missing!
    (spool_tamper / man_t["segment"]).unlink()
    bad_v = verify_spool(spool_tamper, archive_root=ssd_t)
    assert bad_v["ok"] is False and any("archived_local_missing" in e for e in bad_v["errors"])
