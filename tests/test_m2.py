import hashlib
import os
import sqlite3

import pytest
from typer.testing import CliRunner

from snapshot_backup.backup import backup, load_manifest
from snapshot_backup.catalog import Repository
from snapshot_backup.cli import app
from snapshot_backup.domain import BackupError
from snapshot_backup.restore import restore


def fixture_tree(tmp_path):
    root, source = tmp_path / "repo", tmp_path / "source"
    source.mkdir()
    (source / "empty").mkdir()
    (source / "a").write_bytes(b"alpha")
    (source / "b").write_bytes(b"alpha")
    (source / "old").write_bytes(b"old")
    Repository.initialize(root)
    return root, source


def test_complete_independent_snapshots_and_restore(tmp_path):
    root, source = fixture_tree(tmp_path)
    with Repository(root) as repo:
        first = backup(repo, source)
        assert len(first) == 36
        assert len(load_manifest(repo, first)) == 5
        (source / "a").rename(source / "renamed")
        (source / "b").write_bytes(b"beta")
        (source / "old").unlink()
        (source / "added").write_bytes(b"alpha")
        second = backup(repo, source)
        assert len(second) == 36 and second != first
        assert repo.db.execute("SELECT count(*) FROM objects").fetchone()[0] == 3
        third = backup(repo, source)
        assert third not in (first, second)
        assert repo.db.execute("SELECT count(*) FROM objects").fetchone()[0] == 3
        assert repo.db.execute("PRAGMA user_version").fetchone()[0] == 2
        restore(repo, first, tmp_path / "r1")
        restore(repo, second, tmp_path / "r2")
    assert (tmp_path / "r1/a").read_bytes() == b"alpha"
    assert (tmp_path / "r1/old").read_bytes() == b"old"
    assert not (tmp_path / "r2/old").exists()
    assert (tmp_path / "r2/b").read_bytes() == b"beta"
    assert (tmp_path / "r2/empty").is_dir()
    restored = tmp_path / "r2/renamed"
    assert restored.stat().st_nlink == 1
    restored.write_bytes(b"local edit")
    assert (
        root
        / "objects"
        / hashlib.sha256(b"alpha").hexdigest()[:2]
        / hashlib.sha256(b"alpha").hexdigest()
    ).read_bytes() == b"alpha"


def test_restore_metadata_and_empty_tree(tmp_path):
    root, source = tmp_path / "repo", tmp_path / "source"
    source.mkdir()
    Repository.initialize(root)
    with Repository(root) as repo:
        sid = backup(repo, source)
        assert len(sid) == 36
        restore(repo, sid, tmp_path / "empty-restore")
        assert list((tmp_path / "empty-restore").iterdir()) == []
        f = source / "script"
        f.write_bytes(b"executable")
        f.chmod(0o755)
        os.utime(f, ns=(1234567890000000000, 1234567890000000000))
        sid = backup(repo, source)
        restore(repo, sid, tmp_path / "full-restore")
        result = tmp_path / "full-restore/script"
        assert result.stat().st_mode & 0o777 == 0o755
        assert result.stat().st_mtime_ns == f.stat().st_mtime_ns


def test_before_commit_failure_publishes_nothing(tmp_path):
    root, source = fixture_tree(tmp_path)

    def fail(point):
        if point == "before_commit":
            raise OSError("injected failure")

    with Repository(root, fail) as repo:
        with pytest.raises(OSError, match="injected"):
            backup(repo, source)
        assert repo.db.execute("SELECT count(*) FROM snapshots").fetchone()[0] == 0
        assert repo.db.execute("SELECT count(*) FROM entries").fetchone()[0] == 0
    with Repository(root) as repo:
        assert len(backup(repo, source)) == 36


