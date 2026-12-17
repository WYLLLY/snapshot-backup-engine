import os
import select
import signal
import subprocess
import sys
import uuid

import pytest
from typer.testing import CliRunner

from snapshot_backup.backup import backup
from snapshot_backup.catalog import Repository
from snapshot_backup.cli import app
from snapshot_backup.domain import BackupError
from snapshot_backup.maintenance import recover, verify
from snapshot_backup.restore import restore


def scenario(tmp_path):
    root, source = tmp_path / "repo", tmp_path / "source"
    Repository.initialize(root)
    source.mkdir()
    (source / "a").write_bytes(b"original")
    (source / "nested").mkdir()
    (source / "nested/b").write_bytes(b"duplicate")
    with Repository(root) as repo:
        sid = backup(repo, source)
    return root, source, sid


def test_verify_checks_objects(tmp_path):
    root, _, sid = scenario(tmp_path)
    with Repository(root) as repo:
        report = verify(repo)
        assert not report.errors
        assert report.checked == 2
        assert verify(repo, sid).checked == 2


@pytest.mark.parametrize("damage", ["missing", "truncate", "symlink"])
def test_verify_detects_damage(tmp_path, damage):
    root, _, _ = scenario(tmp_path)
    obj = next((root / "objects").glob("*/*"))
    if damage == "missing":
        obj.unlink()
    elif damage == "truncate":
        obj.chmod(0o600)
        obj.write_bytes(b"x")
    else:
        obj.unlink()
        obj.symlink_to(tmp_path / "outside")
    with Repository(root) as repo:
        assert verify(repo).errors
    assert CliRunner().invoke(app, ["--repo", str(root), "verify"]).exit_code == 3


def test_recover_owned_temps_only_and_idempotent(tmp_path):
    root, _, _ = scenario(tmp_path)
    operation = root / "tmp" / str(uuid.uuid4())
    operation.mkdir()
    (operation / f"{uuid.uuid4()}.part").write_bytes(b"partial")
    sentinel = root / "tmp/unrecognized"
    sentinel.write_bytes(b"preserve")
    with Repository(root) as repo:
        report = recover(repo)
        assert report.removed == 1
        assert sentinel.read_bytes() == b"preserve"
        assert not operation.exists()
        assert recover(repo).removed == 0
        assert not verify(repo).errors


def test_valid_orphan_is_retained(tmp_path):
    root, source, _ = scenario(tmp_path)

    def fail(point):
        if point == "object_durable":
            raise OSError("stop before catalog")

    (source / "a").write_bytes(b"new orphan")
    with Repository(root, fail) as repo:
        with pytest.raises(OSError):
            backup(repo, source)
        report = verify(repo)
        assert not report.errors
        assert report.orphans
        count = len(list((root / "objects").glob("*/*")))
        recover(repo)
        assert len(list((root / "objects").glob("*/*"))) == count


CHILD = """
import sys
from pathlib import Path
from snapshot_backup.catalog import Repository
from snapshot_backup.backup import backup
from snapshot_backup.restore import restore
from snapshot_backup.maintenance import recover
root, source, checkpoint, sid, destination = sys.argv[1:]
def hook(point):
    if point == checkpoint:
        print('READY', flush=True)
        sys.stdin.read(1)
with Repository(Path(root), hook) as repo:
    if checkpoint.startswith('recovery_'):
        recover(repo)
    elif checkpoint.startswith('restore_'):
        restore(repo, sid, Path(destination))
    else:
        backup(repo, Path(source))
print('SUCCESS', flush=True)
"""


