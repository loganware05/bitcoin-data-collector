"""Local UTC-partitioned append-only spool for BTC15 (Stage 3, stdlib-only).

Decouples collection from external exFAT SSD latency and disconnects:
- Single writer (`writer.lock`, `O_NOFOLLOW`, `O_NONBLOCK`, `fstat` uid/mode/nlink)
- Persistent cross-process monotonic sequence (recovered even from unmanifested segments)
- Append-only JSONL segments partitioned by UTC `YYYY/MM/DD/HH`
- Atomic segment close (`fsync` file + dir + `os.replace` non-clobbering + immutable SHA-256 manifest)
- Trailing partial-line protection on append (never glues new records onto crash debris)
- Bounded disk reserve & visible pause on backpressure (no hidden drops; `ENOSPC`-safe)
- Hash-verified archival to external SSD (streamed copy + random temp + read-back SHA-256 + dir `fsync`)
- Zero automatic deletion of local or historical segments
- Compatibility reader/export validated against `kxbtc15m_tick_reader` contracts

Never enables live execution (`approved_for_execution` is always False).
"""

from __future__ import annotations

import errno
import fcntl
import gzip
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import zlib
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

from kxbtc15m_depth import atomic_json
from kxbtc15m_quotes import utc
from kxbtc15m_tick_reader import LIMIT as TICK_READER_LIMIT

SPOOL_SCHEMA = "btc15.spool.record.v1"
MANIFEST_SCHEMA = "btc15.spool.segment.v1"
DEFAULT_MIN_FREE_BYTES = 512 * 1024 * 1024  # 512 MiB reserve
DEFAULT_MAX_SEGMENT_BYTES = 8 * 1024 * 1024  # 8 MiB per segment
DEFAULT_MAX_PENDING_SEGMENTS = 168  # 7 days of hourly segments before backpressure pause
MAX_RECORD_BYTES = TICK_READER_LIMIT  # aligned with kxbtc15m_tick_reader.LIMIT (128 KiB)
MAX_ARCHIVED_INDEX_BYTES = 32 * 1024 * 1024  # 32 MiB
MAX_DECOMPRESSED_SEGMENT_BYTES = 128 * 1024 * 1024  # 128 MiB bomb cap per .jsonl.gz
GZIP_COMPRESS_LEVEL = 6
_SEG_NAME_RE = re.compile(r"^seg_\d{8}T\d{2}_\d{12}\.jsonl(\.active|\.gz)?$")


class SpoolPausedError(RuntimeError):
    """Raised when spool visibly pauses due to disk reserve or pending-segment backpressure."""

    def __init__(self, state: str, detail: str, metadata: dict[str, Any] | None = None) -> None:
        super().__init__(f"{state}: {detail}")
        self.state = state
        self.detail = detail
        self.metadata = metadata or {}


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _check_regular_fd(fd: int, path: Path, *, require_private: bool) -> os.stat_result:
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1:
        raise ValueError(f"unsafe_file:{path.name}")
    if require_private and (st.st_mode & 0o077):
        raise ValueError(f"nonprivate_file:{path.name}")
    return st


def _sha256_file(path: Path, *, require_private: bool = False) -> str:
    h = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        _check_regular_fd(fd, path, require_private=require_private)
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _fsync_dir(directory: Path) -> None:
    try:
        dfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return
    try:
        os.fsync(dfd)
    except OSError:
        # Some virtual/foreign filesystems (e.g. certain exFAT mounts) return EINVAL on dir fsync.
        pass
    finally:
        os.close(dfd)


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":"))


def _partition_for(ts: datetime) -> str:
    u = utc(ts)
    return f"{u.year:04d}/{u.month:02d}/{u.day:02d}/{u.hour:02d}"


def _assert_no_execution_approval(obj: Any) -> None:
    """Recursively reject any `approved_for_execution` key whose value is not strictly False."""
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key == "approved_for_execution" and value is not False:
                raise ValueError("execution_denied")
            _assert_no_execution_approval(value)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            _assert_no_execution_approval(item)


def _ensure_private_dir(path: Path) -> None:
    if path.is_symlink():
        raise ValueError(f"unsafe_spool_dir:{path}")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink() or path.resolve() != path.absolute():
        raise ValueError(f"unsafe_spool_dir:{path}")
    st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError(f"private_spool_dir_required:{path}")


