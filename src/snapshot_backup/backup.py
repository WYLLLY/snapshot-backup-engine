import hashlib
import json
import os
import re
import time
import uuid
from collections.abc import Callable
from pathlib import Path, PurePosixPath

from .catalog import Repository
from .domain import BackupError, ManifestEntry
from .filesystem import DIR_FLAGS, disjoint, open_relative, scan, stamp, validate_path


def manifest_digest(entries: list[ManifestEntry]) -> str:
    h = hashlib.sha256(b"SBE-MANIFEST-v1\n")
    for entry in sorted(entries, key=lambda e: e.path):
        h.update(
            (json.dumps(entry.values(), ensure_ascii=True, separators=(",", ":")) + "\n").encode(
                "ascii"
            )
        )
    return h.hexdigest()


def validate_manifest(entries: list[ManifestEntry]) -> None:
    paths = {e.path: e for e in entries}
    if len(paths) != len(entries) or "." not in paths or paths["."].kind != "dir":
        raise BackupError("Invalid manifest root or duplicate paths", 3)
    for e in entries:
        validate_path(e.path)
        if not 0 <= e.mode <= 0o777:
            raise BackupError("Invalid permission bits", 3)
        if e.path == ".":
            if e.parent_path is not None:
                raise BackupError("Invalid root parent", 3)
        else:
            parent = str(PurePosixPath(e.path).parent)
            if e.parent_path != parent or parent not in paths or paths[parent].kind != "dir":
                raise BackupError("Invalid manifest parent", 3)
        if e.kind == "file":
            if (
                e.digest is None
                or re.fullmatch("[0-9a-f]{64}", e.digest) is None
                or e.size is None
                or e.size < 0
            ):
                raise BackupError("Invalid object reference", 3)
        elif e.kind != "dir" or e.digest is not None or e.size is not None:
            raise BackupError("Invalid entry type", 3)


def load_manifest(repo: Repository, identifier: str) -> list[ManifestEntry]:
    try:
        if str(uuid.UUID(identifier)) != identifier:
            raise ValueError("Noncanonical UUID")
    except ValueError as exc:
        raise BackupError("Invalid snapshot identifier", 2) from exc
    header = repo.db.execute(
        "SELECT entry_count,file_count,logical_bytes,manifest_sha256 FROM snapshots WHERE id=?",
        (identifier,),
    ).fetchone()
    if header is None:
        raise BackupError("Snapshot not found", 2)
    entries = [
        ManifestEntry(*row)
        for row in repo.db.execute(
            "SELECT path,parent_path,kind,digest,size,mode,mtime_ns FROM entries WHERE snapshot_id=? ORDER BY path COLLATE BINARY",
            (identifier,),
        )
    ]
    validate_manifest(entries)
    counts = (
        len(entries),
        sum(e.kind == "file" for e in entries),
        sum(e.size or 0 for e in entries),
        manifest_digest(entries),
    )
    if counts != header:
        raise BackupError("Manifest checksum or counters mismatch", 3)
    return entries


def backup(repo: Repository, source: Path, announce: Callable[[str], None] | None = None) -> str:
    disjoint(repo.root, source)
    if source.is_symlink():
        raise BackupError("Source root cannot be a symlink", 2)
    source = source.resolve()
    identifier = str(uuid.uuid4())
    if announce is not None:
        announce(identifier)
    started = time.time_ns()
    root = os.open(source, DIR_FLAGS)
    begun = False
    try:
        repo.db.execute("BEGIN IMMEDIATE")
        begun = True
        scanned = scan(source)
        entries: list[ManifestEntry] = []
        if stamp(os.fstat(root)) != next(e.stamp for e in scanned if e.path == "."):
            raise BackupError("Source root replaced")
        for e in scanned:
            obj = None
            if e.kind == "file":
                fd = open_relative(root, e.path)
                try:
                    obj = repo.store.put(fd, e.stamp)
                finally:
                    os.close(fd)
                repo.db.execute(
                    "INSERT INTO objects VALUES (?,?) ON CONFLICT(digest) DO NOTHING",
                    (obj.digest, obj.size),
                )
                if repo.db.execute(
                    "SELECT size FROM objects WHERE digest=?", (obj.digest,)
                ).fetchone() != (obj.size,):
                    raise BackupError("Object metadata mismatch", 3)
            entry = ManifestEntry(
                e.path,
                None if e.path == "." else str(PurePosixPath(e.path).parent),
                e.kind,
                None if obj is None else obj.digest,
                None if obj is None else obj.size,
                e.mode,
                e.mtime_ns,
            )
            entries.append(entry)
            repo.db.execute(
                "INSERT INTO entries VALUES (?,?,?,?,?,?,?,?)", (identifier, *entry.values())
            )
            repo.hook("after_entry")
        for e in scanned:
            fd = open_relative(root, e.path, DIR_FLAGS if e.kind == "dir" else os.O_RDONLY)
            try:
                if stamp(os.fstat(fd)) != e.stamp:
                    raise BackupError("Source changed before publication")
            finally:
                os.close(fd)
        validate_manifest(entries)
        repo.hook("before_header")
        repo.db.execute(
            "INSERT INTO snapshots VALUES (?,?,?,?,?,?,?,?)",
            (
                identifier,
                str(source),
                started,
                time.time_ns(),
                len(entries),
                sum(e.kind == "file" for e in entries),
                sum(e.size or 0 for e in entries),
                manifest_digest(entries),
            ),
        )
        repo.hook("before_commit")
        repo.db.execute("COMMIT")
        repo.hook("after_commit")
        return identifier
    except BaseException:
        if begun and repo.db.in_transaction:
            repo.db.execute("ROLLBACK")
        raise
    finally:
        os.close(root)
