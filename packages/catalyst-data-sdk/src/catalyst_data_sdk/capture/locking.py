"""Exclusive, refusing write locks over a whole capture run directory.

``atomic.py`` makes a *single file* safe. This module makes a *transaction*
safe: one writer owns a run directory across many writes, and a second writer is
refused rather than allowed to interleave.

Mechanism
---------
The lock is a **directory** -- ``<run>/.writer.lock`` -- and its *emptiness* is
the free state. Acquisition stages a sibling directory holding one entry and
then ``rename()``s it over the lock. POSIX ``rename`` replaces an empty
directory atomically and fails with ``ENOTEMPTY`` against a populated one, so
the rename *is* the test-and-set. This is deliberately not ``flock``/``fcntl``
(advisory, and historically unreliable over NFS) and not ``O_EXCL`` on a file
(which cannot carry a releasable, per-acquisition token).

Release deletes only *our own* token entry and then attempts ``rmdir``,
tolerating ``ENOENT``/``ENOTEMPTY``: by the time we rmdir, a successor may
already have renamed its own lock into that name, and deleting it would hand the
run to a third writer.

Ported from ``image-compare/core/record.ts`` (``acquireRunLock``). The exclusion
mechanism is reproduced; the **reclamation policy is deliberately stricter** --
see ``reclaim_verdict``. The TypeScript probes ``process.kill(pid, 0)`` and
reclaims on ``ESRCH``, which is unsound the moment the directory is reachable
from more than one kernel: a pid is only meaningful in the namespace that issued
it, so a *live remote* writer whose pid happens to be absent locally reads as
dead and gets its lock stolen -- two concurrent writers, silently.

Known limitation, stated rather than papered over: two containers that share a
volume *and* report the same hostname and the same kernel boot id cannot be told
apart by anything available here. On Linux the pid-namespace inode closes that
gap and is folded into ``boot_id``; on macOS there is no equivalent, so the
guarantee there is "same host, same boot, pid-level". Reclamation is refused
whenever any input is unknown, so the failure mode is a stuck lock a human must
clear -- never a second writer.
"""

from __future__ import annotations

import contextlib
import ctypes
import ctypes.util
import errno
import json
import os
import platform
import re
import socket
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Literal
from uuid import uuid4

LOCK_NAME = ".writer.lock"
CANDIDATE_PREFIX = ".writer-"
MAX_OWNER_BYTES = 4096
UNKNOWN_IDENTITY = "unavailable"
"""Returned instead of a fabricated value when no stable boot identity exists."""

REMOTE_FILESYSTEMS = frozenset(
    "9p afs afpfs beegfs ceph cifs davfs davfs2 fuse.rclone fuse.s3fs fuse.sshfs glusterfs "
    "lustre nfs nfs3 nfs4 orangefs pvfs2 smb2 smb3 smbfs webdav".split()
)
"""Refuse to lock here at all: ``rename`` over a directory is not dependably
atomic across these, so the primitive itself would be a lie."""

LOCAL_FILESYSTEMS = frozenset(
    "apfs btrfs exfat ext2 ext3 ext4 f2fs hfs jfs msdos ntfs overlay reiserfs tmpfs ufs vfat xfs zfs".split()
)
"""Reclamation requires a positively identified local filesystem. An unlisted or
undetectable type blocks reclamation rather than permitting a guess."""


class RunLockError(RuntimeError):
    """The lock could not be operated: bad layout, remote storage, broken lock."""


class RunLocked(RunLockError):
    """Refused: a writer holds this run. Never retried blindly, never stolen."""


@dataclass(frozen=True)
class LockOwner:
    """Who holds a run, recorded in the lock so reclamation can be reasoned about."""

    token: str
    pid: int
    hostname: str
    boot_id: str
    acquired_at: str

    @classmethod
    def mint(cls) -> LockOwner:
        return cls(
            token=f"{os.getpid()}-{uuid4().hex}",
            pid=os.getpid(),
            hostname=socket.gethostname(),
            boot_id=boot_identity(),
            acquired_at=datetime.now(UTC).isoformat(),
        )

    def encode(self) -> bytes:
        return json.dumps(self.__dict__, sort_keys=True).encode()

    @classmethod
    def decode(cls, raw: bytes) -> LockOwner | None:
        """Parse an owner record, returning ``None`` for anything unrecognised.

        An unreadable owner is never reclaimed: we cannot establish that the
        writer is gone, so the lock stands.
        """
        try:
            data = json.loads(raw)
            owner = cls(
                token=str(data["token"]),
                pid=int(data["pid"]),
                hostname=str(data["hostname"]),
                boot_id=str(data["boot_id"]),
                acquired_at=str(data["acquired_at"]),
            )
        except (ValueError, TypeError, KeyError):
            return None
        return owner if owner.pid > 0 and owner.token else None

    def describe(self) -> str:
        return f"pid {self.pid} on {self.hostname} (boot {self.boot_id}, since {self.acquired_at})"