def _read_json_strict_file(
    path: Path,
    *,
    max_bytes: int = 2 * 1024 * 1024,
    require_private: bool = True,
) -> tuple[dict[str, Any] | None, bytes | None]:
    """Read and parse JSON. Raises FileNotFoundError if absent; ValueError if corrupt/unsafe."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise ValueError(f"unreadable_json:{path.name}:{exc}") from exc
    with os.fdopen(fd, "rb") as stream:
        _check_regular_fd(fd, path, require_private=require_private)
        raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(f"json_too_large:{path.name}")
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError(f"corrupt_json:{path.name}") from exc
    if not isinstance(obj, dict):
        raise ValueError(f"json_not_object:{path.name}")
    return obj, raw


def _read_json_safe(path: Path, *, max_bytes: int = 2 * 1024 * 1024) -> dict[str, Any] | None:
    try:
        obj, _ = _read_json_strict_file(path, max_bytes=max_bytes, require_private=True)
        return obj
    except (FileNotFoundError, ValueError, OSError):
        return None


def _write_immutable_json(path: Path, payload: dict[str, Any]) -> None:
    data = (json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    tmp = path.parent / f".{path.name}.tmp.{os.getpid()}.{secrets.token_hex(8)}"
    created_tmp = False
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        created_tmp = True
        with os.fdopen(fd, "wb") as stream:
            _check_regular_fd(fd, tmp, require_private=True)
            stream.write(data)
            stream.flush()
            os.fsync(fd)
        try:
            os.link(tmp, path)
        except FileExistsError:
            existing_fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(existing_fd, "rb") as stream:
                _check_regular_fd(existing_fd, path, require_private=True)
                existing = stream.read(len(data) + 1)
            if existing != data:
                raise ValueError(f"immutable_manifest_conflict:{path.name}")
            return
        tmp.unlink(missing_ok=True)
        created_tmp = False
        _fsync_dir(path.parent)
    finally:
        if created_tmp:
            tmp.unlink(missing_ok=True)


def _default_free_bytes(path: Path) -> int:
    return shutil.disk_usage(path).free


def _open_lock(spool_dir: Path):
    _ensure_private_dir(spool_dir)
    fd = os.open(spool_dir / "writer.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    stream = os.fdopen(fd, "r+b")
    try:
        _check_regular_fd(fd, spool_dir / "writer.lock", require_private=True)
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return stream
    except BaseException:
        stream.close()
        raise


def _segment_rel(partition: str, seg_name: str) -> str:
    return f"segments/{partition}/{seg_name}"


def _validate_active_rel(spool_dir: Path, rel: Any) -> Path | None:
    if not isinstance(rel, str) or not rel or rel.startswith("/") or "\\" in rel:
        return None
    parts = Path(rel).parts
    if len(parts) < 2 or parts[0] != "segments" or any(p in ("", ".", "..") for p in parts):
        return None
    name = parts[-1]
    if not name.endswith(".active") or not _SEG_NAME_RE.fullmatch(name):
        return None
    seg_root = (spool_dir / "segments").resolve(strict=False)
    candidate = spool_dir / rel
    if candidate.is_symlink() or not candidate.is_file():
        return None
    try:
        candidate.resolve(strict=True).relative_to(seg_root)
    except (OSError, ValueError):
        return None
    return candidate


def _list_segment_files(spool_dir: Path) -> tuple[list[Path], list[Path]]:
    """Return sorted `(closed_segments, active_segments)` under `segments/` without following links."""
    seg_root = spool_dir / "segments"
    if seg_root.is_symlink() or not seg_root.is_dir():
        return [], []
    closed: list[Path] = []
    active: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(seg_root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not (Path(dirpath) / d).is_symlink())
        dp = Path(dirpath)
        for fn in sorted(filenames):
            if not _SEG_NAME_RE.fullmatch(fn):
                continue
            fp = dp / fn
            try:
                st = os.lstat(fp)
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1:
                continue
            if fn.endswith(".active"):
                active.append(fp)
            else:
                closed.append(fp)
    return sorted(closed), sorted(active)


def _drain_to_newline(stream, *, remaining_bytes: int | None = None, seg_name: str = "") -> int:
    """Drain bytes up to the next newline while respecting optional gzip byte budget."""
    consumed = 0
    while True:
        chunk_limit = 65536
        if remaining_bytes is not None:
            left = remaining_bytes - consumed
            if left <= 0:
                raise ValueError(f"decompressed_segment_too_large:{seg_name}")
            chunk_limit = min(chunk_limit, left + 1)
        chunk = stream.readline(chunk_limit)
        if not chunk:
            break
        consumed += len(chunk)
        if remaining_bytes is not None and consumed > remaining_bytes:
            raise ValueError(f"decompressed_segment_too_large:{seg_name}")
        if chunk.endswith(b"\n"):
            break
    return consumed


def _parse_segment_lines(path: Path, *, require_private: bool = True) -> tuple[list[dict[str, Any]], int]:
    """Read valid JSONL records from a `.jsonl`/`.jsonl.active`/`.jsonl.gz` segment (bounded)."""
    records: list[dict[str, Any]] = []
    bad = 0
    is_gz = path.name.endswith(".gz")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as raw_stream:
        _check_regular_fd(fd, path, require_private=require_private)
        stream: Any = (
            gzip.GzipFile(fileobj=raw_stream, mode="rb") if is_gz else raw_stream
        )
        decompressed_bytes = 0
        try:
            while True:
                raw_line = stream.readline(MAX_RECORD_BYTES + 1)
                if not raw_line:
                    break
                if is_gz:
                    decompressed_bytes += len(raw_line)
                    if decompressed_bytes > MAX_DECOMPRESSED_SEGMENT_BYTES:
                        raise ValueError(f"decompressed_segment_too_large:{path.name}")
                if len(raw_line) > MAX_RECORD_BYTES and not raw_line.endswith(b"\n"):
                    rem = (MAX_DECOMPRESSED_SEGMENT_BYTES - decompressed_bytes) if is_gz else None
                    decompressed_bytes += _drain_to_newline(
                        stream, remaining_bytes=rem, seg_name=path.name
                    )
                    bad += 1
                    continue
                if len(raw_line) > MAX_RECORD_BYTES:
                    bad += 1
                    continue
                if not raw_line.strip():
                    continue
                try:
                    obj = json.loads(raw_line.decode("utf-8"))
                    if (
                        isinstance(obj, dict)
                        and obj.get("schema") == SPOOL_SCHEMA
                        and type(obj.get("sequence")) is int
                        and obj.get("approved_for_execution") is False
                    ):
                        _assert_no_execution_approval(obj)
                        records.append(obj)
                    else:
                        bad += 1
                except (ValueError, UnicodeDecodeError):
                    bad += 1
        except (EOFError, zlib.error, OSError) as exc:
            if is_gz:
                raise ValueError(f"corrupt_gzip_segment:{path.name}") from exc
            raise
        finally:
            if is_gz:
                stream.close()
    return records, bad


def _load_archived_map(spool_dir: Path) -> dict[str, dict[str, Any]]:
    """Load `archived.json`. Missing file -> {}; corrupt/oversized file -> raise ValueError."""
    path = spool_dir / "archived.json"
    try:
        data, _ = _read_json_strict_file(path, max_bytes=MAX_ARCHIVED_INDEX_BYTES, require_private=True)
    except FileNotFoundError:
        return {}
    if data is None or not isinstance(data.get("segments"), dict):
        raise ValueError("corrupt_archived_index")
    return dict(data["segments"])


def _save_archived_map(spool_dir: Path, segments: dict[str, dict[str, Any]]) -> None:
    atomic_json(
        spool_dir / "archived.json",
        {
            "schema": "btc15.spool.archived.v1",
            "updated_utc": datetime.now(UTC).isoformat(),
            "segments": segments,
            "approved_for_execution": False,
        },
    )
    _fsync_dir(spool_dir)


def _write_status(spool_dir: Path, state: str, *, best_effort: bool = False, **extra: Any) -> dict[str, Any] | None:
    payload = {
        "schema": "btc15.spool.status.v1",
        "state": state,
        "updated_utc": datetime.now(UTC).isoformat(),
        "approved_for_execution": False,
        **extra,
    }
    try:
        atomic_json(spool_dir / "status.json", payload)
        _fsync_dir(spool_dir)
        return payload
    except OSError:
        if best_effort:
            return None
        raise


def _manifest_path(seg_path: Path) -> Path:
    return seg_path.with_suffix(seg_path.suffix + ".manifest.json")


def _ensure_trailing_newline(active_path: Path) -> bool:
    """If an active segment crashed mid-line without '\\n', append '\\n' before next record."""
    fd = os.open(active_path, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        st = _check_regular_fd(fd, active_path, require_private=True)
        if st.st_size == 0:
            return False
        os.lseek(fd, -1, os.SEEK_END)
        last = os.read(fd, 1)
        if last == b"\n":
            return False
        os.lseek(fd, 0, os.SEEK_END)
        os.write(fd, b"\n")
        os.fsync(fd)
        return True
    finally:
        os.close(fd)


def _compress_to_gzip_atomic(src: Path, dst: Path) -> tuple[str, int, str, int]:
    """Compress `src` to `dst` (`.jsonl.gz`) atomically via temp + fsync + non-clobber replace.

    Returns `(gz_sha256, gz_bytes, raw_sha256, raw_bytes)`.
    """
    if dst.exists() or dst.is_symlink():
        raise FileExistsError(f"closed_segment_already_exists:{dst.name}")
    tmp = dst.parent / f".{dst.name}.tmp.{os.getpid()}.{secrets.token_hex(8)}"
    created_tmp = False
    raw_hasher = hashlib.sha256()
    raw_bytes = 0
    try:
        src_fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(src_fd, "rb") as src_stream:
            _check_regular_fd(src_fd, src, require_private=True)
            dst_fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            created_tmp = True
            with os.fdopen(dst_fd, "wb") as dst_raw:
                _check_regular_fd(dst_fd, tmp, require_private=True)
                with gzip.GzipFile(
                    filename="",
                    mode="wb",
                    compresslevel=GZIP_COMPRESS_LEVEL,
                    fileobj=dst_raw,
                    mtime=0,
                ) as gz_out:
                    while True:
                        chunk = src_stream.read(65536)
                        if not chunk:
                            break
                        raw_hasher.update(chunk)
                        raw_bytes += len(chunk)
                        gz_out.write(chunk)
                dst_raw.flush()
                os.fsync(dst_fd)
        if raw_bytes > MAX_DECOMPRESSED_SEGMENT_BYTES:
            raise ValueError(f"decompressed_segment_too_large:{src.name}")
        os.link(tmp, dst)
        tmp.unlink(missing_ok=True)
        created_tmp = False
        _fsync_dir(dst.parent)
        gz_sha = _sha256_file(dst, require_private=True)
        gz_bytes = os.lstat(dst).st_size
        return gz_sha, gz_bytes, raw_hasher.hexdigest(), raw_bytes
    finally:
        if created_tmp:
            tmp.unlink(missing_ok=True)


def _sha256_gzip_uncompressed(path: Path, *, require_private: bool = True) -> str:
    """Stream-decompress a `.jsonl.gz` segment within the bomb cap and return its SHA-256."""
    h = hashlib.sha256()
    total = 0
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as raw_stream:
        _check_regular_fd(fd, path, require_private=require_private)
        try:
            with gzip.GzipFile(fileobj=raw_stream, mode="rb") as gz_in:
                while True:
                    chunk = gz_in.read(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_DECOMPRESSED_SEGMENT_BYTES:
                        raise ValueError(f"decompressed_segment_too_large:{path.name}")
                    h.update(chunk)
        except (EOFError, zlib.error, OSError) as exc:
            raise ValueError(f"corrupt_gzip_segment:{path.name}") from exc
    return h.hexdigest()


def _close_active_segment(
    spool_dir: Path,
    active_path: Path,
    *,
    compress_closed: bool = False,
) -> dict[str, Any] | None:
    """Atomically close one `.jsonl.active` segment without clobbering any existing closed file."""
    if not active_path.name.endswith(".active") or not _SEG_NAME_RE.fullmatch(active_path.name):
        raise ValueError(f"invalid_active_segment_name:{active_path.name}")
    if active_path.is_symlink() or not active_path.is_file():
        return None
    records, bad_lines = _parse_segment_lines(active_path)
    if not records:
        return None
    base_name = active_path.name[: -len(".active")]
    fd = os.open(active_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        _check_regular_fd(fd, active_path, require_private=True)
        os.fsync(fd)
    finally:
        os.close(fd)

    if compress_closed:
        closed_path = active_path.with_name(base_name + ".gz")
        digest, size, raw_digest, raw_size = _compress_to_gzip_atomic(active_path, closed_path)
        compression: str | None = "gzip"
    else:
        closed_path = active_path.with_name(base_name)
        if closed_path.exists() or closed_path.is_symlink():
            raise FileExistsError(f"closed_segment_already_exists:{closed_path.name}")
        os.replace(active_path, closed_path)
        _fsync_dir(closed_path.parent)
        digest = _sha256_file(closed_path, require_private=True)
        size = os.lstat(closed_path).st_size
        raw_digest = digest
        raw_size = size
        compression = None

    rel_path = str(closed_path.relative_to(spool_dir))
    partition = str(closed_path.parent.relative_to(spool_dir / "segments"))
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "segment": rel_path,
        "partition": partition,
        "compression": compression,
        "sha256": digest,
        "byte_count": size,
        "uncompressed_sha256": raw_digest,
        "uncompressed_byte_count": raw_size,
        "row_count": len(records),
        "bad_lines": bad_lines,
        "seq_start": records[0]["sequence"],
        "seq_end": records[-1]["sequence"],
        "first_ts_utc": records[0]["recorded_utc"],
        "last_ts_utc": records[-1]["recorded_utc"],
        "closed_utc": datetime.now(UTC).isoformat(),
        "approved_for_execution": False,
    }
    _write_immutable_json(_manifest_path(closed_path), manifest)
    if compress_closed:
        # Remove uncompressed active file only AFTER closed .gz + manifest are durable.
        active_path.unlink(missing_ok=True)
        _fsync_dir(active_path.parent)
    return manifest


def _tail_max_sequence(seg_path: Path) -> int | None:
    """Read the last `2 * MAX_RECORD_BYTES` of an active segment to recover `last_sequence` in O(1)."""
    if seg_path.name.endswith(".gz"):
        # Fail closed on corrupt/oversized unmanifested .gz segments rather than risking seq reuse.
        recs, _ = _parse_segment_lines(seg_path)
        return max((r["sequence"] for r in recs), default=None)
    try:
        fd = os.open(seg_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        st = _check_regular_fd(fd, seg_path, require_private=True)
        size = st.st_size
        if size <= 0:
            return None
        tail_len = min(size, 2 * MAX_RECORD_BYTES)
        os.lseek(fd, size - tail_len, os.SEEK_SET)
        chunks: list[bytes] = []
        remaining = tail_len
        while remaining > 0:
            chunk = os.read(fd, remaining)
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        data = b"".join(chunks)
    finally:
        os.close(fd)
    max_seq: int | None = None
    lines = data.split(b"\n")
    # If we started mid-file, the first slice may be partial; skip it safely.
    if size > tail_len and lines:
        lines = lines[1:]
    for raw in lines:
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if (
            isinstance(obj, dict)
            and obj.get("schema") == SPOOL_SCHEMA
            and type(obj.get("sequence")) is int
            and obj["sequence"] >= 0
        ):
            seq = obj["sequence"]
            if max_seq is None or seq > max_seq:
                max_seq = seq
    if max_seq is None and size > tail_len:
        # Rare fallback when trailing debris exceeds the tail window.
        recs, _ = _parse_segment_lines(seg_path)
        if recs:
            max_seq = max(r["sequence"] for r in recs)
    return max_seq


def _load_or_recover_state(spool_dir: Path) -> dict[str, Any]:
    state = _read_json_safe(spool_dir / "state.json") or {}
    last_seq = state.get("last_sequence", 0)
    if type(last_seq) is not int or last_seq < 0:
        last_seq = 0

    closed, active = _list_segment_files(spool_dir)
    for seg in closed:
        man = _read_json_safe(_manifest_path(seg))
        if man and type(man.get("seq_end")) is int and man["seq_end"] >= 0:
            last_seq = max(last_seq, man["seq_end"])
        else:
            # Recover sequence even when a crash occurred between rename and manifest write.
            tail_seq = _tail_max_sequence(seg)
            if tail_seq is not None:
                last_seq = max(last_seq, tail_seq)
    closed_names = {seg.name for seg in closed}
    reconciled_active: list[Path] = []
    quarantined_active: set[str] = set()
    for act in active:
        tail_seq = _tail_max_sequence(act)
        if tail_seq is not None:
            last_seq = max(last_seq, tail_seq)
        base_name = act.name[: -len(".active")]
        gz_sibling = act.with_name(base_name + ".gz")
        if gz_sibling.name in closed_names and gz_sibling.is_file() and not gz_sibling.is_symlink():
            # Reconcile partial-close crash leaving both .active and .gz on disk.
            man = _read_json_safe(_manifest_path(gz_sibling))
            rel_act = str(act.relative_to(spool_dir))
            if (
                man
                and man.get("schema") == MANIFEST_SCHEMA
                and type(man.get("seq_end")) is int
                and (tail_seq is None or tail_seq <= man["seq_end"])
                and _sha256_file(gz_sibling, require_private=True) == man.get("sha256")
                and isinstance(man.get("uncompressed_sha256"), str)
                and _sha256_gzip_uncompressed(gz_sibling, require_private=True) == man["uncompressed_sha256"]
            ):
                act.unlink(missing_ok=True)
                _fsync_dir(act.parent)
                continue
            # Missing manifest or extra records past seq_end: never append back onto this .active.
            if man is None:
                recs, bad_lines = _parse_segment_lines(act)
                raw_sha = _sha256_file(act, require_private=True)
                raw_bytes = os.lstat(act).st_size
                gz_raw_sha = _sha256_gzip_uncompressed(gz_sibling, require_private=True)
                if recs and gz_raw_sha == raw_sha:
                    gz_sha = _sha256_file(gz_sibling, require_private=True)
                    gz_bytes = os.lstat(gz_sibling).st_size
                    rel_gz = str(gz_sibling.relative_to(spool_dir))
                    partition = str(gz_sibling.parent.relative_to(spool_dir / "segments"))
                    rebuilt = {
                        "schema": MANIFEST_SCHEMA,
                        "segment": rel_gz,
                        "partition": partition,
                        "compression": "gzip",
                        "sha256": gz_sha,
                        "byte_count": gz_bytes,
                        "uncompressed_sha256": raw_sha,
                        "uncompressed_byte_count": raw_bytes,
                        "row_count": len(recs),
                        "bad_lines": bad_lines,
                        "seq_start": recs[0]["sequence"],
                        "seq_end": recs[-1]["sequence"],
                        "first_ts_utc": recs[0]["recorded_utc"],
                        "last_ts_utc": recs[-1]["recorded_utc"],
                        "closed_utc": datetime.now(UTC).isoformat(),
                        "approved_for_execution": False,
                    }
                    _write_immutable_json(_manifest_path(gz_sibling), rebuilt)
                    act.unlink(missing_ok=True)
                    _fsync_dir(act.parent)
                    continue
            quarantined_active.add(rel_act)
            continue
        reconciled_active.append(act)

    active_path = _validate_active_rel(spool_dir, state.get("active_segment"))
    active_rel = str(active_path.relative_to(spool_dir)) if active_path is not None else None
    if active_rel in quarantined_active:
        active_rel = None
    if active_rel is None and reconciled_active:
        active_rel = str(reconciled_active[-1].relative_to(spool_dir))
    return {"last_sequence": last_seq, "active_segment": active_rel}


def append_records_batch(
    spool_dir: Path,
    items: list[tuple[dict[str, Any], str | datetime | None]],
    *,
    min_free_bytes: int = DEFAULT_MIN_FREE_BYTES,
    max_segment_bytes: int = DEFAULT_MAX_SEGMENT_BYTES,
    max_pending_segments: int = DEFAULT_MAX_PENDING_SEGMENTS,
    compress_closed: bool = False,
    disk_free_fn: Callable[[Path], int] = _default_free_bytes,
) -> list[dict[str, Any]]:
    """Append a batch of records atomically with one lock/fsync per touched segment."""
    if not items:
        return []
    if compress_closed and max_segment_bytes > MAX_DECOMPRESSED_SEGMENT_BYTES:
        raise ValueError("max_segment_bytes_exceeds_decompressed_cap")
    prepared: list[tuple[dict[str, Any], datetime, str, str]] = []
    for payload, recorded_at in items:
        if not isinstance(payload, dict):
            raise ValueError("payload_must_be_dict")
        _assert_no_execution_approval(payload)
        ts_dt = utc(recorded_at or datetime.now(UTC))
        partition = _partition_for(ts_dt)
        payload_digest = _sha256_bytes(_canonical_json(payload).encode("utf-8"))
        # Pre-validate final serialized size (using a conservative seq placeholder) before any I/O.
        probe_env = {
            "schema": SPOOL_SCHEMA,
            "sequence": 10**12 - 1,
            "recorded_utc": ts_dt.isoformat(),
            "partition": partition,
            "payload_sha256": payload_digest,
            "payload": payload,
            "approved_for_execution": False,
        }
        probe_len = len((_canonical_json(probe_env) + "\n").encode("utf-8"))
        if probe_len > MAX_RECORD_BYTES:
            raise ValueError("record_too_large")
        prepared.append((payload, ts_dt, partition, payload_digest))

    envelopes: list[dict[str, Any]] = []
    with _open_lock(spool_dir):
        free_bytes = int(disk_free_fn(spool_dir))
        if free_bytes < min_free_bytes:
            meta = {"free_bytes": free_bytes, "min_free_bytes": min_free_bytes}
            _write_status(spool_dir, "paused_low_disk", best_effort=True, **meta)
            raise SpoolPausedError(
                "paused_low_disk",
                f"free_bytes={free_bytes} below reserve {min_free_bytes}",
                meta,
            )

        closed, _ = _list_segment_files(spool_dir)
        archived = _load_archived_map(spool_dir)
        pending_count = sum(
            1 for seg in closed if str(seg.relative_to(spool_dir)) not in archived
        )
        if pending_count >= max_pending_segments:
            meta = {
                "pending_segments": pending_count,
                "max_pending_segments": max_pending_segments,
            }
            _write_status(spool_dir, "paused_backpressure", best_effort=True, **meta)
            raise SpoolPausedError(
                "paused_backpressure",
                f"pending_segments={pending_count} reached cap {max_pending_segments}",
                meta,
            )

        state = _load_or_recover_state(spool_dir)
        seq = state["last_sequence"]
        active_rel = state["active_segment"]
        active_path = (spool_dir / active_rel) if active_rel else None
        cur_size = 0
        cur_partition: str | None = None
        if active_path is not None and active_path.is_file():
            cur_partition = str(active_path.parent.relative_to(spool_dir / "segments"))
            cur_size = os.lstat(active_path).st_size

        buf: list[bytes] = []

        def _flush_buf() -> None:
            nonlocal active_path, cur_size
            if not buf or active_path is None:
                return
            existed = active_path.exists()
            if existed:
                _ensure_trailing_newline(active_path)
            fd = os.open(active_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
            with os.fdopen(fd, "ab") as stream:
                _check_regular_fd(fd, active_path, require_private=True)
                stream.write(b"".join(buf))
                stream.flush()
                os.fsync(fd)
            if not existed:
                _fsync_dir(active_path.parent)
            cur_size = os.lstat(active_path).st_size
            buf.clear()

        for payload, ts_dt, partition, payload_digest in prepared:
            if active_path is not None and (cur_partition != partition or cur_size >= max_segment_bytes):
                _flush_buf()
                _close_active_segment(spool_dir, active_path, compress_closed=compress_closed)
                active_path = None
                active_rel = None
                cur_partition = None
                cur_size = 0
                pending_count += 1
                if pending_count >= max_pending_segments:
                    if envelopes:
                        atomic_json(
                            spool_dir / "state.json",
                            {
                                "last_sequence": seq,
                                "active_segment": active_rel,
                                "updated_utc": datetime.now(UTC).isoformat(),
                                "approved_for_execution": False,
                            },
                        )
                        _fsync_dir(spool_dir)
                    meta = {
                        "pending_segments": pending_count,
                        "max_pending_segments": max_pending_segments,
                        "committed_prefix": len(envelopes),
                    }
                    _write_status(spool_dir, "paused_backpressure", best_effort=True, **meta)
                    raise SpoolPausedError(
                        "paused_backpressure",
                        f"pending_segments={pending_count} reached cap {max_pending_segments}",
                        meta,
                    )

            seq += 1
            if active_path is None:
                part_dir = spool_dir / "segments" / partition
                _ensure_private_dir(part_dir)
                hour_stamp = ts_dt.strftime("%Y%m%dT%H")
                seg_name = f"seg_{hour_stamp}_{seq:012d}.jsonl.active"
                active_path = part_dir / seg_name
                active_rel = _segment_rel(partition, seg_name)
                cur_partition = partition
                cur_size = 0

            envelope = {
                "schema": SPOOL_SCHEMA,
                "sequence": seq,
                "recorded_utc": ts_dt.isoformat(),
                "partition": partition,
                "payload_sha256": payload_digest,
                "payload": payload,
                "approved_for_execution": False,
            }
            line_bytes = (_canonical_json(envelope) + "\n").encode("utf-8")
            if len(line_bytes) > MAX_RECORD_BYTES:
                raise ValueError("record_too_large")
            buf.append(line_bytes)
            cur_size += len(line_bytes)
            envelopes.append(envelope)

        _flush_buf()
        atomic_json(
            spool_dir / "state.json",
            {
                "last_sequence": seq,
                "active_segment": active_rel,
                "updated_utc": datetime.now(UTC).isoformat(),
                "approved_for_execution": False,
            },
        )
        _fsync_dir(spool_dir)
        _write_status(
            spool_dir,
            "healthy",
            last_sequence=seq,
            active_segment=active_rel,
            free_bytes=free_bytes,
            pending_segments=pending_count,
        )
    return envelopes


def append_record(
    spool_dir: Path,
    payload: dict[str, Any],
    *,
    recorded_at: str | datetime | None = None,
    min_free_bytes: int = DEFAULT_MIN_FREE_BYTES,
    max_segment_bytes: int = DEFAULT_MAX_SEGMENT_BYTES,
    max_pending_segments: int = DEFAULT_MAX_PENDING_SEGMENTS,
    compress_closed: bool = False,
    disk_free_fn: Callable[[Path], int] = _default_free_bytes,
) -> dict[str, Any]:
    """Append one record atomically to the UTC-hour-partitioned local spool."""
    if not isinstance(payload, dict):
        raise ValueError("payload_must_be_dict")
    if compress_closed and max_segment_bytes > MAX_DECOMPRESSED_SEGMENT_BYTES:
        raise ValueError("max_segment_bytes_exceeds_decompressed_cap")
    _assert_no_execution_approval(payload)

    ts_dt = utc(recorded_at or datetime.now(UTC))
    partition = _partition_for(ts_dt)

    with _open_lock(spool_dir):
        free_bytes = int(disk_free_fn(spool_dir))
        if free_bytes < min_free_bytes:
            meta = {"free_bytes": free_bytes, "min_free_bytes": min_free_bytes}
            _write_status(spool_dir, "paused_low_disk", best_effort=True, **meta)
            raise SpoolPausedError(
                "paused_low_disk",
                f"free_bytes={free_bytes} below reserve {min_free_bytes}",
                meta,
            )

        closed, _ = _list_segment_files(spool_dir)
        archived = _load_archived_map(spool_dir)
        pending_count = sum(
            1 for seg in closed if str(seg.relative_to(spool_dir)) not in archived
        )
        if pending_count >= max_pending_segments:
            meta = {
                "pending_segments": pending_count,
                "max_pending_segments": max_pending_segments,
            }
            _write_status(spool_dir, "paused_backpressure", best_effort=True, **meta)
            raise SpoolPausedError(
                "paused_backpressure",
                f"pending_segments={pending_count} reached cap {max_pending_segments}",
                meta,
            )

        state = _load_or_recover_state(spool_dir)
        seq = state["last_sequence"] + 1
        active_rel = state["active_segment"]
        active_path = (spool_dir / active_rel) if active_rel else None

        if active_path is not None and active_path.is_file():
            cur_partition = str(active_path.parent.relative_to(spool_dir / "segments"))
            cur_size = os.lstat(active_path).st_size
            if cur_partition != partition or cur_size >= max_segment_bytes:
                _close_active_segment(spool_dir, active_path, compress_closed=compress_closed)
                active_path = None

        if active_path is None:
            part_dir = spool_dir / "segments" / partition
            _ensure_private_dir(part_dir)
            hour_stamp = ts_dt.strftime("%Y%m%dT%H")
            seg_name = f"seg_{hour_stamp}_{seq:012d}.jsonl.active"
            active_path = part_dir / seg_name
            active_rel = _segment_rel(partition, seg_name)
        else:
            _ensure_trailing_newline(active_path)

        payload_digest = _sha256_bytes(_canonical_json(payload).encode("utf-8"))
        envelope = {
            "schema": SPOOL_SCHEMA,
            "sequence": seq,
            "recorded_utc": ts_dt.isoformat(),
            "partition": partition,
            "payload_sha256": payload_digest,
            "payload": payload,
            "approved_for_execution": False,
        }
        line_bytes = (_canonical_json(envelope) + "\n").encode("utf-8")
        if len(line_bytes) > MAX_RECORD_BYTES:
            raise ValueError("record_too_large")

        existed = active_path.exists()
        fd = os.open(active_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        with os.fdopen(fd, "ab") as stream:
            _check_regular_fd(fd, active_path, require_private=True)
            stream.write(line_bytes)
            stream.flush()
            os.fsync(fd)
        if not existed:
            _fsync_dir(active_path.parent)

        atomic_json(
            spool_dir / "state.json",
            {
                "last_sequence": seq,
                "active_segment": active_rel,
                "updated_utc": datetime.now(UTC).isoformat(),
                "approved_for_execution": False,
            },
        )
        _fsync_dir(spool_dir)
        _write_status(
            spool_dir,
            "healthy",
            last_sequence=seq,
            active_segment=active_rel,
            free_bytes=free_bytes,
            pending_segments=pending_count,
        )
        return envelope


def close_active_segment(spool_dir: Path, *, compress_closed: bool = False) -> dict[str, Any] | None:
    """Close the current active segment (if any) atomically with manifest."""
    with _open_lock(spool_dir):
        state = _load_or_recover_state(spool_dir)
        active_rel = state["active_segment"]
        if not active_rel:
            return None
        active_path = spool_dir / active_rel
        manifest = _close_active_segment(spool_dir, active_path, compress_closed=compress_closed)
        if manifest is None:
            return None
        atomic_json(
            spool_dir / "state.json",
            {
                "last_sequence": state["last_sequence"],
                "active_segment": None,
                "updated_utc": datetime.now(UTC).isoformat(),
                "approved_for_execution": False,
            },
        )
        _fsync_dir(spool_dir)
        _write_status(
            spool_dir,
            "healthy",
            last_sequence=state["last_sequence"],
            active_segment=None,
        )
        return manifest


def _copy_atomic_and_verify(src: Path, dst: Path, expected_sha256: str) -> None:
    """Stream `src` to `dst` via random O_EXCL temp + fsync + replace + read-back SHA-256."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.parent.is_symlink():
        raise ValueError(f"unsafe_archive_parent:{dst.parent}")
    tmp = dst.parent / f".{dst.name}.tmp.{os.getpid()}.{secrets.token_hex(8)}"
    created_tmp = False
    try:
        src_fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(src_fd, "rb") as src_stream:
            _check_regular_fd(src_fd, src, require_private=True)
            dst_fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            created_tmp = True
            hasher = hashlib.sha256()
            with os.fdopen(dst_fd, "wb") as dst_stream:
                _check_regular_fd(dst_fd, tmp, require_private=True)
                while True:
                    chunk = src_stream.read(65536)
                    if not chunk:
                        break
                    hasher.update(chunk)
                    dst_stream.write(chunk)
                dst_stream.flush()
                os.fsync(dst_fd)
        if hasher.hexdigest() != expected_sha256:
            raise ValueError(f"local_hash_mismatch:{src.name}")
        os.replace(tmp, dst)
        created_tmp = False
        _fsync_dir(dst.parent)
        if _sha256_file(dst) != expected_sha256:
            raise ValueError(f"archive_readback_mismatch:{dst.name}")
    finally:
        if created_tmp:
            tmp.unlink(missing_ok=True)