def test_sql_immutability(tmp_path):
    root, source = fixture_tree(tmp_path)
    with Repository(root) as repo:
        sid = backup(repo, source)
        assert len(sid) == 36
        for sql in (
            "DELETE FROM entries",
            "UPDATE snapshots SET logical_bytes=0",
            "DELETE FROM snapshots",
            "UPDATE entries SET path='evil'",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                repo.db.execute(sql)
        with pytest.raises(sqlite3.IntegrityError):
            repo.db.execute(
                "INSERT INTO entries VALUES (?, 'late', '.', 'dir', NULL, NULL, 448, 0)", (sid,)
            )
        assert repo.db.execute("PRAGMA foreign_keys").fetchone() == (1,)


@pytest.mark.parametrize("destination", ["exists", "link", "source", "repo"])
def test_unsafe_destination(tmp_path, destination):
    root, source = fixture_tree(tmp_path)
    dest = tmp_path / destination
    if destination == "exists":
        dest.mkdir()
    elif destination == "link":
        dest.symlink_to(tmp_path / "missing")
    with Repository(root) as repo:
        sid = backup(repo, source)
        assert len(sid) == 36
        with pytest.raises(BackupError):
            restore(repo, sid, dest)


def test_corruption_prevents_valid_restore(tmp_path):
    root, source = fixture_tree(tmp_path)
    with Repository(root) as repo:
        sid = backup(repo, source)
        assert len(sid) == 36
        obj = next((root / "objects").glob("*/*"))
        obj.chmod(0o600)
        obj.write_bytes(b"corrupt")
        with pytest.raises(BackupError):
            restore(repo, sid, tmp_path / "dest")


def test_cli_snapshot_flow(tmp_path):
    root, source = fixture_tree(tmp_path)
    runner = CliRunner()
    prefix = ["--repo", str(root)]
    result = runner.invoke(app, prefix + ["backup", str(source)])
    assert result.exit_code == 0
    sid = result.stdout.strip()
    assert len(sid) == 36
    assert sid in runner.invoke(app, prefix + ["snapshots"]).stdout
    assert "old" in runner.invoke(app, prefix + ["ls", sid]).stdout
    assert runner.invoke(app, prefix + ["restore", sid, str(tmp_path / "restored")]).exit_code == 0


def test_punctuation_names_and_file_directory_replacement(tmp_path):
    root, source = fixture_tree(tmp_path)
    (source / "!first").write_bytes(b"!")
    with Repository(root) as repo:
        sid = backup(repo, source)
        assert len(sid) == 36
        (source / "a").unlink()
        (source / "a").mkdir()
        (source / "a/child").write_bytes(b"dir now")
        (source / "empty").rmdir()
        (source / "empty").write_bytes(b"file now")
        sid = backup(repo, source)
        restore(repo, sid, tmp_path / "dest")
        assert (tmp_path / "dest/a/child").read_bytes() == b"dir now"
        assert (tmp_path / "dest/empty").read_bytes() == b"file now"


def test_migration_failure_rolls_back_schema(tmp_path):
    root = tmp_path / "repo"
    Repository.initialize(root)

    def fail(point):
        if point == "before_migration_commit":
            raise OSError("migration failed")

    with pytest.raises(OSError), Repository(root, fail):
        pass
    with sqlite3.connect(root / "metadata.sqlite3") as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        assert (
            db.execute("SELECT count(*) FROM sqlite_master WHERE name='snapshots'").fetchone()[0]
            == 0
        )
    with Repository(root) as repo:
        assert repo.db.execute("PRAGMA user_version").fetchone()[0] == 2


def test_uncommitted_manifest_invisible(tmp_path):
    root, source = fixture_tree(tmp_path)
    seen = []

    def observe(point):
        if point == "before_commit":
            with sqlite3.connect(root / "metadata.sqlite3") as other:
                seen.append(other.execute("SELECT count(*) FROM snapshots").fetchone()[0])
                assert other.execute("SELECT count(*) FROM entries").fetchone()[0] == 0

    with Repository(root, observe) as repo:
        backup(repo, source)
    assert seen == [0]


def test_bad_manifest_rejected_before_destination(tmp_path):
    root, source = fixture_tree(tmp_path)
    with Repository(root) as repo:
        sid = backup(repo, source)
        repo.db.execute("DROP TRIGGER entries_no_update")
        repo.db.execute("PRAGMA ignore_check_constraints=ON")
        repo.db.execute(
            "UPDATE entries SET path='../escape' WHERE snapshot_id=? AND path='a'", (sid,)
        )
        with pytest.raises(BackupError):
            restore(repo, sid, tmp_path / "dest")
    assert not (tmp_path / "dest").exists()
    assert not (tmp_path / "escape").exists()


def test_backup_announces_identifier(tmp_path):
    root, source = fixture_tree(tmp_path)
    result = CliRunner().invoke(app, ["--repo", str(root), "backup", str(source)])
    assert result.exit_code == 0
    assert result.stdout.strip() in result.stderr


def test_failed_begin_closes_source_descriptor(tmp_path):
    root, source = fixture_tree(tmp_path)
    source_stat = source.stat()

    def source_descriptors():
        result = set()
        for fd in range(256):
            try:
                opened = os.fstat(fd)
            except OSError:
                continue
            if os.path.samestat(opened, source_stat):
                result.add(fd)
        return result

    with (
        Repository(root) as repo,
        sqlite3.connect(root / "metadata.sqlite3", autocommit=True) as other,
    ):
        other.execute("BEGIN IMMEDIATE")
        repo.db.execute("PRAGMA busy_timeout=1")
        before = source_descriptors()
        try:
            for _ in range(3):
                with pytest.raises(sqlite3.OperationalError, match="locked"):
                    backup(repo, source)
            assert source_descriptors() == before
        finally:
            other.execute("ROLLBACK")