@cache
def boot_identity() -> str:
    """A string identifying the kernel boot *and pid namespace* pids belong to.

    Self-describing on purpose: the scheme is part of the value, so a record
    written by a platform this build cannot interpret is never mistaken for a
    comparable one. ``UNKNOWN_IDENTITY`` when nothing stable is available --
    no invented value.
    """
    system = platform.system()
    if system == "Linux":
        try:
            value = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        except OSError:
            return UNKNOWN_IDENTITY
        if not value:
            return UNKNOWN_IDENTITY
        # The boot id is shared by every container on a host; the pid namespace
        # inode is what actually scopes a pid, so both are required.
        try:
            namespace = os.stat("/proc/self/ns/pid").st_ino
        except OSError:
            return UNKNOWN_IDENTITY
        return f"linux-boot-id:{value}/pidns:{namespace}"
    if system == "Darwin":
        moment = _darwin_boottime()
        return f"darwin-kern.boottime:{moment}" if moment else UNKNOWN_IDENTITY
    return UNKNOWN_IDENTITY


def _darwin_boottime() -> str | None:
    """``kern.boottime`` via ``sysctlbyname``; verified equal to ``sysctl -n``."""

    class Timeval(ctypes.Structure):
        _fields_ = [("tv_sec", ctypes.c_int64), ("tv_usec", ctypes.c_int64)]

    try:
        libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        value = Timeval()
        size = ctypes.c_size_t(ctypes.sizeof(Timeval))
        if libc.sysctlbyname(b"kern.boottime", ctypes.byref(value), ctypes.byref(size), None, ctypes.c_size_t(0)):
            return None
    except (OSError, AttributeError, TypeError):
        return None
    return f"{value.tv_sec}.{value.tv_usec:06d}"


@cache
def _mount_table() -> tuple[tuple[str, str], ...]:
    """``(mountpoint, fstype)`` pairs, or empty when the platform is unknown."""
    system = platform.system()
    if system == "Linux":
        try:
            raw = Path("/proc/self/mounts").read_text()
        except OSError:
            return ()
        rows = [line.split() for line in raw.splitlines()]
        return tuple((row[1].replace("\\040", " "), row[2]) for row in rows if len(row) >= 3)
    if system == "Darwin":
        try:
            raw = subprocess.run(["/sbin/mount"], capture_output=True, text=True, timeout=10, check=True).stdout
        except (OSError, subprocess.SubprocessError):
            return ()
        found = (re.match(r"^.* on (.+) \(([^,)]+)[,)]", line) for line in raw.splitlines())
        return tuple((match.group(1), match.group(2)) for match in found if match)
    return ()


def filesystem_kind(path: Path) -> str | None:
    """The filesystem type backing ``path``, by longest matching mountpoint."""
    target = Path(path).resolve()
    best, kind = -1, None
    for mountpoint, fstype in _mount_table():
        point = Path(mountpoint)
        if (target == point or point in target.parents) and len(point.parts) > best:
            best, kind = len(point.parts), fstype
    return kind


def assert_local_filesystem(path: Path) -> str | None:
    """Refuse to place a lock on storage where ``rename`` is not a test-and-set."""
    kind = filesystem_kind(path)
    if kind in REMOTE_FILESYSTEMS:
        raise RunLockError(f"Run locking requires local storage; {path} is on {kind}")
    return kind


def _liveness(owner: LockOwner) -> Literal["alive", "dead", "unknown"]:
    try:
        os.kill(owner.pid, 0)
    except ProcessLookupError:
        return "dead"
    except PermissionError:
        # Owned by another user, therefore running.
        return "alive"
    except OSError:
        return "unknown"
    return "alive"


def reclaim_verdict(owner: LockOwner, directory: Path) -> tuple[bool, str]:
    """Whether ``owner``'s entry may be removed, and why.

    Every unknown resolves to *refuse*. A stuck lock is an operator task; a
    wrongly reclaimed lock is two writers in one run directory.
    """
    if owner.hostname != socket.gethostname():
        return False, f"held by another host ({owner.hostname}); cross-host reclamation is never attempted"
    kind = filesystem_kind(directory)
    if kind not in LOCAL_FILESYSTEMS:
        return False, f"filesystem {kind or 'unknown'} is not a confirmed local type, so pid liveness proves nothing"
    mine = boot_identity()
    if UNKNOWN_IDENTITY in (mine, owner.boot_id):
        return False, "no stable boot identity on this platform, so a pid cannot be attributed to a boot"
    if owner.boot_id != mine:
        return True, "recorded against a different kernel boot, so its pid cannot be the holder"
    state = _liveness(owner)
    if state == "dead":
        return True, "same boot, pid is gone"
    return False, f"same boot, pid reads as {state}"