def archive_closed_segments(
    spool_dir: Path,
    archive_root: Path,
    *,
    min_archive_free_bytes: int = 0,
    archive_free_fn: Callable[[Path], int] = _default_free_bytes,
) -> dict[str, Any]:
    """Copy closed segments to `archive_root` with read-back SHA-256 verification.

    Never deletes local or historical files automatically. Gracefully returns
    `archive_unavailable` when the external drive is unplugged.
    """
    if not archive_root.exists() or archive_root.is_symlink() or not archive_root.is_dir():
        return {
            "state": "archive_unavailable",
            "archived_now": 0,
            "repaired": 0,
            "already_archived": 0,
            "errors": ["archive_root_unavailable"],
            "approved_for_execution": False,
        }
    resolved_spool = spool_dir.resolve()
    resolved_archive = archive_root.resolve()
    if resolved_archive == resolved_spool or resolved_archive.is_relative_to(resolved_spool) or resolved_spool.is_relative_to(resolved_archive):
        raise ValueError("archive_root_must_be_separate_from_spool")

    if min_archive_free_bytes > 0:
        try:
            free = archive_free_fn(archive_root)
        except OSError:
            return {
                "state": "archive_unavailable",
                "archived_now": 0,
                "repaired": 0,
                "already_archived": 0,
                "errors": ["archive_root_unavailable"],
                "approved_for_execution": False,
            }
        if free < min_archive_free_bytes:
            return {
                "state": "archive_low_disk",
                "archived_now": 0,
                "repaired": 0,
                "already_archived": 0,
                "errors": ["archive_low_disk"],
                "approved_for_execution": False,
            }

    with _open_lock(spool_dir):
        closed, _ = _list_segment_files(spool_dir)
        archived_map = _load_archived_map(spool_dir)
        archived_now = 0
        repaired = 0
        already = 0
        errors: list[str] = []

        for seg_path in closed:
            rel = str(seg_path.relative_to(spool_dir))
            if rel in archived_map:
                already += 1
                continue
            man_path = _manifest_path(seg_path)
            try:
                manifest, man_raw = _read_json_strict_file(man_path)
            except (FileNotFoundError, ValueError):
                errors.append(f"missing_or_invalid_manifest:{rel}")
                continue
            if manifest is None or manifest.get("schema") != MANIFEST_SCHEMA or man_raw is None:
                errors.append(f"missing_or_invalid_manifest:{rel}")
                continue
            if manifest.get("bad_lines", 0) != 0:
                errors.append(f"segment_has_bad_lines:{rel}")
                continue
            expected_sha = manifest.get("sha256")
            if not isinstance(expected_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha):
                errors.append(f"invalid_manifest_sha256:{rel}")
                continue

            dst_seg = archive_root / rel
            dst_man = _manifest_path(dst_seg)
            try:
                was_present = dst_seg.is_file() and not dst_seg.is_symlink()
                repaired_this = False
                if not (was_present and _sha256_file(dst_seg) == expected_sha):
                    _copy_atomic_and_verify(seg_path, dst_seg, expected_sha)
                    if was_present:
                        repaired_this = True

                man_sha = _sha256_bytes(man_raw)
                man_present = dst_man.is_file() and not dst_man.is_symlink()
                if not (man_present and _sha256_file(dst_man) == man_sha):
                    _copy_atomic_and_verify(man_path, dst_man, man_sha)
                    if man_present:
                        repaired_this = True

                if repaired_this:
                    repaired += 1

                archived_map[rel] = {
                    "sha256": expected_sha,
                    "manifest_sha256": man_sha,
                    "archived_utc": datetime.now(UTC).isoformat(),
                    "archive_path": str(dst_seg),
                    "row_count": manifest.get("row_count"),
                    "byte_count": manifest.get("byte_count"),
                }
                archived_now += 1
            except (OSError, ValueError) as exc:
                errors.append(f"archive_failed:{rel}:{exc}")

        if archived_now:
            _save_archived_map(spool_dir, archived_map)

        return {
            "state": "ok" if not errors else "partial",
            "archived_now": archived_now,
            "repaired": repaired,
            "already_archived": already,
            "errors": errors,
            "approved_for_execution": False,
        }


