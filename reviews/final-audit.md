# Snapshot Backup Engine — remediation audit

**Date** 2026-11-14
**Base** `01b56045da76c324d28663985db16602debf9cb5`
**Verdict** **APPROVE** for the documented local filesystem CLI

**Medium, resolved.** A 72-directory source previously failed with a 64-descriptor limit. Iterative traversal reopens paths through pinned directory descriptors, validates directory stamps and bounds open descriptors independently of depth. The regression now backs up and restores the same deep fixture. Reopening components incurs work proportional to path depth.

**Low, resolved.** The wheel build backend now pins setuptools 84.2.1. CI builds the wheel with the locked backend and runs the suite against the installed distribution. The CI and documented bootstrap now use pip 26.2. The advisory lookup returned no known findings for indexed dependencies.

**Low, resolved.** A previously existing lock-failure test compared every open descriptor in the process and intermittently observed unrelated descriptors closing. It now checks descriptors for the source directory by device and inode. This preserves the leak assertion and removes dependence on unrelated cleanup.

| Check | Result | Evidence |
| --- | --- | --- |
| Installed-wheel maintained suite | PASS | 90 passed, 0 failed, 0 skipped. Separate focused rerun of the SQLite backup module passed all 16 tests. |
| SQLite and recovery | PASS | Tests exercise schema upgrade, rollback, busy handling, visibility, corruption, interruption and recovery. |
| Static and CI workflow checks | PASS | Ruff, strict mypy, actionlint and diff validation. Hosted Linux and macOS CI on the patch was SKIPPED. |
| Docker, CD and physical power interruption | SKIPPED | Standalone POSIX CLI. Fault evidence covers controlled I/O errors and process interruption. |

The portfolio can show two snapshots, deduplication, restore and interruption recovery while preserving the repository's private visibility.
