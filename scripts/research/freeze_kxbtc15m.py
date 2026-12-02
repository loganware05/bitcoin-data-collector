"""Freeze dated offline market ticks, retaining content and a reproducible digest."""

import argparse
import gzip
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def freeze(source, output):
    files = sorted(
        p
        for p in source.glob("kxbtc15m_tick_*.json")
        if p.name <= "kxbtc15m_tick_20261201T235959Z.json"
    )
    digest = hashlib.sha256()

    def read(path):
        data = path.read_bytes()
        return path.name, hashlib.sha256(data).hexdigest(), json.loads(data)

    with gzip.open(output, "wt") as stream, ThreadPoolExecutor(12) as pool:
        for name, checksum, payload in pool.map(read, files):
            digest.update(f"{checksum}  {name}\n".encode())
            stream.write(
                json.dumps([name, checksum, payload], separators=(",", ":")) + "\n"
            )
    print(len(files), digest.hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    freeze(args.source, args.output)