def verify_spool(spool_dir: Path, *, archive_root: Path | None = None) -> dict[str, Any]:
    """Verify SHA-256 manifests, bad_lines, local completeness, and optional archive copies."""
    closed, active = _list_segment_files(spool_dir)
    errors: list[str] = []
    try:
        archived_map = _load_archived_map(spool_dir)
    except ValueError as exc:
        archived_map = {}
        errors.append(str(exc))

    verified_local = 0
    verified_archive = 0
    closed_rels = {str(seg.relative_to(spool_dir)) for seg in closed}

    for rel in sorted(archived_map):
        if rel not in closed_rels:
            errors.append(f"archived_local_missing:{rel}")

    for seg in closed:
        rel = str(seg.relative_to(spool_dir))
        man = _read_json_safe(_manifest_path(seg))
        if not man or man.get("schema") != MANIFEST_SCHEMA:
            errors.append(f"missing_manifest:{rel}")
            continue
        if man.get("bad_lines", 0) != 0:
            errors.append(f"segment_has_bad_lines:{rel}")
            continue
        expected = man.get("sha256")
        try:
            actual_sha = _sha256_file(seg, require_private=True)
        except (OSError, ValueError) as exc:
            errors.append(f"local_read_error:{rel}:{type(exc).__name__}")
            continue
        if actual_sha != expected:
            errors.append(f"local_hash_mismatch:{rel}")
            continue
        if man.get("compression") == "gzip" or seg.name.endswith(".gz"):
            exp_raw = man.get("uncompressed_sha256")
            if not isinstance(exp_raw, str) or not re.fullmatch(r"[0-9a-f]{64}", exp_raw):
                errors.append(f"invalid_uncompressed_sha256:{rel}")
                continue
            try:
                if _sha256_gzip_uncompressed(seg, require_private=True) != exp_raw:
                    errors.append(f"local_uncompressed_hash_mismatch:{rel}")
                    continue
            except ValueError as exc:
                errors.append(f"{exc}:{rel}")
                continue
        verified_local += 1

        if archive_root is not None and rel in archived_map:
            dst = archive_root / rel
            dst_man = _manifest_path(dst)
            if not dst.is_file() or dst.is_symlink():
                errors.append(f"archive_missing:{rel}")
            elif _sha256_file(dst) != expected:
                errors.append(f"archive_hash_mismatch:{rel}")
            elif (
                not dst_man.is_file()
                or dst_man.is_symlink()
                or _sha256_file(dst_man) != archived_map[rel].get("manifest_sha256")
            ):
                errors.append(f"archive_manifest_mismatch:{rel}")
            else:
                verified_archive += 1

    return {
        "ok": not errors,
        "closed_segments": len(closed),
        "active_segments": len(active),
        "verified_local": verified_local,
        "verified_archive": verified_archive,
        "archived_marked": len(archived_map),
        "errors": errors,
        "approved_for_execution": False,
    }


