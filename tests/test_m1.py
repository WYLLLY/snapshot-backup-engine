import hashlib
import os
import sqlite3
from pathlib import Path

import pytest
from typer.testing import CliRunner

from snapshot_backup.catalog import Repository
from snapshot_backup.cli import app
from snapshot_backup.domain import BackupError
from snapshot_backup.filesystem import scan, validate_path


def test_init_schema_and_no_overwrite(tmp_path):
    root = tmp_path / "repo"
    Repository.initialize(root)
    assert (root / "metadata.sqlite3").is_file()
    assert (root / ".lock").is_file()
    with sqlite3.connect(root / "metadata.sqlite3") as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM repository").fetchone()[0] == 1
    with pytest.raises(BackupError):
        Repository.initialize(root)


def test_scan_full_tree(tmp_path):
    (tmp_path / "empty").mkdir()
    (tmp_path / ".hidden").write_bytes(b"abc")
    (tmp_path / "été").write_bytes(b"")
    entries = scan(tmp_path)
    assert [e.path for e in entries] == [".", ".hidden", "empty", "été"]
    assert entries[1].size == 3
    assert entries[2].kind == "dir"


@pytest.mark.parametrize("name", ["link", "broken"])
def test_scan_rejects_links(tmp_path, name):
    (tmp_path / name).symlink_to(tmp_path / ("missing" if name == "broken" else "."))
    with pytest.raises(BackupError):
        scan(tmp_path)


def test_scan_rejects_fifo(tmp_path):
    os.mkfifo(tmp_path / "fifo")
    with pytest.raises(BackupError):
        scan(tmp_path)


@pytest.mark.parametrize(
    "path", ["/x", "../x", "a/../x", "a//x", "a/./x", "a\\x", "C:x", "a\x00x", "a\nx", "a/", ""]
)
def test_bad_paths(path):
    with pytest.raises(BackupError):
        validate_path(path)


def test_store_deduplicates_and_validates(tmp_path):
    root = tmp_path / "repo"
    Repository.initialize(root)
    src = tmp_path / "source"
    src.write_bytes(bytes(range(256)) * 9000)
    before = src.stat()
    with Repository(root) as repo:
        first = repo.put_file(src)
        second = repo.put_file(src)
        expected = hashlib.sha256(src.read_bytes()).hexdigest()
        assert first.digest == second.digest == expected
        assert first.size == src.stat().st_size
        final = root / "objects" / expected[:2] / expected
        assert final.read_bytes() == src.read_bytes()
        assert final.stat().st_nlink == 1
        assert len(list((root / "objects").glob("*/*"))) == 1
        assert repo.db.execute("SELECT count(*) FROM objects").fetchone()[0] == 1
        with pytest.raises(sqlite3.IntegrityError):
            repo.db.execute("INSERT INTO objects VALUES ('bad',-1)")
        assert src.stat().st_mtime_ns == before.st_mtime_ns
        assert src.stat().st_ino == before.st_ino


def test_corrupt_existing_object_is_not_replaced(tmp_path):
    root, src = tmp_path / "repo", tmp_path / "source"
    Repository.initialize(root)
    src.write_bytes(b"original")
    with Repository(root) as repo:
        obj = repo.put_file(src)
        target = root / "objects" / obj.digest[:2] / obj.digest
        target.chmod(0o600)
        target.write_bytes(b"corrupt")
        with pytest.raises(BackupError):
            repo.put_file(src)
        assert target.read_bytes() == b"corrupt"


def test_empty_object(tmp_path):
    root, src = tmp_path / "repo", tmp_path / "empty"
    src.touch()
    Repository.initialize(root)
    with Repository(root) as repo:
        assert repo.put_file(src).digest == hashlib.sha256(b"").hexdigest()


def test_cli_init_scan_errors(tmp_path):
    runner = CliRunner()
    root = tmp_path / "repo"
    result = runner.invoke(app, ["--repo", str(root), "init"])
    assert result.exit_code == 0
    assert (root / "metadata.sqlite3").exists()
    source = tmp_path / "src"
    source.mkdir()
    (source / "file").write_text("hello")
    result = runner.invoke(app, ["--repo", str(root), "scan", str(source)])
    assert result.exit_code == 0
    assert "file" in result.stdout
    assert runner.invoke(app, ["--repo", str(root), "scan", str(root)]).exit_code == 2
    assert runner.invoke(app, ["--help"]).exit_code == 0


