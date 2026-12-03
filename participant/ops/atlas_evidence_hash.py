"""Reuse verified file digests within one Atlas backup pass."""

from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from time import time_ns

from participant.collection.checkpoint import sha256 as _sha256


_hashes = ContextVar('atlas_evidence_hashes',default=None)
RECENT_CTIME_NS = 2_000_000_000


@contextmanager
def reuse_evidence_hashes():
    token = _hashes.set({})
    try:
        yield
    finally:
        _hashes.reset(token)


def _identity(path):
    status = path.stat()
    return status.st_dev,status.st_ino,status.st_size,status.st_mtime_ns,status.st_ctime_ns


def sha256(path):
    """Verify bytes at first use, then reuse the hash only for the same file identity."""
    hashes = _hashes.get()
    if hashes is None:
        return _sha256(path)
    path = Path(path).absolute()
    identity = _identity(path)
    cached = hashes.get(path)
    # Filesystems may report the same ctime for multiple updates within a timestamp tick.
    old_enough = time_ns()-identity[-1]>RECENT_CTIME_NS
    if old_enough and cached is not None and cached[0]==identity:
        return cached[1]
    digest = _sha256(path)
    if _identity(path)!=identity:
        raise ValueError(f'Atlas evidence changed while hashing: {path}')
    if old_enough:
        hashes[path] = identity,digest
    else:
        hashes.pop(path,None)
    return digest