def iter_records(
    spool_dir: Path,
    *,
    start: str | datetime | None = None,
    end: str | datetime | None = None,
    verify_hashes: bool = True,
) -> Iterator[dict[str, Any]]:
    """Stream verified records in monotonic sequence order across closed & active segments."""
    start_dt = utc(start) if start is not None else None
    end_dt = utc(end) if end is not None else None
    closed, active = _list_segment_files(spool_dir)
    collected: list[dict[str, Any]] = []
    for seg in closed:
        if verify_hashes:
            man = _read_json_safe(_manifest_path(seg))
            if not man or _sha256_file(seg, require_private=True) != man.get("sha256"):
                raise ValueError(f"corrupt_segment:{seg.name}")
            if start_dt is not None and utc(man["last_ts_utc"]) < start_dt:
                continue
            if end_dt is not None and utc(man["first_ts_utc"]) >= end_dt:
                continue
        recs, bad = _parse_segment_lines(seg)
        if bad:
            raise ValueError(f"corrupt_segment_lines:{seg.name}:{bad}")
        if verify_hashes:
            for rec in recs:
                expected = _sha256_bytes(_canonical_json(rec.get("payload")).encode("utf-8"))
                if rec.get("payload_sha256") != expected:
                    raise ValueError(f"corrupt_record_digest:{seg.name}:{rec.get('sequence')}")
        collected.extend(recs)
    for act in active:
        try:
            recs, _ = _parse_segment_lines(act)
        except FileNotFoundError:
            # Active segment rotated concurrently; skip gracefully.
            continue
        collected.extend(recs)

    collected.sort(key=lambda r: r["sequence"])
    seen_payloads: dict[int, str] = {}
    for rec in collected:
        seq = rec["sequence"]
        digest = rec.get("payload_sha256")
        if seq in seen_payloads:
            if seen_payloads[seq] != digest:
                raise ValueError(f"conflicting_duplicate_sequence:{seq}")
            continue
        seen_payloads[seq] = str(digest)
        rec_ts = utc(rec["recorded_utc"])
        if start_dt is not None and rec_ts < start_dt:
            continue
        if end_dt is not None and rec_ts >= end_dt:
            continue
        yield rec


