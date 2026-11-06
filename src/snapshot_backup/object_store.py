import hashlib
import os
import stat
import uuid
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path

from .domain import BackupError, ObjectInfo
from .filesystem import BLOCK, DIR_FLAGS, stamp, sync

Hook = Callable[[str], None]


def no_fault(point: str) -> None:
    pass


def digest_fd(fd: int) -> ObjectInfo:
    os.lseek(fd, 0, os.SEEK_SET)
    h = hashlib.sha256()
    size = 0
    while data := os.read(fd, BLOCK):
        h.update(data)
        size += len(data)
    return ObjectInfo(h.hexdigest(), size)


class ObjectStore:
    def __init__(self, root: Path, hook: Hook = no_fault) -> None:
        self.root, self.hook = root, hook

    def validate(self, obj: ObjectInfo) -> None:
        try:
            parent = os.open(self.root / "objects", DIR_FLAGS)
        except OSError as exc:
            raise BackupError("Missing or unsafe object storage root", 3) from exc
        try:
            shard = os.open(obj.digest[:2], DIR_FLAGS, dir_fd=parent)
            try:
                fd = os.open(obj.digest, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=shard)
                try:
                    if not stat.S_ISREG(os.fstat(fd).st_mode) or digest_fd(fd) != obj:
                        raise BackupError(f"Corrupt object: {obj.digest}", 3)
                finally:
                    os.close(fd)
            finally:
                os.close(shard)
        except OSError as exc:
            raise BackupError(f"Missing or unsafe object: {obj.digest}", 3) from exc
        finally:
            os.close(parent)

    def put(self, source: int, expected: tuple[int, ...] | None = None) -> ObjectInfo:
        with ExitStack() as resources:
            before = os.fstat(source)
            if not stat.S_ISREG(before.st_mode) or (
                expected is not None and stamp(before) != expected
            ):
                raise BackupError("Source substituted before read")
            self.hook("before_temp")
            temp_parent = os.open(self.root / "tmp", DIR_FLAGS)
            resources.callback(os.close, temp_parent)
            objects = os.open(self.root / "objects", DIR_FLAGS)
            resources.callback(os.close, objects)
            operation = str(uuid.uuid4())
            os.mkdir(operation, 0o700, dir_fd=temp_parent)
            temp_dir = os.open(operation, DIR_FLAGS, dir_fd=temp_parent)
            resources.callback(os.close, temp_dir)
            name = f"{uuid.uuid4()}.part"
            fd = os.open(
                name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=temp_dir
            )
            resources.callback(os.close, fd)
            try:
                h = hashlib.sha256()
                size = 0
                while data := os.read(source, BLOCK):
                    h.update(data)
                    size += len(data)
                    view = memoryview(data)
                    while view:
                        written = os.write(fd, view)
                        if written <= 0:
                            raise OSError("Short write without progress")
                        view = view[written:]
                    self.hook("after_chunk")
                obj = ObjectInfo(h.hexdigest(), size)
                if stamp(os.fstat(source)) != stamp(before) or size != before.st_size:
                    raise BackupError("Source changed during read")
                self.hook("before_validation")
                if digest_fd(fd) != obj:
                    raise BackupError("Temporary object failed verification", 3)
                os.fchmod(fd, 0o400)
                self.hook("before_sync")
                sync(fd)
                try:
                    os.mkdir(obj.digest[:2], 0o700, dir_fd=objects)
                except FileExistsError:
                    pass
                sync(objects)
                shard = os.open(obj.digest[:2], DIR_FLAGS, dir_fd=objects)
                try:
                    try:
                        os.link(
                            name,
                            obj.digest,
                            src_dir_fd=temp_dir,
                            dst_dir_fd=shard,
                            follow_symlinks=False,
                        )
                        self.hook("after_link")
                    except FileExistsError:
                        self.validate(obj)
                    sync(shard)
                finally:
                    os.close(shard)
                self.hook("object_durable")
                return obj
            finally:
                os.unlink(name, dir_fd=temp_dir)
                sync(temp_dir)
                os.rmdir(operation, dir_fd=temp_parent)
                sync(temp_parent)
