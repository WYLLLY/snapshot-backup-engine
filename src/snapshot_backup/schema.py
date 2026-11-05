SCHEMA2 = """
CREATE TABLE snapshots (
 id TEXT PRIMARY KEY CHECK(length(id)=36),
 source_root TEXT NOT NULL CHECK(substr(source_root,1,1)='/'),
 started_ns INTEGER NOT NULL, completed_ns INTEGER NOT NULL,
 entry_count INTEGER NOT NULL CHECK(entry_count>=1),
 file_count INTEGER NOT NULL CHECK(file_count>=0 AND file_count<entry_count),
 logical_bytes INTEGER NOT NULL CHECK(logical_bytes>=0),
 manifest_sha256 TEXT NOT NULL CHECK(length(manifest_sha256)=64
 AND manifest_sha256 NOT GLOB '*[^0-9a-f]*')
) STRICT;
CREATE TABLE entries (
 snapshot_id TEXT NOT NULL, path TEXT NOT NULL, parent_path TEXT,
 kind TEXT NOT NULL CHECK(kind IN ('file','dir')), digest TEXT, size INTEGER,
 mode INTEGER NOT NULL CHECK(mode BETWEEN 0 AND 511), mtime_ns INTEGER NOT NULL,
 PRIMARY KEY(snapshot_id,path),
 FOREIGN KEY(snapshot_id) REFERENCES snapshots(id) DEFERRABLE INITIALLY DEFERRED,
 FOREIGN KEY(snapshot_id,parent_path) REFERENCES entries(snapshot_id,path) DEFERRABLE INITIALLY DEFERRED,
 FOREIGN KEY(digest,size) REFERENCES objects(digest,size),
 CHECK((kind='file' AND digest IS NOT NULL AND size IS NOT NULL AND size>=0)
 OR (kind='dir' AND digest IS NULL AND size IS NULL)),
 CHECK((path='.' AND parent_path IS NULL AND kind='dir')
 OR (path<>'.' AND parent_path IS NOT NULL AND parent_path<>path)),
 CHECK(path='.' OR (length(path)>0 AND substr(path,1,1)<>'/' AND substr(path,-1,1)<>'/'
 AND instr(path,'//')=0 AND instr('/'||path||'/','/../')=0
 AND instr('/'||path||'/','/./')=0 AND instr(path,char(92))=0
 AND instr(path,':')=0 AND instr(path,char(0))=0))
) STRICT;
CREATE INDEX entries_digest_idx ON entries(digest);
CREATE INDEX snapshots_completed_idx ON snapshots(completed_ns,id);
CREATE TRIGGER entries_no_late_insert BEFORE INSERT ON entries
 WHEN EXISTS(SELECT 1 FROM snapshots WHERE id=NEW.snapshot_id)
 BEGIN SELECT RAISE(ABORT,'snapshot immutable'); END;
CREATE TRIGGER snapshot_publish_guard BEFORE INSERT ON snapshots BEGIN
 SELECT CASE WHEN
 NOT EXISTS(SELECT 1 FROM entries WHERE snapshot_id=NEW.id AND path='.' AND kind='dir')
 OR NEW.entry_count<>(SELECT count(*) FROM entries WHERE snapshot_id=NEW.id)
 OR NEW.file_count<>(SELECT count(*) FROM entries WHERE snapshot_id=NEW.id AND kind='file')
 OR NEW.logical_bytes<>(SELECT coalesce(sum(size),0) FROM entries WHERE snapshot_id=NEW.id AND kind='file')
 OR EXISTS(SELECT 1 FROM entries e LEFT JOIN entries p
 ON p.snapshot_id=e.snapshot_id AND p.path=e.parent_path
 WHERE e.snapshot_id=NEW.id AND e.path<>'.' AND
 (p.kind IS NULL OR p.kind<>'dir'
 OR (e.parent_path='.' AND instr(e.path,'/')<>0)
 OR (e.parent_path<>'.' AND
 (substr(e.path,1,length(e.parent_path)+1)<>e.parent_path||'/'
 OR instr(substr(e.path,length(e.parent_path)+2),'/')<>0))))
 THEN RAISE(ABORT,'invalid manifest') END;
END;
"""
for table in ("entries", "snapshots"):
    for operation in ("UPDATE", "DELETE"):
        SCHEMA2 += f"""CREATE TRIGGER {table}_no_{operation.lower()}
BEFORE {operation} ON {table} BEGIN SELECT RAISE(ABORT,'immutable'); END;\n"""