def export_compat_ticks(
    spool_dir: Path,
    out_dir: Path,
    *,
    start: str | datetime | None = None,
    end: str | datetime | None = None,
) -> dict[str, Any]:
    """Export spooled tick payloads validated against `kxbtc15m_tick_reader.scan()` contracts."""
    if out_dir.is_symlink():
        raise ValueError("unsafe_export_dir")
    out_dir.mkdir(parents=True, exist_ok=True)
    exported = 0
    skipped = 0
    for rec in iter_records(spool_dir, start=start, end=end):
        payload = rec.get("payload")
        if not isinstance(payload, dict) or payload.get("series") != "KXBTC15M":
            skipped += 1
            continue
        rows = payload.get("decisions")
        if (
            payload.get("approved_for_execution") is not False
            or type(payload.get("count")) is not int
            or not isinstance(rows, list)
            or payload["count"] != len(rows)
            or not isinstance(payload.get("timestamp"), str)
            or any(
                not isinstance(r, dict)
                or not isinstance(r.get("contract_ticker"), str)
                or not r["contract_ticker"].startswith("KXBTC15M-")
                for r in rows
            )
        ):
            skipped += 1
            continue
        encoded = json.dumps(payload, allow_nan=False).encode("utf-8")
        if len(encoded) > TICK_READER_LIMIT:
            skipped += 1
            continue
        ts = utc(rec["recorded_utc"])
        name = f"kxbtc15m_tick_{ts.strftime('%Y%m%dT%H%M%SZ')}_{rec['sequence']:012d}.json"
        atomic_json(out_dir / name, payload)
        exported += 1
    return {
        "exported": exported,
        "skipped": skipped,
        "out_dir": str(out_dir),
        "approved_for_execution": False,
    }


