"""Local per-record writer lock shared with practice-studio/src/lib/progressLock.ts."""

import errno
import os
import re
import shutil
import stat
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

_OWNER = re.compile(r"([0-9]+)-([1-9][0-9]*)-[A-Za-z0-9_-]+")
_WAIT_SECONDS = 2
_STALE_MILLISECONDS = 30_000
_NONEMPTY = (errno.EEXIST, errno.ENOTEMPTY)


def _process_is_dead(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        pass
    return False


def _remove_empty(directory: Path) -> None:
    try:
        directory.rmdir()
    except OSError as exc:
        if exc.errno not in (errno.ENOENT, *_NONEMPTY):
            raise


def _recover_stale_owner(lock: Path, candidate_owner: Path) -> bool:
    try:
        if not stat.S_ISDIR(lock.lstat().st_mode):
            raise ValueError(f"Invalid progress lock: {lock}")
        with os.scandir(lock) as scan:
            entries = list(scan)
        if not entries:
            return True  # Acquisition can replace an empty directory.
        entry, *others = entries
        match = _OWNER.fullmatch(entry.name)
        if others or not match or not entry.is_dir(follow_symlinks=False):
            raise ValueError(f"Invalid progress lock owner: {lock}")
        created_ms, pid = map(int, match.groups())
        if time.time() * 1000 - created_ms < _STALE_MILLISECONDS and not _process_is_dead(pid):
            return False

        # Move only the observed owner's directory. This removes the old writer's
        # temp path before another writer can enter, even if the old PID is alive.
        # A competing reaper cannot move a newer owner with a different name.
        retired = candidate_owner / "retired"
        os.rename(entry.path, retired)
    except FileNotFoundError:
        return True
    shutil.rmtree(retired)
    return True


@contextmanager
def progress_write_lock(file: str) -> Iterator[Path]:
    """Yield the owner's temp directory for one synchronous read/merge/replace."""
    destination = Path(file)
    lock = destination.with_suffix(".json.lock")
    destination.parent.mkdir(parents=True, exist_ok=True)
    candidate = Path(tempfile.mkdtemp(prefix=".progress-lock-", dir=destination.parent))
    owner_name = f"{int(time.time() * 1000)}-{os.getpid()}-{candidate.name.removeprefix('.progress-lock-')}"
    candidate_owner = candidate / owner_name
    owner = lock / owner_name
    deadline = time.monotonic() + _WAIT_SECONDS
    try:
        candidate_owner.mkdir()
        while True:
            try:
                # POSIX rename publishes the nonempty directory atomically and
                # refuses to replace another nonempty lock directory.
                os.rename(candidate, lock)
                break
            except OSError as exc:
                if exc.errno not in _NONEMPTY:
                    raise
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Timed out waiting for progress lock: {destination.name}")
            if not _recover_stale_owner(lock, candidate_owner):
                time.sleep(min(0.02, remaining))
        try:
            yield owner
        finally:
            _remove_empty(owner)
            _remove_empty(lock)
    finally:
        shutil.rmtree(candidate, ignore_errors=True)
