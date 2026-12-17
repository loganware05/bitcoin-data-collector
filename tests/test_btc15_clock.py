import json
import time
from datetime import datetime, UTC
from subprocess import Popen
import sys
import pytest
from kxbtc15m_clock import HOSTS, Sampler, parse, consensus, probe_round


def sample(*values):
    return consensus([parse(k, 3, v.encode()) for k, v in zip(HOSTS, values)])


def test_boundaries_and_audit(tmp_path):
    assert sample(".1 +/- .01", ".139 +/- 0", "bad").offset == 0.1195
    assert sample(".1 +/- .01", ".14 +/- 0", "bad").reason == "disagreement"
    assert sample(".1 +/- .01", ".101 +/- 0", ".2 +/- .01").offset is None
    for x in [
        "nan +/- 0",
        "Infinity +/- .01",
        "1 +/- 0",
        "-1 +/- 0",
        "0 +/- .15",
        "0 +/- -1",
        "private",
    ]:
        assert sample(x, ".12 +/- .01", "bad").reason == "insufficient"
    path = tmp_path / "audit"
    s = Sampler(path, probe=lambda: sample("private", ".12 +/- .01", "bad"))
    s.sample(lambda: datetime.now(UTC))
    assert (
        "private" not in path.read_text()
        and json.loads(path.read_text())["number"] == 1
    )
    path.chmod(0o644)
    with pytest.raises(OSError):
        s.sample(lambda: datetime.now(UTC))
    s.lock.acquire()
    with pytest.raises(RuntimeError):
        s.sample(None)


def test_single_deadline():
    children = []

    def launch(args, **kw):
        assert args[:3] == ["/usr/bin/sntp", "-t", "2"] and args[3] in HOSTS.values()
        p = Popen([sys.executable, "-c", "import time;time.sleep(20)"], **kw)
        children.append(p)
        return p

    start = time.monotonic()
    r = probe_round(launch=launch)
    assert time.monotonic() - start < 4.5
    assert all(p.state == "deadline" for p in r.probes)
    assert len(children) == 3 and all(c.returncode is not None for c in children)


def test_independent_failure():
    def launch(args, **kw):
        if args[-1] == HOSTS["apple"]:
            raise OSError
        return Popen([sys.executable, "-c", "print('0.1 +/- 0.02')"], **kw)

    r = probe_round(launch=launch)
    assert r.offset == 0.1 and r.probes[0].state == "process"
