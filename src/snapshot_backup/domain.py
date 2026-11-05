from dataclasses import dataclass


class BackupError(Exception):
    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ObjectInfo:
    digest: str
    size: int


@dataclass(frozen=True)
class ManifestEntry:
    path: str
    parent_path: str | None
    kind: str
    digest: str | None
    size: int | None
    mode: int
    mtime_ns: int

    def values(self) -> tuple[str, str | None, str, str | None, int | None, int, int]:
        return (
            self.path,
            self.parent_path,
            self.kind,
            self.digest,
            self.size,
            self.mode,
            self.mtime_ns,
        )
