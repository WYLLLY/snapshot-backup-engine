import os
import re
import stat
import uuid
from dataclasses import dataclass, field

from .backup import load_manifest
from .catalog import Repository
from .domain import BackupError, ObjectInfo
from .filesystem import DIR_FLAGS, sync


@dataclass
class VerificationReport:
    checked: int = 0
    errors: list[str] = field(default_factory=list)
    orphans: list[str] = field(default_factory=list)


@dataclass
class RecoveryReport:
    removed: int = 0
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    orphans: list[str] = field(default_factory=list)


def catalog_errors(repo: Repository) -> list[str]:
    errors = [repr(row) for row in repo.db.execute("PRAGMA integrity_check") if row != ("ok",)]
    errors.extend(repr(row) for row in repo.db.execute("PRAGMA foreign_key_check"))
    return errors


def verify(repo: Repository, identifier: str | None = None) -> VerificationReport:
    report = VerificationReport(errors=catalog_errors(repo))
    if report.errors:
        return report
    if identifier is None:
        identifiers = [row[0] for row in repo.db.execute("SELECT id FROM snapshots")]
    else:
        identifiers = [identifier]
    referenced: set[str] = set()
    selected: dict[str, int] = {}
    for sid in identifiers:
        try:
            for entry in load_manifest(repo, sid):
                if entry.digest is not None and entry.size is not None:
                    referenced.add(entry.digest)
                    selected[entry.digest] = entry.size
        except BackupError as exc:
            if identifier is not None and exc.code == 2:
                raise
            report.errors.append(f"{sid!r}: {exc}")
    if identifier is None:
        selected.update(dict(repo.db.execute("SELECT digest,size FROM objects")))
        try:
            objects = os.open(repo.root / "objects", DIR_FLAGS)
        except OSError as exc:
            report.errors.append(f"Missing or unsafe object storage root: {exc}")
            return report
        try:
            for name in sorted(os.listdir(objects)):
                if re.fullmatch("[0-9a-f]{2}", name) is None:
                    report.errors.append(f"Unexpected object shard: {name!r}")
                    continue
                try:
                    shard = os.open(name, DIR_FLAGS, dir_fd=objects)
                    try:
                        for digest in os.listdir(shard):
                            if re.fullmatch("[0-9a-f]{64}", digest) is None or digest[:2] != name:
                                report.errors.append(f"Unexpected object: {name!r}/{digest!r}")
                                continue
                            info = os.stat(digest, dir_fd=shard, follow_symlinks=False)
                            if not stat.S_ISREG(info.st_mode):
                                report.errors.append(f"Unsafe object: {digest}")
                            selected.setdefault(digest, info.st_size)
                    finally:
                        os.close(shard)
                except OSError as exc:
                    report.errors.append(f"Unsafe shard {name!r}: {exc}")
        finally:
            os.close(objects)
    for digest, size in sorted(selected.items()):
        report.checked += 1
        try:
            repo.store.validate(ObjectInfo(digest, size))
            if identifier is None and digest not in referenced:
                report.orphans.append(digest)
        except (BackupError, OSError) as exc:
            report.errors.append(str(exc))
    return report


def canonical_uuid(value: str) -> bool:
    try:
        return str(uuid.UUID(value)) == value
    except ValueError:
        return False


def recover(repo: Repository) -> RecoveryReport:
    errors = catalog_errors(repo)
    for (sid,) in repo.db.execute("SELECT id FROM snapshots"):
        try:
            load_manifest(repo, sid)
        except BackupError as exc:
            errors.append(str(exc))
    if errors:
        raise BackupError(f"Catalog invalid; cleanup refused: {errors!r}", 3)
    report = RecoveryReport()
    tmp = os.open(repo.root / "tmp", DIR_FLAGS)
    try:
        for operation in sorted(os.listdir(tmp)):
            if not canonical_uuid(operation):
                report.warnings.append(f"Preserved unrecognized temporary entry {operation!r}")
                continue
            try:
                directory = os.open(operation, DIR_FLAGS, dir_fd=tmp)
            except OSError:
                report.warnings.append(f"Preserved unsafe temporary entry {operation!r}")
                continue
            try:
                for name in os.listdir(directory):
                    info = os.stat(name, dir_fd=directory, follow_symlinks=False)
                    if (
                        name.endswith(".part")
                        and canonical_uuid(name[:-5])
                        and stat.S_ISREG(info.st_mode)
                    ):
                        os.unlink(name, dir_fd=directory)
                        report.removed += 1
                        repo.hook("recovery_after_unlink")
                    else:
                        report.warnings.append(f"Preserved unrecognized temporary file {name!r}")
                sync(directory)
                if not os.listdir(directory):
                    os.rmdir(operation, dir_fd=tmp)
                sync(tmp)
            finally:
                os.close(directory)
    finally:
        os.close(tmp)
    validation = verify(repo)
    report.errors = validation.errors
    report.orphans = validation.orphans
    return report
