"""Opt-in offline comparison. No launchd, network calls or execution gate writes."""

import argparse
from collections import Counter
from datetime import datetime, UTC, timedelta
import fcntl
import json
import os
import re
from pathlib import Path

from kxbtc15m_depth import atomic_json
from kxbtc15m_label_history import STEP, canonical, fingerprint, history, pages, refresh
from kxbtc15m_quotes import utc

SCHEMA = "btc15.labels.shadow.v1"
MAX_AGE = timedelta(minutes=30)


def slot(t):
    return t.replace(minute=t.minute // 15 * 15, second=0, microsecond=0)


def gaps(start, cutoff, seen):
    """Ranges of complete quarter hours with no parsed tick envelope."""
    ranges = []
    t = start
    while t + STEP <= cutoff:
        if t in seen:
            t += STEP
            continue
        first = t
        while t + STEP <= cutoff and t not in seen:
            t += STEP
        ranges.append([first.isoformat(), t.isoformat()])
    return ranges


def reasons(metrics):
    return [
        key
        for key, bad in [
            ("insufficient_verified_days", metrics["verified_days"] < 14),
            ("insufficient_matched_contracts", metrics["matched_contracts"] < 50),
            ("conflicts", metrics["conflicts"] or metrics["conflicting_observations"]),
        ]
        if bad
    ]


def inspect_inputs(db, run, start, cutoff, harvest):
    names = set()
    for m, received in harvest.rows:
        if isinstance(m.get("ticker"), str) and utc(received) < cutoff:
            names.add(m["ticker"])
    observed = set()
    blocked = []
    for alias, metrics in run["roots"].items():
        rejected = Counter()
        ticks = joined = files = 0
        seen = set()
        for reason, text in db.execute(
            """SELECT reason,payload FROM inventory
            LEFT JOIN versions USING(digest) WHERE generation=? AND root=?""",
            (run["generation"], alias),
        ):
            if reason:
                rejected[reason] += 1
                continue
            payload = json.loads(text)
            files += 1
            try:
                t = utc(payload["timestamp"])
            except (TypeError, ValueError, OverflowError):
                rejected["timestamp"] += 1
                continue
            if start <= t < cutoff:
                seen.add(slot(t))
                ticks += len(payload["decisions"])
                joined += sum(
                    r["contract_ticker"] in names for r in payload["decisions"]
                )
        observed.update(seen)
        if rejected or not seen:
            blocked.append(alias + "_incomplete")
        metrics.update(
            scanned_files=files,
            decision_ticks=ticks,
            legacy_join_rows=joined,
            legacy_fallback_rows=0 if joined else len(names),
            scan_cutoff=cutoff.isoformat(),
            rejected=dict(rejected),
            available="root_unavailable" not in rejected,
            scan_complete=not rejected,
            missing_ranges=gaps(start, cutoff, seen),
        )
    combined = run["combined"]
    combined["missing_ranges"] = gaps(start, cutoff, observed)
    combined["decision_ticks_across_roots"] = sum(
        x["decision_ticks"] for x in run["roots"].values()
    )
    combined["legacy_join_rows_across_roots"] = sum(
        x["legacy_join_rows"] for x in run["roots"].values()
    )
    if combined["missing_ranges"]:
        blocked.append("unknown_coverage")
    if run["rejected_facts"]:
        blocked.append("invalid_outcomes")
    if harvest.state != "exhausted" or not harvest.rows:
        blocked.append("harvest_" + harvest.state)
    if (
        harvest.rows
        and cutoff - max(utc(receipt) for _, receipt in harvest.rows) > MAX_AGE
    ):
        blocked.append("stale_harvest")
    if any(utc(receipt) >= cutoff for _, receipt in harvest.rows):
        blocked.append("outside_cutoff")
    return blocked


def read_report(folder, now):
    """Use the manifest as the only entry point. Fail closed on interrupted writes."""
    try:
        pointer = folder / "current.json"
        before = pointer.read_bytes()
        ref = json.loads(before)
        if ref["schema"] != SCHEMA or type(ref["generation"]) is not int:
            raise ValueError
        path = folder / f"generation-{ref['generation']}.json"
        if path.is_symlink() or pointer.is_symlink():
            raise ValueError
        text = path.read_text()
        data = json.loads(text)
        if (
            fingerprint(text) != ref["digest"]
            or data["generation"] != ref["generation"]
            or data["schema"] != SCHEMA
            or pointer.read_bytes() != before
        ):
            raise ValueError
        age = utc(now) - utc(data["cutoff"])
        if age < timedelta(0) or age > MAX_AGE:
            data["blocked"].append("stale_or_future")
        if (folder / "refreshing.json").exists():
            data["blocked"].append("refresh_incomplete")
        if (
            data.get("approved_for_execution") is not False
            or data.get("mode") != "offline_shadow"
            or not isinstance(data.get("blocked"), list)
        ):
            raise ValueError
        data["would_meet_floors"] = not data["blocked"]
        return data
    except (OSError, TypeError, KeyError, ValueError, OverflowError, AttributeError):
        return dict(
            would_meet_floors=False,
            approved_for_execution=False,
            blocked=["unavailable"],
        )


def publish(folder, roots, harvest, start, cutoff, producer):
    if not re.fullmatch(r"[0-9a-f]{7,64}|fixture|synthetic", producer):
        raise ValueError("supply producer commit or synthetic fixture tag")
    start, cutoff = utc(start), utc(cutoff)
    if start != slot(start) or not STEP <= cutoff - start <= timedelta(days=366):
        raise ValueError("expected an aligned start and 15 minutes to one year")
    if (
        set(roots) != {"local", "external"}
        or len({p.resolve() for p in roots.values()}) != 2
    ):
        raise ValueError("two distinct expected roots required")
    if any(folder.resolve().is_relative_to(p.resolve()) for p in roots.values()):
        raise ValueError("state must be outside tick roots")
    with history(folder) as db:
        fd = os.open(
            folder / "writer.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600
        )
        with os.fdopen(fd, "r+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            marker = folder / "refreshing.json"
            atomic_json(marker, {"cutoff": cutoff.isoformat()})
            prior = read_report(folder, cutoff)
            last = prior.get("last_complete_cutoff")
            if "cutoff" in prior and utc(prior["cutoff"]) > cutoff:
                raise ValueError("use a separate history for earlier cutoffs")
            run = refresh(db, roots, harvest, start, cutoff)
            errors = inspect_inputs(db, run, start, cutoff, harvest)
            generation = run["generation"]
            validator = fingerprint(
                "".join(
                    fingerprint(Path(__file__).with_name(name + ".py").read_text())
                    for name in (
                        "kxbtc15m_label_shadow",
                        "kxbtc15m_tick_reader",
                        "kxbtc15m_label_history",
                        "kxbtc15m_evidence",
                        "kxbtc15m_quotes",
                        "kxbtc15m_index_provider",
                    )
                )
            )
            data = dict(
                schema=SCHEMA,
                approved_for_execution=False,
                mode="offline_shadow",
                producer_revision=producer,
                validator_digest=validator,
                start=start.isoformat(),
                cutoff=cutoff.isoformat(),
                harvest=harvest.state,
                raw_fetched=len(harvest.rows),
                last_complete_cutoff=last if errors else cutoff.isoformat(),
                blocked=errors + reasons(run["combined"]),
                **run,
            )
            artifact = folder / f"generation-{generation}.json"
            if artifact.exists():
                raise FileExistsError("immutable generation")
            atomic_json(artifact, data)
            text = artifact.read_text()
            if json.loads(text) != data:
                raise ValueError("generation verification")
            atomic_json(
                folder / "current.json",
                dict(schema=SCHEMA, generation=generation, digest=fingerprint(text)),
            )
            marker.unlink()
            return read_report(folder, cutoff)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("state", "local", "external", "pages"):
        parser.add_argument("--" + arg, required=True, type=Path)
    for arg in ("start", "cutoff", "producer"):
        parser.add_argument("--" + arg, required=True)
    args = parser.parse_args()
    try:
        if args.pages.is_symlink() or not args.pages.is_file():
            raise ValueError
        captured = json.loads(args.pages.read_text())
    except (OSError, ValueError, RecursionError):
        captured = {}  # a failed first page must replace any healthy assessment

    def fetch(cursor):
        record = captured[cursor or "first"]
        return record["markets"], record["next"], record["received"]

    publish(
        args.state,
        dict(local=args.local, external=args.external),
        pages(fetch),
        args.start,
        args.cutoff,
        args.producer,
    )
    print(canonical(read_report(args.state, datetime.now(UTC))))


if __name__ == "__main__":
    main()
