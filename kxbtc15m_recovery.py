"""Opt-in future operator. Supply a pinned run, private output and independent guards."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import json
import time

from kxbtc15m_capture import discover, session
from kxbtc15m_clock import TTL, audit
from kxbtc15m_depth import atomic_json
from kxbtc15m_research import SPAN

FAILURES = {
    "insufficient",
    "disagreement",
    "expired",
    "regression",
    "discontinuity",
    "evidence",
    "guard",
}


class Pause(Exception):
    """Unwind the entire subscription, including pending index requests."""


class Finished(Exception):
    pass


class Recorder:
    """Only the operator thread changes trust or writes. Sampling runs independently."""

    def __init__(
        self,
        journal,
        sampler,
        status,
        guard,
        *,
        wall=lambda: datetime.now(UTC),
        mono=time.monotonic
    ):
        self.journal, self.sampler, self.status, self.guard = (
            journal,
            sampler,
            status,
            guard,
        )
        self.wall, self.mono = wall, mono
        self.end = journal.start + SPAN
        self.run_id = journal.meta["run_id"]
        self.last_wall, self.last_mono = wall(), mono()
        self.limit = self.last_mono + (self.end - self.last_wall).total_seconds()
        self.good = self.offset = self.last_success = self.beat = None
        self.due = self.next_status = self.last_mono
        self.accepted = self.failures = self.epoch = 0
        self.spread = self.failure = self.future = None
        self.ready = self.ended = self.paused = False
        self.state = "Checking"
        if status.exists():
            previous = json.loads(status.read_text())
            if previous["run"] != self.run_id:
                raise ValueError("run mismatch")
            if previous.get("failure") in FAILURES:
                self.failure = previous["failure"]
            self.ended = previous["state"] == "Ended"

    def publish(self, force=False):
        now = self.mono()
        if not force and now < self.next_status:
            return
        self.next_status = now + 10
        recording = self.ready and self.beat is not None and now - self.beat <= 30
        state = (
            "Ended"
            if self.ended
            else (
                "Paused"
                if self.paused
                else (
                    "Checking"
                    if not recording
                    else "Degraded" if self.failures else "Healthy"
                )
            )
        )
        try:
            if self.state != state:
                audit(
                    self.sampler.path,
                    dict(
                        kind="transition",
                        wall=self.wall().isoformat(),
                        state=state,
                        reason=self.failure,
                    ),
                )
            atomic_json(
                self.status,
                dict(
                    version=1,
                    run=self.run_id,
                    state=state,
                    recorder=(
                        "Ended"
                        if self.ended
                        else (
                            "Paused"
                            if self.paused
                            else "Recording" if recording else "Checking"
                        )
                    ),
                    updated=self.wall().isoformat(),
                    heartbeat_age=(
                        None if self.beat is None else max(0, now - self.beat)
                    ),
                    last_success=self.last_success,
                    accepted=self.accepted,
                    spread=self.spread,
                    failure=self.failure,
                    retry_s=(
                        None if self.ended else max(0, min(self.limit, self.due) - now)
                    ),
                ),
            )
        except Exception:
            self.offset = None
            self.paused = True
            raise
        self.state = state

    def invalidate(self, reason):
        self.epoch += 1
        self.failure = reason
        self.paused = True
        self.ready = False
        self.offset = self.beat = None
        self.due = min(self.due, self.mono() + 30)
        self.publish(True)
        raise Pause

    def check(self):
        wall, now = self.wall(), self.mono()
        elapsed = now - self.last_mono
        delta = (wall - self.last_wall).total_seconds()
        self.last_mono, self.last_wall = now, wall
        # Never allow a backwards step to increase the remaining duration.
        self.limit = min(self.limit, now + (self.end - wall).total_seconds())
        allowed = self.guard()
        discontinuity = (
            elapsed < 0 or delta < 0 or abs(delta - elapsed) > 0.15 or elapsed > 30
        )
        trusted = (
            self.offset is not None and 0 <= now - self.good < TTL and not discontinuity
        )
        corrected = wall + timedelta(seconds=self.offset) if trusted else None
        if (
            self.ended
            or now >= self.limit
            or wall >= self.end
            or not allowed
            or (trusted and corrected >= self.end)
        ):
            if (
                not self.ended
                and allowed
                and trusted
                and corrected >= self.end
                and self.journal.last < self.end
            ):
                self.journal.append(corrected, "end", utc_offset_s=self.offset)
            if not allowed:
                self.failure = "guard"
            self.ended = True
            self.ready = False
            self.publish(True)
            raise Finished
        if discontinuity:
            self.invalidate("discontinuity")
        if self.offset is not None and now - self.good >= TTL:
            self.invalidate("expired")
        return wall, now

    def accept(self, at, result):
        wall, now = self.check()
        self.accepted, self.spread = result.accepted, result.spread
        if result.offset is None:
            self.failure = result.reason
            self.failures += 1
            self.due = now + (30, 60, 120, 180)[min(3, self.failures - 1)]
            if self.offset is None:
                self.paused = True
        else:
            if now - at >= TTL:
                self.invalidate("expired")
            if wall + timedelta(seconds=result.offset) < self.journal.last:
                self.invalidate("regression")
            self.good, self.offset = at, result.offset
            self.last_success = wall.isoformat()
            self.due = at + 180
            self.failures = 0
            self.paused = False
        self.publish(True)

    def poll(self, pool):
        _, now = self.check()
        if self.future and self.future.done():
            future, self.future = self.future, None
            try:
                sample = future.result()
            except Exception:
                self.failure = "evidence"
                self.paused = True
                self.offset = None
                self.publish(True)
                raise
            if self.sample_epoch == self.epoch:
                self.accept(*sample)
        if self.future is None and now >= self.due:
            self.sample_epoch = self.epoch
            self.future = pool.submit(self.sampler.sample, self.wall, self.good)
        self.publish()

    def clock(self):
        wall, now = self.check()
        if self.offset is None:
            raise Pause
        stamp = wall + timedelta(seconds=self.offset)
        self.limit = min(self.limit, now + (self.end - stamp).total_seconds())
        if stamp >= self.end:
            self.ended = True
            self.publish(True)
            raise Finished
        if stamp < self.journal.last:
            self.invalidate("regression")
        return stamp

    def append(self, when, kind, **data):
        current = self.clock()
        if when < self.journal.last or when > current:
            self.invalidate("regression")
        if not self.ready and kind in ("trade", "delta", "index", "trade_gap"):
            return
        self.journal.append(when, kind, utc_offset_s=self.offset, **data)
        if kind == "snapshot":
            self.ready = True
        if kind in (
            "restart",
            "discover",
            "gap",
            "disconnect",
            "rollover",
            "sleep",
            "missing",
            "expired",
        ):
            self.ready = False
        self.beat = self.mono()
        self.publish(
            kind in ("snapshot", "restart", "disconnect", "gap", "rollover", "sleep")
        )

    def run(self, client, connect, wait=time.sleep):
        """Use bounded client calls. connect must return a fresh context-managed socket."""
        with ThreadPoolExecutor(1) as worker:

            def clock():
                self.poll(worker)
                return self.clock()

            restart = True
            try:
                while True:
                    try:
                        t = clock()
                        if restart:
                            self.append(t, "restart")
                            restart = False
                        market = discover(
                            client, self, self.end, clock=clock, pause=wait
                        )
                        if not market:
                            wait(1)
                            continue
                        with ThreadPoolExecutor(1) as quotes:
                            with connect(client, market["ticker"]) as ws:
                                session(ws, market, client, self, quotes, clock=clock)
                    except Pause:
                        restart = True
                        wait(0.25)
                    except (OSError, ValueError, KeyError, TypeError) as exc:
                        # Evidence or storage errors must never enter a reconnect loop.
                        raise RuntimeError("operator failed closed") from exc
            except Finished:
                return