def spool_status(spool_dir: Path, *, disk_free_fn: Callable[[Path], int] = _default_free_bytes) -> dict[str, Any]:
    """Return read-only spool status summary."""
    if spool_dir.is_symlink() or not spool_dir.is_dir():
        return {
            "schema": "btc15.spool.status.v1",
            "state": "uninitialized",
            "closed_segments": 0,
            "active_segments": 0,
            "archived_segments": 0,
            "pending_segments": 0,
            "approved_for_execution": False,
        }
    last_status = _read_json_safe(spool_dir / "status.json") or {}
    state_data = _read_json_safe(spool_dir / "state.json") or {}
    closed, active = _list_segment_files(spool_dir)
    archived_error: str | None = None
    try:
        archived = _load_archived_map(spool_dir)
    except ValueError as exc:
        archived = {}
        archived_error = str(exc)
    pending = sum(1 for seg in closed if str(seg.relative_to(spool_dir)) not in archived)
    try:
        free_bytes: int | None = int(disk_free_fn(spool_dir))
    except OSError:
        free_bytes = None
    return {
        "schema": "btc15.spool.status.v1",
        "state": "corrupt_index" if archived_error else last_status.get("state", "unknown"),
        "error": archived_error,
        "last_sequence": state_data.get("last_sequence", 0),
        "active_segment": state_data.get("active_segment"),
        "closed_segments": len(closed),
        "active_segments": len(active),
        "archived_segments": len(archived),
        "pending_segments": pending,
        "free_bytes": free_bytes,
        "approved_for_execution": False,
    }


__all__ = [
    "SPOOL_SCHEMA",
    "MANIFEST_SCHEMA",
    "DEFAULT_MIN_FREE_BYTES",
    "DEFAULT_MAX_SEGMENT_BYTES",
    "DEFAULT_MAX_PENDING_SEGMENTS",
    "SpoolPausedError",
    "append_record",
    "append_records_batch",
    "close_active_segment",
    "archive_closed_segments",
    "verify_spool",
    "iter_records",
    "export_compat_ticks",
    "spool_status",
]