def kill_at(root, source, checkpoint, sid, destination):
    child = subprocess.Popen(
        [sys.executable, "-c", CHILD, str(root), str(source), checkpoint, sid, str(destination)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert select.select([child.stdout], [], [], 15)[0], "Child never reached checkpoint"
        assert child.stdout.readline().strip() == b"READY"
        child.kill()
        out, err = child.communicate(timeout=10)
        assert child.returncode == -signal.SIGKILL, err
        assert b"SUCCESS" not in out
    finally:
        if child.poll() is None:
            child.kill()
            child.communicate(timeout=10)


@pytest.mark.parametrize(
    "checkpoint",
    [
        "before_temp",
        "after_chunk",
        "before_validation",
        "before_sync",
        "after_link",
        "object_durable",
        "after_entry",
        "before_header",
        "before_commit",
        "after_commit",
    ],
)
def test_kill_backup_recovery(tmp_path, checkpoint):
    root, source, old = scenario(tmp_path)
    (source / "a").write_bytes(b"new data" * 200000)
    kill_at(root, source, checkpoint, old, tmp_path / "unused")
    with Repository(root) as repo:
        expected = 2 if checkpoint == "after_commit" else 1
        assert repo.db.execute("SELECT count(*) FROM snapshots").fetchone()[0] == expected
        assert not verify(repo).errors
        recover(repo)
        assert not list((root / "tmp").iterdir())
        assert recover(repo).removed == 0
        restore(repo, old, tmp_path / "old")
        assert (tmp_path / "old/a").read_bytes() == b"original"
        sid = backup(repo, source)
        restore(repo, sid, tmp_path / "new")
        assert (tmp_path / "new/a").read_bytes() == b"new data" * 200000


@pytest.mark.parametrize("checkpoint", ["restore_after_copy", "restore_before_link"])
def test_kill_restore_never_publishes_partial_file(tmp_path, checkpoint):
    root, source, sid = scenario(tmp_path)
    sentinel = tmp_path / "outside"
    sentinel.write_bytes(b"untouched")
    destination = tmp_path / "dest"
    kill_at(root, source, checkpoint, sid, destination)
    assert sentinel.read_bytes() == b"untouched"
    assert not (destination / "a").exists()
    for file in destination.rglob("*"):
        if file.is_file() and not file.name.endswith(".part"):
            assert file.read_bytes() in (b"original", b"duplicate")


def test_generated_tree_roundtrip(tmp_path):
    import random

    root, source, _ = scenario(tmp_path)
    rng = random.Random(42)
    expected = {}
    for i in range(80):
        content = rng.choice([b"duplicate", b"", rng.randbytes(128)])
        name = f"nested/file-{i}"
        (source / name).write_bytes(content)
        expected[name] = content
    with Repository(root) as repo:
        sid = backup(repo, source)
        restore(repo, sid, tmp_path / "dest")
        assert not verify(repo).errors
    assert all(
        (tmp_path / "dest" / name).read_bytes() == content for name, content in expected.items()
    )


@pytest.mark.parametrize("failure", [28, 13, 5])
@pytest.mark.parametrize(
    "checkpoint", ["after_chunk", "before_sync", "before_commit", "after_commit"]
)
def test_io_faults_preserve_sources_and_history(tmp_path, failure, checkpoint):
    root, source, _ = scenario(tmp_path)
    (source / "a").write_bytes(b"new content")
    before = (source / "a").stat()

    def fail(point):
        if point == checkpoint:
            raise OSError(failure, "injected E/S failure")

    with Repository(root, fail) as repo:
        with pytest.raises(OSError):
            backup(repo, source)
        assert repo.db.execute("SELECT count(*) FROM snapshots").fetchone()[0] == (
            2 if checkpoint == "after_commit" else 1
        )
        assert not verify(repo).errors
    assert (source / "a").read_bytes() == b"new content"
    assert (source / "a").stat().st_mtime_ns == before.st_mtime_ns


def test_partial_writes_and_temp_validation(tmp_path, monkeypatch):
    from snapshot_backup import object_store

    root, source, _ = scenario(tmp_path)
    original = os.write

    def partial(fd, data):
        return original(fd, data[:3])

    monkeypatch.setattr(object_store.os, "write", partial)
    (source / "a").write_bytes(b"partial writes handled")
    with Repository(root) as repo:
        sid = backup(repo, source)
        restore(repo, sid, tmp_path / "dest")
        assert (tmp_path / "dest/a").read_bytes() == b"partial writes handled"

    def corrupt(point):
        if point == "before_validation":
            next((root / "tmp").glob("*/*.part")).write_bytes(b"corrupt temp")

    (source / "a").write_bytes(b"new snapshot")
    with Repository(root, corrupt) as repo:
        with pytest.raises(BackupError, match="verification"):
            backup(repo, source)
        assert repo.db.execute("SELECT count(*) FROM snapshots").fetchone()[0] == 2


def test_recover_preserves_symlinks_and_foreign_files(tmp_path):
    root, _, _ = scenario(tmp_path)
    sentinel = tmp_path / "sentinel"
    sentinel.write_bytes(b"outside")
    operation = root / "tmp" / str(uuid.uuid4())
    operation.mkdir()
    (operation / f"{uuid.uuid4()}.part").symlink_to(sentinel)
    (operation / "foreign").write_bytes(b"preserve")
    with Repository(root) as repo:
        report = recover(repo)
        assert report.removed == 0
        assert report.warnings
    assert sentinel.read_bytes() == b"outside"
    assert (operation / "foreign").read_bytes() == b"preserve"


def test_manifest_checksum_and_unsafe_shard(tmp_path):
    root, _, _ = scenario(tmp_path)
    with Repository(root) as repo:
        repo.db.execute("DROP TRIGGER snapshots_no_update")
        repo.db.execute("UPDATE snapshots SET manifest_sha256=?", ("0" * 64,))
        assert verify(repo).errors
    root2 = tmp_path / "repo2"
    Repository.initialize(root2)
    (root2 / "objects/aa").symlink_to(tmp_path, target_is_directory=True)
    with Repository(root2) as repo:
        assert verify(repo).errors


def test_kill_recovery_can_be_repeated(tmp_path):
    root, source, sid = scenario(tmp_path)
    operation = root / "tmp" / str(uuid.uuid4())
    operation.mkdir()
    for _ in range(2):
        (operation / f"{uuid.uuid4()}.part").write_bytes(b"partial")
    kill_at(root, source, "recovery_after_unlink", sid, tmp_path / "unused")
    with Repository(root) as repo:
        report = recover(repo)
        assert report.removed == 1
        assert recover(repo).removed == 0
        assert not verify(repo).errors


@pytest.mark.parametrize("damage", [b"not a database\n", b"SQLite format 3\x00" + b"\x00" * 128])
def test_corrupt_catalog_exit_code(tmp_path, damage):
    root, _, _ = scenario(tmp_path)
    (root / "metadata.sqlite3").write_bytes(damage)
    result = CliRunner().invoke(app, ["--repo", str(root), "verify"])
    assert result.exit_code == 3


def test_cli_interruption_exit_130(tmp_path, monkeypatch):
    def interrupt(root):
        raise KeyboardInterrupt

    monkeypatch.setattr(Repository, "initialize", interrupt)
    result = CliRunner().invoke(app, ["--repo", str(tmp_path / "repo"), "init"])
    assert result.exit_code == 130


@pytest.mark.parametrize(
    ("checkpoint", "message"),
    [
        ("restore_after_copy", "Restored content failed verification"),
        ("restore_before_link", "Destination name collision"),
    ],
)
def test_restore_publication_failure_preserves_existing_bytes(tmp_path, checkpoint, message):
    root, source, sid = scenario(tmp_path)
    destination = tmp_path / "dest"

    def inject(point):
        if point != checkpoint:
            return
        if point == "restore_after_copy":
            (part,) = destination.glob("*.part")
            part.write_bytes(b"corrupt")
        else:
            (destination / "a").write_bytes(b"existing destination")

    with Repository(root, inject) as repo, pytest.raises(BackupError, match=message):
        restore(repo, sid, destination)
    assert (source / "a").read_bytes() == b"original"
    assert not list(destination.rglob("*.part"))
    if checkpoint == "restore_before_link":
        assert (destination / "a").read_bytes() == b"existing destination"
    else:
        assert not (destination / "a").exists()
