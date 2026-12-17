"""Read paper ticks without traversing links. Strict callers never silently skip a file."""

from dataclasses import dataclass
import hashlib
import json
import os
import math
from pathlib import Path
import stat

LIMIT = 128 * 1024


@dataclass(frozen=True)
class Tick:
    name: str
    size: int | None = None
    digest: str | None = None
    payload: dict | None = None
    reason: str | None = None
    fingerprint: str | None = None


def _stamp(s):
    return f"{s.st_dev}:{s.st_ino}:{s.st_size}:{s.st_mtime_ns}:{s.st_ctime_ns}"


def _object(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("duplicate keys")
    return result


def _number(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("nonfinite")
    return value


def _invalid(_):
    raise ValueError("nonfinite")


def _read(directory, name, operational, known):
    before = os.stat(name, dir_fd=directory, follow_symlinks=False)
    size = before.st_size
    if not stat.S_ISREG(before.st_mode):
        return Tick(
            name,
            size,
            reason="symlink" if stat.S_ISLNK(before.st_mode) else "nonregular",
        )
    if size > LIMIT:
        return Tick(name, size, reason="oversized")
    stamp = _stamp(before)
    if known and known(name, stamp):
        return Tick(name, size, fingerprint=stamp)
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, "rb") as stream:
        if _stamp(os.fstat(fd)) != stamp:
            return Tick(name, size, reason="changing")
        raw = stream.read(LIMIT + 1)
        after = os.stat(name, dir_fd=directory, follow_symlinks=False)
        if len(raw) != size or _stamp(after) != stamp or _stamp(os.fstat(fd)) != stamp:
            return Tick(name, size, reason="changing")
    digest = hashlib.sha256(raw).hexdigest()
    try:
        data = json.loads(
            raw.decode("utf8"),
            object_pairs_hook=_object,
            parse_float=_number,
            parse_constant=_invalid,
        )
    except (ValueError, RecursionError):
        return Tick(name, size, digest, reason="malformed" if raw else "empty")
    rows = data.get("decisions") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        return Tick(name, size, digest, reason="schema")
    if operational:
        if data.get("series") != "KXBTC15M":
            return Tick(name, size, digest, reason="series")
        if (
            data.get("approved_for_execution") is not False
            or type(data.get("count")) is not int
            or data["count"] != len(rows)
            or not isinstance(data.get("timestamp"), str)
            or any(
                not isinstance(row.get("contract_ticker"), str)
                or not row["contract_ticker"].startswith("KXBTC15M-")
                for row in rows
            )
        ):
            return Tick(name, size, digest, reason="schema")
    return Tick(name, size, digest, data, fingerprint=stamp)


def scan(root: Path, *, known=None, strict=False):
    """Stream records. The empty name denotes a root-level failure. Cache successes only."""
    try:
        if root.resolve(strict=True) != root.absolute():
            raise OSError("indirect root")
        directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            names = sorted(os.listdir(directory))
            for name in names:
                if not name.startswith("kxbtc15m_tick_") or not name.endswith(".json"):
                    continue
                try:
                    item = _read(directory, name, not strict, known)
                except OSError:
                    if strict:
                        raise
                    item = Tick(name, reason="unreadable")
                if strict and item.reason:
                    raise ValueError(f"invalid tick: {item.reason}")
                yield item
            if not os.path.samestat(os.fstat(directory), root.stat()):
                raise OSError("root replaced")
        finally:
            os.close(directory)
    except (OSError, RuntimeError):
        if strict:
            raise
        yield Tick("", reason="root_unavailable")


def strict_ticks(root):
    if root.is_dir():
        for tick in scan(root, strict=True):
            yield tick.name, tick.payload
