"""Contained files and the shared writer lock for local English practice."""

from __future__ import annotations

import fcntl
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

from code_engine.sandbox import assert_safe_contained_path
from progress_store import progress_root


def contained_file(path: Path) -> Path:
    return assert_safe_contained_path(path, Path(progress_root()), allow_missing=True)


@contextmanager
def locked():
    """Serialize English read-modify-write operations across concurrent requests."""
    path = contained_file(Path(progress_root()) / "_english" / ".word_stages.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield  # Closing the handle releases the lock, including on failure.


def atomic_write(path: Path, text: str) -> None:
    """Publish a validated destination under the caller's lock."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    tmp = Path(handle.name)
    try:
        with handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
