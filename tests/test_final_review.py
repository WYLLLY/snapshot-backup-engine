import hashlib
import os

import pytest
from typer.testing import CliRunner

from snapshot_backup.backup import backup
from snapshot_backup.catalog import Repository
from snapshot_backup.cli import app
from snapshot_backup.domain import BackupError


def setup_repo(tmp_path):
    root, source = tmp_path / "repo", tmp_path / "source"
    source.mkdir()
    (source / "data").write_bytes(b"source")
    Repository.initialize(root)
    with Repository(root) as repo:
        sid = backup(repo, source)
    return root, source, sid


def test_control_database_alias_cannot_mutate_source(tmp_path):
    root, source, _ = setup_repo(tmp_path)
    alias = source / "database-alias"
    os.link(root / "metadata.sqlite3", alias)
    before = hashlib.sha256(alias.read_bytes()).hexdigest()
    result = CliRunner().invoke(app, ["--repo", str(root), "backup", str(source)])
    assert result.exit_code == 3
    assert hashlib.sha256(alias.read_bytes()).hexdigest() == before


@pytest.mark.parametrize("suffix", ["-journal", "-wal", "-shm"])
def test_shared_sqlite_sidecar_rejected_before_open(tmp_path, suffix):
    root, source, _ = setup_repo(tmp_path)
    sidecar = root / f"metadata.sqlite3{suffix}"
    sidecar.write_bytes(b"preserve linked control file")
    alias = source / "sidecar-alias"
    os.link(sidecar, alias)
    with pytest.raises(BackupError), Repository(root):
        pass
    assert alias.read_bytes() == b"preserve linked control file"


@pytest.mark.parametrize("damage", ["missing", "symlink", "file"])
def test_invalid_cas_root_integrity_exit(tmp_path, damage):
    import shutil

    root, _, sid = setup_repo(tmp_path)
    shutil.rmtree(root / "objects")
    if damage == "symlink":
        (root / "objects").symlink_to(tmp_path, target_is_directory=True)
    elif damage == "file":
        (root / "objects").write_bytes(b"wrong type")
    runner = CliRunner()
    prefix = ["--repo", str(root)]
    assert runner.invoke(app, prefix + ["verify"]).exit_code == 3
    assert runner.invoke(app, prefix + ["verify", "--snapshot", sid]).exit_code == 3
    assert runner.invoke(app, prefix + ["restore", sid, str(tmp_path / "dest")]).exit_code == 3
    assert not (tmp_path / "dest").exists()


def test_database_alias_rejected_before_schema_migration(tmp_path):
    root, source = tmp_path / "repo", tmp_path / "source"
    source.mkdir()
    Repository.initialize(root)
    alias = source / "database-alias"
    os.link(root / "metadata.sqlite3", alias)
    before = alias.read_bytes()
    result = CliRunner().invoke(app, ["--repo", str(root), "scan", str(source)])
    assert result.exit_code == 3
    assert alias.read_bytes() == before


def test_cas_loss_during_open_session_is_integrity_error(tmp_path):
    from snapshot_backup.domain import ObjectInfo
    from snapshot_backup.maintenance import verify

    root, _, _ = setup_repo(tmp_path)
    with Repository(root) as repo:
        digest, size = repo.db.execute("SELECT digest,size FROM objects LIMIT 1").fetchone()
        (root / "objects").rename(root / "objects-moved")
        assert verify(repo).errors
        with pytest.raises(BackupError) as failure:
            repo.store.validate(ObjectInfo(digest, size))
        assert failure.value.code == 3
