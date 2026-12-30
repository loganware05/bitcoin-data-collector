#!/usr/bin/env python3
"""Stage 1 pinned isolated paper release tool for BTC15 (read-only, no live orders).

Subcommands:
  inventory    - SHA-256 inventory of a deployed checkout vs a git reference
  build        - Stage an immutable read-only pinned paper release + manifest
  verify       - Verify file list, SHA-256 hashes, and execution-denial flags
  rollback     - Atomically repoint `current` symlink to a prior verified release
  shadow-check - Run merged offline kxbtc15m_label_shadow.py on explicit inputs
  smoke        - Validate startup + rollback in an isolated temp directory

Never modifies ~/Library/LaunchAgents, live clocks, or production data roots.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MANIFEST_SCHEMA = "btc15.paper.release.v1"

INVENTORY_FILES = (
    "kxbtc15m_monitor.py",
    "kxbtc15m_decision_engine.py",
    "kxbtc15m_event_parser.py",
    "kxbtc15m_evidence.py",
    "kxbtc15m_index_provider.py",
    "kxbtc15m_market_evidence.py",
    "kxbtc15m_quotes.py",
    "kxbtc15m_trace.py",
    "kxbtc15m_settlement_labels.py",
    "kxbtc15m_live_labels.py",
    "kxbtc15m_label_history.py",
    "kxbtc15m_label_shadow.py",
    "kxbtc15m_tick_reader.py",
    "kxbtc15m_settlement_model.py",
    "kxbtc15m_clock.py",
    "kxbtc15m_depth.py",
    "kalshi_client.py",
    "scripts/verdant/kxbtc15m_monitor.sh",
    "scripts/verdant/kxbtc15m_labels.sh",
    "scripts/verdant/weekly_retrain.sh",
    "scripts/verdant/env.sh",
    "scripts/verdant/hourly_scan.sh",
    "scripts/verdant/snapshot_daemon.sh",
    "scripts/execution-gate/paper_tick_daily.sh",
    "scripts/execution-gate/paper_tick_kxbtc15m_daily.sh",
)

# Strictly allowlisted read-only/paper modules copied into an isolated release.
RELEASE_FILES = (
    "kalshi_client.py",
    "kxbtc15m_clock.py",
    "kxbtc15m_decision_engine.py",
    "kxbtc15m_depth.py",
    "kxbtc15m_event_parser.py",
    "kxbtc15m_evidence.py",
    "kxbtc15m_index_provider.py",
    "kxbtc15m_label_history.py",
    "kxbtc15m_label_shadow.py",
    "kxbtc15m_live_labels.py",
    "kxbtc15m_market_evidence.py",
    "kxbtc15m_monitor.py",
    "kxbtc15m_quotes.py",
    "kxbtc15m_settlement_labels.py",
    "kxbtc15m_settlement_model.py",
    "kxbtc15m_tick_reader.py",
    "kxbtc15m_trace.py",
    "signal_engine.py",
    "scripts/verdant/env.sh",
    "scripts/verdant/kxbtc15m_labels.sh",
    "scripts/verdant/kxbtc15m_monitor.sh",
    "requirements.txt",
)

PINNED_PACKAGES = (
    "httpx",
    "numpy",
    "pandas",
    "pyarrow",
    "python-dotenv",
    "pytest",
    "scikit-learn",
    "scipy",
    "cryptography",
)

_RELEASE_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")
_RESERVED_RELEASE_IDS = frozenset({".", "..", "current"})
_FORBIDDEN_ORDER_PATTERN = re.compile(
    r"(/portfolio/orders|/orders\b|\bplace_order\b|\bcreate_order\b|\bcancel_order\b|"
    r"\bsubmit_order\b|\bamend_order\b|\bdecrease_order\b|\bbatch_create_orders\b|"
    r"\bbatch_cancel_orders\b|['\"]approved_for_execution['\"]\s*:\s*true|"
    r"\bapproved_for_execution\s*=\s*True\b)",
    re.IGNORECASE,
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), *args],
        text=True,
        stderr=subprocess.DEVNULL,
    ).strip()


def _installed_packages() -> dict[str, str]:
    versions: dict[str, str] = {}
    for pkg in PINNED_PACKAGES:
        try:
            versions[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            versions[pkg] = "not_installed"
    return versions


def _assert_no_live_orders(release_dir: Path) -> None:
    for rel in RELEASE_FILES:
        if not rel.endswith((".py", ".sh")):
            continue
        p = release_dir / rel
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8")
        match = _FORBIDDEN_ORDER_PATTERN.search(text)
        if match:
            raise ValueError(f"forbidden live-order token {match.group(0)!r} in {rel}")


def inventory_checkout(checkout: Path, *, ref: str | None = None, repo: Path | None = None) -> dict[str, Any]:
    """Compare files in `checkout` by SHA-256 against optional git `ref` in `repo`."""
    repo = repo or checkout
    head = "unknown"
    dirty_lines: list[str] = []
    try:
        head = _git(checkout, "rev-parse", "HEAD")
        status = _git(checkout, "status", "--short")
        dirty_lines = [line for line in status.splitlines() if line.strip()]
    except (OSError, subprocess.SubprocessError):
        pass

    files: list[dict[str, Any]] = []
    for rel in INVENTORY_FILES:
        disk_path = checkout / rel
        entry: dict[str, Any] = {"path": rel, "exists": disk_path.is_file()}
        if disk_path.is_file():
            raw = disk_path.read_bytes()
            entry["sha256"] = _sha256_bytes(raw)
            entry["size_bytes"] = len(raw)
        else:
            entry["sha256"] = None
            entry["size_bytes"] = None

        if ref:
            try:
                ref_raw = subprocess.check_output(
                    ["git", "-C", str(repo), "show", f"{ref}:{rel}"],
                    stderr=subprocess.DEVNULL,
                )
                entry["ref_sha256"] = _sha256_bytes(ref_raw)
                entry["matches_ref"] = entry["sha256"] == entry["ref_sha256"]
            except (OSError, subprocess.SubprocessError):
                entry["ref_sha256"] = None
                entry["matches_ref"] = None
        files.append(entry)

    return {
        "schema": "btc15.script.inventory.v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "checkout": str(checkout),
        "head_revision": head,
        "reference": ref,
        "dirty_file_count": len(dirty_lines),
        "files": files,
        "drifted_count": sum(1 for f in files if f.get("matches_ref") is False),
        "missing_count": sum(1 for f in files if not f["exists"]),
        "approved_for_execution": False,
        "live_orders": "DENIED",
    }


def _atomic_symlink(target: Path, link_path: Path) -> None:
    tmp_link = link_path.parent / f".{link_path.name}.tmp.{os.getpid()}.{threading.get_ident()}"
    tmp_link.unlink(missing_ok=True)
    try:
        os.symlink(target.name if target.parent == link_path.parent else str(target), tmp_link)
        os.replace(tmp_link, link_path)
    finally:
        if tmp_link.is_symlink() or tmp_link.exists():
            tmp_link.unlink(missing_ok=True)


def _validate_release_id(release_id: str) -> None:
    if (
        not isinstance(release_id, str)
        or not _RELEASE_ID_RE.fullmatch(release_id)
        or release_id in _RESERVED_RELEASE_IDS
    ):
        raise ValueError(f"invalid release_id: {release_id!r}")


def _is_safe_relpath(rel: str) -> bool:
    if not isinstance(rel, str) or not rel or rel.startswith("/") or "\\" in rel:
        return False
    parts = Path(rel).parts
    return bool(parts) and all(p not in ("", ".", "..") for p in parts)


def _read_regular_inside(root: Path, rel: str) -> bytes:
    """Read `rel` strictly inside `root` without following symlinks on parent or leaf."""
    if not _is_safe_relpath(rel):
        raise ValueError(f"unsafe relative path: {rel!r}")
    resolved_root = root.resolve(strict=True)
    candidate = root / rel
    resolved_candidate = candidate.resolve(strict=True)
    resolved_candidate.relative_to(resolved_root)
    fd = os.open(candidate, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise FileNotFoundError(f"non-regular release source: {candidate}")
        return stream.read()


def _minimal_env() -> dict[str, str]:
    env = {"PYTHONDONTWRITEBYTECODE": "1", "LC_ALL": "C"}
    for key in ("PATH", "HOME", "LANG", "TMPDIR"):
        if key in os.environ:
            env[key] = os.environ[key]
    return env


def _restore_writable(root: Path) -> None:
    for dirpath, dirnames, filenames in os.walk(root):
        try:
            os.chmod(dirpath, 0o755)
        except OSError:
            pass
        for fn in filenames:
            try:
                os.chmod(Path(dirpath) / fn, 0o644)
            except OSError:
                pass


def _set_readonly(root: Path) -> None:
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        dp = Path(dirpath)
        for fn in filenames:
            fp = dp / fn
            mode = 0o555 if fn.endswith(".sh") else 0o444
            os.chmod(fp, mode)
        for dn in dirnames:
            os.chmod(dp / dn, 0o555)
    os.chmod(root, 0o555)


def build_release(
    *,
    source_repo: Path,
    dest_root: Path,
    release_id: str,
    update_current: bool = True,
) -> dict[str, Any]:
    """Build an immutable read-only isolated paper release directory."""
    _validate_release_id(release_id)
    dest_root.mkdir(parents=True, exist_ok=True)
    release_dir = dest_root / release_id
    if release_dir.exists() or release_dir.is_symlink():
        raise FileExistsError(f"release already exists: {release_dir}")

    staging = Path(tempfile.mkdtemp(prefix=f".staging-{release_id}-", dir=dest_root))
    try:
        try:
            git_rev = _git(source_repo, "rev-parse", "HEAD")
        except (OSError, subprocess.SubprocessError):
            git_rev = "unknown"

        file_hashes: dict[str, str] = {}
        file_sizes: dict[str, int] = {}
        for rel in RELEASE_FILES:
            data = _read_regular_inside(source_repo, rel)
            dst = staging / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
            file_hashes[rel] = _sha256_bytes(data)
            file_sizes[rel] = len(data)

        _assert_no_live_orders(staging)

        manifest = {
            "schema": MANIFEST_SCHEMA,
            "release_id": release_id,
            "created_at": datetime.now(UTC).isoformat(),
            "git_revision": git_rev,
            "python_version": platform.python_version(),
            "pinned_packages": _installed_packages(),
            "file_count": len(file_hashes),
            "files": file_hashes,
            "file_sizes": file_sizes,
            "approved_for_execution": False,
            "live_orders": "DENIED",
            "mode": "isolated_paper_release",
        }
        (staging / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        _set_readonly(staging)
        os.rename(staging, release_dir)
    except BaseException:
        _restore_writable(staging)
        shutil.rmtree(staging, ignore_errors=True)
        raise

    if update_current:
        _atomic_symlink(release_dir, dest_root / "current")
    return manifest


def verify_release(release_dir: Path) -> dict[str, Any]:
    """Verify release manifest, file hashes, read-only modes, absence of symlinks/extras, and execution denial."""
    errors: list[str] = []
    if release_dir.is_symlink():
        return {"ok": False, "release_dir": str(release_dir), "errors": ["release_dir_is_symlink"]}
    if not release_dir.is_dir():
        return {"ok": False, "release_dir": str(release_dir), "errors": ["release_dir_missing"]}
    manifest_path = release_dir / "manifest.json"
    if not manifest_path.is_file() or manifest_path.is_symlink():
        return {"ok": False, "release_dir": str(release_dir), "errors": ["manifest_missing"]}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"ok": False, "release_dir": str(release_dir), "errors": [f"manifest_invalid:{exc}"]}

    if not isinstance(manifest, dict):
        return {"ok": False, "release_dir": str(release_dir), "errors": ["manifest_not_object"]}
    if manifest.get("schema") != MANIFEST_SCHEMA:
        errors.append("bad_schema")
    if manifest.get("approved_for_execution") is not False:
        errors.append("execution_flag_not_false")
    if manifest.get("live_orders") != "DENIED":
        errors.append("live_orders_not_denied")

    expected = manifest.get("files")
    if not isinstance(expected, dict) or not expected:
        errors.append("empty_file_manifest")
        return {"ok": False, "release_dir": str(release_dir), "errors": errors}
    if set(expected.keys()) != set(RELEASE_FILES):
        errors.append("manifest_file_set_mismatch")

    actual_files: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(release_dir):
        dp = Path(dirpath)
        for dn in dirnames:
            sub = dp / dn
            if sub.is_symlink():
                errors.append(f"unexpected_symlink:{sub.relative_to(release_dir)}")
        for fn in filenames:
            fp = dp / fn
            rel = str(fp.relative_to(release_dir))
            if fp.is_symlink():
                errors.append(f"unexpected_symlink:{rel}")
                continue
            if rel == "manifest.json":
                continue
            actual_files.add(rel)

    for rel, expected_hash in sorted(expected.items()):
        if not _is_safe_relpath(rel):
            errors.append(f"unsafe_manifest_path:{rel}")
            continue
        fp = release_dir / rel
        if not fp.is_file() or fp.is_symlink():
            errors.append(f"missing_file:{rel}")
            continue
        st = os.lstat(fp)
        if not stat.S_ISREG(st.st_mode):
            errors.append(f"nonregular_file:{rel}")
            continue
        if st.st_mode & 0o222:
            errors.append(f"writable_file:{rel}")
        actual_hash = _sha256_file(fp)
        if actual_hash != expected_hash:
            errors.append(f"hash_mismatch:{rel}")

    extras = sorted(actual_files - set(expected))
    for rel in extras:
        errors.append(f"unexpected_file:{rel}")

    try:
        _assert_no_live_orders(release_dir)
    except ValueError as exc:
        errors.append(str(exc))

    return {
        "ok": not errors,
        "release_dir": str(release_dir),
        "release_id": manifest.get("release_id"),
        "git_revision": manifest.get("git_revision"),
        "verified_files": len(expected),
        "errors": errors,
    }


def rollback_release(dest_root: Path, target_release_id: str) -> dict[str, Any]:
    """Atomically repoint `current` to a previously built, verified release."""
    _validate_release_id(target_release_id)
    target = dest_root / target_release_id
    if target.is_symlink():
        raise ValueError(f"cannot rollback to symlink target: {target_release_id!r}")
    if target.resolve(strict=False).parent != dest_root.resolve(strict=False):
        raise ValueError(f"rollback target escapes dest_root: {target_release_id!r}")
    check = verify_release(target)
    if not check["ok"]:
        raise ValueError(f"cannot rollback to unverified release: {check['errors']}")
    previous = None
    current = dest_root / "current"
    if current.is_symlink():
        previous = os.readlink(current)
    _atomic_symlink(target, current)
    return {
        "ok": True,
        "previous_current": previous,
        "new_current": os.readlink(current),
        "verified": check,
    }


def run_shadow_check(
    *,
    release_dir: Path,
    local_dir: Path,
    external_dir: Path,
    state_dir: Path,
    pages_file: Path,
    producer: str,
    start: str,
    cutoff: str,
) -> dict[str, Any]:
    """Run the pinned release's offline `kxbtc15m_label_shadow.py` without network or secret inheritance."""
    check = verify_release(release_dir)
    if not check["ok"]:
        raise ValueError(f"release verification failed: {check['errors']}")
    script = release_dir / "kxbtc15m_label_shadow.py"
    bootstrap = (
        f"import runpy, sys; sys.path.insert(0, {str(release_dir)!r}); "
        f"sys.argv = { [str(script), '--local', str(local_dir), '--external', str(external_dir), '--state', str(state_dir), '--pages', str(pages_file), '--producer', producer, '--start', start, '--cutoff', cutoff]!r }; "
        f"runpy.run_path({str(script)!r}, run_name='__main__')"
    )
    proc = subprocess.run(
        [sys.executable, "-I", "-B", "-c", bootstrap],
        capture_output=True,
        text=True,
        env=_minimal_env(),
        timeout=60,
        check=False,
    )
    return {
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
        "release_id": check["release_id"],
    }