def read_run_lock_owner(directory: Path) -> LockOwner | None:
    """Inspect a run's current holder without acquiring. ``None`` if free."""
    lock = Path(directory) / LOCK_NAME
    try:
        entries = sorted(os.listdir(lock))
    except (FileNotFoundError, NotADirectoryError):
        return None
    if len(entries) != 1:
        return None
    entry = lock / entries[0]
    try:
        if entry.stat().st_size > MAX_OWNER_BYTES:
            return None
        return LockOwner.decode(entry.read_bytes())
    except OSError:
        return None


def _reclaim_if_stale(lock: Path) -> None:
    """Remove the single entry of a provably gone local writer. Never more."""
    try:
        entries = sorted(os.listdir(lock))
    except (FileNotFoundError, NotADirectoryError):
        return
    # Zero entries is already free; more than one is ambiguous and never guessed.
    if len(entries) != 1:
        return
    owner = read_run_lock_owner(lock.parent)
    if owner is None:
        return
    reclaim, _ = reclaim_verdict(owner, lock.parent)
    if reclaim:
        with contextlib.suppress(OSError):
            (lock / entries[0]).unlink()


def acquire_run_lock(directory: Path, *, timeout: float = 0.0) -> Callable[[], None]:
    """Take exclusive ownership of ``directory``; return its release callable.

    Raises ``RunLocked`` if another writer holds the run. Releasing twice is a
    no-op, and the lock is never stolen from a writer that might be alive.

    ``timeout`` defaults to zero -- refuse at once, as the TypeScript does, which
    is right for a recording that may run for minutes. A short read-check-write
    transaction wants the opposite: pass a timeout so two simultaneous reviewers
    are *serialised* and the loser fails its own revision check (a conflict it
    can act on) rather than being told the run is busy. Waiting is a poll, and it
    is deliberately not fair: a caller can lose repeatedly under heavy
    contention, which is acceptable for human-paced operations and is not a
    queue.
    """
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    assert_local_filesystem(directory)
    deadline = time.monotonic() + max(timeout, 0.0)
    while True:
        try:
            return _claim(directory)
        except RunLocked:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.005)


def _claim(directory: Path) -> Callable[[], None]:
    """One acquisition attempt: stage a candidate and rename it over the lock."""
    lock = directory / LOCK_NAME
    owner = LockOwner.mint()
    candidate = directory / (CANDIDATE_PREFIX + owner.token)
    candidate.mkdir(mode=0o700)
    try:
        (candidate / owner.token).write_bytes(owner.encode())
        _reclaim_if_stale(lock)
        try:
            os.rename(candidate, lock)
        except OSError as error:
            if error.errno in (errno.ENOTEMPTY, errno.EEXIST):
                held = read_run_lock_owner(directory)
                reason = reclaim_verdict(held, directory)[1] if held else "lock directory is not empty"
                raise RunLocked(f"Another writer owns this run: {directory} -- {reason}") from error
            if error.errno == errno.ENOTDIR:
                raise RunLockError(f"{lock} exists but is not a lock directory") from error
            raise
    finally:
        if candidate.exists():
            with contextlib.suppress(OSError):
                (candidate / owner.token).unlink()
                candidate.rmdir()

    released = False

    def release() -> None:
        nonlocal released
        if released:
            return
        released = True
        vanished = False
        try:
            (lock / owner.token).unlink()
        except (FileNotFoundError, NotADirectoryError):
            vanished = True
        try:
            lock.rmdir()
        except OSError as error:
            # A successor may already have renamed its own lock into this name.
            if error.errno not in (errno.ENOENT, errno.ENOTEMPTY, errno.EEXIST, errno.ENOTDIR):
                raise
        if vanished:
            raise RunLockError(f"Run lock entry for {owner.token} was removed by someone else: {directory}")

    return release


@contextmanager
def run_lock(directory: Path, *, timeout: float = 0.0) -> Iterator[LockOwner]:
    """Hold ``directory`` for the body. Released on normal exit *and* on error.

    A failure to release is never allowed to replace the body's exception: the
    original error is what the caller needs to see.
    """
    release = acquire_run_lock(directory, timeout=timeout)
    owner = read_run_lock_owner(directory)
    try:
        yield owner  # type: ignore[misc]
    except BaseException:
        with contextlib.suppress(RunLockError):
            release()
        raise
    else:
        release()
