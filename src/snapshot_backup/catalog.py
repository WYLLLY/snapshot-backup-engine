import fcntl
import os
import sqlite3
import stat
import time
import uuid
from pathlib import Path
from types import TracebackType
from typing import Self

from .domain import BackupError, ObjectInfo
from .filesystem import DIR_FLAGS, disjoint, sync
from .object_store import Hook, ObjectStore, no_fault
from .schema import SCHEMA2

SCHEMA1 = """
CREATE TABLE repository(id INTEGER PRIMARY KEY CHECK(id=1),
 format_version INTEGER NOT NULL CHECK(format_version=1),
 uuid TEXT NOT NULL CHECK(length(uuid)=36), created_ns INTEGER NOT NULL) STRICT;
CREATE TABLE objects(digest TEXT PRIMARY KEY CHECK(length(digest)=64
 AND digest NOT GLOB '*[^0-9a-f]*'), size INTEGER NOT NULL CHECK(size>=0),
 UNIQUE(digest,size)) STRICT;
CREATE TRIGGER objects_no_update BEFORE UPDATE ON objects
 BEGIN SELECT RAISE(ABORT,'object immutable'); END;
CREATE TRIGGER objects_no_delete BEFORE DELETE ON objects
 BEGIN SELECT RAISE(ABORT,'object immutable'); END;
"""


def connect(root: Path, create: bool = False) -> sqlite3.Connection:
    file = root / "metadata.sqlite3"
    # SQLite can modify its database and sidecars while opening/recovering them.
    # Reject shared inodes before connect so a source hardlink cannot be written.
    for suffix in ("", "-journal", "-wal", "-shm"):
        control = root / f"metadata.sqlite3{suffix}"
        try:
            info = control.lstat()
        except FileNotFoundError:
            if not suffix and not create:
                raise BackupError("Database missing", 3) from None
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise BackupError(f"Unsafe or shared SQLite control file: {control.name}", 3)
    db = sqlite3.connect(
        file.as_uri() + ("?mode=rwc" if create else "?mode=rw"), uri=True, autocommit=True
    )
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA synchronous=EXTRA")
        db.execute("PRAGMA fullfsync=ON")
        db.execute("PRAGMA busy_timeout=5000")
    except BaseException:
        db.close()
        raise
    return db


class Repository:
    db: sqlite3.Connection
    lock_fd: int

    def __init__(self, root: Path, hook: Hook = no_fault) -> None:
        if root.is_symlink():
            raise BackupError("Repository cannot be a symlink", 2)
        self.root, self.hook = root.resolve(), hook
        self.store = ObjectStore(self.root, hook)

    @staticmethod
    def initialize(root: Path) -> None:
        if root.exists() or root.is_symlink():
            raise BackupError("Repository already exists", 2)
        root = root.resolve()
        root.mkdir(mode=0o700)
        for name in ("objects", "tmp"):
            (root / name).mkdir(mode=0o700)
        lock = os.open(root / ".lock", os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        os.close(lock)
        db = connect(root, create=True)
        try:
            db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA1)
            db.execute(
                "INSERT INTO repository VALUES (1,1,?,?)", (str(uuid.uuid4()), time.time_ns())
            )
            db.execute("PRAGMA user_version=1")
            db.execute("COMMIT")
        finally:
            db.close()
        os.chmod(root / "metadata.sqlite3", 0o600)
        for path in (root, root.parent):
            fd = os.open(path, DIR_FLAGS)
            try:
                sync(fd)
            finally:
                os.close(fd)

    def __enter__(self) -> Self:
        self.lock_fd = os.open(self.root / ".lock", os.O_RDWR | os.O_NOFOLLOW)
        try:
            try:
                fcntl.flock(self.lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise BackupError("Repository busy", 4) from exc
            for name in ("objects", "tmp"):
                try:
                    directory = os.open(self.root / name, DIR_FLAGS)
                except OSError as exc:
                    raise BackupError(f"Missing or unsafe repository directory: {name}", 3) from exc
                os.close(directory)
            self.db = connect(self.root)
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (1, 2):
                raise BackupError("Unsupported schema version", 3)
            if self.db.execute("SELECT format_version FROM repository WHERE id=1").fetchone() != (
                1,
            ):
                raise BackupError("Invalid repository", 3)
            if version == 1:
                self.db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA2)
                self.hook("before_migration_commit")
                self.db.execute("PRAGMA user_version=2")
                self.db.execute("COMMIT")
            return self
        except BaseException:
            if hasattr(self, "db"):
                self.db.close()
            os.close(self.lock_fd)
            raise

    def __exit__(
        self,
        typ: type[BaseException] | None,
        value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.db.close()
        os.close(self.lock_fd)

    def put_file(self, source: Path) -> ObjectInfo:
        disjoint(self.root, source)
        fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            obj = self.store.put(fd)
        finally:
            os.close(fd)
        self.db.execute(
            "INSERT INTO objects VALUES (?,?) ON CONFLICT(digest) DO NOTHING",
            (obj.digest, obj.size),
        )
        if self.db.execute("SELECT size FROM objects WHERE digest=?", (obj.digest,)).fetchone() != (
            obj.size,
        ):
            raise BackupError("Object metadata mismatch", 3)
        return obj