def test_source_inside_repository_rejected(tmp_path):
    root = tmp_path / "repo"
    Repository.initialize(root)
    with Repository(root) as repo, pytest.raises(BackupError):
        repo.put_file(root / "metadata.sqlite3")


def test_source_change_during_read(tmp_path):
    root, src = tmp_path / "repo", tmp_path / "source"
    Repository.initialize(root)
    src.write_bytes(b"original")

    def mutate(point):
        if point == "after_chunk":
            src.write_bytes(b"changed")

    with Repository(root, mutate) as repo:
        with pytest.raises(BackupError):
            repo.put_file(src)
        assert repo.db.execute("SELECT count(*) FROM objects").fetchone()[0] == 0
    assert not list((root / "objects").glob("*/*"))


def test_sync_failure_prevents_publication(tmp_path, monkeypatch):
    from snapshot_backup import object_store

    root, src = tmp_path / "repo", tmp_path / "source"
    Repository.initialize(root)
    src.write_bytes(b"original")

    def fail(fd):
        raise OSError("injected fsync failure")

    monkeypatch.setattr(object_store, "sync", fail)
    with Repository(root) as repo:
        with pytest.raises(OSError, match="injected"):
            repo.put_file(src)
        assert repo.db.execute("SELECT count(*) FROM objects").fetchone()[0] == 0
    assert not list((root / "objects").glob("*/*"))


def test_process_lock(tmp_path):
    import subprocess
    import sys

    root = tmp_path / "repo"
    Repository.initialize(root)
    code = """
import sys
from pathlib import Path
from snapshot_backup.catalog import Repository
from snapshot_backup.domain import BackupError
try:
    with Repository(Path(sys.argv[1])):
        pass
except BackupError as exc:
    sys.exit(exc.code)
"""
    with Repository(root):
        result = subprocess.run(
            [sys.executable, "-c", code, str(root)],
            timeout=10,
            check=False,
            env={**os.environ, "PYTHONPATH": str(Path("src").resolve())},
        )
        assert result.returncode == 4
    assert (
        subprocess.run(
            [sys.executable, "-c", code, str(root)],
            timeout=10,
            check=False,
            env={**os.environ, "PYTHONPATH": str(Path("src").resolve())},
        ).returncode
        == 0
    )


def test_sync_failure_closes_descriptors(tmp_path, monkeypatch):
    import fcntl

    from snapshot_backup import object_store

    root, src = tmp_path / "repo", tmp_path / "source"
    Repository.initialize(root)
    src.write_bytes(b"x")

    def descriptors():
        result = set()
        for fd in range(256):
            try:
                fcntl.fcntl(fd, fcntl.F_GETFD)
                result.add(fd)
            except OSError:
                pass
        return result

    def fail(fd):
        raise OSError("sync failure")

    with Repository(root) as repo:
        before = descriptors()
        monkeypatch.setattr(object_store, "sync", fail)
        for _ in range(3):
            with pytest.raises(OSError):
                repo.put_file(src)
        assert descriptors() == before


def test_retry_after_shard_parent_sync_failure(tmp_path, monkeypatch):
    from snapshot_backup import object_store

    root, src = tmp_path / "repo", tmp_path / "source"
    Repository.initialize(root)
    src.write_bytes(b"x")
    identity = (root / "objects").stat().st_ino
    original = object_store.sync
    failed = False
    retry_syncs = []

    def once(fd):
        nonlocal failed
        if os.fstat(fd).st_ino == identity:
            if not failed:
                failed = True
                raise OSError("parent sync interrupted")
            retry_syncs.append(fd)
        original(fd)

    monkeypatch.setattr(object_store, "sync", once)
    with Repository(root) as repo:
        with pytest.raises(OSError, match="parent sync interrupted"):
            repo.put_file(src)
        repo.put_file(src)
        assert retry_syncs, "Existing shards still require durable parent publication"
