import os
import shutil
import uuid
from contextlib import ExitStack
from pathlib import Path, PurePosixPath

from .backup import load_manifest
from .catalog import Repository
from .domain import BackupError, ObjectInfo
from .filesystem import BLOCK, DIR_FLAGS, disjoint, open_relative, sync
from .object_store import digest_fd


def restore(repo: Repository, identifier: str, destination: Path) -> None:
    entries = load_manifest(repo, identifier)
    disjoint(repo.root, destination)
    for (source,) in repo.db.execute("SELECT DISTINCT source_root FROM snapshots"):
        disjoint(Path(source), destination)
    if destination.exists() or destination.is_symlink():
        raise BackupError("Destination must not exist", 2)
    for entry in entries:
        if entry.kind == "file":
            assert entry.digest is not None and entry.size is not None
            repo.store.validate(ObjectInfo(entry.digest, entry.size))
    with ExitStack() as resources:
        destination.mkdir(mode=0o700)
        root = os.open(destination, DIR_FLAGS)
        resources.callback(os.close, root)
        objects = os.open(repo.root / "objects", DIR_FLAGS)
        resources.callback(os.close, objects)
        directories = sorted(
            (e for e in entries if e.kind == "dir"), key=lambda e: (e.path.count("/"), e.path)
        )
        for entry in directories:
            if entry.path != ".":
                parent = open_relative(root, str(PurePosixPath(entry.path).parent), DIR_FLAGS)
                try:
                    os.mkdir(PurePosixPath(entry.path).name, 0o700, dir_fd=parent)
                    sync(parent)
                finally:
                    os.close(parent)
        for entry in entries:
            if entry.kind != "file":
                continue
            assert entry.digest is not None and entry.size is not None
            parent = open_relative(root, str(PurePosixPath(entry.path).parent), DIR_FLAGS)
            name = f"{uuid.uuid4()}.part"
            try:
                fd = os.open(
                    name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent
                )
                try:
                    source_fd = open_relative(objects, f"{entry.digest[:2]}/{entry.digest}")
                    with (
                        os.fdopen(source_fd, "rb") as source,
                        os.fdopen(os.dup(fd), "wb") as target,
                    ):
                        shutil.copyfileobj(source, target, BLOCK)
                        target.flush()
                    repo.hook("restore_after_copy")
                    if digest_fd(fd) != ObjectInfo(entry.digest, entry.size):
                        raise BackupError("Restored content failed verification", 3)
                    os.fchmod(fd, entry.mode)
                    os.utime(fd, ns=(entry.mtime_ns, entry.mtime_ns))
                    sync(fd)
                    repo.hook("restore_before_link")
                    try:
                        os.link(
                            name,
                            PurePosixPath(entry.path).name,
                            src_dir_fd=parent,
                            dst_dir_fd=parent,
                            follow_symlinks=False,
                        )
                    except FileExistsError as exc:
                        raise BackupError("Destination name collision", 2) from exc
                    sync(parent)
                finally:
                    os.close(fd)
                    os.unlink(name, dir_fd=parent)
                    sync(parent)
            finally:
                os.close(parent)
        for entry in reversed(directories):
            fd = open_relative(root, entry.path, DIR_FLAGS)
            try:
                os.fchmod(fd, entry.mode)
                os.utime(fd, ns=(entry.mtime_ns, entry.mtime_ns))
                sync(fd)
            finally:
                os.close(fd)
        parent = os.open(destination.resolve().parent, DIR_FLAGS)
        try:
            sync(parent)
        finally:
            os.close(parent)
