# November 2026 maintenance report

This independent rerun covered the local snapshot CLI, SHA-256 object storage, SQLite manifests, versioned restores, integrity verification, and recovery. The review found no application change necessary within the supported scope. This update records the results in the repository.

Python 3.14 ran all 89 maintained tests and 15 independent checks successfully on macOS. Ruff lint and formatting and strict mypy passed. The independent checks used disposable real files and an on-disk SQLite catalog to exercise version history, content reuse, interrupted publication, integrity failures, and independent restored copies. The maintained tests also cover controlled SIGKILL and I/O failure injection. CI verifies the maintained suite and CLI on Ubuntu and macOS.

The interruption exercises model process failures. Physical power loss, network filesystems, and backup to another host were outside this verification.

GitHub rulesets returned HTTP 403 on the current private plan. Merge requires independent review and successful pull request CI.
