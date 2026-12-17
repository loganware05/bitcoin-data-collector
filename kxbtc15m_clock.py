"""Read-only UTC consensus for future research operators. No OS adjustments."""

from dataclasses import dataclass, asdict
from decimal import Decimal, InvalidOperation
import json
import os
import stat
import subprocess
import threading
import time

HOSTS = {
    "apple": "time.apple.com",
    "cloudflare": "time.cloudflare.com",
    "google": "time.google.com",
}
TTL = 900


@dataclass(frozen=True)
class Probe:
    source: str
    duration_ms: int
    state: str
    offset: float | None = None
    uncertainty: float | None = None


@dataclass(frozen=True)
class Round:
    probes: tuple[Probe, ...]
    spread: float | None
    offset: float | None
    reason: str

    @property
    def accepted(self):
        return sum(p.state == "ok" for p in self.probes)


def parse(source, elapsed, output):
    try:
        fields = output.decode("ascii").split()
        offset, error = Decimal(fields[0]), Decimal(fields[2])
        if (
            not offset.is_finite()
            or not error.is_finite()
            or abs(offset) >= 1
            or not 0 <= error < Decimal(".15")
        ):
            return Probe(source, elapsed, "quality")
        return Probe(source, elapsed, "ok", float(offset), float(error))
    except (InvalidOperation, UnicodeError, IndexError, ValueError, ArithmeticError):
        return Probe(source, elapsed, "parse")


def consensus(probes):
    if sorted(p.source for p in probes) != sorted(HOSTS):
        raise ValueError("expected one probe per provider")
    offsets = sorted(Decimal(str(p.offset)) for p in probes if p.state == "ok")
    spread = offsets[-1] - offsets[0] if len(offsets) > 1 else None
    if spread is None:
        return Round(tuple(probes), None, None, "insufficient")
    if spread >= Decimal(".04"):
        return Round(tuple(probes), float(spread), None, "disagreement")
    median = offsets[1] if len(offsets) == 3 else sum(offsets) / 2
    return Round(tuple(probes), float(spread), float(median), "ok")


def probe_round(*, monotonic=time.monotonic, launch=subprocess.Popen, wait=time.sleep):
    """Start all children before waiting. Only accept completions observed before deadline."""
    start = monotonic()
    deadline = start + 4
    active = {}
    results = {}

    def elapsed():
        return round((monotonic() - start) * 1000)

    try:
        for key, host in HOSTS.items():
            try:
                active[key] = launch(
                    ["/usr/bin/sntp", "-t", "2", host],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    stdin=subprocess.DEVNULL,
                    env={"LC_ALL": "C"},
                )
            except OSError:
                results[key] = Probe(key, elapsed(), "process")
        while active and monotonic() < deadline:
            for key, child in tuple(active.items()):
                if child.poll() is None:
                    continue
                output, _ = child.communicate()
                if monotonic() >= deadline:
                    break
                results[key] = (
                    Probe(key, elapsed(), "process")
                    if child.returncode
                    else parse(key, elapsed(), output)
                )
                del active[key]
            if active:
                wait(max(0, min(0.01, deadline - monotonic())))
    finally:
        for key, child in active.items():
            child.kill()
            results[key] = Probe(key, elapsed(), "deadline")
        for child in active.values():
            child.communicate()
    return consensus([results[key] for key in HOSTS])


def audit(path, event):
    """Caller supplies a private run directory. Reject links and nonprivate files."""
    fd = os.open(
        path,
        os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
        0o600,
    )
    with os.fdopen(fd, "wb") as stream:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_nlink != 1
            or info.st_mode & 0o077
        ):
            raise OSError("unsafe clock audit")
        line = json.dumps(dict(version=1, **event), allow_nan=False).encode() + b"\n"
        if len(line) > 4096:
            raise ValueError("oversize clock event")
        stream.write(line)
        stream.flush()
        os.fsync(fd)


class Sampler:
    def __init__(self, path, *, probe=probe_round, monotonic=time.monotonic):
        self.path = path
        self.probe = probe
        self.monotonic = monotonic
        self.lock = threading.Lock()
        self.number = 0

    def sample(self, wall, last_good=None):
        if not self.lock.acquire(False):
            raise RuntimeError("overlapping clock round")
        try:
            self.number += 1
            result = self.probe()
            at = self.monotonic()
            audit(
                self.path,
                dict(
                    kind="round",
                    number=self.number,
                    wall=wall().isoformat(),
                    age_s=(
                        0
                        if result.offset is not None
                        else None if last_good is None else at - last_good
                    ),
                    **asdict(result)
                ),
            )
            return at, result
        finally:
            self.lock.release()
