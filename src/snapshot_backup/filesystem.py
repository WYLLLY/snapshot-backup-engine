import fcntl
import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

from .domain import BackupError

BLOCK = 1024 * 1024
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def validate_path(path: str) -> None:
    if path == ".":
        return
    if (
        not path
        or any(p in ("", ".", "..") for p in path.split("/"))
        or any(c in path for c in ("\\", ":"))
        or any(ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF for c in path)
    ):
        raise BackupError(f"Unsafe path: {path!r}", 2)


def disjoint(a: Path, b: Path) -> None:
    a, b = a.resolve(), b.resolve()
    if a.is_relative_to(b) or b.is_relative_to(a):
        raise BackupError("Source, repository and destination must be disjoint", 2)


def sync(fd: int) -> None:
    os.fsync(fd)
    if sys.platform == "darwin" and stat.S_ISREG(os.fstat(fd).st_mode):
        fcntl.fcntl(fd, fcntl.F_FULLFSYNC)


def open_relative(root: int, path: str, flags: int = os.O_RDONLY, mode: int = 0o600) -> int:
    validate_path(path)
    parent = os.dup(root)
    try:
        parts = path.split("/")
        for component in parts[:-1]:
            child = os.open(component, DIR_FLAGS, dir_fd=parent)
            os.close(parent)
            parent = child
        return os.open(parts[-1], flags | os.O_NOFOLLOW | os.O_NONBLOCK, mode, dir_fd=parent)
    finally:
        os.close(parent)


def stamp(s: os.stat_result) -> tuple[int, ...]:
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_mode)


@dataclass(frozen=True)
class SourceEntry:
    path: str
    kind: str
    mode: int
    mtime_ns: int
    size: int | None
    stamp: tuple[int, ...]


def scan(root: Path) -> list[SourceEntry]:
    if root.is_symlink():
        raise BackupError("Source root cannot be a symlink", 2)
    result: list[SourceEntry] = []
    fd = os.open(root, DIR_FLAGS)
    device = os.fstat(fd).st_dev

    def visit(directory: int, path: str) -> None:
        before = os.fstat(directory)
        result.append(
            SourceEntry(
                path, "dir", before.st_mode & 0o777, before.st_mtime_ns, None, stamp(before)
            )
        )
        for name in sorted(os.listdir(directory)):
            relative = name if path == "." else f"{path}/{name}"
            validate_path(relative)
            info = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if info.st_dev != device:
                raise BackupError("Crossing mount points is unsupported")
            if stat.S_ISDIR(info.st_mode):
                child = os.open(name, DIR_FLAGS, dir_fd=directory)
                try:
                    if stamp(os.fstat(child)) != stamp(info):
                        raise BackupError("Directory changed during scan")
                    visit(child, relative)
                finally:
                    os.close(child)
            elif stat.S_ISREG(info.st_mode):
                result.append(
                    SourceEntry(
                        relative,
                        "file",
                        info.st_mode & 0o777,
                        info.st_mtime_ns,
                        info.st_size,
                        stamp(info),
                    )
                )
            else:
                raise BackupError(f"Unsupported source entry: {relative!r}")
        if stamp(os.fstat(directory)) != stamp(before):
            raise BackupError("Directory changed during scan")

    try:
        visit(fd, ".")
    finally:
        os.close(fd)
    return sorted(result, key=lambda e: e.path)
