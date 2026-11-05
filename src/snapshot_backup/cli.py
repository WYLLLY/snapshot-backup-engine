import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from .catalog import Repository
from .domain import BackupError
from .filesystem import disjoint
from .filesystem import scan as scan_source

app = typer.Typer(no_args_is_help=True)
console = Console()
errors = Console(stderr=True)


def execute(action: Callable[[], None]) -> None:
    try:
        action()
    except BackupError as exc:
        errors.print(str(exc), markup=False)
        raise typer.Exit(exc.code) from exc
    except (OSError, sqlite3.Error) as exc:
        errors.print(str(exc), markup=False)
        raise typer.Exit(1) from exc


@app.callback()
def options(ctx: typer.Context, repo: Annotated[Path, typer.Option()]) -> None:
    ctx.obj = repo


@app.command()
def init(ctx: typer.Context) -> None:
    execute(lambda: Repository.initialize(ctx.obj))


@app.command()
def scan(ctx: typer.Context, source: Path) -> None:
    def action() -> None:
        disjoint(ctx.obj, source)
        with Repository(ctx.obj):
            for entry in scan_source(source):
                console.print(f"{entry.kind} {entry.path!r} {entry.size}", markup=False)

    execute(action)


@app.command("backup")
def backup_command(ctx: typer.Context, source: Path) -> None:
    from .backup import backup

    def action() -> None:
        with Repository(ctx.obj) as repo:
            identifier = backup(repo, source, lambda value: errors.print(value, markup=False))
            typer.echo(identifier)

    execute(action)


@app.command()
def snapshots(ctx: typer.Context) -> None:
    def action() -> None:
        with Repository(ctx.obj) as repo:
            for row in repo.db.execute(
                "SELECT id,source_root,completed_ns,file_count,logical_bytes FROM snapshots ORDER BY completed_ns,id"
            ):
                console.print(repr(row), markup=False)

    execute(action)


@app.command("ls")
def list_contents(ctx: typer.Context, identifier: str) -> None:
    from .backup import load_manifest

    def action() -> None:
        with Repository(ctx.obj) as repo:
            for entry in load_manifest(repo, identifier):
                console.print(repr(entry), markup=False)

    execute(action)


@app.command("restore")
def restore_command(ctx: typer.Context, identifier: str, destination: Path) -> None:
    from .restore import restore

    def action() -> None:
        with Repository(ctx.obj) as repo:
            restore(repo, identifier, destination)

    execute(action)