def run_synthetic_smoke(source_repo: Path) -> dict[str, Any]:
    """Validate isolated build, startup tick, verify, shadow check, and rollback offline."""
    with tempfile.TemporaryDirectory(prefix="btc15-stage1-smoke-") as tmp:
        root = Path(tmp)
        releases = root / "releases"
        try:
            r1 = build_release(source_repo=source_repo, dest_root=releases, release_id="gen-1")
            r2 = build_release(source_repo=source_repo, dest_root=releases, release_id="gen-2")
            v1 = verify_release(releases / "gen-1")
            v2 = verify_release(releases / "gen-2")

            # Run a single hermetic offline monitor tick inside gen-2 using no network or inherited secrets.
            tick_dir = root / "ticks"
            smoke_code = f"""
import json, sys
from pathlib import Path
sys.path.insert(0, {str((releases / 'current').resolve())!r})
from kalshi_client import normalize_market, FetchResult
from kxbtc15m_index_provider import SettlementIndexQuote
import kxbtc15m_monitor as m

raw = {{
    "ticker": "KXBTC15M-26NOV141530-T65586.65",
    "event_ticker": "KXBTC15M-26NOV141530",
    "series_ticker": "KXBTC15M",
    "status": "active",
    "open_time": "2026-11-14T15:15:00Z",
    "close_time": "2026-11-14T15:30:00Z",
    "floor_strike": 65586.65,
    "yes_bid": 48,
    "no_bid": 46,
    "yes_bid_dollars": "0.4800",
    "no_bid_dollars": "0.4600",
    "yes_ask_dollars": "0.5400",
    "no_ask_dollars": "0.5200",
    "yes_bid_size_fp": "5",
    "no_bid_size_fp": "5",
}}

class FakeClient:
    def fetch_kxbtc15m_markets(self):
        return FetchResult(markets=[normalize_market(raw)], warnings=[], api_available=True)
    def fetch_cf_brti_observation(self):
        return SettlementIndexQuote(None, "unavailable", "cf_brti_auth_missing")

reports = m.monitor_once(FakeClient(), output_dir=Path({str(tick_dir)!r}))
assert len(reports) == 1 and reports[0]["trace"]["pre_filter_captured"] is True
assert reports[0]["approved_for_execution"] is False
sidecar = Path({str(tick_dir)!r}) / "trace_v1" / "monitor_trace.jsonl"
assert sidecar.is_file()
sidecar_row = json.loads(sidecar.read_text().splitlines()[-1])
print(json.dumps({{
    "reports": len(reports),
    "trace_schema": reports[0]["trace"]["schema"],
    "sequence": sidecar_row["sequence"],
    "approved_for_execution": reports[0]["approved_for_execution"],
}}))
"""
            proc = subprocess.run(
                [sys.executable, "-I", "-B", "-c", smoke_code],
                capture_output=True,
                text=True,
                env=_minimal_env(),
                timeout=30,
                check=True,
            )
            tick_files = sorted(tick_dir.glob("kxbtc15m_tick_*.json"))
            tick_bytes = tick_files[0].stat().st_size if tick_files else 0

            rb = rollback_release(releases, "gen-1")
            current_target = os.readlink(releases / "current")
            preserved = sorted(p.name for p in releases.iterdir() if p.name != "current")

            return {
                "ok": v1["ok"] and v2["ok"] and rb["ok"] and current_target == "gen-1" and preserved == ["gen-1", "gen-2"],
                "gen1_release_id": r1["release_id"],
                "gen2_release_id": r2["release_id"],
                "startup_tick": json.loads(proc.stdout.strip()),
                "tick_bytes": tick_bytes,
                "rollback": rb,
                "preserved_generations": preserved,
            }
        finally:
            _restore_writable(releases)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)

    p_inv = sub.add_parser("inventory", help="SHA-256 inventory of a checkout")
    p_inv.add_argument("--checkout", type=Path, required=True)
    p_inv.add_argument("--ref", default=None, help="Git ref in --repo to compare against")
    p_inv.add_argument("--repo", type=Path, default=None)
    p_inv.add_argument("--out", type=Path, default=None)

    p_build = sub.add_parser("build", help="Stage an immutable read-only paper release")
    p_build.add_argument("--source-repo", type=Path, default=Path(__file__).resolve().parents[2])
    p_build.add_argument("--dest-root", type=Path, required=True)
    p_build.add_argument("--release-id", required=True)
    p_build.add_argument("--no-current", action="store_true")

    p_ver = sub.add_parser("verify", help="Verify an isolated paper release")
    p_ver.add_argument("--release-dir", type=Path, required=True)

    p_rb = sub.add_parser("rollback", help="Atomically repoint current symlink")
    p_rb.add_argument("--dest-root", type=Path, required=True)
    p_rb.add_argument("--target", required=True)

    p_sh = sub.add_parser("shadow-check", help="Run offline label shadow comparison")
    p_sh.add_argument("--release-dir", type=Path, required=True)
    p_sh.add_argument("--local", type=Path, required=True)
    p_sh.add_argument("--external", type=Path, required=True)
    p_sh.add_argument("--state", type=Path, required=True)
    p_sh.add_argument("--pages", type=Path, required=True)
    p_sh.add_argument("--producer", required=True)
    p_sh.add_argument("--start", required=True)
    p_sh.add_argument("--cutoff", required=True)

    p_sm = sub.add_parser("smoke", help="Synthetic isolated startup and rollback smoke test")
    p_sm.add_argument("--source-repo", type=Path, default=Path(__file__).resolve().parents[2])

    args = ap.parse_args(argv)
    if args.command == "inventory":
        result = inventory_checkout(args.checkout, ref=args.ref, repo=args.repo)
        text = json.dumps(result, indent=2) + "\n"
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(text, encoding="utf-8")
        print(text, end="")
        return 0
    if args.command == "build":
        result = build_release(
            source_repo=args.source_repo,
            dest_root=args.dest_root,
            release_id=args.release_id,
            update_current=not args.no_current,
        )
        print(json.dumps(result, indent=2))
        return 0
    if args.command == "verify":
        result = verify_release(args.release_dir)
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1
    if args.command == "rollback":
        result = rollback_release(args.dest_root, args.target)
        print(json.dumps(result, indent=2))
        return 0
    if args.command == "shadow-check":
        result = run_shadow_check(
            release_dir=args.release_dir,
            local_dir=args.local,
            external_dir=args.external,
            state_dir=args.state,
            pages_file=args.pages,
            producer=args.producer,
            start=args.start,
            cutoff=args.cutoff,
        )
        print(json.dumps(result, indent=2))
        return result["returncode"]
    if args.command == "smoke":
        result = run_synthetic_smoke(args.source_repo)
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
